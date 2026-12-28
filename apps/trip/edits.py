"""The few changes the app makes to the trip, each one straight to Notion.

The app is where the trip is used and Notion where it is kept, so an edit made
here is written to Notion first and the local snapshot is then refreshed from
**Notion's own reply** — the page as Notion now holds it. The app never keeps a
version of a stop that Notion does not have.

Four things, chosen because they are what happens on the move:

  * **mark a stop booked**, with whatever the venue gave as confirmation;
  * **edit a stop's time and notes** — a clock time also goes into the Date,
    in the trip's zone, so Notion Calendar and the phone alerts move with it;
  * **add a place to a day** from the map or the list, as a new stop linked
    to that place;
  * **mark a place Been or Skip** (Skip takes it off the map and near-me).

Only columns the app already reads are written. A stop added here can be taken
back out (to Notion's trash, which keeps it recoverable), but only one the app
itself added: removing a stop you wrote in Notion is a decision for Notion.
Undo brings it back out of the trash (`restore_added_stop`).
"""

from __future__ import annotations

import contextlib
import json
import logging
import threading
import time
import uuid
from datetime import date, timedelta
from typing import Any, Dict, Generator, List, Optional

from apps.trip import db, scope, template, when
from apps.trip.notion import Client, NotionError, flatten, normalize_id
from apps.trip.sync import configured, ids_for
from core import attribution
from core.notion import p_place

log = logging.getLogger("trip.edits")

TEXT_LIMIT = 2000                # characters per text object, Notion's limit
PLACE_STATUSES = ("Want to go", "Booked", "Been", "Skip")
KIND_OF_TYPE = {
    "Tacos & street food": "Eat", "Restaurants": "Eat", "Cafés": "Eat", "Panaderías & sweets": "Eat",
    "Mercados": "Eat", "Bars & cantinas": "Drink", "Music & dancing": "Drink",
    "Sights & museums": "See", "Parks & plazas": "See", "Shops": "Shop", "Day trips": "Do",
}


# What a stop's Kind and a place's Type may be: the template's own choices, so a new one is never made by a typo.
STOP_KINDS = tuple(template.option_names("itinerary", "Kind"))
PLACE_TYPES = tuple(template.option_names("places", "Type"))
NAME_LIMIT = 200


class EditRefused(ValueError):
    """The request is wrong in a way the app can say — a 400, not a 502."""


class ConfirmationChanged(EditRefused):
    """Notion's Confirmation is one the person has not seen: a 409 that says what it is `now`."""

    def __init__(self, now: str) -> None:
        super().__init__(("Notion now says “{}” for this confirmation".format(now) if now
                          else "This confirmation is now empty in Notion")
                         + ", so nothing was saved. Save again to replace it.")
        self.now = now


# ── Property values, as Notion takes them ────────────────────────────────────

def text(value: Optional[str]) -> List[Dict[str, Any]]:
    """Rich text in pieces Notion accepts: 2,000 characters each."""
    value = value or ""
    return [{"type": "text", "text": {"content": value[i:i + TEXT_LIMIT]}}
            for i in range(0, len(value), TEXT_LIMIT)]


def _clock(value: str) -> int:
    try:
        hh, mm = (int(part) for part in value.strip().split(":"))
    except (ValueError, AttributeError):
        raise EditRefused("a time is HH:MM, like 19:30")
    # Each half checked on its own: "19:75" adds up to a minute inside the
    # day and is still not a time.
    if not (0 <= hh < 24 and 0 <= mm < 60):
        raise EditRefused("a time is HH:MM, like 19:30")
    return hh * 60 + mm


def _stamp(day: date, minute: int) -> str:
    day = day + timedelta(days=minute // 1440)
    minute %= 1440
    return "{}T{:02d}:{:02d}:00".format(day.isoformat(), minute // 60, minute % 60)


def _date_value(day: date, minute: Optional[int], trip_id: Optional[str] = None, *,
                end: Optional[int] = None, end_day: Optional[date] = None) -> Dict[str, Any]:
    """A Notion date: a bare day, or a local time with the trip's zone named.

    Sent without an offset and with `time_zone`, as Notion's docs ask, so 19:30
    means 19:30 in the trip's own zone (Mexico City's by default) wherever the
    server is. `end` (minutes from `day`'s midnight, past 1440 for the next day) or
    `end_day` (a range of days) keeps an end the Date already had.
    """
    later = end_day if end_day is not None and end_day > day else None
    if minute is None:
        return {"date": {"start": day.isoformat(), "end": later.isoformat() if later else None}}
    if end is not None and end > minute:
        until: Optional[str] = _stamp(day, end)
    elif later is not None:
        until = _stamp(later, minute)
    else:
        until = None
    return {"date": {"start": _stamp(day, minute), "end": until, "time_zone": when.zone_name(trip_id)}}


def day_label(day: date) -> str:
    """The Day column's own spelling: 'Tue Oct 27', 'Sun Nov 1'."""
    return "{} {} {}".format(day.strftime("%a"), day.strftime("%b"), day.day)


# ── The snapshot ─────────────────────────────────────────────────────────────

def _row(conn, source: str, page_id: str, trip_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """A page's props, or None. With `trip_id`, only if the page is that trip's."""
    r = conn.execute("SELECT props, trip_id FROM pages WHERE source = ? AND id = ?", (source, page_id)).fetchone()
    if r is None or (trip_id is not None and r["trip_id"] != scope.resolve(trip_id)):
        return None
    return json.loads(r["props"])


def _trip_of(conn, page_id: str) -> str:
    """Which trip a page belongs to (Mexico City's if the page is not in the snapshot)."""
    r = conn.execute("SELECT trip_id FROM pages WHERE id = ?", (page_id,)).fetchone()
    return r["trip_id"] if r else scope.DEFAULT_TRIP_ID


def _store(conn, source: str, page: Dict[str, Any], trip_id: Optional[str] = None) -> Dict[str, Any]:
    """Keep Notion's reply as the snapshot's copy of that page. A page already
    held keeps the trip it is in; a new one is put in `trip_id`'s."""
    flat = flatten(page)
    conn.execute("INSERT INTO pages (source, id, url, edited, props, trip_id) VALUES (?, ?, ?, ?, ?, ?) "
                 "ON CONFLICT(source, id) DO UPDATE SET url = excluded.url, edited = excluded.edited, "
                 "props = excluded.props",
                 (source, flat["id"], flat["url"], flat["edited"], json.dumps(flat["props"], ensure_ascii=False),
                  scope.resolve(trip_id)))
    conn.commit()
    return flat


def _created(conn, trip_id: Optional[str] = None, what: str = "created_stops") -> List[str]:
    row = conn.execute("SELECT value FROM settings WHERE key = ?",
                       (scope.setting_key(what, trip_id),)).fetchone()
    return json.loads(row["value"]) if row else []


def _remember_created(conn, page_id: str, trip_id: Optional[str] = None, what: str = "created_stops") -> None:
    ids = _created(conn, trip_id, what) + [page_id]
    conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) "
                 "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                 (scope.setting_key(what, trip_id), json.dumps(ids)))
    conn.commit()


def _send(client: Optional[Client], call, trip_id: Optional[str] = None) -> Dict[str, Any]:
    """Run one Notion call with a client that is always closed if made here.
    Refuses, saying what is missing, when the trip's Notion setup is not complete."""
    trip = scope.resolve(trip_id)
    if trip == scope.DEFAULT_TRIP_ID:
        setup = configured()
    else:
        conn = db.connect()
        try:
            setup = ids_for(conn, trip)
        finally:
            conn.close()
    if not setup["ok"]:
        raise NotionError("Not configured: set {} in .env.".format(", ".join(setup["missing"])))
    owned = client is None
    client = client or Client()
    try:
        return call(client)
    finally:
        if owned:
            client.close()


def _follow(trip_id: Optional[str] = None) -> None:
    """The calendar follows the plan — only after an edit has succeeded."""
    try:
        from apps.trip import calendar_sync

        calendar_sync.after_sync(trip_id)
    except Exception as exc:                        # noqa: BLE001 — the edit itself succeeded
        log.warning("trip: calendar update after an edit failed: %s", exc)


# ── The four edits ───────────────────────────────────────────────────────────

BOOKED_UNDOS = 20                # how many Mark booked presses are remembered for their Undo, a trip


def _booking_columns(page: Dict[str, Any]) -> Dict[str, str]:
    """The three columns Mark booked writes, as a page holds them; an empty one is ""."""
    props = flatten(page)["props"]
    return {name: props.get(name) or "" for name in ("Booking", "Reservation status", "Confirmation")}


def _records(conn, trip_id: str, what: str) -> List[Dict[str, Any]]:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (scope.setting_key(what, trip_id),)).fetchone()
    return json.loads(row["value"]) if row else []


def _keep_record(conn, trip_id: str, what: str, stop_id: str, record: Optional[Dict[str, Any]], limit: int) -> None:
    """Keep `record` as the stop's one record of `what`, or with None, none. The list is the trip's, so it is
    read and written in one turn."""
    with _LOCKS_LOCK:
        kept = [r for r in _records(conn, trip_id, what) if r["stop"] != stop_id] + ([record] if record else [])
        conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) "
                     "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                     (scope.setting_key(what, trip_id), json.dumps(kept[-limit:], ensure_ascii=False)))
        conn.commit()


# One change to a stop at a time, of those an Undo is about (remove, restore, book, undo): each reads the page and
# the records and then writes, and two people may press at once. The app runs one process (Dockerfile: --workers 1),
# so a lock in it is enough. Held for the Notion calls, whose waits have limits, and never for the calendar's.
_STOP_LOCKS: Dict[str, List[Any]] = {}          # stop id -> [its lock, how many hold or wait for it]
_LOCKS_LOCK = threading.Lock()
STOP_WAIT = 30                                  # seconds to wait for a turn before saying so


@contextlib.contextmanager
def _one_at_a_time(stop_id: str) -> Generator[None, None, None]:
    with _LOCKS_LOCK:
        entry = _STOP_LOCKS.setdefault(stop_id, [threading.Lock(), 0])
        entry[1] += 1
    try:
        if not entry[0].acquire(timeout=STOP_WAIT):
            raise EditRefused("this stop is being changed right now; try again in a moment")
        try:
            yield
        finally:
            entry[0].release()
    finally:
        with _LOCKS_LOCK:
            entry[1] -= 1
            if not entry[1]:
                _STOP_LOCKS.pop(stop_id, None)


UNDO_SECONDS = 600               # how long the partner's Undo is taken for: what they just did


def _just_now(record: Dict[str, Any]) -> bool:
    """Whether a press or removal is recent enough for the partner's Undo; one with no time kept is not."""
    return record.get("at") is not None and time.time() - record["at"] <= UNDO_SECONDS


def _still_in_itinerary(conn, trip_id: str, page: Dict[str, Any]) -> None:
    """Refuse the partner's Undo on a page that has been moved to another database since."""
    parent = normalize_id((page.get("parent") or {}).get("data_source_id"))
    if not parent or parent != normalize_id(ids_for(conn, trip_id)["ids"]["itinerary"]):
        raise EditRefused("this stop is no longer in this trip's itinerary, so nothing was undone")


PARTS_LIMIT = 100                # rich-text pieces per property, Notion's limit


def _confirmation(page: Dict[str, Any]) -> Optional[List[Dict[str, Any]]]:
    """The Confirmation as Notion would take it back, its links, formatting and mentions kept; None when it holds
    something that could not go back exactly as it was (a link preview, or more than Notion's limits)."""
    parts = ((page.get("properties") or {}).get("Confirmation") or {}).get("rich_text") or []
    out = []
    for part in parts:
        kind = part.get("type")
        item = part.get(kind) or {}
        if kind == "text" and len(item.get("content") or "") <= TEXT_LIMIT:
            url = (item.get("link") or {}).get("url")
            if url and url.startswith("/"):              # a link to a Notion page is answered without its host
                url = "https://www.notion.so" + url
            item = {"content": item.get("content") or "", "link": {"url": url} if url else None}
        elif kind == "mention" and item.get("type") == "date" and item.get("date"):
            item = {"type": "date", "date": item["date"]}
        elif kind == "mention" and item.get("type") in ("user", "page", "database") \
                and (item.get(item["type"]) or {}).get("id"):
            item = {"type": item["type"], item["type"]: {"id": item[item["type"]]["id"]}}
        else:
            return None
        out.append({"type": kind, kind: item, **({"annotations": part["annotations"]} if part.get("annotations") else {})})
    return out if len(out) <= PARTS_LIMIT else None


def mark_booked(stop_id: str, confirmation: Optional[str] = None, client: Optional[Client] = None, *,
                opened: Optional[str] = None) -> Dict[str, Any]:
    """Mark a stop booked. The answer's `undo` names this press for `undo_booked`; what the columns held is read
    from Notion just before the write, since the snapshot can be some minutes behind.

    `opened` is the Confirmation the form was filled with, from a copy that can be some minutes old: if Notion holds
    neither that nor the new one (a press whose answer was lost), someone wrote it since. That is refused, and kept
    in the snapshot so the plan shows it.

    `undo` is None when the app cannot be sure of putting back what was there: a stop that is booked already (it
    may be by an earlier press whose answer was lost), or a Confirmation that would not go back as it was."""
    with _one_at_a_time(stop_id), contextlib.closing(db.connect()) as conn:
        if _row(conn, "itinerary", stop_id) is None:
            raise EditRefused("there is no such stop in the trip")
        trip = _trip_of(conn, stop_id)

        def book(c: Client) -> Any:
            before = c.page(stop_id)
            was, rich = _booking_columns(before), _confirmation(before)
            now = was["Confirmation"]
            if None not in (confirmation, opened) and now not in (opened.strip(), confirmation.strip()):
                _store(conn, "itinerary", before, trip)
                raise ConfirmationChanged(now)
            # Both columns: Reservation status decides the app's view where it is
            # set, so changing only Booking left a "Requested" stop requested.
            properties: Dict[str, Any] = {"Booking": {"select": {"name": "Booked"}},
                                          "Reservation status": {"select": {"name": "Booked"}}}
            # A confirmation that says what the page says is not written: that would flatten its links.
            if confirmation is not None and confirmation.strip() != now:
                properties["Confirmation"] = {"rich_text": text(confirmation.strip())}
            return was, rich, properties, c.update_page(stop_id, properties)

        was, rich, sent, page = _send(client, book, trip)
        flat = _store(conn, "itinerary", page, trip)
        press = {"id": uuid.uuid4().hex, "stop": stop_id, "by": attribution.current_person(), "at": time.time(),
                 "was": was, "wrote": _booking_columns(page), "was_rich": None, "wrote_rich": None}
        sure = not was["Booking"] == was["Reservation status"] == "Booked"
        if "Confirmation" in sent:
            press.update(was_rich=rich, wrote_rich=_confirmation(page))
            sure = sure and None not in (press["was_rich"], press["wrote_rich"])
        # Only the latest press on a stop can be undone: an earlier one's Undo would take the later one away.
        _keep_record(conn, trip, "booked_undo", stop_id, press if sure else None, BOOKED_UNDOS)
    _follow(trip)
    return {**flat, "undo": press["id"] if sure else None}


def undo_booked(stop_id: str, press_id: str, client: Optional[Client] = None) -> Dict[str, Any]:
    """Undo of one `mark_booked`: Booking, Reservation status and Confirmation back together as they were, the
    empty ones empty and the Confirmation with its links and formatting. The page is read first, and if any of the
    three is not what that press left, someone has changed it since: nothing is written, and the refusal says so.
    The partner undoes only a press they just made themselves; the owner, either's."""
    partner = attribution.current_person() == "partner"
    with _one_at_a_time(stop_id), contextlib.closing(db.connect()) as conn:
        if _row(conn, "itinerary", stop_id) is None:
            raise EditRefused("there is no such stop in the trip")
        trip = _trip_of(conn, stop_id)
        press = next((r for r in _records(conn, trip, "booked_undo") if r["id"] == press_id and r["stop"] == stop_id), None)
        if press is None:
            raise EditRefused("this can no longer be undone here; change the stop in Notion")
        if partner and press.get("by") != "partner":
            raise EditRefused("only the person who marked this stop booked can undo it")
        if partner and not _just_now(press):
            raise EditRefused("this can no longer be undone here; change the stop in Notion")
        was, wrote = press["was"], press["wrote"]
        properties: Dict[str, Any] = {
            name: {"select": {"name": was[name]} if was[name] else None} for name in ("Booking", "Reservation status")}
        if press["was_rich"] is not None:                # None: that press left the Confirmation alone
            properties["Confirmation"] = {"rich_text": press["was_rich"]}

        def back(c: Client) -> Dict[str, Any]:
            page = c.page(stop_id)
            if page.get("in_trash") or page.get("archived"):
                raise EditRefused("this stop is in Notion's trash, so there is nothing to undo")
            if partner:
                _still_in_itinerary(conn, trip, page)
            now = _booking_columns(page)
            if now == was:                              # an Undo whose answer was lost: already done
                return page
            if now != wrote or ("Confirmation" in properties and _confirmation(page) != press["wrote_rich"]):
                raise EditRefused("this stop was changed after it was marked booked, so nothing was undone")
            return c.update_page(stop_id, properties)

        flat = _store(conn, "itinerary", _send(client, back, trip), trip)
        _keep_record(conn, trip, "booked_undo", stop_id, None, BOOKED_UNDOS)
    _follow(trip)
    return flat


RESERVATION_STATUSES = ("Booked", "Reconfirmed", "Requested", "Waitlist", "Not booked", "Sold out",
                        "Walk-in", "Not needed", "Cancelled")
BOOKING_OF = {"Booked": "Booked", "Reconfirmed": "Booked", "Not needed": "No booking needed",
              "Walk-in": "No booking needed"}


def set_reservation(stop_id: str, status: str, client: Optional[Client] = None) -> Dict[str, Any]:
    """Set a stop's Reservation status — "Reconfirmed" after the call to Em,
    "Waitlist", "Cancelled" — and Booking with it where the two must agree."""
    if status not in RESERVATION_STATUSES:
        raise EditRefused("status is one of: {}".format(", ".join(RESERVATION_STATUSES)))
    conn = db.connect()
    try:
        if _row(conn, "itinerary", stop_id) is None:
            raise EditRefused("there is no such stop in the trip")
        properties: Dict[str, Any] = {"Reservation status": {"select": {"name": status}}}
        if status in BOOKING_OF:
            properties["Booking"] = {"select": {"name": BOOKING_OF[status]}}
        trip = _trip_of(conn, stop_id)
        page = _send(client, lambda c: c.update_page(stop_id, properties), trip)
        flat = _store(conn, "itinerary", page, trip)
    finally:
        conn.close()
    _follow(trip)
    return flat


def edit_stop(stop_id: str, *, time: Optional[str] = None, clock: Optional[str] = None,
              notes: Optional[str] = None, client: Optional[Client] = None) -> Dict[str, Any]:
    """Change a stop's time text, its clock time, or its notes.

    `clock` ("19:30") goes into the Date on the stop's own day, so everything
    that reads the Date — the plan, the alerts, Notion Calendar — moves with it.
    An empty `clock` takes the time back out, leaving the day.
    """
    conn = db.connect()
    try:
        props = _row(conn, "itinerary", stop_id)
        if props is None:
            raise EditRefused("there is no such stop in the trip")
        trip = _trip_of(conn, stop_id)
        properties: Dict[str, Any] = {}
        # A field equal to what the snapshot holds is not written: rewriting it would flatten Notes' rich text,
        # put back an older copy over someone's newer words, or (the Date) drop its end (review 2026-11-15, #2).
        if time is not None and time.strip() != (props.get("Time") or "").strip():
            properties["Time"] = {"rich_text": text(time.strip())}
        if notes is not None and notes != (props.get("Notes") or ""):
            properties["Notes"] = {"rich_text": text(notes)}
        given = (time, notes, clock) != (None, None, None)
        if clock is not None:
            value = props.get("Date")
            day, start, end = when.span(value, trip)
            minute = _clock(clock) if clock.strip() else None
            if minute != start:
                if day is None:
                    raise EditRefused("this stop has no day to put a time on")
                end_day, _ = when.local(value.get("end"), value.get("time_zone"), trip)
                # A new time keeps the stop's length; taking the time out keeps a range of days.
                length_end = (minute + (end - start) if minute is not None and start is not None and end is not None
                              else None)
                properties["Date"] = _date_value(day, minute, trip, end=length_end, end_day=end_day)
        if not properties:
            if given:
                # Everything sent is what Notion already holds: nothing to write, and nothing wrong.
                row = conn.execute("SELECT url, edited FROM pages WHERE source = 'itinerary' AND id = ?",
                                   (stop_id,)).fetchone()
                return {"id": stop_id, "url": row["url"], "edited": row["edited"], "props": props}
            raise EditRefused("nothing to change")
        page = _send(client, lambda c: c.update_page(stop_id, properties), trip)
        flat = _store(conn, "itinerary", page, trip)
    finally:
        conn.close()
    _follow(trip)
    return flat


def _swap_lines(current: str, base: str, want: str) -> str:
    """`current` with each line of `base` that `want` says differently ("Check out 2026-12-08") put right, and
    everything the owner wrote kept."""
    before, after = base.splitlines(), want.splitlines()
    for line in before:
        if line in after or line not in current:
            continue
        label = line.split(" ")[0]
        newer = next((w for w in after if w not in before and w.split(" ")[0] == label), None)
        if newer:
            current = current.replace(line, newer)
    return current


def follow_booking(stop_id: str, base: Dict[str, Any], want: Dict[str, Any], *, by_hand: bool = False,
                   client: Optional[Client] = None) -> str:
    """Make a stop say what its booking now says (bookings.py): `base` is the stop as the app last wrote it, `want`
    as the booking has it now, both `{day, minute, time, name, notes, cancelled}`. The page is read again first,
    and one PATCH writes only what changed. Answers:

      written   Notion has the change
      same      the stop already said so: nothing was written
      edited    the stop's time is not the one the app wrote: it is the owner's, and nothing was written
                (never with `by_hand`, his own press)
      gone      the stop is not in the itinerary any more
    """
    conn = db.connect()
    try:
        if _row(conn, "itinerary", stop_id) is None:
            return "gone"
        trip = _trip_of(conn, stop_id)

        def change(c: Client) -> Any:
            page = c.page(stop_id)
            if page.get("in_trash") or page.get("archived"):
                return "gone", None
            props = flatten(page)["props"]
            properties: Dict[str, Any] = {}
            if bool(want.get("cancelled")) != bool(base.get("cancelled")):
                off = props.get("Reservation status") == "Cancelled"
                if want.get("cancelled") and not off:
                    properties["Reservation status"] = {"select": {"name": "Cancelled"}}
                elif off and not want.get("cancelled"):
                    properties["Reservation status"] = {"select": {"name": "Booked"}}
                    properties["Booking"] = {"select": {"name": "Booked"}}
            if not want.get("cancelled"):
                day, start, end = when.span(props.get("Date"), trip)
                at = (day.isoformat() if day else None, start)
                written, wanted = (base.get("day"), base.get("minute")), (want["day"], want["minute"])
                words, said = (props.get("Time") or "").strip(), (base.get("time") or "").strip()
                if wanted != written or want.get("time") != base.get("time"):
                    if (at != written or words != said) and at != wanted and not by_hand:
                        return "edited", None
                    moves = wanted != written and at != wanted
                    if moves:
                        on = date.fromisoformat(want["day"])
                        _on_the_trip(conn, trip, on)
                        length = (want["minute"] + (end - start) if None not in (want["minute"], start, end) else None)
                        properties["Date"] = _date_value(on, want["minute"], trip, end=length)
                        if day != on:
                            properties["Day"] = {"select": {"name": day_label(on)}}
                            properties["Order"] = {"number": _order_after(conn, trip, on)}
                    if words != (want.get("time") or "") and (moves or by_hand or words == said):
                        properties["Time"] = {"rich_text": text(want.get("time") or "")}
                if props.get("Stop") == base.get("name") and want["name"] != base.get("name"):
                    properties["Stop"] = {"title": text(want["name"])}
                notes = props.get("Notes") or ""
                newer = (want.get("notes") or "" if notes.strip() == (base.get("notes") or "").strip()
                         else _swap_lines(notes, base.get("notes") or "", want.get("notes") or ""))
                if newer.strip() != notes.strip():
                    properties["Notes"] = {"rich_text": text(newer)}
            if not properties:
                return "same", page
            return "written", c.update_page(stop_id, properties)

        outcome, page = _send(client, change, trip)
        if page is not None:
            _store(conn, "itinerary", page, trip)
    finally:
        conn.close()
    if outcome == "written":
        _follow(trip)
    return outcome


def _order_after(conn, trip: str, on: date) -> float:
    """The Order that puts a new stop last on its day."""
    last = 0.0
    for r in conn.execute("SELECT props FROM pages WHERE source = 'itinerary' AND trip_id = ?", (trip,)):
        other = json.loads(r["props"])
        other_day, _, _ = when.span(other.get("Date"), trip)
        if other_day == on and isinstance(other.get("Order"), (int, float)):
            last = max(last, float(other["Order"]))
    return last + 1


def _name(value: Optional[str], what: str) -> str:
    name = " ".join((value or "").split())
    if not name:
        raise EditRefused("give the {} a name".format(what))
    if len(name) > NAME_LIMIT:
        raise EditRefused("the {} name is longer than {} characters".format(what, NAME_LIMIT))
    return name


DAY_SLACK = 1        # a stop the day before the trip starts or after it ends (the flight out or home) is the trip's


def _on_the_trip(conn, trip: str, on: date) -> None:
    """Refuse a day the trip does not have: the Day column is a select, and a date far outside the trip (a typo)
    would make a new option in Notion (review 2026-11-15, #16). A trip without dates yet takes any day."""
    from datetime import timedelta

    row = conn.execute("SELECT start_date, end_date FROM trips WHERE id = ?", (trip,)).fetchone()
    if row is None or not row["start_date"]:
        return
    try:
        start = date.fromisoformat(row["start_date"][:10])
        end = date.fromisoformat((row["end_date"] or row["start_date"])[:10])
    except ValueError:
        return
    if not (start - timedelta(days=DAY_SLACK) <= on <= end + timedelta(days=DAY_SLACK)):
        raise EditRefused("{} is not one of the trip's days ({} to {})".format(on.isoformat(), start.isoformat(),
                                                                                end.isoformat()))


def create_stop(day: str, *, name: Optional[str] = None, place_id: Optional[str] = None,
                clock: Optional[str] = None, time: Optional[str] = None, kind: Optional[str] = None,
                notes: Optional[str] = None, client: Optional[Client] = None,
                trip_id: Optional[str] = None) -> Dict[str, Any]:
    """A new stop on `day` (YYYY-MM-DD): linked to a place of the trip's research (`place_id`; its name,
    kind and booking come from the place unless given), or on its own (`name`, with an optional
    `kind`: Eat, Drink, See, Do, Shop or Event). Written straight to Notion; Notion's reply is kept."""
    try:
        on = date.fromisoformat(day)
    except (TypeError, ValueError):
        raise EditRefused("day is YYYY-MM-DD")
    if kind is not None and kind not in STOP_KINDS:
        raise EditRefused("kind is one of: {}".format(", ".join(STOP_KINDS)))
    trip = scope.resolve(trip_id)
    conn = db.connect()
    try:
        _on_the_trip(conn, trip, on)
        place = None
        if place_id:
            # The place must be on this trip: a stop is never related to another trip's place.
            place = _row(conn, "places", place_id, trip)
            if place is None:
                raise EditRefused("there is no such place in the trip's research")
        title = (name.strip() if name and name.strip() else None) or (place or {}).get("Name")
        if not title:
            raise EditRefused("give the stop a name, or choose a place")
        minute = _clock(clock) if clock and clock.strip() else None
        properties: Dict[str, Any] = {
            "Stop": {"title": text(_name(title, "stop"))},
            "Day": {"select": {"name": day_label(on)}},
            "Order": {"number": _order_after(conn, trip, on)},
            "Booking": {"select": {"name": "To book" if (place or {}).get("Reserve") else "No booking needed"}},
            "Kind": {"select": {"name": kind or KIND_OF_TYPE.get((place or {}).get("Type") or "", "Do")}},
            "Time": {"rich_text": text((time or clock or "").strip())},
            "Date": _date_value(on, minute, trip),
        }
        if place_id:
            properties["Place"] = {"relation": [{"id": place_id}]}
        if notes:
            properties["Notes"] = {"rich_text": text(notes)}
        itinerary = ids_for(conn, trip)["ids"]["itinerary"]
        page = _send(client, lambda c: c.create_page(itinerary, properties), trip)
        flat = _store(conn, "itinerary", page, trip)
        _remember_created(conn, flat["id"], trip)
    finally:
        conn.close()
    _follow(trip)
    return flat


def add_stop(place_id: str, day: str, *, clock: Optional[str] = None, time: Optional[str] = None,
             notes: Optional[str] = None, client: Optional[Client] = None,
             trip_id: Optional[str] = None) -> Dict[str, Any]:
    """A new stop on `day`, linked to a place from the research."""
    return create_stop(day, place_id=place_id, clock=clock, time=time, notes=notes, client=client, trip_id=trip_id)


def add_place(name: Optional[str], *, kind: Optional[str] = None, address: Optional[str] = None,
              lat: Any = None, lon: Any = None, notes: Optional[str] = None,
              client: Optional[Client] = None, trip_id: Optional[str] = None) -> Dict[str, Any]:
    """A new place in the trip's Places database: a name, a Type (the template's: Restaurants, Cafés,
    Sights & museums ..., `Other` when none is given), an optional address and map pin and notes. A pin
    needs both a latitude and a longitude. The place is the trip's own, kept as Notion answers it, and
    one the app made, so it may take it back out (`remove_added_place`)."""
    title = _name(name, "place")
    if kind is not None and kind not in PLACE_TYPES:
        raise EditRefused("type is one of: {}".format(", ".join(PLACE_TYPES)))
    if (lat in (None, "")) != (lon in (None, "")):
        raise EditRefused("a map pin needs a latitude and a longitude")
    properties: Dict[str, Any] = {"Name": {"title": text(title)}, "Type": {"select": {"name": kind or "Other"}},
                                  "Status": {"select": {"name": "Want to go"}}}
    if lat not in (None, ""):
        try:
            la, lo = float(lat), float(lon)
        except (TypeError, ValueError):
            raise EditRefused("a map pin is two numbers")
        if not (-90 <= la <= 90 and -180 <= lo <= 180):
            raise EditRefused("a map pin is a latitude from -90 to 90 and a longitude from -180 to 180")
        properties["Location"] = p_place(la, lo, title, (address or "").strip() or None)
    if notes and notes.strip():
        properties["Notes"] = {"rich_text": text(notes.strip())}
    trip = scope.resolve(trip_id)
    conn = db.connect()
    try:
        places = ids_for(conn, trip)["ids"]["places"]
        page = _send(client, lambda c: c.create_page(places, properties), trip)
        flat = _store(conn, "places", page, trip)
        _remember_created(conn, flat["id"], trip, "created_places")
    finally:
        conn.close()
    _follow(trip)
    return flat


REMOVALS = 20                    # how many of the partner's removals are remembered for their Undo, a trip


def _note_removal(conn, trip_id: str, stop_id: str, theirs: Optional[Dict[str, Any]]) -> None:
    """The stop's latest removal, if it is the partner's: anyone else's, or a restore, ends an earlier one. Kept
    with when it was, and the page's last edit as Notion answered it: another one means it was changed since.

    Notion rounds that time down to the minute, so a change in the same minute as the removal is not seen; and its
    docs do not say that trashing or restoring a page counts as an edit."""
    record = {"stop": stop_id, "at": time.time(), "edited": theirs.get("last_edited_time")} if theirs else None
    _keep_record(conn, trip_id, "partner_removed_stops", stop_id, record, REMOVALS)


def remove_added_stop(stop_id: str, client: Optional[Client] = None, trip_id: Optional[str] = None) -> bool:
    """Take back a stop this app added — to Notion's trash, recoverable there. Whether this person may undo it:
    not the partner when the page was in the trash already, since that removal may be someone else's."""
    partner = attribution.current_person() == "partner"
    with _one_at_a_time(stop_id), contextlib.closing(db.connect()) as conn:
        # The stop's own trip decides, when it is in the snapshot; `trip_id` names it otherwise.
        trip = _trip_of(conn, stop_id) if conn.execute("SELECT 1 FROM pages WHERE id = ?", (stop_id,)).fetchone() \
            else scope.resolve(trip_id)
        if stop_id not in _created(conn, trip):
            raise EditRefused("only a stop added from the app can be removed from the app; "
                              "remove the others in Notion")

        def remove(c: Client) -> Optional[Dict[str, Any]]:
            if partner:                                  # only their Undo depends on it
                page = c.page(stop_id)
                if page.get("in_trash") or page.get("archived"):
                    return None
            return c.update_page(stop_id, in_trash=True)

        page = _send(client, remove, trip)
        conn.execute("DELETE FROM pages WHERE source = 'itinerary' AND id = ? AND trip_id = ?", (stop_id, trip))
        conn.commit()
        _note_removal(conn, trip, stop_id, page if partner else None)
    _follow(trip)
    return page is not None


def restore_added_stop(stop_id: str, client: Optional[Client] = None, trip_id: Optional[str] = None) -> Dict[str, Any]:
    """Undo of `remove_added_stop`: the page out of Notion's trash, and back in the snapshot as Notion has it.
    No column is written. The page is read first: one already out of the trash (put back in Notion, or a second
    press) is only read back in, so nothing changed there in between is touched. The partner puts back only a stop
    they just removed themselves; the owner, either's."""
    trip = scope.resolve(trip_id)
    partner = attribution.current_person() == "partner"
    with _one_at_a_time(stop_id), contextlib.closing(db.connect()) as conn:
        if stop_id not in _created(conn, trip):
            raise EditRefused("only a stop added from the app can be put back from the app; "
                              "restore the others from Notion's trash")
        theirs = next((r for r in _records(conn, trip, "partner_removed_stops") if r["stop"] == stop_id), None)
        if partner:
            if theirs is None:
                raise EditRefused("only the person who removed this stop can put it back")
            if not _just_now(theirs):
                raise EditRefused("this can no longer be undone here; restore the stop from Notion's trash")

        def back(c: Client) -> Dict[str, Any]:
            try:
                page = c.page(stop_id)
            except NotionError as exc:
                if exc.status == 404:
                    raise EditRefused("this stop is no longer in Notion's trash, so it cannot be put back") from exc
                raise
            if partner:
                _still_in_itinerary(conn, trip, page)
            if page.get("in_trash") or page.get("archived"):
                if partner and (not theirs.get("edited") or page.get("last_edited_time") != theirs["edited"]):
                    raise EditRefused("this stop was changed in Notion after it was removed, so it was not put back")
                page = c.update_page(stop_id, in_trash=False)
            return page

        flat = _store(conn, "itinerary", _send(client, back, trip), trip)
        _note_removal(conn, trip, stop_id, None)
    _follow(trip)
    return flat


def remove_added_place(place_id: str, client: Optional[Client] = None, trip_id: Optional[str] = None) -> None:
    """Take back a place this app added — to Notion's trash, recoverable there. A stop that points at
    it is left (it is the owner's to change); only a place the app made can be taken back."""
    conn = db.connect()
    try:
        trip = _trip_of(conn, place_id) if conn.execute("SELECT 1 FROM pages WHERE id = ?", (place_id,)).fetchone() \
            else scope.resolve(trip_id)
        if place_id not in _created(conn, trip, "created_places"):
            raise EditRefused("only a place added from the app can be removed from the app; "
                              "remove the others in Notion")
        _send(client, lambda c: c.update_page(place_id, in_trash=True), trip)
        conn.execute("DELETE FROM pages WHERE source = 'places' AND id = ? AND trip_id = ?", (place_id, trip))
        conn.commit()
    finally:
        conn.close()
    _follow(trip)


def set_place_status(place_id: str, status: Optional[str], client: Optional[Client] = None) -> Dict[str, Any]:
    if status is not None and status not in PLACE_STATUSES:
        raise EditRefused("status is one of: {}, or empty".format(", ".join(PLACE_STATUSES)))
    conn = db.connect()
    try:
        if _row(conn, "places", place_id) is None:
            raise EditRefused("there is no such place in the trip's research")
        trip = _trip_of(conn, place_id)
        page = _send(client, lambda c: c.update_page(place_id, {"Status": {"select": {"name": status} if status else None}}), trip)
        flat = _store(conn, "places", page, trip)
    finally:
        conn.close()
    _follow(trip)
    return flat


def set_place_last_check(place_id: str, line: str, client: Optional[Client] = None) -> Dict[str, Any]:
    """Write a Check now answer to the place's "Last check" in Notion — the
    latest answer only; Notion's own history keeps the rest."""
    conn = db.connect()
    try:
        if _row(conn, "places", place_id) is None:
            raise EditRefused("there is no such place in the trip's research")
        trip = _trip_of(conn, place_id)
        page = _send(client, lambda c: c.update_page(place_id, {"Last check": {"rich_text": text(line)}}), trip)
        return _store(conn, "places", page, trip)
    finally:
        conn.close()
