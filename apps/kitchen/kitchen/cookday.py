"""Which day a cook-log entry happened on, in the household's time zone.

`cook_log.cooked_on` used to default to SQLite's `datetime('now')`, which is
UTC with no zone written down. A dinner logged at 8:30pm in New York was
stored as 01:30 the next day, so it counted toward tomorrow: next week's goal
on a Sunday night, and a "Last cooked" in Notion a day late (#22).

From now on a stamp the app writes carries its offset, in the app's zone:
"2026-11-14 20:30:00-05:00". A space, not a "T", so it still sorts with the
older rows by its text (db.py, `_NOW`, has why that matters).

Older rows are not rewritten. Every naive "YYYY-MM-DD HH:MM:SS" in the table
was written by that UTC default, so reading one as UTC gives its true day, and
a read-time rule cannot be applied twice, the way a backfill could. A bare
"YYYY-MM-DD" (a day someone chose) is that day as written.

The zone is `TZ`, which the container sets (docker-compose.yml), falling back
to America/New_York, the household's.
"""

from __future__ import annotations

import os
import re
from datetime import date, datetime, timezone
from typing import Optional

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover - 3.9 has it; kept for a stripped image
    ZoneInfo = None  # type: ignore[assignment,misc]

DEFAULT_ZONE = "America/New_York"
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_FORMAT = "%Y-%m-%d %H:%M:%S%z"


def zone():
    """The app's time zone: `TZ`, else New York. A bad `TZ` falls back too."""
    for name in (os.environ.get("TZ"), DEFAULT_ZONE):
        if not name:
            continue
        try:
            return ZoneInfo(name.lstrip(":"))
        except Exception:  # noqa: BLE001 - unknown zone name, missing tzdata
            continue
    return timezone.utc


def _with_colon(stamp: str) -> str:
    # %z writes "-0500"; "-05:00" is what fromisoformat reads on 3.9.
    return stamp[:-2] + ":" + stamp[-2:]


def stamp(when: Optional[datetime] = None) -> str:
    """Now (or `when`) in the app's zone, with its offset: "2026-11-14 20:30:00-05:00"."""
    when = when or datetime.now(timezone.utc)
    if when.tzinfo is None:
        when = when.replace(tzinfo=zone())
    return _with_colon(when.astimezone(zone()).strftime(_FORMAT))


def normalize(raw: str) -> str:
    """A `cookedOn` someone sent, stored the app's way.

    "2026-11-14" stays a day. A stamp with an offset is moved to the app's zone.
    A stamp without one is the cook's own clock, so it is read in the app's zone
    (the old UTC default is the only writer of naive stamps, and it no longer
    runs). Anything unreadable is a ValueError.
    """
    text = str(raw).strip()
    if _DAY.match(text):
        date.fromisoformat(text)
        return text
    when = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return stamp(when)


def day(raw: Optional[str]) -> Optional[str]:
    """The local day of a stored `cooked_on`, as "YYYY-MM-DD"; None if unreadable."""
    if not raw:
        return None
    text = str(raw).strip()
    if _DAY.match(text):
        return text
    try:
        when = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return text[:10] if _DAY.match(text[:10]) else None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)   # the old datetime('now') default
    return when.astimezone(zone()).date().isoformat()
