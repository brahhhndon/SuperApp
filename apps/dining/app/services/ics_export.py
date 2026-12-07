"""Plain .ics export of planned nights.

Imports cleanly into Google Calendar and Apple Calendar. Same placeholder
7-9 PM hold the artifact produced, but with the timezone resolved properly
instead of a hardcoded -04:00 that would be an hour off half the year.
"""

from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional, Sequence

from core import ics as core_ics

from app.services.booking_window import app_tz

PRODID = "-//Date Night Tracker//EN"


def _utc_stamp(local_dt: datetime) -> str:
    """Local wall clock → the UTC form iCalendar wants."""
    return core_ics.utc_stamp(local_dt, app_tz())


def _escape(text: str) -> str:
    """RFC 5545 escaping. See `core/ics.py` for why the order matters and why
    line endings are normalized before anything else."""
    return core_ics.escape(text)


def _fold(line: str) -> Iterable[str]:
    """RFC 5545 caps a content line at 75 octets; continuations start with a
    space, and the split never lands mid-character."""
    return core_ics.fold(line)


def build_ics(
    nights: Sequence,
    start_time: str = "19:00",
    end_time: str = "21:00",
    description: Optional[str] = None,
) -> str:
    """`nights` is any sequence of PlannedNight rows."""
    description = description or (
        "Placeholder hold from the Date Night tracker. Confirm the actual "
        "reservation time once booked."
    )
    stamp = _utc_stamp(datetime.now(app_tz()).replace(tzinfo=None))

    events = []

    for night in nights:
        name = night.display_name
        start_hour, start_minute = _parse_time(start_time)
        end_hour, end_minute = _parse_time(end_time)
        start = datetime(
            night.date.year, night.date.month, night.date.day, start_hour, start_minute
        )
        end = datetime(night.date.year, night.date.month, night.date.day, end_hour, end_minute)
        if end <= start:
            end = start + timedelta(hours=2)

        surprise = bool(getattr(night, "surprise", False))
        # A surprise names nothing, in the file as on the calendar: the UID
        # too, since some calendars show it.
        uid = "{}-{}@datenighttracker".format(
            night.date.isoformat(),
            night.id if surprise else ("".join(c for c in name if c.isalnum()) or night.id),
        )
        body = description
        if night.notes and not surprise:
            body = "{}\n\n{}".format(body, night.notes)
        if surprise:
            body = ""

        events.append([
            ("UID", uid),
            ("DTSTAMP", stamp),
            ("DTSTART", _utc_stamp(start)),
            ("DTEND", _utc_stamp(end)),
            ("SUMMARY", _escape("Busy" if surprise else "Date night — {}".format(name))),
            ("DESCRIPTION", _escape(body)),
            ("STATUS", "CONFIRMED" if night.status == "confirmed" else "TENTATIVE"),
            *([("CLASS", "PRIVATE")] if surprise else []),
        ])

    return core_ics.document(PRODID, events)


DEFAULT_HOUR, DEFAULT_MINUTE = 19, 0


def _parse_time(value: str) -> tuple:
    """A wall-clock `HH:MM`, or the 7 PM default.

    The range check is the part that matters. `start_time` and `end_time` are
    free-text query parameters on `GET /export.ics`, and `"25:99"` parsed
    cleanly into `(25, 99)` — which reached `datetime(...)` and raised
    `hour must be in 0..23`, i.e. a 500 on a URL anyone could type. Everything
    else unparseable already fell back here; out-of-range was the one shape
    that got through.
    """
    try:
        hour, minute = value.split(":")[:2]
        hour, minute = int(hour), int(minute)
    except (ValueError, AttributeError, TypeError):
        return DEFAULT_HOUR, DEFAULT_MINUTE
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return DEFAULT_HOUR, DEFAULT_MINUTE
    return hour, minute
