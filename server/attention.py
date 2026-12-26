"""Needs-you: one list of what wants the owner's attention (phase 2.7).

docs/specs/needs-you.md. Every source says what it has and how urgent:

  * **now**    a table releases in fifteen minutes; a deadline within the hour
  * **today**  something due today; a sync conflict
  * **fyi**    something failed and can wait: an edit that did not reach
               Notion, a database that cannot be read, a scheduled job failing

It lives in the merged server rather than in `core/` because it reads every
section, which only the merged process can (`/api/day` and `/api/search` sit
here for the same reason). Each source is asked separately: one that fails is
logged and skipped, and the list is still the rest. The answer is kept for
30 seconds, so the bell polling once a minute costs a few queries, not a
trip plan per request.

Items carry an id stable across calls, a section, words, and the actions
they offer: an `href` to go and do it, or an `op` the app performs here
(keep mine / keep Notion's for a conflict; retry or drop a failed edit).
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, List, Optional

from core import access, clock

log = logging.getLogger("server.attention")

LEVELS = ("now", "today", "fyi")
CACHE_SECONDS = 30
NOW_MINUTES = 60           # a deadline this close is "now"
DROP_NOW_MINUTES = 15      # a reservation release this close is "now"

_lock = threading.Lock()
# One cached answer per person: the owner's list and the partner's are different
# lists, and the 30 seconds must never serve one to the other.
_cached: Dict[str, Dict[str, Any]] = {}

# What reaches the partner (2026-11-11): the trip's deadlines and a table's
# release, and nothing of the owner's own machinery. Her list is these sources
# and no others, so a source added tomorrow is the owner's until someone decides.
# Money (review, Nov 13, §8.2): her own list, read as her (signals.PARTNER_SOURCES:
# her connections to sign in to again, her card due, her checking running short),
# never his; and a connection of hers is never on his.
PARTNER_SOURCES = ("trip", "dining", "money")


def item(id: str, level: str, section: str, title: str, detail: str = "",
         actions: Optional[List[Dict[str, str]]] = None, at: Optional[str] = None) -> Dict[str, Any]:
    return {"id": id, "level": level, "section": section, "title": title, "detail": detail,
            "actions": actions or [], "at": at}


# ── Sources ──────────────────────────────────────────────────────────────────

def mirror_conflicts() -> List[Dict[str, Any]]:
    from core import outbox
    out = []
    for c in outbox.open_conflicts():
        out.append(item(
            "conflict:" + c["id"], "today", "sync",
            "{} changed in the app and in Notion".format(c["property"]),
            "In the app: {}. In Notion: {}.".format(_show(c["ours"]), _show(c["theirs"])),
            [{"label": "Keep mine", "op": "conflict", "id": c["id"], "keep": "ours"},
             {"label": "Keep Notion's", "op": "conflict", "id": c["id"], "keep": "theirs"}],
            c["at"]))
    return out


def failed_edits() -> List[Dict[str, Any]]:
    from core import mirror
    conn = mirror.connect()
    try:
        rows = conn.execute("SELECT id, page_id, patch_json, error, created_at FROM outbox "
                            "WHERE status = 'failed' ORDER BY created_at").fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        out.append(item(
            "edit:" + r["id"], "fyi", "sync", "An edit did not reach Notion",
            r["error"] or "Notion did not accept it after five tries.",
            [{"label": "Retry", "op": "retry", "id": r["id"]},
             {"label": "Drop it", "op": "drop", "id": r["id"]}],
            r["created_at"]))
    return out


def mirror_errors() -> List[Dict[str, Any]]:
    from core import mirror
    return [item("source:" + s["data_source"], "fyi", "sync", "{} cannot be read from Notion".format(
                 s["label"] or "A database"), s["error"],
                 [{"label": "See the mirror", "href": "/schedules"}], s["polled_at"] or None)
            for s in mirror.status() if s["error"]]


def sync_notes() -> List[Dict[str, Any]]:
    """What the two-way Notion syncs could not decide (core/sync_notes.py)."""
    from core import sync_notes as notes
    return [item("note:" + n["key"], n["level"], n["section"], n["title"], n["detail"],
                 [{"label": "Open", "href": n["href"]}] if n["href"] else [], n["at"])
            for n in notes.open_notes()]


def captures_waiting() -> List[Dict[str, Any]]:
    """Captures filed but left unsaved (server/capture.py)."""
    from server import capture
    n = capture.waiting()
    if not n:
        return []
    return [item("captures", "fyi", "search", "{} capture{} waiting to be filed".format(n, "" if n == 1 else "s"),
                 "Save, change or discard them under Add.", [{"label": "Open Add", "href": "/search"}])]


def job_failures() -> List[Dict[str, Any]]:
    from core import schedules as coreschedules
    out = []
    for job in coreschedules.describe():
        last = job.get("last_result") or {}
        if last and last.get("ok") is False:
            ran = last.get("ran_at")
            out.append(item(
                "job:" + job["id"], "fyi", job.get("feature") or "schedules",
                "{} is failing".format(job.get("description") or job["id"]),
                str(last.get("message") or ""), [{"label": "Open Schedules", "href": "/schedules"}],
                ran.isoformat() if isinstance(ran, datetime) else ran))
    return out


def trip_deadlines(now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """The trips' cancel-by and reconfirm deadlines due today or tomorrow.

    Every trip in progress or beginning within the sync's window (a cancel-by date can fall months
    before the trip), each on its own plan and on its own clock: a reconfirm by 6 pm in Tokyo is judged
    against Tokyo's evening, not Mexico City's (a trip's time zone is its own). A clock given (a test,
    the demo) is every trip's. Stop ids are Notion page ids, so two trips never share a need's id."""
    from apps.trip import plan, trips, when
    if now is not None:
        clocks = [(trip_id, now) for trip_id in trips.active(trips.AHEAD_DAYS, now.date())]
    else:
        clocks = [(trip_id, when.now(trip_id)) for trip_id in trips.active(trips.AHEAD_DAYS)]
    out = []
    for trip_id, here in clocks:
        out.extend(_trip_deadlines(plan.build(here.date(), trip_id=trip_id), here, trip_id))
    return out


def _trip_deadlines(built: Dict[str, Any], now: datetime, trip_id: Optional[str] = None) -> List[Dict[str, Any]]:
    if not built.get("synced"):
        return []
    from apps.trip import trips
    href = trips.link(trip_id, "book")
    out = []
    minute_now = now.hour * 60 + now.minute
    for r in built.get("reminders") or []:
        days = r.get("days_left")
        if days is None or days > 1 or days < 0:
            continue
        minute = r.get("minute")
        soon = days == 0 and minute is not None and 0 <= minute - minute_now <= NOW_MINUTES
        level = "now" if soon else "today" if days == 0 else "fyi"
        verb = {"cancel": "Cancel by", "reconfirm": "Reconfirm"}.get(r.get("kind"), "Due")
        out.append(item(
            "trip:{}:{}:{}".format(r.get("stop_id"), r.get("date"), r.get("kind") or "note"), level, "trip",
            "{} {}{}".format(verb, "today" if days == 0 else "tomorrow", ": " + r["stop"] if r.get("stop") else ""),
            r.get("text") or "", [{"label": "Open the trip", "href": href}]))
    return out


DROP_BOARD = "/dining#board"


def drop_href(restaurant_id: Any) -> str:
    """Where a release opens: Drop mode for that restaurant, the address the
    T-2 push uses (drop_alarms.py) and web/src/sections/dining/board.js reads."""
    return "{}?drop={}".format(DROP_BOARD, restaurant_id)


def link_of(entry: Optional[Dict[str, Any]], default: str) -> str:
    """The page an item's first link opens, else `default`."""
    return next((a["href"] for a in (entry or {}).get("actions") or [] if a.get("href")), default)


SMALL_HOURS = 4                               # a release before this, on the next date, is said as "tonight"
DROP_AFTER_MIDNIGHT = timedelta(hours=1)      # how far past the day's end a release is still tonight's


def _drops_until(now: datetime, given: bool) -> datetime:
    """The end of the asker's day, and the hour after it, as New York's wall clock (which `now` is).
    The day is the trip's while one is on: by New York's alone, Tokyo's evening lost the releases
    still ahead of it. The hour after: a place that opens its books at 12:00am does it "tonight",
    and by the date alone it was never said until it had happened."""
    from app.services.booking_window import app_tz

    home = app_tz()
    moment = now.replace(tzinfo=home)
    zone = home
    try:
        from apps.trip import trips, when

        on = trips.active(0, moment.date()) if given else trips.active(0)
        if on:
            zone = when.zone(on[0])
    except Exception:                                   # noqa: BLE001 — New York's day, then
        log.warning("attention: the trip's clock could not be read", exc_info=True)
    tomorrow = moment.astimezone(zone).date() + timedelta(days=1)
    ends = datetime(tomorrow.year, tomorrow.month, tomorrow.day, tzinfo=zone)
    return ends.astimezone(home).replace(tzinfo=None) + DROP_AFTER_MIDNIGHT


def dining_drops(now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Reservation releases for starred restaurants and planned nights: within
    15 minutes is now; later today, or in the hour after midnight, is today."""
    from app.database import SessionLocal
    from app.services import drop_alarms
    from app.services.booking_window import app_tz
    db = SessionLocal()
    try:
        until = _drops_until(now or drop_alarms.now_local(), now is not None)
        now = now or drop_alarms.now_local()
        out = []
        # His drops, or hers (2026-11-14): her own stars' and the nights she can
        # see, never a surprise's night (drop_alarms.plan_alarms).
        for alarm in drop_alarms.planned_for_viewer(db, now, partner=access.is_partner()):
            at = alarm.drop_at
            if not now <= at < until:
                continue
            level = "now" if at - now <= timedelta(minutes=DROP_NOW_MINUTES) else "today"
            one = item(
                "drop:{}:{}".format(alarm.restaurant.id, at.isoformat()), level, "dining",
                "{} releases tables {}at {}".format(
                    alarm.restaurant.name, "tonight " if at.date() != now.date() and at.hour < SMALL_HOURS else "",
                    clock.at(at)),
                alarm.summary(), [{"label": "Book", "href": drop_href(alarm.restaurant.id)}],
                # Said with its zone: Today reads this on the trip's clock while you are away, and a
                # bare 10:00 was taken for 10:00 there. The id keeps the bare form it has always had.
                at.replace(tzinfo=app_tz()).isoformat())
            if alarm.surprise_dates:
                # Said here, from the alarm itself, for what his widget and lock-screen push
                # leave unnamed (server/widgets.quiet_releases): this answer is kept for 30s, so
                # asking the alarms again later misses a drop that has opened since (Neon
                # review 2026-11-22, #25). Hers never carry it: her drops skip a surprise's night.
                one["surprise"] = True
            out.append(one)
        return out
    finally:
        db.close()


def bookings_waiting() -> List[Dict[str, Any]]:
    """Booking emails that need his word: the ones a model read, which change
    nothing until he applies them (core/mail.py), and the trip ones that matched
    no single trip (apps/trip/bookings.py). They waited on screens nobody opens
    without a reason to."""
    from apps.trip import bookings
    from core import mail

    out = []
    drafts = mail.counts().get("draft") or 0 if mail.enabled() else 0
    if drafts:
        out.append(item("mail:drafts", "today", "mail",
                        "{} booking email{} to check".format(drafts, "" if drafts == 1 else "s"),
                        "Read by the model. Nothing changes until you apply {}.".format("it" if drafts == 1 else "them"),
                        [{"label": "Check {}".format("it" if drafts == 1 else "them"), "href": "/today?display=mail"}]))
    loose = len(bookings.unfiled())
    if loose:
        out.append(item("mail:unfiled", "today", "trip",
                        "{} booking{} without a trip".format(loose, "" if loose == 1 else "s"),
                        "From your Gmail label. Pick the trip {} for, or leave {} out.".format(
                            *(("it is", "it") if loose == 1 else ("they are", "them"))),
                        [{"label": "Open Unfiled", "href": "/trip#book"}]))
    return out


def money_signals() -> List[Dict[str, Any]]:
    """Money's own list (apps/money/signals.py): a bank to sign in to again, a
    card due, checking running short, a double charge. Private purchases are
    never among them."""
    from apps.money import db as money_db
    from apps.money import signals
    conn = money_db.connect()
    try:
        return signals.items(conn)
    finally:
        conn.close()


SOURCES: Dict[str, Callable[[], List[Dict[str, Any]]]] = {
    "conflicts": mirror_conflicts,
    "failed_edits": failed_edits,
    "mirror": mirror_errors,
    "notion": sync_notes,
    "captures": captures_waiting,
    "bookings": bookings_waiting,
    "jobs": job_failures,
    "trip": trip_deadlines,
    "dining": dining_drops,
    "money": money_signals,
}


def _show(value: Any) -> str:
    if value in (None, "", []):
        return "empty"
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    if isinstance(value, dict) and value.get("start"):
        return str(value["start"])
    return str(value)


def collect(fresh: bool = False, person: Optional[str] = None) -> Dict[str, Any]:
    """The list for `person` (default: whoever the gate said is asking, the owner
    when no request is in hand). The partner's has only PARTNER_SOURCES."""
    person = person or access.viewer()
    mine = access.PARTNER if person == access.PARTNER else access.OWNER
    with _lock:
        kept = _cached.get(mine)
        if not fresh and kept and time.monotonic() - kept["at"] < CACHE_SECONDS:
            return kept["value"]
    items: List[Dict[str, Any]] = []
    failed: List[str] = []
    # Each source reads as the person the list is for (a push run asks for hers with no request in hand).
    token = access.set_viewer(mine)
    try:
        for name, source in SOURCES.items():
            if mine == access.PARTNER and name not in PARTNER_SOURCES:
                continue
            try:
                items.extend(source())
            except Exception as exc:                       # noqa: BLE001 — one source never empties the list
                log.warning("attention: %s could not be read: %s: %s", name, type(exc).__name__, exc)
                failed.append(name)
    finally:
        access.reset_viewer(token)
    items.sort(key=lambda i: (LEVELS.index(i["level"]), i["at"] or "", i["title"]))
    counts = {level: sum(1 for i in items if i["level"] == level) for level in LEVELS}
    value = {"items": items, "counts": counts, "badge": counts["now"], "unread_sources": failed,
             "as_of": date.today().isoformat()}
    with _lock:
        _cached[mine] = {"at": time.monotonic(), "value": value}
    return value


def forget() -> None:
    """After an action changes something, the next read is fresh."""
    with _lock:
        _cached.clear()
