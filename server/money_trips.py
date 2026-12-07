"""Trip and Money together: a trip's dates, so Money can say what it cost.

Only the merged server can read both sections, so the tie lives here, as
server/nights.py's does for Date Night. Money keeps each trip it is told
about (apps/money/insights.py `trips`), so a past trip keeps its cost after
the Trip section moves on to the next one. Only the name and the dates cross;
nothing about the trip's stops or places does.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

log = logging.getLogger("money.trips")


def current_trip() -> Optional[Dict[str, Any]]:
    """The Trip section's trip, as {name, start, end}, or None before a sync
    or while it has no dated stops."""
    from apps.trip import plan as trip_plan

    built = trip_plan.build()
    trip = (built or {}).get("trip") or {}
    if not built.get("synced") or not trip.get("start") or not trip.get("end"):
        return None
    return {"name": trip.get("name") or "Trip", "start": trip["start"], "end": trip["end"]}


def known_trips() -> List[Dict[str, Any]]:
    """Every trip the Trip section knows with dates, past ones too, as [{name, start, end}]: Money
    keeps what each cost (and a trip created in Notion later is there without asking), so a trip's
    cost outlives it and a second trip has its own."""
    from apps.trip import trips

    from core import access

    try:
        with access.as_the_app():             # every trip, whoever is asking: a private one must still keep its Money row
            listed = trips.listing()["trips"]
    except Exception:                                   # noqa: BLE001 — Money goes on without them
        log.exception("money: the trips could not be listed")
        return []
    return [{"name": t["name"] or "Trip", "start": t["start"], "end": t["end"], "private": bool(t.get("private"))}
            for t in listed if t.get("start") and t.get("end") and not t.get("gone")]


def on_visibility_change() -> None:
    """A trip was made, changed, or made private or shared (the Trip section calls this after it): Money
    learns it at once, so a trip the owner has just made private is gone from the partner's picker without
    waiting for the next 15 minutes' look. Runs as the app, which sees every trip."""
    from apps.money import db as money_db
    from apps.money import insights
    from core import access

    try:
        with access.as_the_app():
            conn = money_db.connect()
            try:
                insights.remember_trip(conn, force=True)
                conn.commit()
            finally:
                conn.close()
    except Exception:                                   # noqa: BLE001 — a trip's save never fails for Money's sake
        log.exception("money: the trips' visibility could not be passed on")


def register() -> None:
    """Called once at startup (server/main.py)."""
    from apps.money import insights

    # The older single-trip source is left registered by name for anything that still adds it, but
    # the list below includes it (Mexico City is a row in the trips list), so it is not added twice.
    if known_trips not in insights.TRIP_SOURCE:
        insights.TRIP_SOURCE.append(known_trips)
    from apps.trip import trips

    if on_visibility_change not in trips.LISTENERS:
        trips.LISTENERS.append(on_visibility_change)
