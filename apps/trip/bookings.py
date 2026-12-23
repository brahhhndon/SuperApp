"""Flights and stays from confirmation emails: the Bookings tab and the Unfiled tray (spec trip.md, "Bookings").

core/mail.py reads the owner's labeled Gmail and hands each flight and stay it found to `handle`
(registered for the `flight` and `lodging` kinds). What happens to one:

* **schema.org markup** (the sender saying what the booking is, CLAUDE.md rule 7) whose dates fall
  inside exactly one trip that is also in its place (a stay's address naming the trip's city, a flight
  to or from an airport in the trip's zone that is not a New York one) is **attached** to that trip: it shows on the trip's
  Bookings. Dates alone never attach one: a surprise booked inside a shared trip's dates must not show.
* **Anything the model read**, and markup that matches no trip (or more than one), lands in the
  **Unfiled tray** with the best guess beside it, for the owner to file. A deterministic one that
  matched nothing is asked again on the mail pipeline's later runs (RETRY_DAYS), so a trip made after
  the booking still picks it up.
* **Notion is written only on his press.** "Add to the itinerary" makes the stop through edits.py,
  the same path every edit takes (Notion first, its reply kept), then marks it booked with the
  confirmation. Nothing else here writes to Notion.
* **Visibility follows the trip.** A booking on a private trip is as hidden from the partner as the
  trip (routes.py answers its trip's 404); the Unfiled tray is never hers (core/access.py denies it),
  because a booking that matched no trip may be the surprise.

Kept per booking: the handful of fields core/mail_extract.py keeps, the subject, and when it came.
A change email for the same booking (same confirmation, flight and day; or same confirmation and
hotel) updates the one already here instead of adding a second.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from apps.trip import db, scope

log = logging.getLogger("trip.bookings")

NAME = "trip"
KINDS = ("flight", "lodging")
DETERMINISTIC = ("jsonld", "microdata")
STATES = ("unfiled", "attached", "added", "dismissed")
# A flight the day before a trip starts (the red-eye out) or the day after it ends is the trip's.
FLIGHT_SLACK_DAYS = 1


class Refused(ValueError):
    """The request is wrong in a way the screen can say: a 400."""


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _day(text: Any) -> Optional[date]:
    try:
        return date.fromisoformat(str(text or "")[:10])
    except ValueError:
        return None


# ── What a booking is ────────────────────────────────────────────────────────

def natural_key(kind: str, fields: Dict[str, Any], message_id: str, idx: int) -> str:
    """The booking itself, so a second email about it is the same booking. Without a confirmation
    number there is nothing to tie two emails together: the message is the key."""
    conf = (fields.get("confirmation") or "").strip().upper()
    if kind == "flight" and conf and (fields.get("flight_number") or fields.get("from")):
        return "|".join((conf, (fields.get("flight_number") or "").upper().replace(" ", ""),
                         (fields.get("from") or "").upper(), (fields.get("departs") or "")[:10]))
    if kind == "lodging" and conf:
        return "|".join((conf, (fields.get("name") or "").strip().lower()))
    return "msg:{}:{}".format(message_id, idx)


def days_of(kind: str, fields: Dict[str, Any]) -> Tuple[Optional[date], Optional[date]]:
    if kind == "flight":
        d = _day(fields.get("departs")) or _day(fields.get("departs_utc"))
        return d, d
    return _day(fields.get("check_in")), _day(fields.get("check_out")) or _day(fields.get("check_in"))


def title(kind: str, fields: Dict[str, Any]) -> str:
    """How the booking reads in a list and as a stop's name. A flight's name starts with "Flight",
    which is what calendar_sync gives a flight's alerts by."""
    if kind == "flight":
        route = " → ".join(p for p in (fields.get("from"), fields.get("to")) if p)
        return " ".join(p for p in ("Flight", fields.get("flight_number") or fields.get("airline") or "", route) if p)
    return "Check in: {}".format(fields.get("name") or "the stay")


# ── Which trip ───────────────────────────────────────────────────────────────

def _trips(conn: sqlite3.Connection) -> List[sqlite3.Row]:
    return conn.execute("SELECT id, name, start_date, end_date, city, local_city, where_, timezone FROM trips "
                        "WHERE hidden_at IS NULL AND gone_at IS NULL AND start_date IS NOT NULL").fetchall()


def _holds(row: sqlite3.Row, kind: str, first: date, last: date) -> bool:
    start = _day(row["start_date"])
    end = _day(row["end_date"]) or start
    if start is None or end is None:
        return False
    if kind == "flight":
        return start - timedelta(days=FLIGHT_SLACK_DAYS) <= first <= end + timedelta(days=FLIGHT_SLACK_DAYS)
    # A stay: its check-in is on the trip (or the evening before it starts).
    return start - timedelta(days=1) <= first <= end


def _names_city(row: sqlite3.Row, fields: Dict[str, Any]) -> bool:
    text = " ".join(str(fields.get(k) or "") for k in ("address", "name", "to")).lower()
    names = [row["city"], row["local_city"], row["where_"], row["name"]]
    words = [w.strip().lower() for n in names if n for w in re.split(r"[,·]", n) if len(w.strip()) >= 3]
    return any(w in text for w in words)


def _trip_zone(row: sqlite3.Row) -> Optional[str]:
    if row["timezone"]:
        return row["timezone"]
    try:
        from apps.trip import config

        return config.get(row["id"]).timezone
    except Exception:                               # noqa: BLE001 — no zone known: the place cannot agree by it
        return None


def _place_agrees(row: sqlite3.Row, kind: str, fields: Dict[str, Any]) -> bool:
    """Whether the booking is in the trip's place, not only on its dates: a stay whose address or name names
    the trip's city, a flight whose far end is an airport in the trip's zone (or that names its city).
    Dates alone are not enough (review 2026-11-15, #8): a surprise booked inside a shared trip's dates, before
    its private trip is made, would show on the shared trip and push to the partner.

    The far end is the one that is not home: the destination of a flight on or before the trip's first day,
    the origin of one on or after its last, either end of one in between. A home airport never agrees
    (review 2026-11-20, #1): every flight leaves from New York, so for a trip in the Eastern zone (Miami,
    Boston) "an end in the trip's zone" was every flight, and a surprise JFK → MEX the day after a shared
    Miami trip attached to Miami."""
    if _names_city(row, fields):
        return True
    if kind != "flight":
        return False
    from apps.trip import airports

    zone = _trip_zone(row)
    flew = _day(fields.get("departs")) or _day(fields.get("departs_utc"))
    start = _day(row["start_date"])
    end = _day(row["end_date"]) or start
    if not zone or flew is None or start is None or end is None:
        return False
    ends = []
    if flew <= start:
        ends.append(fields.get("to"))
    if flew >= end:
        ends.append(fields.get("from"))
    if start < flew < end:
        ends += [fields.get("from"), fields.get("to")]
    return any(not airports.is_home(code) and airports.zone_name(code) == zone for code in ends)


def match(conn: sqlite3.Connection, kind: str, fields: Dict[str, Any]) -> Tuple[Optional[str], str, Optional[str]]:
    """(trip_id or None, how, the best guess). None unless exactly one trip holds the dates and is in the
    booking's place; otherwise the best guess goes with it to the Unfiled tray."""
    first, last = days_of(kind, fields)
    if first is None:
        return None, "", None
    held = [r for r in _trips(conn) if _holds(r, kind, first, last or first)]
    if not held:
        return None, "", None
    placed = [r for r in held if _place_agrees(r, kind, fields)]
    if len(placed) == 1:
        return placed[0]["id"], "dates and place", placed[0]["id"]
    return None, "", (placed or held)[0]["id"]


# ── The mail consumer ────────────────────────────────────────────────────────

def _find(conn: sqlite3.Connection, kind: str, natural: str) -> Optional[sqlite3.Row]:
    return conn.execute("SELECT * FROM bookings WHERE kind = ? AND natural = ?", (kind, natural)).fetchone()


def store(conn: sqlite3.Connection, *, message_id: str, kind: str, fields: Dict[str, Any], source: str,
          subject: str = "", received_at: str = "", idx: int = 0) -> Tuple[Dict[str, Any], str]:
    """Keep one booking, and say what became of it: 'attached', 'unfiled', or 'kept' (one already here
    that the owner has filed, added or dismissed: its fields follow the newer email, its place does not),
    or 'older' (a later email has said more: nothing changed)."""
    if kind not in KINDS:
        raise Refused("a booking is a flight or a stay")
    fields = {k: v for k, v in fields.items() if not k.startswith("_")}
    natural = natural_key(kind, fields, message_id, idx)
    deterministic = source in DETERMINISTIC
    trip, how, guess = match(conn, kind, fields)
    existing = _find(conn, kind, natural)
    body = json.dumps(fields, sort_keys=True, ensure_ascii=False)
    if existing is not None and _before(received_at, existing["received_at"]):
        return dict(get(conn, existing["id"]) or {}), "older"
    if existing is not None:
        conn.execute("UPDATE bookings SET received_at = ? WHERE id = ?",
                     (received_at or existing["received_at"], existing["id"]))
        if existing["state"] != "unfiled" or existing["how"] in ("owner", "replaced"):
            conn.execute("UPDATE bookings SET fields_json = ?, updated_at = ? WHERE id = ?",
                         (body, _now(), existing["id"]))
            conn.commit()
            return dict(get(conn, existing["id"]) or {}), "kept"
        booking_id = existing["id"]
    else:
        cur = conn.execute("INSERT INTO bookings (message_id, idx, kind, natural, fields_json, source, subject, "
                           "received_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                           (message_id, idx, kind, natural, body, source, subject[:300], received_at))
        booking_id = cur.lastrowid
    if deterministic and trip:
        conn.execute("UPDATE bookings SET fields_json = ?, source = ?, trip_id = ?, suggested_trip = ?, "
                     "state = 'attached', how = ?, updated_at = ? WHERE id = ?",
                     (body, source, trip, guess, how, _now(), booking_id))
        outcome = "attached"
        if kind == "flight" and _retire_replaced(conn, booking_id, trip, fields, received_at):
            outcome = "older"
    else:
        conn.execute("UPDATE bookings SET fields_json = ?, source = ?, trip_id = NULL, suggested_trip = ?, "
                     "state = 'unfiled', how = NULL, updated_at = ? WHERE id = ?",
                     (body, source, guess, _now(), booking_id))
        outcome = "unfiled"
    conn.commit()
    return dict(get(conn, booking_id) or {}), outcome


def _before(a: Optional[str], b: Optional[str]) -> bool:
    """Whether one email came before another (core/mail.py's UTC stamps); False when either is unknown."""
    return bool(a and b and a < b)


def _retire_replaced(conn: sqlite3.Connection, booking_id: int, trip: str, fields: Dict[str, Any],
                     received_at: str = "") -> bool:
    """A rescheduled flight (same confirmation and route, a new day or number) is a new booking by its key: the one
    it replaces goes back to the Unfiled tray, marked replaced, so the flight he is no longer on is neither listed
    nor polled nor pushed (review 2026-11-15, #10). The tray is the owner's; he leaves it out or files it back.
    True when this one is the flight replaced: its email came before the other's."""
    conf = (fields.get("confirmation") or "").strip().upper()
    if not conf:
        return False

    def retire(replaced: int) -> None:
        conn.execute("UPDATE bookings SET trip_id = NULL, suggested_trip = ?, state = 'unfiled', how = 'replaced', "
                     "updated_at = ? WHERE id = ?", (trip, _now(), replaced))
        conn.execute("DELETE FROM flight_status WHERE key = ?", ("b:{}".format(replaced),))

    route = ((fields.get("from") or "").upper(), (fields.get("to") or "").upper())
    for r in conn.execute("SELECT id, fields_json, received_at FROM bookings WHERE kind = 'flight' AND id != ? AND trip_id = ? "
                          "AND state IN ('attached', 'added')", (booking_id, trip)).fetchall():
        other = json.loads(r["fields_json"] or "{}")
        if ((other.get("confirmation") or "").strip().upper() == conf
                and ((other.get("from") or "").upper(), (other.get("to") or "").upper()) == route):
            if _before(received_at, r["received_at"]):
                retire(booking_id)
                return True
            retire(r["id"])
    return False


def handle(item: Any) -> Any:
    """core/mail.py's handler for `flight` and `lodging`."""
    from core import mail

    conn = db.connect()
    try:
        # Two legs of one email are two items with the same message id; the leg tells them apart.
        idx = _leg_index(conn, item)
        row, outcome = store(conn, message_id=item.message_id, kind=item.kind, fields=dict(item.fields),
                             source=item.source, subject=item.subject, received_at=item.received_at, idx=idx)
        name = _trip_name(conn, row.get("trip_id"))
    finally:
        conn.close()
    what = title(item.kind, item.fields)
    if outcome == "attached":
        return mail.Outcome("applied", "{} is on {}'s Bookings: add it to the itinerary from there".format(what, name))
    if outcome == "older":
        return mail.Outcome("skipped", "{}: a later email about it was read already".format(what))
    if outcome == "kept":
        return mail.Outcome("applied", "{} was already in Trip; its details were updated".format(what))
    if item.source in DETERMINISTIC:
        # Asked again on later runs: the trip may be made after the booking arrived.
        return mail.Outcome("no_match", "{} matched no one trip by its dates: it is in Trip's Unfiled tray".format(what))
    return mail.Outcome("applied", "{} is in Trip's Unfiled tray to file".format(what))


def _leg_index(conn: sqlite3.Connection, item: Any) -> int:
    """The message's earlier bookings of this kind that are not this one: 0 for the first leg."""
    natural = natural_key(item.kind, item.fields, item.message_id, 0)
    if not natural.startswith("msg:"):
        return 0
    rows = conn.execute("SELECT idx, fields_json FROM bookings WHERE message_id = ? AND kind = ? ORDER BY idx",
                        (item.message_id, item.kind)).fetchall()
    mine = json.dumps({k: v for k, v in item.fields.items() if not k.startswith("_")}, sort_keys=True,
                      ensure_ascii=False)
    for r in rows:
        if r["fields_json"] == mine:
            return r["idx"]
    return len(rows)


def _trip_name(conn: sqlite3.Connection, trip_id: Optional[str]) -> str:
    if not trip_id:
        return "the trip"
    row = conn.execute("SELECT name FROM trips WHERE id = ?", (trip_id,)).fetchone()
    return row["name"] if row else "the trip"


def register() -> None:
    from core import mail

    for kind in KINDS:
        mail.register(kind, NAME, handle)


# ── Reading ──────────────────────────────────────────────────────────────────

def public(row: Any) -> Dict[str, Any]:
    r = dict(row)
    fields = json.loads(r.get("fields_json") or "{}")
    first, last = days_of(r["kind"], fields)
    return {"id": r["id"], "kind": r["kind"], "title": title(r["kind"], fields), "fields": fields,
            "state": r["state"], "trip_id": r.get("trip_id"), "suggested_trip": r.get("suggested_trip"),
            "how": r.get("how"), "stop_id": r.get("stop_id"), "source": r.get("source"),
            "model": r.get("source") == "model", "subject": r.get("subject") or "",
            "received_at": r.get("received_at") or "", "date": first.isoformat() if first else None,
            "until": last.isoformat() if last else None,
            "cancelled": (fields.get("status") or "") == "cancelled"}


def get(conn: sqlite3.Connection, booking_id: int) -> Optional[Dict[str, Any]]:
    row = conn.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
    return public(row) if row else None


def for_trip(trip_id: Optional[str], conn: Optional[sqlite3.Connection] = None) -> List[Dict[str, Any]]:
    """The trip's bookings, by date: attached and added, never a dismissed one."""
    own = conn is None
    conn = conn or db.connect()
    try:
        rows = conn.execute("SELECT * FROM bookings WHERE trip_id = ? AND state IN ('attached', 'added')",
                            (scope.resolve(trip_id),)).fetchall()
    finally:
        if own:
            conn.close()
    out = [public(r) for r in rows]
    out.sort(key=lambda b: (b["date"] or "9999", b["kind"], b["id"]))
    return out


def unfiled(conn: Optional[sqlite3.Connection] = None) -> List[Dict[str, Any]]:
    own = conn is None
    conn = conn or db.connect()
    try:
        rows = conn.execute("SELECT * FROM bookings WHERE state = 'unfiled' ORDER BY id DESC").fetchall()
    finally:
        if own:
            conn.close()
    return [public(r) for r in rows]


# ── The owner's presses ──────────────────────────────────────────────────────

def _require(conn: sqlite3.Connection, booking_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
    if row is None:
        raise LookupError("no such booking")
    return row


def file(booking_id: int, trip_id: Optional[str]) -> Dict[str, Any]:
    """Put a booking on a trip (from the tray, or moved off the wrong one), or back in the tray (None)."""
    conn = db.connect()
    try:
        row = _require(conn, booking_id)
        if row["state"] == "added":
            raise Refused("this booking is already in the itinerary; change it in the trip")
        if trip_id is not None and not conn.execute(
                "SELECT 1 FROM trips WHERE id = ? AND hidden_at IS NULL", (trip_id,)).fetchone():
            raise LookupError("No such trip.")
        if trip_id is None:
            conn.execute("UPDATE bookings SET trip_id = NULL, state = 'unfiled', how = 'owner', updated_at = ? "
                         "WHERE id = ?", (_now(), booking_id))
        else:
            conn.execute("UPDATE bookings SET trip_id = ?, state = 'attached', how = 'owner', updated_at = ? "
                         "WHERE id = ?", (trip_id, _now(), booking_id))
        _status_follows(conn, booking_id, trip_id)
        conn.commit()
        return get(conn, booking_id) or {}
    finally:
        conn.close()


def _status_follows(conn: sqlite3.Connection, booking_id: int, trip_id: Optional[str]) -> None:
    """A flight's status (flights.py) is shown by its row's trip, so it goes where the booking goes: onto
    the new trip, or gone with a booking sent back to the tray or dismissed. Left behind, a booking moved
    off a trip she can see (to the tray, or onto a private trip) would still show her its flight there."""
    if trip_id is None:
        conn.execute("DELETE FROM flight_status WHERE booking_id = ?", (booking_id,))
    else:
        conn.execute("UPDATE flight_status SET trip_id = ? WHERE booking_id = ?", (trip_id, booking_id))


def dismiss(booking_id: int) -> Dict[str, Any]:
    conn = db.connect()
    try:
        row = _require(conn, booking_id)
        if row["state"] == "added":
            raise Refused("this booking is in the itinerary; remove the stop instead")
        conn.execute("UPDATE bookings SET state = 'dismissed', updated_at = ? WHERE id = ?", (_now(), booking_id))
        _status_follows(conn, booking_id, None)
        conn.commit()
        return get(conn, booking_id) or {}
    finally:
        conn.close()


def _stop_for(kind: str, fields: Dict[str, Any], trip_id: str) -> Dict[str, Any]:
    """The stop a booking becomes: its day, clock on the trip's clock, the Time text in the
    booking's own words, and notes."""
    from apps.trip import airports, when
    from core import clock

    if kind == "flight":
        day = _day(fields.get("departs"))
        minute: Optional[int] = None
        local = (fields.get("departs") or "")[11:16]
        at: Optional[datetime] = None
        if fields.get("departs_utc"):
            try:
                at = datetime.strptime(fields["departs_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            except ValueError:
                at = None
        # `departs` is the departure airport's clock: with the airport's zone it is an instant too.
        origin_zone = airports.zone(fields.get("from"))
        if at is None and origin_zone is not None and day is not None and re.fullmatch(r"\d{2}:\d{2}", local):
            at = datetime(day.year, day.month, day.day, int(local[:2]), int(local[3:]), tzinfo=origin_zone)
        if at is not None:
            # The instant is known: the trip's clock says it right wherever the plane leaves from.
            at = at.astimezone(when.zone(trip_id))
            day, minute = at.date(), at.hour * 60 + at.minute
        # Without the instant (an airport airports.py does not list) the clock is the airport's, not the trip's:
        # it is kept in the words, and the stop is given no clock rather than a wrong one (review 2026-11-15, #11).
        time_text = ""
        if re.fullmatch(r"\d{2}:\d{2}", local):
            time_text = "Departs {} {}".format(fields.get("from") or "", clock.minutes(int(local[:2]) * 60 + int(local[3:])))
            time_text = " ".join(time_text.split()) + " local time"
        notes = [p for p in (
            fields.get("airline"),
            "Arrives {}".format(fields["arrives"].replace("T", " ")) if fields.get("arrives") else None,
            "Passenger: {}".format(fields["passenger"]) if fields.get("passenger") else None,
            "Added from a confirmation email") if p]
    else:
        day = _day(fields.get("check_in"))
        clock_text = (fields.get("check_in") or "")[11:16]
        minute = int(clock_text[:2]) * 60 + int(clock_text[3:]) if re.fullmatch(r"\d{2}:\d{2}", clock_text) else None
        time_text = ""
        notes = [p for p in (
            fields.get("address"),
            "Check out {}".format(fields["check_out"].replace("T", " ")) if fields.get("check_out") else None,
            "Added from a confirmation email") if p]
    if day is None:
        raise Refused("the booking has no day to put it on")
    return {"day": day.isoformat(), "clock": "{:02d}:{:02d}".format(minute // 60, minute % 60) if minute is not None
            else None, "time": time_text or None, "notes": "\n".join(notes)}


def add_to_itinerary(booking_id: int, client: Any = None) -> Dict[str, Any]:
    """The owner's confirm: the booking becomes a booked stop in the trip's itinerary in Notion, through
    edits.py (create, then mark booked with the confirmation). Answers the booking, with its stop."""
    from apps.trip import edits

    conn = db.connect()
    try:
        row = _require(conn, booking_id)
        if row["state"] == "added" and row["stop_id"]:
            return get(conn, booking_id) or {}
        if not row["trip_id"] or row["state"] != "attached":
            raise Refused("file the booking on a trip first")
        fields = json.loads(row["fields_json"] or "{}")
        if fields.get("status") == "cancelled":
            raise Refused("this booking was cancelled: nothing to add")
        trip_id = row["trip_id"]
        kind = row["kind"]
        # One add at a time (review 2026-11-15, #15): a double tap or a retry while the first is still in Notion
        # would both pass the check above and make two stops. A claim left by a crash lapses after CLAIM_SECONDS.
        claim = ADDING_PREFIX + str(booking_id)
        now = datetime.now(timezone.utc)
        if not conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET "
                            "value = excluded.value WHERE settings.value < ?",
                            (claim, now.isoformat(), (now - timedelta(seconds=CLAIM_SECONDS)).isoformat())).rowcount:
            raise Refused("this booking is already being added to the itinerary")
        conn.commit()
        made_before = row["stop_id"]
    finally:
        conn.close()
    try:
        stop_id = made_before
        if not stop_id:
            stop = _stop_for(kind, fields, trip_id)
            made = edits.create_stop(stop["day"], name=title(kind, fields), clock=stop["clock"], time=stop["time"],
                                     kind="Do", notes=stop["notes"], client=client, trip_id=trip_id)
            stop_id = made["id"]
            # Kept at once: a failure before the end below resumes from this stop instead of making another.
            _set_stop(booking_id, stop_id)
        try:
            edits.mark_booked(stop_id, fields.get("confirmation") or None, client=client)
        finally:
            conn = db.connect()
            try:
                conn.execute("UPDATE bookings SET state = 'added', stop_id = ?, updated_at = ? WHERE id = ?",
                             (stop_id, _now(), booking_id))
                conn.commit()
                out = get(conn, booking_id) or {}
            finally:
                conn.close()
    finally:
        conn = db.connect()
        try:
            conn.execute("DELETE FROM settings WHERE key = ?", (claim,))
            conn.commit()
        finally:
            conn.close()
    return out


ADDING_PREFIX = "booking_adding:"
CLAIM_SECONDS = 120


def _set_stop(booking_id: int, stop_id: str) -> None:
    conn = db.connect()
    try:
        conn.execute("UPDATE bookings SET stop_id = ?, updated_at = ? WHERE id = ?", (stop_id, _now(), booking_id))
        conn.commit()
    finally:
        conn.close()
