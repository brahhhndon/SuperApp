"""The trip, written into Google Calendar — so the phone and the watch speak up.

A calendar event is the one thing on a phone that interrupts at the right
moment without the app being open: an alert an hour before the table, on the
lock screen and on the wrist. Google pushes it to the phone, and it reaches
Apple Calendar and Notion Calendar through the accounts already linked there.

**Notion stays the plan.** This writes a *projection* of it, rebuilt after
every sync: an event appears when a stop is booked or timed, moves when its
time changes in Notion, and disappears when the stop does. Nothing is read
back from the calendar into the trip.

**Only what this app created is ever touched.** Every event it writes is
recorded here and carries a private tag; updating and removing go by that
record, never by searching the calendar. An event you made yourself, or
dining's drop alarms beside these, is invisible to it.

What gets an event:

  * a stop that is **Booked** and has a time — the flights, the tables, the
    tickets;
  * a stop with an **exact clock time** that is not optional — 09:00 at the
    Templo Mayor;
  * a **deadline** written in the notes ("Cancel by Sat Oct 31"), at 10:00 that
    day, marked free so it never blocks an evening.

"Dinner" or "After" is not a time, so those stops are left to the app.

Alerts, chosen for what each one asks of you: a flight at three hours and one
(leave for the airport, then the gate), a booking at an hour and fifteen
minutes (get moving, then be at the door), anything else at fifteen minutes,
and a deadline on the morning before and at the time itself.

Writes go through dining's Google Calendar client, so it uses the account and
the calendar already authorized for Date Night — no new sign-in.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

from apps.trip import booking, db, scope, when
from apps.trip import config as trip_config

log = logging.getLogger("trip.calendar")

TAG_KEY = "superAppTrip"            # never dining's key: dining reads its own back
DEADLINE_MINUTE = 10 * 60           # deadlines land at 10:00 on their day
ALERTS = {"flight": [180, 60], "booked": [60, 15], "timed": [15], "deadline": [0, 14 * 60]}


# ── The outside world, as replaceable calls (tests swap these) ───────────────

def _client():
    from app.services import google_calendar

    return google_calendar


def _with_session(fn: Callable[[Any], Any]) -> Any:
    """Run with dining's session, so the calendar is the one Date Night writes to."""
    from app.database import SessionLocal

    session = SessionLocal()
    try:
        return fn(session)
    finally:
        session.close()


def _insert(body: Dict[str, Any]) -> str:
    return _with_session(lambda s: _client().insert_event(s, body))


def _patch(event_id: str, body: Dict[str, Any]) -> None:
    _with_session(lambda s: _client().patch_event(s, event_id, body))


def _delete(event_id: str, calendar: Optional[str] = None) -> None:
    """`calendar`: the one the event was written to, when it is not the current write calendar."""
    where = {"calendar": calendar} if calendar else {}
    _with_session(lambda s: _client().delete_event(s, event_id, **where))


def _calendar() -> str:
    """The calendar events are written to now (Date Night's setting)."""
    return _with_session(lambda s: _client().calendar_id(s))


def _connection() -> str:
    """Which Google sign-in the app holds (google_calendar.connection_id)."""
    return _client().connection_id()


def _authorized() -> bool:
    return bool(_client().token_available())


INSERT = _insert
PATCH = _patch
DELETE = _delete
CALENDAR = _calendar
CONNECTION = _connection
AUTHORIZED = _authorized


def available() -> Dict[str, Any]:
    try:
        ok = AUTHORIZED()
    except Exception as exc:                        # noqa: BLE001
        return {"ok": False, "reason": "Google Calendar is not reachable from here: {}".format(exc)}
    if not ok:
        return {"ok": False, "reason": "Google Calendar is not connected. Connect it once in "
                                       "Date Night's settings; the trip uses the same account."}
    return {"ok": True, "reason": ""}


# ── Settings ─────────────────────────────────────────────────────────────────

def _get(conn, key: str, default: Optional[str] = None) -> Optional[str]:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def _set(conn, key: str, value: str) -> None:
    conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) "
                 "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))


def is_enabled(conn=None) -> bool:
    own = conn is None
    conn = conn or db.connect()
    try:
        return _get(conn, "calendar_enabled") == "1"
    finally:
        if own:
            conn.close()


# ── What the calendar should hold ────────────────────────────────────────────

def _stamp(day: date, minute: int) -> str:
    return (datetime(day.year, day.month, day.day) + timedelta(minutes=minute)).isoformat()


def _location(stop: Dict[str, Any], city: str = trip_config.DEFAULT_LOCAL_CITY) -> str:
    """Where a stop is: its address, else its place's name, neighborhood and `city`
    (the trip's own, in the local language: config.TripConfig.calendar_city)."""
    if stop.get("address"):
        return stop["address"]
    place = (stop.get("places") or [None])[0]
    if place:
        if place.get("address"):
            return place["address"]
        area = (place.get("neighborhood") or "").strip()
        return ", ".join(x for x in (place.get("name"), area, city) if x)
    return ""


def _description(stop: Dict[str, Any]) -> str:
    lines: List[str] = []
    if stop.get("time"):
        lines.append(stop["time"])
    if stop.get("confirmation"):
        lines.append("Confirmation: {}".format(stop["confirmation"]))
    if stop.get("cost"):
        lines.append("Cost: {}".format(stop["cost"]))
    if stop.get("notes"):
        lines += ["", stop["notes"]]
    links = [("Booking", stop.get("link")), ("In Notion", stop.get("url"))]
    tail = ["{}: {}".format(label, url) for label, url in links if url]
    if tail:
        lines += [""] + tail
    return "\n".join(lines).strip()


def _alerts(kind: str) -> Dict[str, Any]:
    return {"useDefault": False,
            "overrides": [{"method": "popup", "minutes": m} for m in ALERTS[kind]]}


def _stop_kind(stop: Dict[str, Any]) -> Optional[str]:
    """Which alerts a stop earns, or None if it does not belong in the calendar."""
    if not stop.get("date") or stop.get("starts") is None:
        return None
    # Reservation status decides where set (Reconfirmed is booked too), and a
    # canceled or sold-out stop holds no slot, timed or not.
    if (stop.get("booking") or {}).get("status") in booking.OFF:
        return None
    booked = booking.is_booked(stop)
    if (stop.get("name") or "").lower().startswith("flight"):
        return "flight"
    if booked:
        return "booked"
    if stop.get("exact") and not stop.get("optional"):
        return "timed"
    return None


def _moved(estimated: datetime, on: date, stop: Dict[str, Any], ends: int, zone: str, description: str,
           source: str = "FlightAware's estimate"):
    """A stop's event at the time now known, as long as it was: (start, end, summary, description)."""
    from zoneinfo import ZoneInfo

    local = estimated.astimezone(ZoneInfo(zone))
    length = max(15, ends - stop["starts"])
    start = local.replace(tzinfo=None, second=0, microsecond=0)
    end = start + timedelta(minutes=length)
    planned = "{:02d}:{:02d}".format(stop["starts"] // 60, stop["starts"] % 60)
    note = "{}: {} (planned {} on {})".format(source, start.strftime("%H:%M"), planned, on.isoformat())
    return (start.strftime("%Y-%m-%dT%H:%M:%S"), end.strftime("%Y-%m-%dT%H:%M:%S"),
            "{} (now {})".format(stop["name"], start.strftime("%H:%M")), "{}\n\n{}".format(note, description).strip())


def desired(plan: Dict[str, Any], today: date, trip_id: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
    """Key → event body, for everything from today on, in the trip's own zone and city."""
    from apps.trip import trips

    cfg = trip_config.get(trip_id)
    zone = cfg.timezone
    # A private trip may be a surprise for the partner, and her view of a shared calendar shows titles and
    # addresses: "private" shows her only a busy block. Every event says which it is, so a trip made private
    # (or made ordinary again) changes its events' digest and the next sync patches each of them.
    visibility = "private" if trips.is_private(trip_id) else "default"
    # A flight that FlightAware says leaves late (or early) moves to its estimated time, and its three-hour
    # and one-hour alerts with it (flights.py). Nothing is known until the flight is in the next 48 hours.
    # A booking an email changed or cancelled whose stop does not say so yet is followed too (bookings.py).
    from apps.trip import bookings, flights

    moved = flights.estimates(trip_id)
    gone, rebooked, _ = bookings.as_known(trip_id)
    gone |= flights.cancelled_stops(trip_id)
    out: Dict[str, Dict[str, Any]] = {}
    for day in plan.get("days") or []:
        for stop in day["stops"]:
            kind = _stop_kind(stop)
            if kind is None or stop["id"] in gone:
                continue
            on = date.fromisoformat(stop["date"])
            if on < today:
                continue
            ends = stop.get("ends") or stop["starts"] + 60
            key = "stop:{}".format(stop["id"])
            start_at, end_at = _stamp(on, stop["starts"]), _stamp(on, ends)
            summary, description = stop["name"], _description(stop)
            if kind == "flight" and stop["id"] in moved:
                start_at, end_at, summary, description = _moved(moved[stop["id"]], on, stop, ends, zone, description)
            elif stop["id"] in rebooked:
                start_at, end_at, summary, description = _moved(rebooked[stop["id"]], on, stop, ends, zone, description,
                                                                "From the booking's latest email")
            out[key] = {
                "summary": summary,
                "location": _location(stop, cfg.calendar_city),
                "description": description,
                "start": {"dateTime": start_at, "timeZone": zone},
                "end": {"dateTime": end_at, "timeZone": zone},
                "reminders": _alerts(kind),
                "transparency": "opaque",
                "visibility": visibility,
                # One removed by hand comes back when its stop changes, should Google take the change (dining's
                # drop alarms do the same).
                "status": "confirmed",
                "extendedProperties": {"private": {TAG_KEY: key}},
            }
    for r in plan.get("reminders") or []:
        on = date.fromisoformat(r["date"])
        if on < today or r["stop_id"] in gone:
            continue
        key = "deadline:{}:{}".format(r["stop_id"], r["date"])
        # A stop can have a reconfirm and a cancel-by on one day: two events.
        if r.get("kind") in ("cancel", "reconfirm"):
            key += ":" + r["kind"]
        # At its own time when it has one (Cancel by 20:30), else mid-morning.
        at = r.get("minute") if r.get("minute") is not None else DEADLINE_MINUTE
        label = {"cancel": "Cancel by", "reconfirm": "Reconfirm"}.get(r.get("kind"), "Deadline")
        out[key] = {
            "summary": "{}: {}".format(label, r["stop"]),
            "description": r["text"],
            "start": {"dateTime": _stamp(on, at), "timeZone": zone},
            "end": {"dateTime": _stamp(on, min(at + 15, 24 * 60 - 1)), "timeZone": zone},
            # A cancel-by is on the calendar to be seen, not to ring: every
            # booking has one, and it matters only if plans change.
            "reminders": _alerts("deadline") if r.get("task", True) else {"useDefault": False, "overrides": []},
            # A note, not a commitment: Date Night must not read it as a busy night.
            "transparency": "transparent",
            "visibility": visibility,
            "status": "confirmed",
            "extendedProperties": {"private": {TAG_KEY: key}},
        }
    return out


LAST_PREFIX = "calendar_last:"


def _digest(body: Dict[str, Any]) -> str:
    return hashlib.sha1(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


# ── Making the calendar match ────────────────────────────────────────────────

def _record(conn, trip: Optional[str] = None, **result) -> Dict[str, Any]:
    """Remember the answer: the latest overall, and each trip's own, so one trip's success never hides
    another's refusal."""
    result["at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    body = json.dumps(result, ensure_ascii=False)
    _set(conn, "calendar_last", body)
    if trip:
        _set(conn, LAST_PREFIX + trip, body)
    conn.commit()
    return result


# One run at a time. A sync, an edit and a flight's delay can each ask for one in the same second; two at once
# both saw a stop with no event and each wrote one, and only the second was on record (review 2026-12-24). The
# app runs one process, so a lock in it is enough.
_LOCK = threading.RLock()


def _take_off(conn, row: Dict[str, Any], current: str) -> None:
    """Remove one recorded event, from the calendar it was written to, then its record."""
    if row["calendar_id"] and row["calendar_id"] != current:
        DELETE(row["event_id"], calendar=row["calendar_id"])
    else:
        DELETE(row["event_id"])
    conn.execute("DELETE FROM calendar_events WHERE key = ?", (row["key"],))
    conn.commit()


def _check_connection(conn) -> None:
    """After a new Google sign-in, which may be another account's, every event is written again: one that is
    not on that calendar is made there (an empty digest matches no body)."""
    now = CONNECTION()
    before = _get(conn, "calendar_connection")
    if not now or now == before:
        return
    if before:
        conn.execute("UPDATE calendar_events SET digest = ''")
    _set(conn, "calendar_connection", now)
    conn.commit()


def clear_trashed() -> int:
    """Take the events of trips the app has moved to the trash off the calendar. Run when one is trashed and
    before each later run, so an event Google would not remove then goes the next time."""
    from apps.trip import creation

    conn = db.connect()
    try:
        with _LOCK:
            gone = creation.trashed_ids(conn)
            rows = [dict(r) for r in conn.execute("SELECT * FROM calendar_events") if r["trip_id"] in gone]
            if not rows or not available()["ok"]:
                return 0
            current, removed = CALENDAR(), 0
            for row in rows:
                try:
                    _take_off(conn, row, current)
                    removed += 1
                except Exception as exc:                # noqa: BLE001 — its record stays for the next run
                    log.warning("trip: an event of a trashed trip is still to be removed: %s", type(exc).__name__)
            return removed
    finally:
        conn.close()


def reconcile(today: Optional[date] = None, trip_id: Optional[str] = None) -> Dict[str, Any]:
    """`_reconcile`, one at a time: a run that waited reads what the one before it wrote."""
    with _LOCK:
        return _reconcile(today, trip_id)


def _reconcile(today: Optional[date] = None, trip_id: Optional[str] = None) -> Dict[str, Any]:
    """Make the calendar hold exactly what one trip's plan says (Mexico City's
    when none is named), and report it. Only that trip's events are compared,
    updated or removed: reconciling one trip never touches another's."""
    from apps.trip import plan as trip_plan

    trip = scope.resolve(trip_id)
    today = today or when.now(trip).date()
    conn = db.connect()
    try:
        if _get(conn, "calendar_enabled") != "1":
            return {"ok": True, "message": "the calendar is switched off"}
        ready = available()
        if not ready["ok"]:
            return _record(conn, trip=trip, ok=False, message=ready["reason"])
        p = trip_plan.build(today, conn=conn, trip_id=trip)
        if not p.get("synced"):
            return _record(conn, trip=trip, ok=False, message="nothing has been read from Notion yet")
        want = desired(p, today, trip)
        _check_connection(conn)
        current = CALENDAR()
        conn.execute("UPDATE calendar_events SET calendar_id = ? WHERE calendar_id IS NULL AND trip_id = ?", (current, trip))
        conn.commit()
        have = {r["key"]: dict(r) for r in conn.execute("SELECT * FROM calendar_events WHERE trip_id = ?", (trip,))}
        created = updated = removed = 0
        try:
            for key, body in want.items():
                digest = _digest(body)
                row = have.get(key)
                if row is not None and row["calendar_id"] != current:
                    # Written to the calendar he wrote to before: off that one, onto the current one.
                    _take_off(conn, row, current)
                    row, moved = None, True
                else:
                    moved = False
                if row is not None and row["digest"] != digest:
                    try:
                        PATCH(row["event_id"], body)
                    except Exception as exc:
                        if not getattr(exc, "event_gone", False):
                            raise
                        # Removed from the calendar by hand. That stopped every later run of this trip; the stop
                        # has changed since, so it is written again.
                        conn.execute("DELETE FROM calendar_events WHERE key = ?", (key,))
                        conn.commit()
                        row, moved = None, True
                if row is None:
                    event_id = INSERT(body)
                    conn.execute("INSERT INTO calendar_events (key, event_id, digest, summary, trip_id, calendar_id) "
                                 "VALUES (?, ?, ?, ?, ?, ?)", (key, event_id, digest, body["summary"], trip, current))
                    created += not moved
                    updated += moved
                elif row["digest"] != digest:
                    conn.execute("UPDATE calendar_events SET digest = ?, summary = ?, "
                                 "updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE key = ?",
                                 (digest, body["summary"], key))
                    updated += 1
                conn.commit()
            for key, row in have.items():
                if key in want:
                    continue
                # Gone from the plan, canceled, or in the past: this app made
                # it, so this app takes it away.
                _take_off(conn, row, current)
                removed += 1
        except Exception as exc:                    # noqa: BLE001 — recorded, and the next sync retries
            log.warning("trip: calendar update stopped: %s", exc)
            return _record(conn, trip=trip, ok=False, created=created, updated=updated, removed=removed,
                           count=len(want), message="Google Calendar refused a change: {}".format(exc))
        if created or updated or removed:
            message = "{} added, {} updated, {} removed".format(created, updated, removed)
        else:
            message = "already up to date"
        return _record(conn, trip=trip, ok=True, created=created, updated=updated, removed=removed,
                       count=len(want), message=message)
    finally:
        conn.close()


def switch(on: bool) -> Dict[str, Any]:
    """Turn the calendar on (and fill it) or off (and empty it of this app's events)."""
    conn = db.connect()
    try:
        if on:
            ready = available()
            if not ready["ok"]:
                return {"ok": False, "message": ready["reason"]}
            _set(conn, "calendar_enabled", "1")
            conn.commit()
        else:
            _set(conn, "calendar_enabled", "0")
            conn.commit()
            removed, failed = 0, []
            with _LOCK:                             # after any run in progress, so what it wrote goes too
                rows = [dict(r) for r in conn.execute("SELECT * FROM calendar_events").fetchall()]
                current = CALENDAR() if rows else ""
            for row in rows:
                try:
                    with _LOCK:
                        _take_off(conn, row, current)
                    removed += 1
                except Exception as exc:            # noqa: BLE001 — keep the record so it can be retried
                    failed.append(str(exc))
            if failed:
                return _record(conn, ok=False, removed=removed, count=0,
                               message="{} removed; {} could not be: {}".format(removed, len(failed), failed[0]))
            return _record(conn, ok=True, removed=removed, count=0,
                           message="switched off; {} event(s) removed".format(removed))
    finally:
        conn.close()
    return reconcile()


def status() -> Dict[str, Any]:
    conn = db.connect()
    try:
        last = _get(conn, "calendar_last")
        last = json.loads(last) if last else None
        each = {r["key"][len(LAST_PREFIX):]: json.loads(r["value"])
                for r in conn.execute("SELECT key, value FROM settings WHERE key LIKE ?", (LAST_PREFIX + "%",))}
        # A trip that was refused stays on the page until its own next run succeeds.
        refused = sorted((v for v in each.values() if not v.get("ok")), key=lambda v: v.get("at") or "")
        count = conn.execute("SELECT COUNT(*) FROM calendar_events").fetchone()[0]
        return {"enabled": _get(conn, "calendar_enabled") == "1", "events": count,
                "last": refused[-1] if refused else last, "trips": each, "available": available()}
    finally:
        conn.close()


def after_sync(trip_id: Optional[str] = None) -> None:
    if is_enabled():
        from apps.trip import creation

        clear_trashed()
        conn = db.connect()
        try:
            if scope.resolve(trip_id) in creation.trashed_ids(conn):
                return                              # nothing of it goes back on the calendar
        finally:
            conn.close()
        result = reconcile(trip_id=trip_id)
        log.info("trip: calendar %s", result.get("message"))
