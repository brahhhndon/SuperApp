"""The trip's alerts to the phone, a few minutes before they are needed.

Runs every few minutes on trip days and says, once each: a booked or
exactly-timed stop an hour out and fifteen minutes out, with what the door
will ask for; and a task deadline — a reconfirmation, a cancel-by the notes
made an instruction — an hour before its time, or at ten for one with none.

Each message is named (`once`), so a job that fires at 20:30, 20:35 and 20:40
says "Em in an hour" at 20:30 only. A message is due from its time until the
next one would replace it (the hour alert until the fifteen-minute one, that one
until the stop starts, a deadline until it passes), so a run missed for a restart
or a slow run still says it late rather than never; the `once` key keeps it to
one. A stop just after midnight has its hour alert the evening before: each run
also looks at tomorrow's early stops. Times are the trip's clock (when.py), never
the server's.

A flight that leaves late, early or not at all, and a booking an email moved or cancelled, are told at the time
now known and not at the planned one (`as_now_known`), as the calendar does.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from core import clock, push

from apps.trip import booking, plan, scope, when

log = logging.getLogger("trip.alerts")

EVERY = 5                       # minutes between runs; jobs.py schedules it so
LEADS = (60, 15)                # minutes before a stop
DEADLINE_LEAD = 60
UNTIMED_DEADLINE_AT = 10 * 60   # a deadline with a day and no time rings at ten
UNTIMED_CATCH_UP = 120          # ... or, if no run was there to say it, until noon


def as_now_known(built: Dict[str, Any], trip_id: Optional[str]) -> Dict[str, Any]:
    """The plan with each moved stop on the day and minute it is now at, and the cancelled ones out: what
    FlightAware estimates (flights.py), else what the booking's latest email said (bookings.py)."""
    from apps.trip import bookings, flights

    gone, rebooked, marks = bookings.as_known(trip_id)
    gone |= flights.cancelled_stops(trip_id)
    moved = {**rebooked, **flights.estimates(trip_id)}
    if not (gone or moved or marks):
        return built
    days = {d["date"]: {**d, "stops": []} for d in built.get("days") or []}
    for day in built.get("days") or []:
        for stop in day.get("stops") or []:
            on = day["date"]
            if stop["id"] in gone:
                continue
            if stop["id"] in moved and stop.get("starts") is not None:
                at = moved[stop["id"]].astimezone(when.zone(trip_id))
                on = at.date().isoformat()
                # Its own once-key: the planned time's alert may have gone out already.
                stop = {**stop, "starts": at.hour * 60 + at.minute, "time": "", "mark": "moved"}
            elif stop["id"] in marks:
                stop = {**stop, "mark": marks[stop["id"]]}
            days.setdefault(on, {"date": on, "stops": []})["stops"].append(stop)
    return {**built, "days": list(days.values()),
            "reminders": [r for r in built.get("reminders") or [] if r.get("stop_id") not in gone]}


def _in_window(fire_at: int, now: int, until: int) -> bool:
    """Due from `fire_at` until `until` (minutes on the same day's clock; negative for the evening before)."""
    return fire_at <= now < max(until, fire_at + EVERY)


def _door(stop: Dict[str, Any]) -> str:
    """What the door asks for, in one line: time, place, confirmation."""
    place = (stop.get("places") or [{}])[0]
    res = stop.get("reservation") or {}
    parts = [when.time_column(stop.get("time"), stop.get("starts")),
             place.get("name") if place.get("name") and place["name"] != stop["name"] else None,
             stop.get("address") or place.get("neighborhood"),
             "#" + res["number"] if res.get("number") else None,
             res.get("platform"),
             "under " + res["name"] if res.get("name") else None]
    return " · ".join(p for p in parts if p)


def due(built: Dict[str, Any], today: date, now_min: int, every: int = EVERY,
        trip_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """The messages due in this run's window, each with its once-key. `trip_id` names the trip in where a message
    opens (trips.link: with two trips a phone's alert for one must not open the other)."""
    from apps.trip import trips

    out: List[Dict[str, Any]] = []
    # Today's, and tomorrow's on today's clock (minus a day): a 12:10am stop's hour alert is at 11:10pm today.
    for on, now_ in ((today, now_min), (today + timedelta(days=1), now_min - 1440)):
        out += _due_on(built, on, now_, trip_id)
    return out


def _due_on(built: Dict[str, Any], today: date, now_min: int, trip_id: Optional[str]) -> List[Dict[str, Any]]:
    from apps.trip import trips

    out: List[Dict[str, Any]] = []
    day = next((d for d in built.get("days") or [] if d.get("date") == today.isoformat()), None)
    for stop in (day or {}).get("stops") or []:
        if stop.get("optional") or stop.get("starts") is None:
            continue
        status = stop["booking"]["status"]
        if status in booking.OFF:
            continue                  # canceled or sold out: nothing to be at
        booked = status == "booked"
        if not (booked or stop.get("exact")):
            continue
        for i, lead in enumerate(LEADS):
            # Until the next lead's alert, and the last one until the stop starts.
            until = stop["starts"] - (LEADS[i + 1] if i + 1 < len(LEADS) else 0)
            if _in_window(stop["starts"] - lead, now_min, until):
                out.append({
                    "once": ":".join(str(p) for p in ("stop", stop["id"], today.isoformat(), lead, stop.get("mark")) if p),
                    "title": "{}: {}".format("In an hour" if lead == 60 else "In 15 minutes", stop["name"]),
                    "body": _door(stop), "url": trips.link(trip_id, "plan"), "tag": "trip-stop-{}".format(stop["id"]),
                })
    for r in built.get("reminders") or []:
        if r.get("date") != today.isoformat() or r.get("task") is False:
            continue
        fire_at = (r["minute"] - DEADLINE_LEAD) if r.get("minute") is not None else UNTIMED_DEADLINE_AT
        until = r["minute"] if r.get("minute") is not None else UNTIMED_DEADLINE_AT + UNTIMED_CATCH_UP
        if _in_window(fire_at, now_min, until):
            label = {"reconfirm": "Reconfirm", "cancel": "Cancel by"}.get(r.get("kind"), "Deadline")
            when_ = " by {}".format(clock.minutes(r["minute"])) if r.get("minute") is not None else " today"
            out.append({
                "once": "deadline:{}:{}:{}".format(r["stop_id"], r["date"], r.get("kind") or "note"),
                "title": "{}{}: {}".format(label, when_, r["stop"]),
                "body": clock.twelve_hour(r.get("text") or ""), "url": trips.link(trip_id, "book"),
                "tag": "trip-deadline-{}".format(r["stop_id"]),
            })
    return out


class AlertsFailed(RuntimeError):
    """A message was due and the push service would not take it."""


def run_alerts_job(now: Optional[Any] = None, trip_id: Optional[str] = None) -> str:
    """The scheduled half. Quiet off trip days and when no phone has alerts
    on; raises when a due message failed to send, so the run is red.

    With a trip named, that trip's (`run_alerts_for`). Without one, every trip in progress
    (trips.active), each on its own clock: no trip in progress means "not a trip day", a past
    trip never alerts, and with two in progress each alert names its trip. The `once` keys
    carry Notion's page ids, which no two trips share, so two trips never dedupe each other.
    One trip's failure never stops another's alerts: the run is red afterwards."""
    if trip_id is not None:
        return run_alerts_for(now, trip_id)
    from apps.trip import trips

    # A trip starting tomorrow too: a stop just after midnight on its first day has its hour alert tonight.
    ids = trips.active(1, now.date() if now is not None else None)
    if not ids:
        return "not a trip day"
    named = len(ids) > 1
    went, failed = trips.each(ids, lambda each: run_alerts_for(now, each, named=named), "alerts")
    if failed:
        raise AlertsFailed("; ".join(failed))
    return " | ".join(went)


def run_alerts_for(now: Optional[Any] = None, trip_id: Optional[str] = None, named: bool = False) -> str:
    from apps.trip import trips

    """One trip's alerts (Mexico City's when none is named), on that trip's own clock. `named`
    puts the trip's name on each message, for the days two trips are in progress."""
    trip = scope.resolve(trip_id)
    moment = now or when.now(trip)
    today = moment.date()
    built = plan.build(today, trip_id=trip)
    trip = built.get("trip") or {}
    if not built.get("synced") or not trip.get("start"):
        return "no plan to alert on"
    eve = (today + timedelta(days=1)).isoformat()
    if not (trip["start"] <= today.isoformat() <= (trip.get("end") or trip["start"]) or eve == trip["start"]):
        return "not a trip day"
    if not push.subscriptions():
        return "no phone has alerts on"
    private = trips.is_private(scope.resolve(trip_id))
    messages = due(as_now_known(built, scope.resolve(trip_id)), today, moment.hour * 60 + moment.minute, trip_id=scope.resolve(trip_id))
    if named:
        messages = [{**m, "title": "{}: {}".format(trip.get("name") or "Trip", m["title"])} for m in messages]
    if not messages:
        return "nothing due"
    sent, failed = [], []
    for m in messages:
        # A private trip's alerts are the owner's phones' alone (trips.is_private): the partner's phones are sent
        # the trip kind, and a message that names a trip she must not see must not reach them.
        result = push.send(m["title"], m["body"], url=m["url"], tag=m["tag"], once=m["once"], kind="trip",
                           person=push.OWNER if private else None)
        # The job's outcome reaches ntfy when it fails, and when it works again: no stop of a private trip in it.
        told = "a private trip's alert" if private else m["title"]
        if result.get("sent"):
            sent.append(told)
        elif result.get("failed"):
            failed.append(told)
    if failed:
        raise AlertsFailed("the push service refused: " + "; ".join(failed))
    return "sent: " + "; ".join(sent) if sent else "already sent"
