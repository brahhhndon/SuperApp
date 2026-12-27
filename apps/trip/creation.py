"""Making a trip in the app (the owner, 2026-11-11: new trips are made in the app, which makes the
trip's Notion databases from a template; Notion stays the system of record).

`create` writes a row to Notion's Travel Plans database (the trip's name, dates and, in columns
the app adds to Travel Plans once, where, time zone, home base and currency), keeps the app's own
row for it in `trips`, and then builds the trip's page: a 🏠 callout and a start-here note, then
the databases of `template.py` (Places, Itinerary, Trip days, Crawl stops, Crawls) and one Trip
days row for each date. About forty requests, which is why it runs in the background and the
trips list shows the trip as "Setting up…" meanwhile.

**It is resumable and never makes a second of anything.** `trips.setup` is a JSON record of each
step (`pending`, `started`, `done`, or `adopted` for something that was already there), and the
ids of what was made. A step that failed is retried from itself. A step left `started` (the call
may have landed with the answer lost) first looks at the page for what it would make and adopts
it. A run that died with the process shows as failed ("interrupted") with a Retry. Nothing is ever
left half-made and invisible: the row is in Travel Plans and in the list from the first step.

**A new trip never falls back to Mexico City.** Its time zone, home pin and currency are required
(config.py would otherwise default to Mexico City's, with a warning): a request without one is
refused with a message that names it. `set_up_planning` does the same for a row someone made
in Notion by hand, reading what that row already says in its columns first.

**Trash** moves to Notion's trash only what the app made: the databases it created, and the row if
it created that too. A row the owner made himself stays, and goes back to being an idea. Mexico
City's page and databases are never touched here: it has no setup record, so every call refuses.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import threading
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

from apps.trip import config, db, discovery, scope, template, trips
from apps.trip.notion import Client, NotionError, flatten, normalize_id
from core.notion import b_callout, b_paragraph, p_checkbox, p_date, p_number, p_place, p_select, p_text, p_title

log = logging.getLogger("trip.creation")

# What a trip's setup goes through, in order. `row` is making Travel Plans' row (or adopting one
# the owner made); the databases are in template.ORDER; `day_rows` is one Trip days row per date.
STEPS = ("columns", "row", "callout") + template.ORDER + ("day_rows", "finish")

START_HERE = ("Start here: add the places you might go to the Places database, then put stops on days "
              "in the Itinerary. The app reads both, and the day-by-day plan builds itself from the Itinerary.")

# A run in this process, by trip id: a trip whose record says `running` and that is not here died
# with the last process, and is shown as interrupted.
_running: Dict[str, threading.Thread] = {}
_lock = threading.Lock()
# Requests being made right now, by request id: a second Create with the same id while the first is in
# Notion is told so, and makes nothing (there is one worker, so this is the whole of "at once").
_creating: set = set()

BACKGROUND = True            # tests set this False to run a setup to its end before answering


class Invalid(ValueError):
    """The request is wrong in a way the app can say: a 400."""


class Forbidden(PermissionError):
    """The person asking may not change this trip: a 403. The owner may change any trip the app made; the
    partner only one she made (the owner, 2026-11-12: "let the partner also create trips")."""


def _may_change(row: sqlite3.Row, person: str) -> None:
    if person == "partner" and row["private"]:
        raise LookupError("No such trip.")          # a trip she must not see is a trip that is not there (a 404, never a 403)
    if person == "partner" and row["created_by"] != "partner":
        raise Forbidden("Only the person who made a trip can change it.")


# ── The request ──────────────────────────────────────────────────────────────

def _text(value: Any, field: str, limit: int, required: bool = False) -> Optional[str]:
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise Invalid("Give the trip a {}.".format(field))
        return None
    if not isinstance(value, str):
        raise Invalid("The {} must be text.".format(field))
    value = " ".join(value.split())
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise Invalid("The {} has characters that cannot be used.".format(field))
    if len(value) > limit:
        raise Invalid("The {} is longer than {} characters.".format(field, limit))
    return value


def _day(value: Any, field: str) -> date:
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        raise Invalid("The trip's {} date must look like 2026-12-01.".format(field))


def _number(value: Any, field: str, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise Invalid("The home base's {} must be a number.".format(field))
    try:
        number = float(value)
    except ValueError:
        raise Invalid("The home base's {} must be a number.".format(field))
    if not (low <= number <= high):
        raise Invalid("The home base's {} must be between {} and {}.".format(field, low, high))
    return number


def _zone(value: Any) -> str:
    zone = _text(value, "time zone", 60)
    if not zone:
        raise Invalid("Give the trip's time zone, like Europe/Paris: without one it would read as Mexico City.")
    if not config.zone_ok(zone):
        raise Invalid("{!r} is not a time zone name; use one like Europe/Paris or America/New_York.".format(zone))
    return zone


def _currency(value: Any) -> str:
    code = (_text(value, "currency", 20) or "").upper()
    if not re.fullmatch(r"[A-Z]{3}", code):
        raise Invalid("Give the trip's currency as a three-letter code like EUR or MXN: without one it would read as pesos.")
    if not config.currency_ok(code):
        raise Invalid("{} is not a currency code; use one like EUR, USD or MXN.".format(code))
    return code


def _home(home: Any) -> Dict[str, Any]:
    if not isinstance(home, dict) or home.get("lat") in (None, "") or home.get("lon") in (None, ""):
        raise Invalid("Give the trip's home base as a map pin (latitude and longitude): without one the weather "
                      "and the map would read as Mexico City.")
    return {"lat": _number(home["lat"], "latitude", -90, 90), "lon": _number(home["lon"], "longitude", -180, 180),
            "label": _text(home.get("label"), "home base name", 120), "address": _text(home.get("address"), "address", 200),
            "note": _text(home.get("note"), "stay note", 200)}


def validate(req: Dict[str, Any]) -> Dict[str, Any]:
    """The request as the app keeps it, or `Invalid` saying what to change. Time zone, home pin and
    currency are required: a new trip must not read as Mexico City."""
    if not isinstance(req, dict):
        raise Invalid("Send the trip as a JSON object.")
    out: Dict[str, Any] = {"name": _text(req.get("name"), "name", 120, required=True)}
    start, end = _day(req.get("start"), "start"), _day(req.get("end") or req.get("start"), "end")
    try:
        template.days_between(start, end)
    except ValueError as exc:
        raise Invalid(str(exc)[0].upper() + str(exc)[1:] + ".")
    out["start"], out["end"] = start.isoformat(), end.isoformat()
    out["where"] = _text(req.get("where"), "place", 120)
    out["city"] = _text(req.get("city"), "city", 80) or out["where"]
    out["local_city"] = _text(req.get("local_city"), "local city name", 80)
    out["language"] = _text(req.get("language"), "language", 40)
    country = (_text(req.get("country"), "country", 2) or "").upper()
    if country and not re.fullmatch(r"[A-Z]{2}", country):
        raise Invalid("The country is a two-letter code like FR or MX.")
    out["country"] = country or None
    units = (_text(req.get("units"), "units", 10) or "").lower()
    if units and units not in ("metric", "imperial"):
        raise Invalid("Units are metric or imperial.")
    out["units"] = units or None
    private = req.get("private", False)
    if not isinstance(private, bool):
        raise Invalid("Private is on or off.")
    out["private"] = private
    out["timezone"] = _zone(req.get("timezone"))
    out["currency"] = _currency(req.get("currency"))
    out["home"] = _home(req.get("home"))
    meals = req.get("meals")
    if meals is not None:
        if not isinstance(meals, dict) or not all(isinstance(k, str) and isinstance(v, (list, tuple)) and len(v) == 2
                                                  and all(isinstance(x, int) and not isinstance(x, bool) for x in v)
                                                  and 0 <= v[0] < v[1] <= 1440 for k, v in meals.items()):
            raise Invalid("Meal times are {name: [start, end]} in minutes from midnight, start before end.")
        out["meals"] = {k: list(v) for k, v in meals.items()}
    request_id = _text(req.get("request_id"), "request id", 80)
    if request_id:
        out["request_id"] = request_id
    return out


# ── The record ───────────────────────────────────────────────────────────────

def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def record(conn: sqlite3.Connection, trip_id: str) -> Optional[Dict[str, Any]]:
    row = conn.execute("SELECT setup FROM trips WHERE id = ?", (trip_id,)).fetchone()
    if row is None or not row["setup"]:
        return None
    try:
        return json.loads(row["setup"])
    except ValueError:
        return None


def trashed_ids(conn: sqlite3.Connection) -> set:
    """The trips the app has moved to Notion's trash (`trash`) and not set up again since: nothing of theirs
    belongs on the calendar, and their flights are not followed."""
    out = set()
    for row in conn.execute("SELECT id, setup FROM trips WHERE setup IS NOT NULL").fetchall():
        try:
            if (json.loads(row["setup"]) or {}).get("state") == "trashed":
                out.add(row["id"])
        except (ValueError, AttributeError):
            continue
    return out


def _save(conn: sqlite3.Connection, trip_id: str, state: Dict[str, Any]) -> None:
    state["updated_at"] = _now()
    conn.execute("UPDATE trips SET setup = ? WHERE id = ?", (json.dumps(state, ensure_ascii=False), trip_id))
    conn.commit()


def _fresh(request: Dict[str, Any], by_app_row: bool) -> Dict[str, Any]:
    return {"v": 1, "by_app": True, "state": "running", "step": "columns", "error": None,
            "steps": {s: "pending" for s in STEPS}, "ids": {}, "request": request,
            "created": {"page": by_app_row, "databases": []}, "day_rows": [], "started_at": _now()}


def status(conn: sqlite3.Connection, trip_id: str) -> Optional[Dict[str, Any]]:
    """What the list shows of a trip's setup: `{state, step, error, done, total}`, or None when the
    trip was never set up by the app (Mexico City, a trip found in Notion with a plan)."""
    state = record(conn, trip_id)
    if not state or state.get("state") == "trashed":
        return None
    shown = state.get("state")
    error = state.get("error")
    if shown == "running" and trip_id not in _running:
        shown, error = "failed", error or "It was interrupted when the app restarted. Retry will pick up where it stopped."
    steps = state.get("steps") or {}
    done = sum(1 for v in steps.values() if v in ("done", "adopted"))
    return {"state": shown, "step": state.get("step"), "error": error, "done": done, "total": len(STEPS),
            "by_app": bool(state.get("by_app"))}


def setting_up(conn: sqlite3.Connection, trip_id: str) -> bool:
    """Whether the app is in the middle of making this trip's page (so Notion's watcher leaves its databases alone)."""
    state = record(conn, trip_id)
    return bool(state and state.get("state") in ("running", "failed") and state.get("by_app"))


# ── Travel Plans' columns ────────────────────────────────────────────────────

def ensure_columns(client: Client, source: str) -> List[str]:
    """Add Travel Plans' Where, Time zone, Home base, Currency and Status columns where they are
    absent, and only those: an existing column is left alone. A column that exists with another
    type is an error that says so (writing a place to a text column would fail row by row)."""
    have = client.data_source(source).get("properties") or {}
    missing: Dict[str, Any] = {}
    for prop in template.TRAVEL_PLANS_COLUMNS:
        found = have.get(prop.name)
        if found is None:
            missing[prop.name] = template.property_body(prop)
        elif found.get("type") != prop.type:
            raise NotionError("Travel Plans already has a {!r} column of type {}, and the app needs it to be {}. "
                              "Rename or change that column in Notion, then retry.".format(
                                  prop.name, found.get("type"), prop.type))
    if missing:
        client.update_data_source(source, missing)
    return sorted(missing)


def _row_properties(req: Dict[str, Any], status_name: str = "Planning") -> Dict[str, Any]:
    home = req["home"]
    props: Dict[str, Any] = {"Name": p_title(req["name"]), "Date": p_date(req["start"], req["end"]),
                             "Time zone": p_text(req["timezone"]), "Currency": p_text(req["currency"]),
                             "Home base": p_place(home["lat"], home["lon"], home.get("label"), home.get("address")),
                             "Status": p_select(status_name)}
    if req.get("where"):
        props["Where"] = p_text(req["where"])
    for column, key in (("Language", "language"), ("Country", "country")):
        if req.get(key):
            props[column] = p_text(req[key])
    if req.get("units"):
        props["Units"] = p_select(req["units"])
    props["Private"] = p_checkbox(bool(req.get("private")))
    if req.get("request_id"):
        props["App id"] = p_text(req["request_id"])
    return props


# ── Starting ─────────────────────────────────────────────────────────────────

def _existing_by_request(conn: sqlite3.Connection, request_id: str, person: str = "me") -> Optional[str]:
    for row in conn.execute("SELECT id, setup, created_by, private FROM trips WHERE setup IS NOT NULL").fetchall():
        try:
            if (json.loads(row["setup"]).get("request") or {}).get("request_id") == request_id:
                _not_someone_elses(row, person)
                return row["id"]
        except ValueError:
            continue
    return None


def _not_someone_elses(row: Any, person: str) -> None:
    """A Create that names another person's request id (ids are made on the phone, so only by a replay) is told
    nothing about that trip: not its id, name or dates, and never a private one's (review 2026-11-15). The owner
    sees every trip, so only the partner's Create is held to this."""
    if person == "partner" and row is not None and (row["private"] or row["created_by"] != "partner"):
        raise Invalid("That request was already used. Start the trip again.")


def _insert_trip(conn: sqlite3.Connection, page: Dict[str, Any], req: Dict[str, Any], state: Dict[str, Any],
                 person: str = "me") -> None:
    home = req["home"]
    # An upsert: the watcher may have read the new row between Notion making it and this save, and its
    # own insert must not turn the save into an error (and an orphan row that nothing can trash).
    conn.execute(
        "INSERT INTO trips (id, name, start_date, end_date, kind, where_, timezone, currency, home_lat, home_lon, home_label, "
        "city, local_city, language, meals, url, row_edited, setup, discovered_at, seen_at, "
        "country, units, private, created_by) "
        "VALUES (?,?,?,?,'idea',?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(id) DO UPDATE SET name = excluded.name, start_date = excluded.start_date, end_date = excluded.end_date, "
        "where_ = excluded.where_, timezone = excluded.timezone, currency = excluded.currency, home_lat = excluded.home_lat, "
        "home_lon = excluded.home_lon, home_label = excluded.home_label, city = excluded.city, local_city = excluded.local_city, "
        "language = excluded.language, meals = excluded.meals, url = excluded.url, row_edited = excluded.row_edited, "
        "setup = excluded.setup, gone_at = NULL, seen_at = excluded.seen_at, country = excluded.country, "
        "units = excluded.units, private = excluded.private, created_by = excluded.created_by",
        (page["id"], req["name"], req["start"], req["end"], req.get("where"), req["timezone"], req["currency"],
         home["lat"], home["lon"], home.get("label") or req.get("where") or req["name"], req.get("city"),
         req.get("local_city"), req.get("language"), json.dumps(req["meals"]) if req.get("meals") else None,
         page.get("url"), page.get("last_edited_time"), json.dumps(state, ensure_ascii=False), _now(), _now(),
         req.get("country"), req.get("units"), 1 if req.get("private") else 0, "partner" if person == "partner" else "me"))
    conn.commit()


def _made_of_local(conn: sqlite3.Connection, trip_id: str) -> Dict[str, Any]:
    """What the app's own row says an earlier try of this request made."""
    row = conn.execute("SELECT name, start_date, end_date, timezone, currency FROM trips WHERE id = ?", (trip_id,)).fetchone()
    return {"name": row["name"], "start": row["start_date"], "end": row["end_date"],
            "timezone": row["timezone"], "currency": row["currency"]} if row else {}


def _made_of_row(page: Dict[str, Any]) -> Dict[str, Any]:
    """What Travel Plans' row an earlier try made says (its Name, Date, Time zone, Currency)."""
    props = flatten(page)["props"]
    span = props.get("Date") if isinstance(props.get("Date"), dict) else {}
    return {"name": props.get("Name"), "start": (span or {}).get("start"), "end": (span or {}).get("end") or (span or {}).get("start"),
            "timezone": props.get("Time zone"), "currency": props.get("Currency")}


def _same_attempt(made: Dict[str, Any], request: Dict[str, Any]) -> None:
    """A Create found an earlier try of the same request (a tap twice, or a lost answer). It goes on only
    when the form is the same: with a changed name or dates it would make the app's trip and Notion's row
    disagree (the row says Paris in December, the app Lyon in May, and the next look reverts it). So it
    stops, and says what that try made."""
    if not made:
        return
    differs = [k for k in ("name", "start", "end", "timezone", "currency")
               if made.get(k) not in (None, "") and made.get(k) != request.get(k)]
    if differs:
        raise Invalid("An earlier try of this trip already made {} ({} to {}) in Travel Plans. Change it with Edit trip, "
                      "or start a new trip.".format(made.get("name") or "a trip", made.get("start") or "?", made.get("end") or "?"))


def _find_by_marker(client: Client, source: str, request_id: str) -> Optional[Dict[str, Any]]:
    """The Travel Plans row an earlier try of this request made (its `App id` column holds the request id),
    for a Create whose answer was lost after Notion made the row. Checked again here, not left to the
    filter alone: only a row that really carries the id is ours, never one of the owner's."""
    for row in client.query(source, filter={"property": "App id", "rich_text": {"equals": request_id}}):
        if flatten(row)["props"].get("App id") == request_id:
            return row
    return None


def create(client: Client, req: Dict[str, Any], source: Optional[str] = None, person: str = "me") -> Dict[str, Any]:
    """Start a new trip: Travel Plans' row and the app's row for it, now; the rest of its page in
    the background (`start`). Answers `{id, setup, created}`; raises `Invalid` for a request that is
    wrong and `NotionError` when Notion refuses (nothing is then half-made: the row is the first
    write, and if even that fails there is nothing).

    **One trip per request.** The request id is written into the row (`App id`). A Create whose
    answer was lost after Notion made the row is found by it on the next try and carried on, not made
    again; a second Create with the same id while the first is still in Notion is told so and makes nothing."""
    request = validate(req)
    if person == "partner" and request.get("private"):
        raise Invalid("Planning privately hides a trip from your partner; the owner sees every trip, so there is nothing to hide "
                      "from. Leave it off.")
    request_id = request.get("request_id")
    if request_id:
        with _lock:
            if request_id in _creating:
                raise Invalid("That trip is already being made; give it a moment.")
            _creating.add(request_id)
    try:
        return _create(client, request, source, person)
    finally:
        if request_id:
            with _lock:
                _creating.discard(request_id)


def _create(client: Client, request: Dict[str, Any], source: Optional[str], person: str = "me") -> Dict[str, Any]:
    conn = db.connect()
    try:
        if request.get("request_id"):
            same = _existing_by_request(conn, request["request_id"], person)
            if same:                                              # a tapped-twice Create: the same trip
                _same_attempt(_made_of_local(conn, same), request)
                return {"id": same, "setup": status(conn, same), "created": False}
        source = source or discovery.trips_source(client, conn)
        ensure_columns(client, source)
        page = _find_by_marker(client, source, request["request_id"]) if request.get("request_id") else None
        if page is None:
            page = client.create_page(source, _row_properties(request))
        else:                                                     # a lost answer: carry on only with the SAME trip
            mine = conn.execute("SELECT created_by, private FROM trips WHERE id = ?",
                                (normalize_id(page["id"]),)).fetchone()
            if mine is None and person == "partner" and trips.row_config(flatten(page)["props"]).get("private"):
                raise Invalid("That request was already used. Start the trip again.")
            _not_someone_elses(mine, person)
            _same_attempt(_made_of_row(page), request)
        state = _fresh(request, by_app_row=True)
        state["ids"]["page"] = page["id"]
        state["ids"]["source"] = source
        state["steps"]["columns"] = "done"
        state["steps"]["row"] = "done"
        state["step"] = "callout"
        _insert_trip(conn, page, request, state, person)
        trip_id = page["id"]
    finally:
        conn.close()
    start(client, trip_id)
    trips.notify_changed()                                         # Money learns of it (and whether it is private)
    conn = db.connect()
    try:
        return {"id": trip_id, "setup": status(conn, trip_id), "created": True}
    finally:
        conn.close()


def set_up_planning(client: Client, trip_id: str, extra: Optional[Dict[str, Any]] = None,
                    person: str = "me") -> Dict[str, Any]:
    """Make the databases for a row that has none yet (an idea: someone made the row in Notion).
    The row's own columns and what `extra` says give the settings; what is still missing is
    refused by name. Never for Mexico City or a trip that already has a plan."""
    if trip_id == scope.DEFAULT_TRIP_ID:
        raise Invalid("Mexico City already has its plan.")
    conn = db.connect()
    try:
        row = conn.execute("SELECT * FROM trips WHERE id = ? AND hidden_at IS NULL", (trip_id,)).fetchone()
        if row is None:
            raise LookupError("No such trip.")
        _may_change(row, person)
        if row["gone_at"]:
            raise Invalid("That trip is no longer in Travel Plans.")
        state = record(conn, trip_id)
        if row["itinerary_ds"] and row["places_ds"]:
            raise Invalid("That trip already has a plan.")
        if state and state.get("state") in ("running", "failed"):
            return retry(client, trip_id)
        extra = dict(extra or {})
        for key in ("name", "start", "end"):        # the row's own Name and Date are the record: never overridden here
            extra.pop(key, None)
        page = client.page(trip_id)
        merged = _config_from_row(row, flatten(page)["props"])
        says = trips.row_config(flatten(page)["props"])
        for key, value in extra.items():
            if value in (None, ""):
                continue
            # The row's own columns are the record (Notion first): a value that disagrees with a filled one is
            # refused, not kept locally to be reverted by the next look.
            if isinstance(says.get(key), str) and says[key] != value:
                raise Invalid("The row's {} column says {!r}; change it in Notion if it is wrong.".format(key, says[key]))
            merged[key] = value
        merged["name"] = row["name"]
        merged["start"] = merged.get("start") or row["start_date"]
        merged["end"] = merged.get("end") or row["end_date"] or merged["start"]
        request = validate(merged)
        source = discovery.trips_source(client, conn)
        ensure_columns(client, source)
        # Only the columns that were blank: the owner's own Status ("Booked") and the rest are his.
        have = flatten(page)["props"]
        props = {k: v for k, v in _row_properties(request).items() if k not in ("Name", "Date") and _blank(have.get(k))}
        if props:
            client.update_page(trip_id, props)
        new = _fresh(request, by_app_row=False)
        new["ids"]["page"], new["ids"]["source"] = trip_id, source
        # What was already on his page, so a database found there later that is not in this list is one the
        # app made whose answer was lost, and Trash takes it.
        new["ids"]["preexisting"] = sorted(d["database_id"] for d in client.child_databases(trip_id).values()
                                           if d.get("database_id"))
        new["steps"].update({"columns": "done", "row": "adopted"})
        new["step"] = "callout"
        conn.execute("UPDATE trips SET where_ = ?, timezone = ?, currency = ?, home_lat = ?, home_lon = ?, home_label = ?, "
                     "city = ?, local_city = ?, language = ?, meals = ?, start_date = ?, end_date = ? WHERE id = ?",
                     (request.get("where"), request["timezone"], request["currency"], request["home"]["lat"],
                      request["home"]["lon"], request["home"].get("label") or request.get("where") or request["name"],
                      request.get("city"), request.get("local_city"), request.get("language"),
                      json.dumps(request["meals"]) if request.get("meals") else None, request["start"], request["end"], trip_id))
        _save(conn, trip_id, new)
    finally:
        conn.close()
    start(client, trip_id)
    conn = db.connect()
    try:
        return {"id": trip_id, "setup": status(conn, trip_id), "created": False}
    finally:
        conn.close()


def _blank(value: Any) -> bool:
    """A column with nothing in it (as `flatten` reads it)."""
    return value is None or value == "" or value == [] or value == {}


def _config_from_row(row: sqlite3.Row, props: Dict[str, Any]) -> Dict[str, Any]:
    """What a row already says: Travel Plans' columns first (Notion is the record), then what the
    app kept of an earlier look. Used to prefill 'Set up planning'."""
    out: Dict[str, Any] = {}
    found = trips.row_config(props)
    for key in ("where", "timezone", "currency", "home"):
        if found.get(key):
            out[key] = found[key]
    if "where" not in out and row["where_"]:
        out["where"] = row["where_"]
    if "timezone" not in out and row["timezone"]:
        out["timezone"] = row["timezone"]
    if "currency" not in out and row["currency"]:
        out["currency"] = row["currency"]
    if "home" not in out and row["home_lat"] is not None and row["home_lon"] is not None:
        out["home"] = {"lat": row["home_lat"], "lon": row["home_lon"], "label": row["home_label"]}
    for key in ("city", "local_city", "language"):
        if row[key]:
            out[key] = row[key]
    if row["meals"]:
        try:
            out["meals"] = json.loads(row["meals"])
        except ValueError:
            pass
    return out


# ── Running the steps ────────────────────────────────────────────────────────

def start(client: Client, trip_id: str) -> None:
    """Run (or resume) a trip's setup: in the background, or to its end when BACKGROUND is off."""
    if not BACKGROUND:
        run(client, trip_id)
        return
    with _lock:
        if trip_id in _running:
            return
        thread = threading.Thread(target=_background, args=(trip_id,), daemon=True, name="trip-setup-" + trip_id[:8])
        _running[trip_id] = thread
    thread.start()


def _background(trip_id: str) -> None:
    client = Client()
    try:
        run(client, trip_id)
    finally:
        client.close()
        with _lock:
            _running.pop(trip_id, None)


def retry(client: Client, trip_id: str) -> Dict[str, Any]:
    """Pick a failed (or interrupted) setup up from the step that stopped."""
    conn = db.connect()
    try:
        state = record(conn, trip_id)
        if not state or not state.get("by_app"):
            raise Invalid("The app did not start that trip's setup, so there is nothing to retry.")
        if state.get("state") == "done":
            raise Invalid("That trip is already set up.")
        if trip_id in _running:
            return {"id": trip_id, "setup": status(conn, trip_id), "created": False}
        state["state"], state["error"] = "running", None
        _save(conn, trip_id, state)
    finally:
        conn.close()
    start(client, trip_id)
    conn = db.connect()
    try:
        return {"id": trip_id, "setup": status(conn, trip_id), "created": False}
    finally:
        conn.close()


def run(client: Client, trip_id: str) -> Dict[str, Any]:
    """Every step still to do, in order. Records each as it goes; the first failure stops the run,
    is recorded with its step, and is returned (never raised: this runs in a thread)."""
    conn = db.connect()
    try:
        state = record(conn, trip_id)
        if not state:
            return {"state": "missing"}
        state["state"], state["error"] = "running", None
        _save(conn, trip_id, state)
        try:
            for step in STEPS:
                if state["steps"].get(step) in ("done", "adopted"):
                    continue
                state["step"] = step
                resumed = state["steps"].get(step) == "started"
                state["steps"][step] = "started"
                _save(conn, trip_id, state)
                result = _STEP[step](client, conn, trip_id, state, resumed)
                state["steps"][step] = result or "done"
                _save(conn, trip_id, state)
            state["state"], state["step"] = "done", "finish"
            _save(conn, trip_id, state)
            log.info("trip: set up %s", trip_id)
        except (NotionError, Invalid, LookupError) as exc:
            state["state"], state["error"] = "failed", str(exc)
            _save(conn, trip_id, state)
            log.warning("trip: setting up %s stopped at %s: %s", trip_id, state.get("step"), exc)
        except Exception as exc:                                  # noqa: BLE001 - a thread must say why it stopped
            state["state"], state["error"] = "failed", "Unexpected: {}".format(exc)
            _save(conn, trip_id, state)
            log.exception("trip: setting up %s failed unexpectedly", trip_id)
        return state
    finally:
        conn.close()


def _request(state: Dict[str, Any]) -> Dict[str, Any]:
    return state["request"]


def _step_columns(client: Client, conn, trip_id: str, state: Dict[str, Any], resumed: bool) -> str:
    ensure_columns(client, state["ids"]["source"])
    return "done"


def _step_row(client: Client, conn, trip_id: str, state: Dict[str, Any], resumed: bool) -> str:
    return "done"                       # made (or adopted) by create / set_up_planning before the run


def _step_callout(client: Client, conn, trip_id: str, state: Dict[str, Any], resumed: bool) -> str:
    """The 🏠 callout (the form stay.py reads) when an address is given, and the start-here note."""
    req = _request(state)
    home = req["home"]
    blocks: List[Dict[str, Any]] = []
    address = home.get("address")
    if address:
        note = home.get("note")
        blocks.append(b_callout("Staying at {}{}".format(address, " · " + note if note else ""), "🏠"))
    blocks.append(b_paragraph(START_HERE))
    if resumed or not state["created"].get("page"):
        # The append may have landed with its answer lost, or this is a row that had a setup before (and a
        # Trash that left the page alone): do not write the page's top twice.
        seen = " ".join(_plain(b) for b in client.block_children(trip_id))
        if START_HERE[:40] in seen:
            return "done"
    client.append_children(trip_id, blocks)
    return "done"


def _plain(block: Dict[str, Any]) -> str:
    body = block.get(block.get("type") or "") or {}
    return "".join(p.get("plain_text") or "" for p in body.get("rich_text") or [])


def _ensure_database(client: Client, trip_id: str, state: Dict[str, Any], key: str, resumed: bool) -> str:
    """One database of the template. If the page already has one by that title it is adopted, not
    made again: on a row the owner made that is his, and left to him on Trash; on a row the app
    made, any database on it is the app's (nothing else could be there), so a lost answer is found.
    Otherwise it is made, and what is made is recorded so Trash can find it."""
    ids = state["ids"].setdefault("databases", {})
    by_app_page = bool(state["created"].get("page"))
    look = resumed or not by_app_page          # a fresh page of the app's has nothing to find
    found = client.child_databases(trip_id).get(template.TITLES[key].casefold()) if look else None
    if found and found.get("data_source_id"):
        before = state["ids"].get("preexisting")
        mine = (by_app_page or found["database_id"] in state["created"]["databases"]
                or (before is not None and found["database_id"] not in before))
        ids[key] = {**found, "adopted": not mine}
        if mine and found["database_id"] not in state["created"]["databases"]:
            state["created"]["databases"].append(found["database_id"])
        return "done" if mine else "adopted"
    targets = {k: v["data_source_id"] for k, v in ids.items()}
    req = _request(state)
    days = template.day_options(date.fromisoformat(req["start"]), date.fromisoformat(req["end"]))
    made = client.create_database(trip_id, template.TITLES[key], template.properties_body(key, targets, days))
    sources = made.get("data_sources") or []
    if not sources:
        raise NotionError("Notion made the {} database but did not say where its rows go.".format(template.TITLES[key]))
    ids[key] = {"database_id": made["id"], "data_source_id": normalize_id(sources[0]["id"]), "adopted": False}
    state["created"]["databases"].append(made["id"])
    return "done"


def _make_step(key: str):
    def step(client: Client, conn, trip_id: str, state: Dict[str, Any], resumed: bool) -> str:
        return _ensure_database(client, trip_id, state, key, resumed)
    return step


def _day_of(props: Dict[str, Any]) -> str:
    value = props.get("Date")
    return str((value or {}).get("start") or "")[:10] if isinstance(value, dict) else ""


def _step_day_rows(client: Client, conn, trip_id: str, state: Dict[str, Any], resumed: bool) -> str:
    """One Trip days row per date (Day, Date, Order). Resuming, or a database that was already
    there, first reads what is in it, so no date gets two rows."""
    req = _request(state)
    source = state["ids"]["databases"]["days"]["data_source_id"]
    days = template.days_between(date.fromisoformat(req["start"]), date.fromisoformat(req["end"]))
    done = set(state.get("day_rows") or [])
    if resumed or state["ids"]["databases"]["days"].get("adopted"):
        done |= {d for d in (_day_of(flatten(page)["props"]) for page in client.query(source)) if d}
    for index, day in enumerate(days, start=1):
        iso = day.isoformat()
        if iso in done:
            continue
        made = client.create_page(source, {"Day": p_title(template.day_label(day)), "Date": p_date(iso), "Order": p_number(index)})
        done.add(iso)
        state["day_rows"] = sorted(done)
        state.setdefault("day_row_ids", {})[iso] = made["id"]         # the rows the app made, so a change of dates trashes only those
        _save(conn, trip_id, state)
    state["day_rows"] = sorted(done)
    return "done"


def _step_finish(client: Client, conn, trip_id: str, state: Dict[str, Any], resumed: bool) -> str:
    """The trip is a plan now: its databases are in its row, and it is read once."""
    ids = state["ids"]["databases"]
    modules = [template.TITLES[k] for k in template.ORDER if k in ids]
    conn.execute("UPDATE trips SET itinerary_ds = ?, places_ds = ?, kind = 'planned', modules = ?, watched_at = ? WHERE id = ?",
                 (ids["itinerary"]["data_source_id"], ids["places"]["data_source_id"], json.dumps(modules), _now(), trip_id))
    conn.commit()
    try:
        from apps.trip import sync
        sync.run(client, trip_id=trip_id)
        conn.execute("UPDATE trips SET last_synced_at = ? WHERE id = ?", (_now(), trip_id))
        conn.commit()
    except Exception as exc:                                       # noqa: BLE001 - the setup is done; the watcher reads it next
        log.warning("trip: first read of %s failed (the watcher will retry): %s", trip_id, exc)
        state["first_sync_error"] = str(exc)
    return "done"


_STEP = {"columns": _step_columns, "row": _step_row, "callout": _step_callout, "day_rows": _step_day_rows,
         "finish": _step_finish, **{key: _make_step(key) for key in template.ORDER}}


# ── Changing a trip ──────────────────────────────────────────────────────────

CHANGEABLE = ("name", "start", "end", "where", "timezone", "currency", "home", "language", "country", "units", "private")


def validate_changes(changes: Dict[str, Any], current: sqlite3.Row) -> Dict[str, Any]:
    """What a change to a trip says, checked: only the fields sent are looked at (a trip found in
    Notion may not have all of its settings yet, and an edit of its name is not the place to demand them),
    each as `validate` checks it when the trip is made. Dates are checked together with the one not sent."""
    if not isinstance(changes, dict):
        raise Invalid("Send the changes as a JSON object.")
    unknown = sorted(set(changes) - set(CHANGEABLE))
    if unknown:
        raise Invalid("A trip's {} cannot be changed here.".format(", ".join(unknown)))
    out: Dict[str, Any] = {}
    if "name" in changes:
        out["name"] = _text(changes["name"], "name", 120, required=True)
    if "where" in changes:
        out["where"] = _text(changes["where"], "place", 120)
    if "timezone" in changes:
        out["timezone"] = _zone(changes["timezone"])
    if "currency" in changes:
        out["currency"] = _currency(changes["currency"])
    if "language" in changes:
        out["language"] = _text(changes["language"], "language", 40)
    if "country" in changes:
        country = (_text(changes["country"], "country", 2) or "").upper()
        if country and not re.fullmatch(r"[A-Z]{2}", country):
            raise Invalid("The country is a two-letter code like FR or MX.")
        out["country"] = country or None
    if "units" in changes:
        units = (_text(changes["units"], "units", 10) or "").lower()
        if units and units not in ("metric", "imperial"):
            raise Invalid("Units are metric or imperial.")
        out["units"] = units or None
    if "private" in changes:
        if not isinstance(changes["private"], bool):
            raise Invalid("Private is on or off.")
        out["private"] = changes["private"]
    if "home" in changes:
        out["home"] = _home(changes["home"])
        out["home_names_address"] = isinstance(changes["home"], dict) and "address" in changes["home"]
    if "start" in changes or "end" in changes:
        start = _day(changes.get("start") or current["start_date"], "start")
        end = _day(changes.get("end") or current["end_date"] or changes.get("start") or current["start_date"], "end")
        try:
            template.days_between(start, end)
        except ValueError as exc:
            raise Invalid(str(exc)[0].upper() + str(exc)[1:] + ".")
        out["start"], out["end"] = start.isoformat(), end.isoformat()
    if not out:
        raise Invalid("Nothing to change.")
    return out


def _has_content(props: Dict[str, Any]) -> bool:
    """Whether a Trip days row holds anything beyond the three columns the app writes (Day, Date, Order):
    a headline, a warning, events, a forecast. Anyone's words, or a job's, are not the app's to trash."""
    return any(not _blank(v) for k, v in props.items() if k not in ("Day", "Date", "Order"))


def _sync_day_rows(client: Client, state: Dict[str, Any], start: str, end: str) -> Dict[str, Any]:
    """Make the trip's Trip days database hold a row for each date from `start` to `end`: a missing date
    gets one; a row outside the range goes to Notion's trash **only if the app made it and it is still
    empty**: no column written in, still titled as the app titled it, nothing in its page (each row about to go is
    read once for that). Everything else stays, and is listed in `kept` with why: a row with something written in
    it or renamed, a row the owner added (dated or not), any row of a Trip days database that was his to begin with. Stops
    are never touched. A trip with no Trip days database the app knows of is left alone."""
    entry = ((state.get("ids") or {}).get("databases") or {}).get("days") if state else None
    source = (entry or {}).get("data_source_id")
    if not source:
        return {"added": 0, "removed": 0, "kept": []}
    wanted = template.days_between(date.fromisoformat(start), date.fromisoformat(end))
    wanted_iso = {d.isoformat() for d in wanted}
    mine: Dict[str, str] = state.setdefault("day_row_ids", {})          # date -> the page id the app made for it
    have: Dict[str, List[Dict[str, Any]]] = {}
    for page in client.query(source):
        flat = flatten(page)
        have.setdefault(_day_of(flat["props"]), []).append(flat)
    removed, kept = 0, []
    for day, rows in sorted(have.items()):
        if day in wanted_iso:
            continue
        for flat in rows:
            if entry.get("adopted"):
                why = "that Trip days database is yours"
            elif not day:
                why = "it has no date"
            elif mine.get(day) != flat["id"]:
                why = "you added it"
            elif _has_content(flat["props"]):
                why = "something is written in it"
            elif (flat["props"].get("Day") or "") != template.day_label(date.fromisoformat(day)):
                why = "you renamed it"                         # the title is the app's own spelling until he changes it
            elif client.block_children(flat["id"]):
                why = "something is written in it"             # words in the page itself, not in a column
            else:
                why = None
            if why:
                kept.append({"day": day, "title": flat["props"].get("Day") or "", "reason": why})
                continue
            client.update_page(flat["id"], in_trash=True)
            mine.pop(day, None)
            removed += 1
    added = 0
    for index, day in enumerate(wanted, start=1):
        if day.isoformat() not in have:
            made = client.create_page(source, {"Day": p_title(template.day_label(day)), "Date": p_date(day.isoformat()),
                                               "Order": p_number(index)})
            mine[day.isoformat()] = made["id"]
            added += 1
            continue
        # The app's own rows are numbered again by their place in the new range: a start moved earlier would
        # otherwise give the new first days the same Order as rows already there (review 2026-11-15, #16).
        for flat in have[day.isoformat()]:
            if mine.get(day.isoformat()) == flat["id"] and flat["props"].get("Order") != index:
                client.update_page(flat["id"], {"Order": p_number(index)})
    state["day_rows"] = sorted(wanted_iso)
    return {"added": added, "removed": removed, "kept": kept}


def update(client: Client, trip_id: str, changes: Dict[str, Any], person: str = "me") -> Dict[str, Any]:
    """Change a trip: its name, dates, place, time zone, currency or home pin. Written to the trip's row in
    Travel Plans first (the columns the app added), then to the app's own row. A change of dates adds a Trip
    days row for each new date and trashes the empty rows the app made for dates that left the trip (a row with
    anything in it, or that is not the app's, stays and is named in the answer's `days.kept`): stops are never
    deleted, so a stop on a date that left stays in the Itinerary for the owner to move. Never Mexico City (its page is
    not touched by the app), and never a trip still being set up."""
    if trip_id == scope.DEFAULT_TRIP_ID:
        raise Invalid("Mexico City is kept as it was; the app does not change it.")
    conn = db.connect()
    try:
        row = conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()
        if row is None:
            raise LookupError("No such trip.")
        _may_change(row, person)
        if trip_id in _running or setting_up(conn, trip_id):
            raise Invalid("That trip is still being set up; change it once it is done.")
        if person == "partner" and isinstance(changes, dict) and "private" in changes:
            raise Invalid("Only the owner can plan a trip privately.")
        found = validate_changes(changes, row)
        named_address = found.pop("home_names_address", True)
        state = record(conn, trip_id)
        old_home = dict(((state or {}).get("request") or {}).get("home") or {})
        if "home" in found and not named_address:
            # A change of the pin that says nothing of the address (an Undo, a map nudge) keeps the one the row
            # has: Notion's Home base is a place with its address, and writing the pin alone would blank it.
            kept = (trips.row_config(flatten(client.page(trip_id))["props"]).get("home") or {}).get("address")
            found["home"]["address"] = kept or old_home.get("address") or ""
        properties: Dict[str, Any] = {}
        if "name" in found:
            properties["Name"] = p_title(found["name"])
        if "start" in found:
            properties["Date"] = p_date(found["start"], found["end"])
        if "where" in found:
            properties["Where"] = p_text(found["where"] or "")
        if "timezone" in found:
            properties["Time zone"] = p_text(found["timezone"])
        if "currency" in found:
            properties["Currency"] = p_text(found["currency"])
        for column, key in (("Language", "language"), ("Country", "country")):
            if key in found:
                properties[column] = p_text(found[key] or "")
        if "units" in found:
            properties["Units"] = p_select(found["units"])
        if "private" in found:
            properties["Private"] = p_checkbox(found["private"])
        if "home" in found:
            home = found["home"]
            properties["Home base"] = p_place(home["lat"], home["lon"], home.get("label"), home.get("address"))
        page = client.update_page(trip_id, properties)
        home_callout = _rewrite_home_callout(client, trip_id, old_home, found["home"]) if "home" in found else None
        days = {"added": 0, "removed": 0, "kept": []}
        if "start" in found and (found["start"], found["end"]) != (row["start_date"], row["end_date"]):
            days = _sync_day_rows(client, state, found["start"], found["end"])
        sets, args = [], []
        for column, key in (("name", "name"), ("start_date", "start"), ("end_date", "end"), ("where_", "where"),
                            ("timezone", "timezone"), ("currency", "currency"), ("language", "language"),
                            ("country", "country"), ("units", "units")):
            if key in found:
                sets.append("{} = ?".format(column))
                args.append(found[key])
        if "private" in found:
            sets.append("private = ?")
            args.append(1 if found["private"] else 0)
        if "home" in found:
            home = found["home"]
            sets += ["home_lat = ?", "home_lon = ?", "home_label = ?"]
            args += [home["lat"], home["lon"], home.get("label") or found.get("where") or row["where_"] or row["name"]]
        if found.get("where") and found["where"] != row["where_"]:
            # Another place: its city goes with it, or menus, hours and searches keep asking about the old one.
            sets += ["city = ?", "local_city = NULL"]
            args.append(found["where"])
        elif "name" in found and not row["city"]:
            sets.append("city = ?")
            args.append(found["name"])
        sets.append("row_edited = ?")
        args.append((page or {}).get("last_edited_time") or row["row_edited"])
        conn.execute("UPDATE trips SET {} WHERE id = ?".format(", ".join(sets)), args + [trip_id])
        discovery.mark_app_write(conn, trip_id)
        if state and isinstance(state.get("request"), dict):
            state["request"].update({k: v for k, v in found.items() if k in state["request"] or k in CHANGEABLE})
            _save(conn, trip_id, state)
        conn.commit()
        from apps.trip import config as trip_config
        trip_config.clear_cache()                                  # the plan reads the new zone and pin at once
        out = {"id": trip_id, "changed": sorted(found), "days": days}
        trips.notify_changed()                                     # a trip made private is gone from her Money at once
        if "private" in found and bool(found["private"]) != bool(row["private"]):
            # Its events say who may read them (calendar_sync): not left readable until the next sync.
            from apps.trip import edits
            edits._follow(trip_id)
        if home_callout:
            out["home_callout"] = home_callout
        return out
    finally:
        conn.close()


def _rewrite_home_callout(client: Client, trip_id: str, old: Dict[str, Any], new: Dict[str, Any]) -> Optional[str]:
    """The page's 🏠 callout (what the Home card and Show driver read) follows a new address: the callout the
    app wrote ("Staying at <the old address>…") is replaced by one for the new address; one the owner has
    reworded is his, and is left (`left`). Nothing is touched when the address did not change (None)."""
    before, after = (old.get("address") or "").strip(), (new.get("address") or "").strip()
    if before == after:
        return None
    mine = None
    if before:
        for block in client.block_children(trip_id):
            if block.get("type") == "callout" and _plain(block).startswith("Staying at {}".format(before)):
                mine = block
                break
        if mine is None:
            return "left"
    if mine is not None:
        client.delete_block(mine["id"])
    if after:
        note = new.get("note")                  # the note was about the old stay: not carried to another place
        client.append_children(trip_id, [b_callout("Staying at {}{}".format(after, " · " + note if note else ""), "🏠")])
    return "rewritten"


# ── Trash ────────────────────────────────────────────────────────────────────

THE_PAGE = "the trip's page, and everything on it"


def _trash_database(client: Client, database_id: str) -> None:
    """Move one database to the trash, and count it done if it already is (a second Trash after one that
    stopped half-way must carry on, not stop at the first thing the last one finished)."""
    try:
        found = client.database(database_id)
    except NotionError as exc:
        if exc.status == 404:
            return
        raise
    if found.get("in_trash") or found.get("archived"):
        return
    try:
        client.trash_database(database_id)
    except NotionError as exc:
        if exc.status == 404 or (exc.status == 400 and "archived" in str(exc).lower()):
            return
        raise


def _trash_page(client: Client, page_id: str) -> None:
    try:
        found = client.page(page_id)
    except NotionError as exc:
        if exc.status == 404:
            return
        raise
    if found.get("in_trash") or found.get("archived"):
        return
    try:
        client.update_page(page_id, in_trash=True)
    except NotionError as exc:
        if exc.status == 404 or (exc.status == 400 and "archived" in str(exc).lower()):
            return
        raise


def _remove_app_blocks(client: Client, trip_id: str, state: Dict[str, Any]) -> int:
    """On a row the owner made, the page keeps what he put there; what the app wrote at its top (the start-here
    note, and the 🏠 callout it made from the address) goes, so setting the trip up again writes them once."""
    address = ((state.get("request") or {}).get("home") or {}).get("address")
    gone = 0
    for block in client.block_children(trip_id):
        text = _plain(block)
        if text == START_HERE or (address and block.get("type") == "callout" and text.startswith("Staying at {}".format(address))):
            try:
                client.delete_block(block["id"])
                gone += 1
            except NotionError as exc:
                if exc.status != 404:
                    raise
    return gone


def trash(client: Client, trip_id: str, person: str = "me") -> Dict[str, Any]:
    """Move to Notion's trash what the app made for this trip, and nothing else: the databases it
    created and, if it made it, the row (with everything on its page: `what` says so). Refuses a trip the
    app did not set up (Mexico City among them). A row the owner made himself is left, as an idea again,
    and only the app's own notes at the top of its page go. Safe to run again after one that stopped."""
    conn = db.connect()
    try:
        row = conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()
        if row is None:
            raise LookupError("No such trip.")
        _may_change(row, person)
        state = record(conn, trip_id)
        if trip_id == scope.DEFAULT_TRIP_ID or not state or not state.get("by_app"):
            raise Invalid("The app can only trash a trip it set up itself.")
        _may_change(row, person)
        if trip_id in _running:
            raise Invalid("That trip is still being set up; try again in a minute.")
        titles = {v.get("database_id"): template.TITLES[k] for k, v in (state["ids"].get("databases") or {}).items()}
        what = [titles.get(d, "a database") for d in state["created"].get("databases", [])]
        for database_id in state["created"].get("databases", []):
            _trash_database(client, database_id)
        if state["created"].get("page"):
            _trash_page(client, trip_id)
            what.append(THE_PAGE)
            conn.execute("UPDATE trips SET hidden_at = ?, gone_at = COALESCE(gone_at, ?) WHERE id = ?", (_now(), _now(), trip_id))
        else:
            _remove_app_blocks(client, trip_id, state)
            conn.execute("UPDATE trips SET itinerary_ds = NULL, places_ds = NULL, kind = 'idea', modules = NULL WHERE id = ?", (trip_id,))
        state["state"] = "trashed"
        _save(conn, trip_id, state)
        # Its events come off the calendar now; what Google refuses is tried again with the next run.
        from apps.trip import edits
        edits._follow(trip_id)
        return {"id": trip_id, "trashed": True, "row_kept": not state["created"].get("page"), "what": what}
    finally:
        conn.close()
