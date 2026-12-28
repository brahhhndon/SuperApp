"""HTTP surface for the trip section, mounted at `/api/trip`.

Reading, checking and researching never write to Notion; the edits at the
bottom are the only routes that do, each one a single change made straight
there (see edits.py):

  * `GET  /trips`            — every trip (Notion's Travel Plans) and which is current.
  * `POST /trips/{id}/pin`, `DELETE /trips/pin` — keep a trip as the current one, or let go.
  * `POST /trips/refresh`    — look at Travel Plans now (also every half hour: discovery.py).
  * `GET  /status`           — what is configured and when the last sync ran.
  * `POST /sync`             — read the trip from Notion now.
  * `GET  /plan`             — the trip, checked, with any research findings.
  * `POST /research/{kind}`  — start re-checking hours, or finding events.
  * `GET  /research`         — whether research can run, and how runs went.
  * `POST /nearby`           — what is near a point, worth going to, open now.
  * `GET  /digest`           — this morning's message, previewed, not sent.
  * `GET|POST /calendar`     — the trip in Google Calendar: status, on, off.
  * `POST /stops/{id}/booked`, `PATCH /stops/{id}`, `POST /stops`,
    `DELETE /stops/{id}`, `POST /places/{id}/status` — the edits.
  * `POST /stops/{id}/restore`, `POST /stops/{id}/booked/undo` — Undo for a
    removed stop and for one marked booked. The partner's own only; the owner, either's.

**Any route is for one trip**: `?trip=<id>` (a trip from `GET /trips`), Mexico City when
none is named (`/plan` alone answers for the current trip instead, or says there is none).
A trip this section does not have is a 404.

A Notion failure is a 502 carrying Notion's reason in words: "the integration
cannot see this page" and "the token is wrong" need different fixes, and both
arrive at this layer as an exception from someone else's server.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Optional

from fastapi import APIRouter, Body, Depends, File, HTTPException, Query, UploadFile
from starlette.concurrency import run_in_threadpool

from apps.trip import creation, db, discovery, geocode, plan, research, scope, sync, trips
from apps.trip.notion import Client, NotionError
from core import access, attribution, clock, cooldown

log = logging.getLogger("trip.routes")


async def _for_a_trip(trip: Optional[str] = Query(default=None, max_length=64)):
    """`?trip=` on any route: this request is for that trip, so everything below that says
    "the trip" (scope.resolve) answers for it. A trip the section does not have is a 404."""
    if not trip:
        yield
        return
    conn = db.connect()
    try:
        if not trips.known(conn, trip):
            raise HTTPException(404, "No such trip.")
    finally:
        conn.close()
    token = scope.set_request_trip(trip)
    try:
        yield
    finally:
        scope.reset_request_trip(token)


api_router = APIRouter(dependencies=[Depends(_for_a_trip)])


def _page_is_visible(page_id: str) -> None:
    """A route that names a Notion page (a stop or a place) answers for that page's trip, so the partner gets
    the same 404 for a page of a trip hidden from her (a private one) as for the trip itself (trips.known).
    A page the snapshot does not hold is left to the route, which answers its own 404."""
    if not access.is_partner():
        return
    conn = db.connect()
    try:
        row = conn.execute("SELECT trip_id FROM pages WHERE id = ?", (page_id,)).fetchone()
        if row is not None and not trips.known(conn, row["trip_id"]):
            raise HTTPException(404, "no such page in the trip")
    finally:
        conn.close()


def _trip_is_visible(trip_id: Optional[str] = None) -> None:
    """A route that acts on "the trip" (research) without naming a page: for the partner, the trip this
    request resolves to (`?trip=`, else Mexico City) must be one she can see, or it is the same 404 as the
    trip itself. `?trip=` is already checked by `_for_a_trip`; this also holds when the request names none."""
    if not access.is_partner():
        return
    conn = db.connect()
    try:
        if not trips.known(conn, scope.resolve(trip_id)):
            raise HTTPException(404, "No such trip.")
    finally:
        conn.close()


def _today() -> date:
    """Today on the trip's clock, not the server's."""
    from apps.trip import when

    return when.now().date()


@api_router.get("/status")
def status() -> dict:
    setup = sync.configured()
    return {"configured": setup["ok"], "missing": setup["missing"], **sync.last()}


def _nothing_new() -> dict:
    """The newest sync, answered as one that found nothing new: what a pull inside the gap
    between pulls gets (core/cooldown.py), so the screen keeps its plan and shows no error."""
    last = sync.last()
    good = dict(last["last_success"] or {})
    kept = [k for k in (good.get("changes") or {}) if k not in ("stops", "first")] or ["itinerary", "places"]
    good["changes"] = {k: {"added": 0, "changed": 0, "removed": 0} for k in kept}
    return {**last, "last_success": good, "skipped": "synced a moment ago"}


@api_router.post("/sync")
def run_sync() -> dict:
    setup = sync.configured()
    if not setup["ok"]:
        raise HTTPException(400, "Not configured: set {} in .env.".format(", ".join(setup["missing"])))
    # Pulling down on Trip: hers (2026-11-11) runs as the app, and inside a minute of another pull
    # it does no new work and answers as a sync that found nothing new.
    partner = access.is_partner()
    if partner and cooldown.hold("trip-sync"):
        return _nothing_new()
    if not partner:
        cooldown.note("trip-sync")
    try:
        with access.as_the_app():
            return sync.run()
    except NotionError as exc:
        raise HTTPException(502, str(exc))


def _day(value: Optional[str], what: str = "today") -> Optional[date]:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(400, "{} must be YYYY-MM-DD".format(what))


@api_router.get("/trips")
def list_trips(today: Optional[str] = None) -> dict:
    """Every trip in Travel Plans and which is current: the one pinned, else one in progress,
    else the next to start, else none (trips.py). `?today=` is the caller's date."""
    return trips.listing(_day(today))


@api_router.post("/trips/{trip_id}/pin")
def pin_trip(trip_id: str, today: Optional[str] = None) -> dict:
    """Keep this trip as the current one."""
    try:
        return trips.pin(trip_id, _day(today))
    except LookupError:
        raise HTTPException(404, "No such trip.")
    except trips.Refused as exc:
        raise HTTPException(400, str(exc))


@api_router.delete("/trips/pin")
def unpin_trip(today: Optional[str] = None) -> dict:
    """Let go of the pin: the current trip is chosen by date again."""
    return trips.pin(None, _day(today))


@api_router.post("/trips")
async def create_trip(body: dict = Body(...)) -> dict:
    """Make a new trip: a row in Travel Plans now, and its page (databases and days) in the
    background, shown in `GET /trips` as setting up. Needs name, start, end, timezone,
    currency and a home pin (creation.py says which is missing). `request_id` makes a tapped-twice
    Create the same trip."""
    person = attribution.current_person()          # read here: the work below runs as the app, which is the owner's
    try:
        with access.as_the_app():
            return await run_in_threadpool(_with_client, creation.create, body, None, person)
    except creation.Invalid as exc:
        raise HTTPException(400, str(exc))
    except NotionError as exc:
        raise HTTPException(502, str(exc))


@api_router.post("/trips/{trip_id}/setup")
async def set_up_trip(trip_id: str, body: Optional[dict] = Body(default=None)) -> dict:
    """Make the databases for a trip that has none (a row made in Notion), or pick a failed setup
    up where it stopped. `body` fills in what the row's columns do not say."""
    person = attribution.current_person()
    try:
        with access.as_the_app():
            return await run_in_threadpool(_with_client, creation.set_up_planning, trip_id, body or {}, person)
    except LookupError:
        raise HTTPException(404, "No such trip.")
    except creation.Forbidden as exc:
        raise HTTPException(403, str(exc))
    except creation.Invalid as exc:
        raise HTTPException(400, str(exc))
    except NotionError as exc:
        raise HTTPException(502, str(exc))


@api_router.post("/trips/geocode")
async def geocode_place(body: dict = Body(...)) -> dict:
    """Places matching `q` for the new-trip form: name, country, map pin, time zone and currency
    (geocode.py). A POST like the other routes that ask a live service something (search, events): it
    is not a read of the app's own data, and the browser keeps no copy of it. Read by the server so the
    browser never calls the service; open to the partner too (she can make a trip).

    `kind: "stay"` finds a hotel or a street address instead (geocode.search_stay: Google Places when
    GOOGLE_MAPS_API_KEY is set, else OpenStreetMap), near `near` ({lat, lon}: the trip's city), and says
    which service answered (`source`) so the screen can credit it."""
    query = body.get("q") if isinstance(body, dict) else None
    if not isinstance(query, str):
        raise HTTPException(400, "send q, the place to look for")
    kind = body.get("kind") or "city"
    if kind not in ("city", "stay"):
        raise HTTPException(400, "kind is city or stay")
    try:
        if kind == "stay":
            return await run_in_threadpool(geocode.search_stay, query, body.get("near"))
        return {"results": await run_in_threadpool(geocode.search, query)}
    except geocode.Unavailable as exc:
        raise HTTPException(502, str(exc))


@api_router.patch("/trips/{trip_id}")
async def change_trip(trip_id: str, body: dict = Body(...)) -> dict:
    """Change a trip's name, dates, place, time zone, currency or home pin (creation.update). A change
    of dates adds and removes Trip days rows and never deletes a stop. Never Mexico City."""
    person = attribution.current_person()
    try:
        with access.as_the_app():
            return await run_in_threadpool(_with_client, creation.update, trip_id, body, person)
    except LookupError:
        raise HTTPException(404, "No such trip.")
    except creation.Forbidden as exc:
        raise HTTPException(403, str(exc))
    except creation.Invalid as exc:
        raise HTTPException(400, str(exc))
    except NotionError as exc:
        raise HTTPException(502, str(exc))


@api_router.post("/trips/{trip_id}/trash")
async def trash_trip(trip_id: str) -> dict:
    """Move to Notion's trash what the app made for this trip (never Mexico City, never a row
    or database it did not create)."""
    person = attribution.current_person()
    try:
        with access.as_the_app():
            return await run_in_threadpool(_with_client, creation.trash, trip_id, person)
    except LookupError:
        raise HTTPException(404, "No such trip.")
    except creation.Forbidden as exc:
        raise HTTPException(403, str(exc))
    except creation.Invalid as exc:
        raise HTTPException(400, str(exc))
    except NotionError as exc:
        raise HTTPException(502, str(exc))


def _with_client(fn, *args):
    client = Client()
    try:
        return fn(client, *args)
    finally:
        client.close()


@api_router.post("/trips/refresh")
async def refresh_trips() -> dict:
    """Look at Travel Plans now: new, changed and gone trips, and a sync of those that matter."""
    with access.as_the_app():
        out = await run_in_threadpool(discovery.watch)
    if not out["ok"]:
        raise HTTPException(502, out.get("error") or "Notion could not be read.")
    return out


@api_router.get("/plan")
def get_plan(today: Optional[str] = None, trip: Optional[str] = None) -> dict:
    """`?today=YYYY-MM-DD` answers "what would this have said on that day".

    `?trip=` (any route) names the trip. Without it the plan is the current trip's, or an
    explicit `no_trip` answer when none is current (a past trip is not)."""
    on = _day(today)
    if not trip:
        current = trips.current_id(on)
        if current is None:
            return {"synced": False, "no_trip": True, "today": (on or date.today()).isoformat(),
                    "configured": True, "missing": []}
        with scope.use(current):
            return _plan_for(on, current)
    return _plan_for(on, scope.resolve(None))


def _plan_for(on: Optional[date], trip_id: str) -> dict:
    result = plan.build(on, trip_id=trip_id)
    conn = db.connect()
    try:
        setup = sync.ids_for(conn, trip_id)
    finally:
        conn.close()
    result["configured"] = setup["ok"]
    # Names only — which settings are blank, never what any of them holds.
    result["missing"] = setup["missing"]
    result["research"] = {"available": research.available(), "runs": research.status()}
    from apps.trip import calendar_sync

    calendar = calendar_sync.status()
    if access.is_partner():
        # The calendar is his (GET /calendar is refused to her), and its status is keyed by every trip that
        # ever reconciled, private ones included, with counts and times: she is told only whether it is on.
        calendar = {"enabled": calendar["enabled"]}
    result["calendar"] = calendar
    return result


@api_router.post("/research/{kind}")
def start_research(kind: str, force: bool = False) -> dict:
    """Start re-checking hours (`hours`) or finding events (`events`).

    Returns at once with the run; the work happens in the background and
    `GET /research` reports progress. A second request while one is going
    gets the one already going, not a second run spending the same budget.
    """
    if kind not in research.RUNNERS:
        raise HTTPException(404, "Unknown research: {}".format(kind))
    _trip_is_visible()
    if not sync.last()["last_success"]:
        raise HTTPException(409, "Sync the trip from Notion first — research works from it.")
    ready = research.available()
    if not ready["ok"]:
        raise HTTPException(409, "Research cannot run: {}.".format("; ".join(ready["reasons"])))
    return research.start(kind, force=force)


@api_router.get("/digest")
def preview_digest(today: Optional[str] = None) -> dict:
    """What this morning's message says, without sending it or syncing.

    `?today=YYYY-MM-DD` answers what it would have said on that morning.
    """
    from apps.trip import digest

    try:
        on = date.fromisoformat(today) if today else _today()
    except ValueError:
        raise HTTPException(400, "today must be YYYY-MM-DD")
    message = digest.compose(plan.build(on), on)
    return {"date": on.isoformat(), "send": message is not None,
            "title": message[0] if message else None, "body": message[1] if message else None}


@api_router.post("/nearby")
def post_nearby(lat: float = Body(...), lon: float = Body(...), date_: Optional[str] = Body(None, alias="date"),
                minute: Optional[int] = Body(None), kind: str = Body("all"), open_only: bool = Body(False),
                radius: float = Body(1500), limit: int = Body(25)) -> dict:
    """Places from the trip's research near a point, with open-now at the
    caller's own local date and minute (the phone's, not the server's). A POST
    like `/transit/leave`: a position goes in the body."""
    from apps.trip import nearby

    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise HTTPException(400, "lat and lon must be a real position")
    if kind != "all" and kind not in nearby.KINDS:
        raise HTTPException(400, "kind must be one of: all, {}".format(", ".join(sorted(nearby.KINDS))))
    if minute is not None and not 0 <= minute < 1440:
        raise HTTPException(400, "minute is minutes since midnight, 0 to 1439")
    if not 100 <= radius <= 6000:
        raise HTTPException(400, "radius must be 100 to 6000 meters")
    if not 1 <= limit <= 50:
        raise HTTPException(400, "limit must be 1 to 50")
    try:
        on = date.fromisoformat(date_) if date_ else _today()
    except ValueError:
        raise HTTPException(400, "date must be YYYY-MM-DD")
    if minute is None:
        from apps.trip import when
        now = when.now()
        minute = now.hour * 60 + now.minute
    return nearby.search(lat, lon, on, minute, kind=kind, open_only=open_only,
                         radius_m=radius, limit=limit)


@api_router.get("/calendar")
def calendar_status() -> dict:
    """Whether the trip is in Google Calendar, how many events, and how the last update went."""
    from apps.trip import calendar_sync

    return calendar_sync.status()


@api_router.post("/calendar")
def calendar_switch(body: dict = Body(...)) -> dict:
    """`{"enabled": true}` puts the trip in Google Calendar and keeps it there;
    `false` takes out every event this app put in, and nothing else."""
    from apps.trip import calendar_sync

    enabled = body.get("enabled") if isinstance(body, dict) else None
    if not isinstance(enabled, bool):
        raise HTTPException(400, "send {\"enabled\": true} or {\"enabled\": false}")
    if enabled and not sync.last()["last_success"]:
        raise HTTPException(409, "Sync the trip from Notion first.")
    result = calendar_sync.switch(enabled)
    if not result.get("ok"):
        raise HTTPException(409 if enabled else 502, result.get("message") or "the calendar update failed")
    return calendar_sync.status()


@api_router.get("/places")
def get_places(date_: Optional[str] = Query(None, alias="date"), minute: Optional[int] = None) -> dict:
    """Every place for the map, with open-now at the caller's date and minute
    on the trip's clock (defaults to now on that clock)."""
    from apps.trip import nearby, when

    if minute is not None and not 0 <= minute < 1440:
        raise HTTPException(400, "minute is minutes since midnight, 0 to 1439")
    try:
        on = date.fromisoformat(date_) if date_ else _today()
    except ValueError:
        raise HTTPException(400, "date must be YYYY-MM-DD")
    if minute is None:
        now = when.now()
        minute = now.hour * 60 + now.minute
    return nearby.map_places(on, minute)


# ── Edits: each one straight to Notion (see edits.py) ───────────────────────

def _editing(call):
    """Run an edit: a request the app can see is wrong is a 400; Notion
    refusing is a 502 carrying Notion's reason in words."""
    from apps.trip import edits

    try:
        return call(edits)
    except edits.ConfirmationChanged as exc:
        raise HTTPException(409, {"error": str(exc), "confirmation": exc.now})
    except edits.EditRefused as exc:
        raise HTTPException(400, str(exc))
    except NotionError as exc:
        raise HTTPException(502, str(exc))


def _text_field(body: dict, name: str) -> Optional[str]:
    value = body.get(name)
    if value is not None and not isinstance(value, str):
        raise HTTPException(400, "{} must be text".format(name))
    return value


@api_router.get("/gist/{page_id}")
def page_gist(page_id: str) -> dict:
    """The short version of a stop's or place's long note (gist.py).

    A GET, so the phone keeps its answer for the plane like any other read.
    """
    _page_is_visible(page_id)
    from apps.trip import gist
    from core import budget

    try:
        return gist.get(page_id, within_budget=lambda key: budget.within_budget(key, feature="trip"))
    except KeyError:
        raise HTTPException(status_code=404, detail="no such stop or place")
    except gist.GistError as exc:
        raise HTTPException(status_code=503, detail=str(exc))


@api_router.post("/menu")
async def read_menu(photo: UploadFile = File(...)) -> dict:
    """A menu photo read into dishes and prices (menu.py). Keeps nothing.

    `async` for `UploadFile.read`; the model call is synchronous, so it runs
    in the thread pool rather than holding the loop for its few seconds.
    """
    from apps.trip import menu
    from core import budget

    try:
        # One byte past the limit is enough to refuse it: an upload of any size is never all read into memory.
        data = await photo.read(menu.MAX_BYTES + 1)
    finally:
        await photo.close()
    try:
        return await run_in_threadpool(menu.read, data, photo.content_type or "", None, None,
                                       lambda key: budget.within_budget(key, feature="trip"))
    except menu.MenuOverBudget as exc:
        raise HTTPException(status_code=429, detail=str(exc))
    except menu.MenuError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@api_router.get("/weather")
def weather(refresh: bool = False) -> dict:
    """The forecast for the apartment, sixteen days out, kept three hours."""
    from apps.trip import outside

    return outside.forecast(force=refresh)


@api_router.get("/fx")
def fx(refresh: bool = False) -> dict:
    """What a peso is worth in dollars today, kept a day."""
    from apps.trip import outside

    return outside.rate(force=refresh)


@api_router.get("/pages/{page_id}/body")
def page_body(page_id: str, refresh: bool = False) -> dict:
    """The write-up on a Place or stop page, read from Notion on first request
    and kept until Notion edits the page."""
    _page_is_visible(page_id)
    from apps.trip import body

    try:
        return body.get(page_id, force=refresh)
    except KeyError:
        raise HTTPException(404, "no such page in the trip")
    except NotionError as exc:
        raise HTTPException(502, str(exc))


@api_router.get("/stops/{stop_id}/tickets")
def stop_tickets(stop_id: str) -> dict:
    """The stop's ticket files, with URLs fresh from Notion (they expire hourly)."""
    _page_is_visible(stop_id)
    from apps.trip import body

    try:
        return {"tickets": body.tickets(stop_id)}
    except KeyError:
        raise HTTPException(404, "no such stop in the trip")
    except NotionError as exc:
        raise HTTPException(502, str(exc))


@api_router.post("/stops/{stop_id}/reservation")
def set_reservation(stop_id: str, body: dict = Body(...)) -> dict:
    """Set a stop's Reservation status: Reconfirmed, Waitlist, Cancelled…"""
    _page_is_visible(stop_id)
    if not isinstance(body, dict) or not isinstance(body.get("status"), str):
        raise HTTPException(400, "send a status")
    return _editing(lambda e: e.set_reservation(stop_id, body["status"]))


@api_router.post("/stops/{stop_id}/booked")
def mark_booked(stop_id: str, body: dict = Body(default={})) -> dict:
    """Mark a stop booked, with whatever the venue gave as `confirmation` (left out: not touched). `opened` is what
    the form showed before it was typed over; a 409 says Notion has another, and what it is."""
    _page_is_visible(stop_id)
    fields = {k: _text_field(body if isinstance(body, dict) else {}, k) for k in ("confirmation", "opened")}
    return _editing(lambda e: e.mark_booked(stop_id, fields["confirmation"], opened=fields["opened"]))


@api_router.post("/stops/{stop_id}/booked/undo")
def undo_booked(stop_id: str, body: dict = Body(...)) -> dict:
    """Undo one Mark booked (`undo`, from its answer), unless the stop's booking was changed since."""
    _page_is_visible(stop_id)
    if not isinstance(body, dict) or not isinstance(body.get("undo"), str):
        raise HTTPException(400, "send the undo that Mark booked answered with")
    _editing(lambda e: e.undo_booked(stop_id, body["undo"]))
    return {"ok": True}


@api_router.patch("/stops/{stop_id}")
def edit_stop(stop_id: str, body: dict = Body(...)) -> dict:
    """Change a stop's `time` text, its `clock` ("19:30", or "" to clear) and `notes`."""
    _page_is_visible(stop_id)
    if not isinstance(body, dict):
        raise HTTPException(400, "send an object of time, clock and notes")
    fields = {k: _text_field(body, k) for k in ("time", "clock", "notes")}
    return _editing(lambda e: e.edit_stop(stop_id, **fields))


@api_router.post("/stops")
def add_stop(body: dict = Body(...)) -> dict:
    """Add a stop to a day (`day`, YYYY-MM-DD): either a place from the research (`place_id`) or a stop of its
    own (`name`, with an optional `kind`: Eat, Drink, See, Do, Shop or Event). Optional `clock`, `time`, `notes`."""
    if not isinstance(body, dict) or not (isinstance(body.get("place_id"), str) or isinstance(body.get("name"), str)):
        raise HTTPException(400, "send day and a place_id or a name")
    fields = {k: _text_field(body, k) for k in ("day", "clock", "time", "notes", "name", "kind", "place_id")}
    if fields["place_id"]:
        _page_is_visible(fields["place_id"])
    return _editing(lambda e: e.create_stop(fields["day"], name=fields["name"], place_id=fields["place_id"],
                                            clock=fields["clock"], time=fields["time"], kind=fields["kind"],
                                            notes=fields["notes"]))


@api_router.delete("/stops/{stop_id}")
def remove_stop(stop_id: str) -> dict:
    """Take back a stop the app added. Others are removed in Notion."""
    _page_is_visible(stop_id)
    undoable = _editing(lambda e: e.remove_added_stop(stop_id))
    return {"ok": True} if undoable else {"ok": True, "undo": None}


@api_router.post("/stops/{stop_id}/restore")
def restore_stop(stop_id: str) -> dict:
    """Undo of a removal: a stop the app added comes back out of Notion's trash, as it was."""
    _page_is_visible(stop_id)
    _trip_is_visible()                                   # removed, the stop's page no longer says which trip it is in
    _editing(lambda e: e.restore_added_stop(stop_id))
    return {"ok": True}


@api_router.post("/places")
def add_place(body: dict = Body(...)) -> dict:
    """Add a place to the trip's Places: `name`, optional `kind` (a Type: Restaurants, Cafés, Sights & museums ...),
    `address`, a map pin (`lat` and `lon`) and `notes`."""
    if not isinstance(body, dict) or not isinstance(body.get("name"), str):
        raise HTTPException(400, "send a name")
    fields = {k: _text_field(body, k) for k in ("name", "kind", "address", "notes")}
    return _editing(lambda e: e.add_place(fields["name"], kind=fields["kind"], address=fields["address"],
                                          lat=body.get("lat"), lon=body.get("lon"), notes=fields["notes"]))


@api_router.delete("/places/{place_id}")
def remove_place(place_id: str) -> dict:
    """Take back a place the app added. Others are removed in Notion."""
    _page_is_visible(place_id)
    _editing(lambda e: e.remove_added_place(place_id))
    return {"ok": True}


@api_router.post("/places/{place_id}/status")
def place_status(place_id: str, body: dict = Body(...)) -> dict:
    """Set a place's Status: Want to go, Booked, Been, Skip — or null to clear."""
    _page_is_visible(place_id)
    if not isinstance(body, dict) or "status" not in body:
        raise HTTPException(400, "send a status, or null to clear it")
    status = _text_field(body, "status")
    return _editing(lambda e: e.set_place_status(place_id, status))


@api_router.post("/places/{place_id}/live")
def place_live_check(place_id: str, body: dict = Body(default={})) -> dict:
    """Check now: ask the place's booking platform what is open on one night.

    Read-only and anonymous (core/availability.py): it never books. The
    answer goes to the place's "Last check" in Notion as a sentence; if
    Notion can't be written the answer still comes back, saying so.
    """
    _page_is_visible(place_id)
    import json
    from datetime import date as _date

    from core import availability

    from apps.trip import db as trip_db, edits, when

    day_text = body.get("date") if isinstance(body, dict) else None
    try:
        day = _date.fromisoformat(str(day_text))
    except (TypeError, ValueError):
        raise HTTPException(400, "date is YYYY-MM-DD")
    party = body.get("party", 2) if isinstance(body, dict) else 2
    if not isinstance(party, int) or not 1 <= party <= 20:
        raise HTTPException(400, "party is a number from 1 to 20")
    if day < when.now().date():
        raise HTTPException(400, "that night has already happened")
    conn = trip_db.connect()
    try:
        row = conn.execute("SELECT props FROM pages WHERE source = 'places' AND id = ?", (place_id,)).fetchone()
    finally:
        conn.close()
    if row is None:
        raise HTTPException(404, "no such place in the trip's research")
    props = json.loads(row["props"])
    link = props.get("Booking link")
    try:
        found = availability.check(link, day, party)
    except availability.CannotCheck as exc:
        raise HTTPException(422, str(exc))
    except availability.CheckFailed as exc:
        raise HTTPException(502, str(exc))
    name = availability.PLATFORM_NAMES.get(found.platform, found.platform)
    checked = when.now()
    night = "{} {} {}".format(day.strftime("%a"), day.strftime("%b"), day.day)
    stamp = clock.moment(checked)
    if found.listed:
        answer = "{} on {}{}".format(found.summary(10), name, " — {}".format(found.note) if found.note else "")
    else:
        # Never "nothing": the platform won't book this listing (or this
        # date), and the note says which in a sentence of its own.
        answer = found.note
    line = "{} for {}: {} · checked {}".format(night, party, answer, stamp)
    saved = True
    try:
        edits.set_place_last_check(place_id, line)
    except (edits.EditRefused, NotionError) as exc:
        log.warning("trip: a live check's answer could not be written to Notion: %s", exc)
        saved = False
    place = props.get("Name") or found.venue or "That place"
    if not found.listed:
        message = "{} isn't bookable on {}: {}".format(place, name, found.note)
    elif found.slots:
        message = "{}: {}".format(place, found.summary(8))
    else:
        message = "{}: nothing for {} that night".format(place, party)
    return {**found.as_dict(), "message": message, "last_check": line, "saved_to_notion": saved}


@api_router.get("/research")
def research_status() -> dict:
    return {"available": research.available(), "runs": research.status()}


# ── Bookings from mail, flight status, transit times ────────────────────────
#
# Reads open to the partner for a trip she can see: the trip's bookings, its flights' status, and
# the legs and "leave by". The Unfiled tray, filing, the itinerary confirm and the flight budget are
# the owner's (core/access.py: the tray and the budget are named in PARTNER_DENY; the writes are not
# on her list), and each refuses her itself as well.

def _owner_only() -> None:
    if access.is_partner():
        raise HTTPException(404, "Not found.")


def _booking_call(call):
    from apps.trip import bookings, edits

    try:
        return call(bookings)
    except bookings.Refused as exc:
        raise HTTPException(400, str(exc))
    except edits.EditRefused as exc:
        raise HTTPException(400, str(exc))
    except LookupError as exc:
        raise HTTPException(404, str(exc).strip("'\"") or "no such booking")
    except NotionError as exc:
        raise HTTPException(502, str(exc))


@api_router.get("/bookings")
def trip_bookings() -> dict:
    """The trip's flights and stays read from confirmation emails (bookings.py), with each flight's status."""
    _trip_is_visible()
    from apps.trip import bookings, flights

    owner = not access.is_partner()
    listed = bookings.for_trip(None)
    if not owner:
        # The guess kept beside a booking may be a private trip's id (two trips held its dates): not hers.
        listed = [{k: v for k, v in b.items() if k not in ("suggested_trip", "how")} for b in listed]
        # A change still on offer is his to answer, and may come from a booking in his tray: she is told of one made.
        for b in listed:
            if b["change"] and b["change"]["state"] != "applied":
                b["change"] = None
    out = {"bookings": listed, "flights": flights.for_trip(None, owner=owner)}
    if owner:
        out["unfiled"] = len(bookings.unfiled())
    return out


@api_router.get("/bookings/unfiled")
def unfiled_bookings() -> dict:
    """The Unfiled tray: what the model read, or what matched no one trip. The owner's alone."""
    _owner_only()
    from apps.trip import bookings

    listed = trips.listing()
    return {"bookings": bookings.unfiled(),
            "trips": [{"id": t["id"], "name": t["name"], "start": t["start"], "end": t["end"]}
                      for t in listed["trips"] if not t["gone"]]}


@api_router.post("/bookings/{booking_id}/file")
def file_booking(booking_id: int, body: dict = Body(...)) -> dict:
    """File a booking on a trip (`trip_id`), or back in the tray (`trip_id: null`)."""
    _owner_only()
    if not isinstance(body, dict) or not (body.get("trip_id") is None or isinstance(body.get("trip_id"), str)):
        raise HTTPException(400, "send trip_id")
    return _booking_call(lambda b: b.file(booking_id, body.get("trip_id")))


@api_router.post("/bookings/{booking_id}/dismiss")
def dismiss_booking(booking_id: int) -> dict:
    _owner_only()
    return _booking_call(lambda b: b.dismiss(booking_id))


@api_router.post("/bookings/{booking_id}/add")
def add_booking(booking_id: int) -> dict:
    """The owner's confirm: the booking becomes a booked stop in Notion, through edits.py."""
    _owner_only()
    return _booking_call(lambda b: b.add_to_itinerary(booking_id))


@api_router.post("/bookings/{booking_id}/change")
def answer_booking_change(booking_id: int, body: dict = Body(...)) -> dict:
    """The owner's answer to a change an email made: put it on the stop in Notion (`apply: true`), or leave the stop."""
    _owner_only()
    if not isinstance(body, dict) or not isinstance(body.get("apply"), bool):
        raise HTTPException(400, "send apply, true or false")
    return _booking_call(lambda b: b.answer_change(booking_id, body["apply"]))


@api_router.get("/flights")
def trip_flights() -> dict:
    """The trip's tracked flights: gate, delay, cancellation, when last asked (flights.py)."""
    _trip_is_visible()
    from apps.trip import flights

    return flights.for_trip(None, owner=not access.is_partner())


@api_router.get("/flights/settings")
def flight_settings() -> dict:
    """Whether flight status is on, and this month's AeroAPI spend against its budget. The owner's."""
    _owner_only()
    from apps.trip import flights

    conn = db.connect()
    try:
        return {**flights.configured(), **flights.spend(conn)}
    finally:
        conn.close()


@api_router.post("/flights/settings")
def set_flight_settings(body: dict = Body(...)) -> dict:
    """`budget_cents`: the most AeroAPI may cost this app in a month (the Personal tier's first $5 are free)."""
    _owner_only()
    from apps.trip import flights

    if not isinstance(body, dict) or "budget_cents" not in body:
        raise HTTPException(400, "send budget_cents")
    try:
        return {**flights.configured(), **flights.set_budget(body["budget_cents"])}
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@api_router.get("/transit/legs")
def transit_legs(date_: str = Query(..., alias="date", max_length=10)) -> dict:
    """The legs between one day's stops: Google's transit time where configured, the walk always."""
    _trip_is_visible()
    from apps.trip import transit

    try:
        return transit.legs(date_)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@api_router.post("/transit/leave")
def transit_leave(body: dict = Body(...)) -> dict:
    """When to leave from here (`lat`, `lon`, in the body so a location is never in a URL) for `stop_id`."""
    _trip_is_visible()
    from apps.trip import transit

    if not isinstance(body, dict) or not isinstance(body.get("stop_id"), str):
        raise HTTPException(400, "send lat, lon and stop_id")
    try:
        lat, lon = float(body.get("lat")), float(body.get("lon"))
    except (TypeError, ValueError):
        raise HTTPException(400, "lat and lon are numbers")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise HTTPException(400, "lat is -90 to 90 and lon -180 to 180")
    _page_is_visible(body["stop_id"])
    try:
        return transit.leave_by({"lat": lat, "lon": lon}, body["stop_id"])
    except LookupError as exc:
        raise HTTPException(404, str(exc).strip("'\""))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
