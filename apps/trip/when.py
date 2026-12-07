"""Turning Notion's dates into the trip's own days and clock.

**Notion stores a timed date in UTC.** Rosetta at 14:45 in Mexico City comes
back as `2026-10-27T20:45:00.000Z`. Read off the string, that is lunch at
20:45 — and every evening stop is on the *next day*: the ballet at 19:00 on
Saturday is `2026-11-01T01:00Z`, Sunday. The first version of this code read
the string, and its test passed, because the test was written with the offset
expected (`-06:00`) instead of the one Notion sends. Everything here converts
to the trip's zone first and takes the date and the clock from the result.

The zone is the trip's own (`trips.timezone`, config.py), and Mexico City's,
`TRIP_TIMEZONE`, when the trip has none: Mexico City has kept one offset all
year since it dropped daylight saving in 2022. Every helper here takes the trip
(`trip_id`, Mexico City's when none is named). The phone works out "now" in the
same zone, so a stop is "next" by Mexico City's clock even while you are still
in New York.

A date with no time is a day, and stays exactly that day: there is no instant
to convert.
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime, timezone
from typing import Any, Optional, Tuple

from apps.trip import config
from core import clock

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover — 3.9+ always has it
    ZoneInfo = None  # type: ignore

log = logging.getLogger("trip.when")

DEFAULT_ZONE = config.DEFAULT_ZONE


def zone_name(trip_id: Optional[str] = None) -> str:
    return config.get(trip_id).timezone


def zone(trip_id: Optional[str] = None):
    name = zone_name(trip_id)
    try:
        return ZoneInfo(name)
    except Exception:                               # noqa: BLE001 — a bad setting must not break the plan
        log.warning("trip: %r is not a time zone; using %s", name, DEFAULT_ZONE)
        return ZoneInfo(DEFAULT_ZONE)


def _instant(stamp: str, given_zone: Optional[str], trip_id: Optional[str] = None) -> Optional[datetime]:
    try:
        moment = datetime.fromisoformat(stamp.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        # No offset: Notion's own `time_zone`, else the trip's.
        try:
            moment = moment.replace(tzinfo=ZoneInfo(given_zone) if given_zone else zone(trip_id))
        except Exception:                           # noqa: BLE001
            moment = moment.replace(tzinfo=zone(trip_id))
    return moment.astimezone(zone(trip_id))


def local(stamp: Optional[str], given_zone: Optional[str] = None,
          trip_id: Optional[str] = None) -> Tuple[Optional[date], Optional[int]]:
    """(the trip's date, minutes from its midnight) — minutes None for a bare date."""
    if not stamp or not isinstance(stamp, str):
        return None, None
    if "T" not in stamp:
        try:
            return date.fromisoformat(stamp[:10]), None
        except ValueError:
            return None, None
    moment = _instant(stamp, given_zone, trip_id)
    if moment is None:
        return None, None
    return moment.date(), moment.hour * 60 + moment.minute


def span(value: Any, trip_id: Optional[str] = None) -> Tuple[Optional[date], Optional[int], Optional[int]]:
    """A Notion date value as (day, start minute, end minute) in the trip's zone.

    An end on a later day than the start runs past midnight, so its minutes
    carry on past 1440 — the same convention as opening hours.
    """
    if not isinstance(value, dict):
        return None, None, None
    tz = value.get("time_zone")
    day, start = local(value.get("start"), tz, trip_id)
    end_day, end = local(value.get("end"), tz, trip_id)
    if start is not None and end is not None and end_day and day and end_day > day:
        end += 1440 * (end_day - day).days
    if start is None or end is None or end <= start:
        end = None
    return day, start, end


def now(trip_id: Optional[str] = None) -> datetime:
    return datetime.now(timezone.utc).astimezone(zone(trip_id))


# ── 12-hour time ────────────────────────────────────────────────────────────
# core/clock.py, the app's one way of writing a time. The push alerts and the
# morning digest once said "Reconfirm by 21:30" and "First: 09:00" while the
# app said "9:30pm" (2026-10-25).

_BARE = re.compile(r"^(~?)\s*(\d{1,2}):([0-5]\d)$")


def time_column(text: Optional[str], starts: Optional[int]) -> str:
    """A stop's Time column for display (web/src/shared/time.js timeColumn):
    a bare "9:00" there is a clock, shown from the minute it was read as
    (hours.stop_window), so a push says the same time the alert rings at."""
    t = (clock.twelve_hour(text) or "").strip()
    bare = _BARE.match(t)
    if bare and starts is not None:
        return bare.group(1) + clock.minutes(starts)
    if bare and int(bare.group(2)) < 24:
        return bare.group(1) + clock.twelve(int(bare.group(2)), int(bare.group(3)))
    if t:
        return t
    return clock.minutes(starts) if starts is not None else ""

