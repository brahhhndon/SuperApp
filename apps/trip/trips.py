"""More than one trip (the owner, 2026-11-11: "The Trip app is still only focused on
Mexico City, which is in the past. How can I create a new trip and minimize Mexico City
from the main view? I'd love to have a history of trips, but I don't need to be
overwhelmed with the past.").

The trips are Notion's: each is a row of the Travel Plans database, found and kept up to
date by `discovery.py` (a row per trip in `trips`, never deleted). This module is what the
section does with that list:

**Which trip is current** (`listing`): the one the owner pinned if it is still there and
has a plan, else a trip in progress (the one that began last, when two overlap), else the
next one to start, else none. A trip that has ended is never current by itself, which is
how Mexico City leaves the main view without anyone removing it. A trip that is only an
idea (no Itinerary or Places database yet) is listed but is not something to open as a
plan, so it is never current. A trip Notion no longer has (`gone_at`) stays in the
history, keeps its data, and cannot be pinned.

`state` of each, on the caller's date: `now`, `soon` or `past`.

**Which trips are kept in step with Notion** (`window`): the current one, one pinned, one
in progress and any that start within `AHEAD_DAYS`. A past trip is history: it is read
once and left as it is.
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import logging
import sqlite3
import time
from datetime import date, timedelta
from typing import Any, Dict, Generator, List, Optional, Tuple

from apps.trip import db, scope
from core import access

log = logging.getLogger("trip.trips")

AHEAD_DAYS = 90                     # a trip this close to starting is kept in step with Notion


# A planned trip whose plan has no dates yet is looked at once, not on every listing (a plan is built to find
# them, which Home, Today, search, the alerts and the rest would each do): the answer is kept for a while.
_NO_DATES_FOR = 300.0
_no_dates: Dict[str, float] = {}


def clear_caches() -> None:
    _no_dates.clear()


class Refused(ValueError):
    """The request is wrong in a way the app can say: a 400, not a 500."""


def _state(start: Optional[str], end: Optional[str], today: date) -> str:
    """`now`, `soon` or `past`. Without dates a trip is `soon`: not over, not begun."""
    iso = today.isoformat()
    if end and end < iso:
        return "past"
    if start and start <= iso:
        return "now"
    return "soon"


# A stop this many days or fewer outside the trip's dates (the flight home the day after) is part of the trip;
# one farther out (a mistyped year) is listed on its own day and stretches nothing.
SPAN_SLACK_DAYS = 14


def span(start: Optional[str], end: Optional[str], stop_days: List[str]) -> Tuple[Optional[str], Optional[str]]:
    """The first and last day of a trip: its own dates (Travel Plans), stretched by the stops just outside them.
    A trip without dates of its own has its stops'."""
    try:
        first = date.fromisoformat((start or end or "")[:10])
        last = date.fromisoformat((end or start or "")[:10])
    except ValueError:
        return (min(stop_days), max(stop_days)) if stop_days else (start, end)
    slack = timedelta(days=SPAN_SLACK_DAYS)
    near = [d for d in map(date.fromisoformat, stop_days) if first - slack <= d <= last + slack]
    return min([first] + near).isoformat(), max([last] + near).isoformat()


def _stop_days(conn: sqlite3.Connection, trip_id: str) -> List[str]:
    """The days of a trip's stops, on its own clock, from the last sync: one small read, not a plan."""
    from apps.trip import when       # here: when reads the trips' config

    out = set()
    for r in conn.execute("SELECT json_extract(props, '$.Date') AS d FROM pages WHERE source = 'itinerary' "
                          "AND trip_id = ? AND json_extract(props, '$.Date') IS NOT NULL", (trip_id,)):
        value = json.loads(r["d"])
        on = when.span(value, trip_id)[0]
        if on is not None:
            out.add(on.isoformat())
    return sorted(out)


def _has_plan(conn: sqlite3.Connection, row: sqlite3.Row) -> bool:
    """Whether there is a plan to open: the databases are known, or (Mexico City, whose
    databases are named in .env) a sync has succeeded."""
    if row["itinerary_ds"] and row["places_ds"]:
        return True
    if row["id"] == scope.DEFAULT_TRIP_ID:
        return bool(conn.execute("SELECT 1 FROM syncs WHERE ok = 1 AND trip_id = ? LIMIT 1", (row["id"],)).fetchone())
    return False


def _dates_from_the_plan(conn: sqlite3.Connection, row: sqlite3.Row, today: date) -> Optional[Dict[str, Any]]:
    """The dates and name of a trip with none yet but a good sync: the itinerary's own.
    Once, then kept in the row (Mexico City is seeded without them, until Notion is read)."""
    from apps.trip import plan

    asked = _no_dates.get(row["id"])
    if asked is not None and time.monotonic() - asked < _NO_DATES_FOR:
        return None
    built = plan.build(today, conn, row["id"])
    trip = built.get("trip") or {}
    if not (trip.get("start") and trip.get("end")):
        _no_dates[row["id"]] = time.monotonic()
        return None
    _no_dates.pop(row["id"], None)
    conn.execute("UPDATE trips SET start_date = ?, end_date = ? WHERE id = ? AND start_date IS NULL",
                 (trip["start"], trip["end"], row["id"]))
    conn.commit()
    return {"start": trip["start"], "end": trip["end"]}


def row_config(props: Dict[str, Any]) -> Dict[str, Any]:
    """The settings a Travel Plans row carries in its own columns (a flattened page's props):
    `{where, timezone, currency, home}`, each only if the column has a value. Notion's columns are
    the record for a trip started there (discovery.py reads them back; creation.py prefills from them)."""
    out: Dict[str, Any] = {}
    for column, key in (("Where", "where"), ("Time zone", "timezone"), ("Currency", "currency"),
                        ("Language", "language"), ("Country", "country"), ("Units", "units")):
        value = props.get(column)
        if isinstance(value, str) and value.strip():
            out[key] = value.strip()
    # A checkbox is True or False when the column is there, None when it is not: only a column that exists
    # decides (an older Travel Plans without a Private column leaves the app's own value alone).
    if isinstance(props.get("Private"), bool):
        out["private"] = props["Private"]
    pin = props.get("Home base")
    if isinstance(pin, dict) and pin.get("lat") is not None and pin.get("lon") is not None:
        out["home"] = {"lat": pin["lat"], "lon": pin["lon"], "label": pin.get("name"), "address": pin.get("address")}
    return out


WARNING_KEY = "trip_warning:"


def set_warning(conn: sqlite3.Connection, trip_id: str, text: str) -> None:
    """Keep (or, with no text, clear) what is wrong with a trip's settings in Notion that the app could not use."""
    if text:
        conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                     (WARNING_KEY + trip_id, text))
    else:
        conn.execute("DELETE FROM settings WHERE key = ?", (WARNING_KEY + trip_id,))


def _kept_address(row: sqlite3.Row) -> Optional[str]:
    """The stay's address the app was given when it set the trip up (None for a trip made in Notion: its
    address is on the row's Home base there), so an Undo of a change of the pin can put it back."""
    try:
        request = (json.loads(row["setup"]) if row["setup"] else {}).get("request") or {}
    except (TypeError, ValueError):
        return None
    return (request.get("home") or {}).get("address") or None


def _warning(conn: sqlite3.Connection, row: sqlite3.Row) -> Optional[str]:
    """What the list says is wrong with a trip's settings, visibly: a wrong value typed into Notion, else what
    is not set (it then reads as Mexico City's: a clock, a pin, pesos)."""
    kept = conn.execute("SELECT value FROM settings WHERE key = ?", (WARNING_KEY + row["id"],)).fetchone()
    if kept and kept["value"]:
        return kept["value"]
    missing = [name for name, have in (("time zone", row["timezone"]), ("currency", row["currency"]),
                                       ("home base", row["home_lat"])) if have in (None, "")]
    if missing:
        return "No {} is set, so it reads as Mexico City's until it is.".format(", ".join(missing))
    return None


def _visible() -> str:
    """The partner is given no private trip, by any read of the trips table (the owner, 2026-11-12: "an option
    to plan things out privately"). The owner's own reads, and the app's jobs, see every trip. Every query
    that lists, finds or checks a trip for a request goes through this, so a trip she must not see is
    a trip that is not there: a 404, never a 403, and absent from every list."""
    return " AND private = 0" if access.is_partner() else ""


def _item(conn: sqlite3.Connection, row: sqlite3.Row, today: date) -> Dict[str, Any]:
    from apps.trip import creation      # here, not at the top: creation reads discovery, which reads this module
    start, end = row["start_date"], row["end_date"]
    if not start and not end and _has_plan(conn, row):
        found = _dates_from_the_plan(conn, row, today)
        if found:
            start, end = found["start"], found["end"]
    plan_here = _has_plan(conn, row)
    # On until its last stop: a flight home the day after the trip's end still has its alerts, digest and Today
    # card. Only a trip that is not long over is asked, so the history costs nothing.
    first, last = start, end
    if plan_here and start and (end or start) >= (today - timedelta(days=SPAN_SLACK_DAYS)).isoformat():
        first, last = span(start, end, _stop_days(conn, row["id"]))
    state = _state(first, last, today)
    partner = access.is_partner()
    setup = creation.status(conn, row["id"])
    if partner and setup:
        # The state and how far along, not the owner's machinery: which step, and the raw text of what Notion
        # said (page ids, the integration's name) (second review, R2-4).
        setup = {"state": setup["state"], "done": setup["done"], "total": setup["total"]}
    return {
        "id": row["id"], "name": row["name"], "start": start, "end": end, "state": state,
        "days_until": (date.fromisoformat(first) - today).days if state == "soon" and first else None,
        "kind": "planned" if plan_here else "idea", "has_plan": plan_here, "gone": bool(row["gone_at"]),
        "pinned": bool(row["pinned_at"]), "url": None if partner else row["url"], "source": "notion",
        # Who made it, whether it is hidden from the partner, and whether THIS viewer may change it: the owner
        # any trip the app made, the partner only one she made (never Mexico City, for anyone).
        "created_by": row["created_by"], "private": bool(row["private"]),
        "can_edit": row["id"] != scope.DEFAULT_TRIP_ID and (not partner or row["created_by"] == "partner"),
        "synced": row["last_synced_at"] is not None or row["id"] == scope.DEFAULT_TRIP_ID and plan_here,
        "default": row["id"] == scope.DEFAULT_TRIP_ID,
        # While (or after failing) to make the trip's page in Notion: `{state, step, error, done, total}`,
        # and what the owner may do (creation.py); None for a trip the app never set up.
        "setup": setup,
        # What the trip's own row says of where it is, for the screen that changes it (None for Mexico City,
        # whose settings are the app's own defaults and which the app does not change).
        "settings": None if row["id"] == scope.DEFAULT_TRIP_ID else {
            "where": row["where_"], "timezone": row["timezone"], "currency": row["currency"],
            "country": row["country"], "language": row["language"], "units": row["units"], "private": bool(row["private"]),
            "home": ({"lat": row["home_lat"], "lon": row["home_lon"], "label": row["home_label"],
                      "address": _kept_address(row)}
                     if row["home_lat"] is not None and row["home_lon"] is not None else None),
            "warning": None if partner else _warning(conn, row)},
    }


def listing(today: Optional[date] = None, conn: Optional[sqlite3.Connection] = None) -> Dict[str, Any]:
    """Every trip and which is current: `{today, current, pinned, trips}`, `trips` newest first.

    With no date given, each trip is judged on its own clock (its time zone: a trip in Tokyo is on while it is
    still the day before in New York), as `active` does; a date given is every trip's."""
    from apps.trip import when       # here: when reads the trips' config

    own = conn is None
    conn = conn or db.connect()
    try:
        rows = conn.execute("SELECT * FROM trips WHERE hidden_at IS NULL" + _visible()).fetchall()
        found = [_item(conn, r, today or when.now(r["id"]).date()) for r in rows]
    finally:
        if own:
            conn.close()
    today = today or date.today()
    found.sort(key=lambda t: (t["start"] or "9999-99-99", t["id"]), reverse=True)
    pinned = next((t for t in found if t["pinned"] and t["has_plan"] and not t["gone"]), None)
    current: Optional[str] = None
    if pinned:
        current = pinned["id"]
    else:
        able = [t for t in found if t["has_plan"] and not t["gone"]]
        running = [t for t in able if t["state"] == "now"]
        coming = sorted((t for t in able if t["state"] == "soon"), key=lambda t: (t["start"] or "9999-99-99", t["id"]))
        if running:
            current = running[0]["id"]          # newest start first, from the sort above
        elif coming:
            current = coming[0]["id"]
    return {"today": today.isoformat(), "current": current, "pinned": bool(pinned), "trips": found}


def current_id(today: Optional[date] = None, conn: Optional[sqlite3.Connection] = None) -> Optional[str]:
    return listing(today, conn)["current"]


def each(ids: List[str], run: Any, what: str) -> Any:
    """`run(trip_id)` for each of `ids`: `(outcomes, failures)`. One trip's failure never stops
    the others (a message about one trip still goes out when another trip's sync is down); the
    caller raises after, with every failure, so the scheduled run is red. Kept here, out of the job
    bodies, because a job body that catches is how a failure is lost (the scheduler judges a run by
    whether its body raises)."""
    went: List[str] = []
    failed: List[str] = []
    for trip_id in ids:
        try:
            went.append(run(trip_id))
        except Exception as exc:                      # noqa: BLE001 — returned, and raised by the caller
            log.warning("trip %s: %s failed: %s", what, trip_id, exc)
            failed.append(str(exc))
    return went, failed


# The plans already built for the request in hand, or None outside `remembered`.
_built: "contextvars.ContextVar[Optional[Dict[Any, Dict[str, Any]]]]" = contextvars.ContextVar("trip_plans", default=None)


@contextlib.contextmanager
def remembered() -> Generator[None, None, None]:
    """Within this, `current_plan` builds each day's plan once. Today's answer asked for the same
    plan five times (the day, its sentence, the clock, the cards, and tomorrow's). For the length of one
    request that only reads; what it gets is shared, so it is not to be changed. Kept by date and by
    who is asking: the partner's plan has no private trip."""
    if _built.get() is not None:
        yield
        return
    token = _built.set({})
    try:
        yield
    finally:
        _built.reset(token)


def current_plan(today: Optional[date] = None, conn: Optional[sqlite3.Connection] = None) -> Dict[str, Any]:
    """`_current_plan`, built once for each day inside `remembered`."""
    kept = _built.get()
    if kept is None or conn is not None:
        return _current_plan(today, conn)
    key = (today, access.viewer())
    if key not in kept:
        kept[key] = _current_plan(today)
    return kept[key]


def _current_plan(today: Optional[date] = None, conn: Optional[sqlite3.Connection] = None) -> Dict[str, Any]:
    """The plan of the current trip on `today`, for everything that asks for "the trip" (Today, Home,
    the brief, the review's facts, Needs-you, Money): the answer `plan.build` gives, or, with no current
    trip, the explicit empty one, `{synced: False, no_trip: True}`, which every reader of a plan
    already treats as "no trip" (a past trip is never current, so Mexico City leaves these on
    its own when it ends)."""
    from apps.trip import plan, when       # here, not at the top: plan reads this module's neighbors

    own = conn is None
    conn = conn or db.connect()
    try:
        current = current_id(today, conn)
        if today is None:
            # No date given: the day is the current trip's own (its time zone), the server's when there is none.
            today = when.now(current).date() if current else date.today()
        if current is None:
            return {"synced": False, "no_trip": True, "today": today.isoformat()}
        return plan.build(today, conn, current)
    finally:
        if own:
            conn.close()


def active(lead_days: int = 0, today: Optional[date] = None, conn: Optional[sqlite3.Connection] = None) -> List[str]:
    """The ids of the trips that need something done now: in progress, or beginning within
    `lead_days` (the morning digest's run-up; Needs-you's deadlines), that have a plan and are
    still in Notion. Each is judged on its own clock (its time zone), unless `today` is given.
    Newest start first. No trip in these means every job that loops over them is quiet."""
    from apps.trip import when       # here: when reads the trips' config

    own = conn is None
    conn = conn or db.connect()
    try:
        found = []
        for row in conn.execute("SELECT * FROM trips WHERE hidden_at IS NULL" + _visible()).fetchall():
            here = today or when.now(row["id"]).date()
            item = _item(conn, row, here)
            if not item["has_plan"] or item["gone"]:
                continue
            ahead = item["days_until"]
            if item["state"] == "now" or (ahead is not None and ahead <= lead_days):
                found.append(item)
    finally:
        if own:
            conn.close()
    found.sort(key=lambda t: (t["start"] or "9999-99-99", t["id"]), reverse=True)
    return [t["id"] for t in found]


def order(conn: sqlite3.Connection, today: Optional[date] = None) -> List[Dict[str, Any]]:
    """Every trip with a plan, for anything that reads all of them (search, the MCP's places,
    meaning): the current one first, then the ones to come (soonest first), then past ones
    (newest first). `{id, name, city, state, rank}`; the name is how a hit says which trip it is."""
    from apps.trip import config as trip_config

    today = today or date.today()
    listed = listing(today, conn)
    rank = {}
    for t in listed["trips"]:
        if not t["has_plan"]:
            continue
        rank[t["id"]] = (0 if t["id"] == listed["current"] else 1 if t["state"] in ("now", "soon") else 2)
    found = [t for t in listed["trips"] if t["id"] in rank]
    found.sort(key=lambda t: (rank[t["id"]], (t["start"] or "9999-99-99") if rank[t["id"]] < 2 else "", t["id"]))
    past = sorted((t for t in found if rank[t["id"]] == 2), key=lambda t: (t["start"] or "", t["id"]), reverse=True)
    ahead = [t for t in found if rank[t["id"]] < 2]
    return [{"id": t["id"], "name": t["name"], "city": trip_config.get(t["id"], conn).city, "state": t["state"],
             "rank": rank[t["id"]]} for t in ahead + past]


def link(trip_id: Optional[str], fragment: str, conn: Optional[sqlite3.Connection] = None) -> str:
    """Where a message about a trip opens: `/trip#book`, or `/trip?trip=<id>#book` once there is more than one
    trip with a plan (a phone's alert for one trip must not open the other). With one trip it is the plain
    address the phone has always had."""
    base = "/trip"
    if trip_id:
        try:
            planned = [t for t in listing(None, conn)["trips"] if t["has_plan"] and not t["gone"]]
        except Exception:                                    # noqa: BLE001 - a link must never fail a message
            planned = []
        if len(planned) > 1:
            base += "?trip=" + trip_id
    return "{}#{}".format(base, fragment)


# Called after a trip is made or changed (creation.py), so what else keeps a copy of the trips (Money's
# picker, server/money_trips.py) learns at once, notably that a trip is now private. A listener never
# raises into the save.
LISTENERS: List[Any] = []


def notify_changed() -> None:
    for listener in list(LISTENERS):
        try:
            listener()
        except Exception:                                  # noqa: BLE001
            log.exception("trip: a listener for a changed trip failed")


def is_private(trip_id: Optional[str], conn: Optional[sqlite3.Connection] = None) -> bool:
    """Whether this trip is hidden from the partner. What decides who a trip's pushes may go to (alerts.py:
    a private trip's go to the owner's phones alone); Mexico City, and a trip the section does not have, are not."""
    own = conn is None
    conn = conn or db.connect()
    try:
        row = conn.execute("SELECT private FROM trips WHERE id = ?", (scope.resolve(trip_id),)).fetchone()
        return bool(row and row["private"])
    except sqlite3.Error:
        return False
    finally:
        if own:
            conn.close()


def known(conn: sqlite3.Connection, trip_id: str) -> bool:
    """Whether `trip_id` is a trip this section has (a request for any other is a 404)."""
    return bool(conn.execute("SELECT 1 FROM trips WHERE id = ? AND hidden_at IS NULL" + _visible(), (trip_id,)).fetchone())


def pin(trip_id: Optional[str], today: Optional[date] = None) -> Dict[str, Any]:
    """Keep `trip_id` as the current trip, or let go of the pin (`None`). Answers the listing."""
    conn = db.connect()
    try:
        if trip_id is not None:
            row = conn.execute("SELECT * FROM trips WHERE id = ? AND hidden_at IS NULL" + _visible(), (trip_id,)).fetchone()
            if row is None:
                raise LookupError("No such trip.")
            if row["gone_at"]:
                raise Refused("That trip is no longer in Notion.")
            if not _has_plan(conn, row):
                raise Refused("That trip has no plan to open yet.")
        conn.execute("UPDATE trips SET pinned_at = NULL WHERE pinned_at IS NOT NULL")
        if trip_id is not None:
            conn.execute("UPDATE trips SET pinned_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE id = ?", (trip_id,))
        conn.commit()
        return listing(today, conn)
    finally:
        conn.close()


def window(today: Optional[date] = None, conn: Optional[sqlite3.Connection] = None) -> List[str]:
    """The ids of the trips kept in step with Notion: the current one, a pinned one, one in
    progress, and any that start within AHEAD_DAYS, that have a plan and are still in Notion.
    A trip that has ended is not here: it is history."""
    today = today or date.today()
    out: List[str] = []
    listed = listing(today, conn)
    horizon = (today + timedelta(days=AHEAD_DAYS)).isoformat()
    for t in listed["trips"]:
        if not t["has_plan"] or t["gone"]:
            continue
        near = t["state"] == "soon" and (t["start"] is None or t["start"] <= horizon)
        if t["id"] == listed["current"] or t["pinned"] or t["state"] == "now" or near:
            out.append(t["id"])
    return out
