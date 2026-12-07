"""Today's mode, by rule and never by the model (docs/specs/today.md, "Modes").

    Release  A Date Night drop within 60 minutes (beats all others)
    Travel   A trip stop or flight today (Trip mode active)
    Morning  Until the brief is triaged or 11:00
    Day      After triage until 17:30
    Evening  From 17:30, or once the day's last item has passed
    Closed   Shutdown done

A tap on the mode chip overrides it for the rest of the day. The one thing a
tap does not hold back is Release: a table drop inside the hour is the case
the whole mode exists for, and the spec says it beats all others.

Pure: `choose(now, facts)` reads nothing but its arguments. main.py gathers
the facts (/api/day?brief=true), and server/tests/test_today_mode.py has a row
per line of the table above plus the overrides.

`facts` (every key optional):
    releases       [{"at": datetime or ISO string, "title": str}]  today's drops
    trip_active    bool    a trip is on today (home.trip_phase == "active")
    flight_today   bool    a flight today, whether or not a trip is synced
    brief_total    int     cards in today's brief
    brief_handled  int     of those, done or dismissed
    last_item_end  int     minute of the day the last fixed item ends; None with none
    shutdown_done  bool    the evening shutdown was finished today
    override       str     a mode tapped on the chip today, or None
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional, Tuple

MODES = ("release", "travel", "morning", "day", "evening", "closed")
LABELS = {
    "release": "Release",
    "travel": "Travel",
    "morning": "Morning",
    "day": "Day",
    "evening": "Evening",
    "closed": "Closed",
}

RELEASE_WINDOW = 60                   # minutes before a drop
MORNING_ENDS = 11 * 60                # 11:00
EVENING_STARTS = 17 * 60 + 30         # 17:30


def _when(value: Any, now: datetime) -> Optional[datetime]:
    """A drop's moment as a datetime comparable with `now`."""
    if isinstance(value, datetime):
        at = value
    else:
        try:
            at = datetime.fromisoformat(str(value))
        except (TypeError, ValueError):
            return None
    # One side with a zone and one without: read both as wall-clock time in
    # `now`'s zone rather than refuse to compare.
    if (at.tzinfo is None) != (now.tzinfo is None):
        if at.tzinfo is not None:
            at = at.astimezone(now.tzinfo).replace(tzinfo=None) if now.tzinfo else at.replace(tzinfo=None)
        else:
            at = at.replace(tzinfo=now.tzinfo)
    return at


def next_release(now: datetime, releases: Any) -> Optional[Tuple[int, Dict[str, Any]]]:
    """(minutes until, the drop) for the soonest drop 0–60 minutes away."""
    best = None
    for drop in releases or []:
        at = _when((drop or {}).get("at"), now)
        if at is None:
            continue
        gap = (at - now).total_seconds() / 60
        if 0 <= gap <= RELEASE_WINDOW and (best is None or gap < best[0]):
            best = (gap, drop)
    if best is None:
        return None
    return int(best[0] // 1), best[1]


def triaged(facts: Dict[str, Any]) -> bool:
    """Every card in the brief done or dismissed. A brief with no cards was
    never triaged: its morning is "Nothing needs you today" until 11:00."""
    total = int(facts.get("brief_total") or 0)
    return total > 0 and int(facts.get("brief_handled") or 0) >= total


def automatic(now: datetime, facts: Dict[str, Any]) -> Tuple[str, str]:
    """The mode the clock and the data choose, and why, in a few words."""
    minute = now.hour * 60 + now.minute
    drop = next_release(now, facts.get("releases"))
    if drop is not None:
        gap, found = drop
        title = found.get("title") or "A table"
        return "release", "{} in {} min".format(title, gap) if gap else "{} now".format(title)
    if facts.get("shutdown_done"):
        return "closed", "Shutdown done"
    if facts.get("trip_active") or facts.get("flight_today"):
        return "travel", "A flight today" if facts.get("flight_today") and not facts.get("trip_active") else "On the trip"
    if minute < MORNING_ENDS and not triaged(facts):
        return "morning", "Until the brief is handled or 11:00am"
    if minute >= EVENING_STARTS:
        return "evening", "From 5:30pm"
    last = facts.get("last_item_end")
    if last is not None and minute >= int(last):
        return "evening", "The day's last plan has passed"
    return "day", "Until 5:30pm"


def choose(now: datetime, facts: Dict[str, Any]) -> Dict[str, Any]:
    """The mode Today renders: {id, label, auto, reason, overridden, modes}.

    `auto` is what the rules chose; `id` is what to draw, which is the tap's
    choice when there is one, except over Release."""
    auto, reason = automatic(now, facts)
    override = facts.get("override")
    chosen = auto
    if override in MODES and auto != "release":
        chosen = override
    return {
        "id": chosen,
        "label": LABELS[chosen],
        "auto": auto,
        "reason": reason if chosen == auto else "Chosen for today (automatic: {})".format(LABELS[auto]),
        "overridden": chosen != auto,
        "modes": [{"id": m, "label": LABELS[m]} for m in MODES],
    }
