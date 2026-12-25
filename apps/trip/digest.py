"""A morning message in the run-up to a trip — only on mornings that need one.

`core.notify` is deliberately quiet (it says so at length), and this keeps to
that: **it speaks about what changes on a date, never about what is merely
still true.** Pujol has been past its booking window for weeks; saying so every
morning would teach you to swipe the message away, including on the morning it
mattered. So a line appears only when, today:

  * a booking window **opens** ("Booking opens today: lucha libre"),
  * a book-by date is **today or tomorrow**,
  * a stop **crossed** its usual window **yesterday** — the one day that is news.

  * a deadline written into a stop's notes ("by Mon Oct 26") is today or
    tomorrow.

No such line, no message. Lines are drawn from the same plan the screen shows,
after a fresh read of Notion, so a stop booked last night is not nagged about.

Runs from 45 days before the trip to its last day. Outside that it does nothing,
so it can stay scheduled between trips without anyone remembering to switch it
off.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from apps.trip import booking, db, plan, scope, sync, when
from apps.trip.notion import NotionError
from core import clock

log = logging.getLogger("trip.digest")

LEAD_DAYS = 45


def _short(iso: Optional[str]) -> str:
    if not iso:
        return ""
    d = date.fromisoformat(iso)
    return "{} {} {}".format(d.strftime("%a"), d.strftime("%b"), d.day)


def compose(p: Dict[str, Any], today: date) -> Optional[Tuple[str, str]]:
    """(title, body) for this morning, or None when there is nothing new to say."""
    if not p.get("synced") or not p["trip"].get("start"):
        return None
    start = date.fromisoformat(p["trip"]["start"])
    end = date.fromisoformat(p["trip"]["end"] or p["trip"]["start"])
    if not (start - timedelta(days=LEAD_DAYS) <= today <= end):
        return None

    yesterday, tomorrow = today - timedelta(days=1), today + timedelta(days=1)
    on_trip = start <= today <= end
    opens, due, missed = [], [], []
    for stop in p["to_book"]:
        b = stop["booking"]
        by = date.fromisoformat(b["by"]) if b.get("by") else None
        label = "{} ({})".format(stop["name"], _short(stop["date"]))
        if b["status"] == "open" and by == today:
            opens.append(label)
        elif b["status"] in ("due", "upcoming") and by in (today, tomorrow):
            due.append((by, label))
        elif b["status"] == "late" and by == yesterday:
            missed.append("{}: {}".format(label, b["detail"]))

    # Deadlines written into the notes — "RECONFIRM 48h ahead (by Mon Oct 26)".
    # Said the day before and on the day; never as a standing reminder.
    # Tasks only: a cancel-by every booking has is a term, said on the Book tab.
    deadlines = ["{} {}: {}".format("Today" if r["days_left"] == 0 else "Tomorrow", r["stop"], r["text"])
                 for r in p.get("reminders") or [] if r["days_left"] in (0, 1) and r.get("task", True)]

    # On a trip day the morning has something to say whether or not a booking
    # is due: the day's headline and warning, the first stop, tonight's table,
    # the weather. Before the trip, silence unless there is news.
    brief = _brief(p, today) if on_trip else []

    lines: List[str] = []
    lines += brief
    lines += deadlines
    lines += ["Booking opens today: {}".format(x) for x in opens]
    lines += ["Book by {}: {}".format("today" if by == today else "tomorrow", x)
              for by, x in sorted(due)]
    lines += ["Now past its usual window: {}".format(x) for x in missed]
    if not lines:
        return None

    count = len(opens) + len(due) + len(missed) + len(deadlines)
    if on_trip:
        day = _day(p, today)
        number = (today - start).days + 1
        headline = (day or {}).get("title") or p["trip"]["name"]
        title = "Day {}: {}".format(number, headline)
        if count:
            lines.append("")
            lines.append("{} thing{} to do today — the Book tab has the list.".format(count, "" if count == 1 else "s"))
        return clock.twelve_hour(title), clock.twelve_hour("\n".join(lines))
    left = len(p["to_book"])
    lines.append("")
    lines.append("{} stop{} still to book — the Trip tab has the list.".format(left, "" if left == 1 else "s"))
    title = "{}: {} thing{} to do".format(p["trip"]["name"], count, "" if count == 1 else "s")
    return clock.twelve_hour(title), clock.twelve_hour("\n".join(lines))


def _day(p: Dict[str, Any], today: date) -> Optional[Dict[str, Any]]:
    return next((d for d in p.get("days") or [] if d.get("date") == today.isoformat()), None)


def _clock(stop: Dict[str, Any]) -> str:
    return when.time_column(stop.get("time"), stop.get("starts"))


def _brief(p: Dict[str, Any], today: date) -> List[str]:
    """The day in four lines: warning, first stop, tonight's table, weather."""
    day = _day(p, today)
    if not day:
        return []
    out: List[str] = []
    for warning in day.get("warnings") or []:
        out.append("⚠ " + warning)
    # Not optional, and happening: a canceled stop is not the day's first.
    stops = [s for s in day.get("stops") or []
             if not s.get("optional") and s["booking"]["status"] not in booking.OFF]
    timed = [s for s in stops if s.get("starts") is not None]
    first = min(timed, key=lambda s: s["starts"]) if timed else (stops[0] if stops else None)
    if first:
        out.append("First: {} {}".format(_clock(first), first["name"]).strip())
    booked = [s for s in timed if s["booking"]["status"] == "booked"]
    tonight = [s for s in booked if s["starts"] >= 17 * 60] or booked
    if tonight:
        last = max(tonight, key=lambda s: s["starts"])
        res = last.get("reservation") or {}
        detail = " · ".join(x for x in ("#" + res["number"] if res.get("number") else None, res.get("platform")) if x)
        out.append("Tonight: {} {}{}".format(_clock(last), last["name"], " (" + detail + ")" if detail else ""))
    weather = p.get("weather_today")
    if weather and weather.get("summary"):
        out.append("Weather: " + weather["summary"])
    return out


class DigestFailed(RuntimeError):
    """A message was due and did not go, or Notion could not be read."""


def _refresh(trip_id: Optional[str] = None) -> Optional[str]:
    """Read Notion again (the trip's own databases; Mexico City's by default); the reason it failed, or None.

    Returned rather than raised because the morning's message is still worth
    sending from the last good copy — a deadline does not move because Notion
    was unreachable. `run_digest_job` raises on it once the message is out, so
    the run is recorded as failed; it is not swallowed.
    """
    conn = db.connect()
    try:
        ready = sync.ids_for(conn, trip_id)
    finally:
        conn.close()
    if not ready["ok"]:
        return None
    try:
        sync.run(trip_id=trip_id)
    except NotionError as exc:
        log.warning("trip digest: Notion sync failed, using the last copy: %s", exc)
        return str(exc)
    return None


def run_digest_job(today: Optional[date] = None, trip_id: Optional[str] = None) -> str:
    """The scheduled half. Raises when something failed, so the run is red.

    With a trip named, that trip's (`run_digest_for`). Without one, every trip in its run-up or
    in progress (trips.active), each on its own day and clock: a past trip is never read, so the
    morning job no longer syncs Mexico City from Notion every day after it ended; with several
    trips, each message names its trip; with none, it is quiet. One trip's failure never stops
    another's message: the run is red afterwards."""
    if trip_id is not None:
        return run_digest_for(today, trip_id)
    from apps.trip import trips

    ids = trips.active(LEAD_DAYS, today)
    if not ids:
        return "no trip in its run-up"
    named = len(ids) > 1
    went, failed = trips.each(ids, lambda each: run_digest_for(today, each, named=named), "digest")
    if failed:
        raise DigestFailed("; ".join(failed + went))
    return " | ".join(went)


# The morning, on the trip's own clock (review 2026-11-13, #18): a cron at 08:30 New York sent a Tokyo
# trip's "Day 3: first 9:00am" at 22:30 the night before. The job now runs every quarter hour (jobs.py) and
# each trip's message goes once on its own day, at the first run from 08:30 there. A quarter hour fits every
# zone, the half- and quarter-hour ones too; a container that was down at 08:30 still sends it until noon,
# and after noon "this morning" is over and that day has none.
DIGEST_HOUR, DIGEST_MINUTE = 8, 30
LATEST_HOUR = 12
SENT_PREFIX = "digest_sent:"


def _due(local) -> bool:
    return (DIGEST_HOUR, DIGEST_MINUTE) <= (local.hour, local.minute) and local.hour < LATEST_HOUR


def _claim(trip_id: str, day: date) -> bool:
    """True once per trip and trip-day: the first run to ask claims the morning. Claimed before the run, so a
    message that went out and then failed on its Notion sync is never sent a second time by the next run."""
    conn = db.connect()
    try:
        key = SENT_PREFIX + trip_id
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if row is not None and row["value"] == day.isoformat():
            return False
        conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) "
                     "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, day.isoformat()))
        conn.commit()
        return True
    finally:
        conn.close()


def run_digest_scheduled() -> str:
    """The scheduled job: each trip in its run-up or in progress gets its morning at 08:30 on its own clock,
    once that day. Between those mornings it does nothing and reads nothing."""
    from apps.trip import trips

    ids = trips.active(LEAD_DAYS)
    if not ids:
        return "no trip in its run-up"
    named = len(ids) > 1
    due = []
    for trip in ids:
        local = when.now(trip)
        if _due(local) and _claim(trip, local.date()):
            due.append((trip, local.date()))
    if not due:
        return "not yet 08:30 on any trip's clock, or already sent today"
    days = dict(due)
    went, failed = trips.each([t for t, _ in due], lambda each: run_digest_for(days[each], each, named=named),
                              "digest")
    if failed:
        raise DigestFailed("; ".join(failed + went))
    return " | ".join(went)


def run_digest_for(today: Optional[date] = None, trip_id: Optional[str] = None, named: bool = False) -> str:
    """One trip's morning: its day, its sync, its plan and its weather (Mexico City's when none is
    named). `named` puts the trip's name on the message, for the days two trips are in progress."""
    from core import notify

    from apps.trip import trips, when

    trip = scope.resolve(trip_id)
    today = today or when.now(trip).date()
    stale = _refresh(trip)

    built = plan.build(today, trip_id=trip)
    # The weather is read now so the brief can carry it. `forecast` never
    # raises — a service that is down returns the last copy or an error dict —
    # so there is nothing here to catch, and nothing this body swallows.
    from apps.trip import outside

    outside.forecast(trip_id=trip)
    built["weather_today"] = outside.weather_for(today.isoformat(), trip)
    message = compose(built, today)
    if message is None:
        outcome = "nothing new to book today"
    elif not notify.listening("trip"):
        # Not a failure: nobody asked for it — no ntfy topic, and no phone
        # with Trip days on.
        outcome = ("a message was due but NOTIFY_URL is not set and no phone has alerts on "
                   "for Trip days: " + ("a private trip's" if trips.is_private(trip) else message[0]))
    else:
        title, body = message
        if named:
            title = "{}: {}".format((built.get("trip") or {}).get("name") or "Trip", title)
        if stale:
            body += "\n\n(Couldn't refresh from Notion, so this is from the last sync.)"
        # One send: notify.send posts to ntfy (the record) *and* pushes to
        # every phone with alerts on. This used to call push.send as well,
        # from before notify could push, and a phone got the digest twice.
        # `kind` lets a phone that switched Trip days off skip it.
        # A private trip is the owner's phones' alone, as in alerts.py, and ntfy gets a plain line: a
        # topic is readable by anyone who has its name, and the message names the trip and what to book
        # (review 2026-11-20, #4; the same as career/backups.run_review).
        from core import push

        private = trips.is_private(trip)
        went = [notify.send(title, body, tags="airplane", url=trips.link(trip, "book"), kind="trip",
                            person=push.OWNER if private else None,
                            ntfy_title="Trip" if private else None,
                            ntfy_body="Your trip's morning message is in the app." if private else None)]
        # What the job says it did goes to ntfy too when it fails, and when it works again (core/scheduler.py).
        told = "a private trip's message" if private else title
        if not any(went):
            raise DigestFailed("the trip digest did not send: " + told)
        outcome = "sent: " + told
    if stale:
        raise DigestFailed("{} — and the Notion sync failed: {}".format(outcome, stale))
    return outcome
