"""What is near here, worth going to, and open now — from the trip's own Places.

The question a phone gets asked on a street corner. Answered from the 875
places already researched for this trip, not from a map search: every one of
them is here because a friend named it or a guide ranked it, and most carry a
friend's own sentence about it. A map knows what is near; this knows what is
near *and was worth writing down*.

**The time is the phone's, not the server's.** The caller sends its local
date and minute. On the trip that is Mexico City time, and the server runs on
New York's — an hour or two ahead, which at 11pm is already tomorrow.

**Open-now is only claimed where hours were recorded** (about one place in
eight). Everywhere else it says unknown: a list that marks a closed place open
sends you walking to a shutter, and "unknown" sends you to check.

Distances are straight-line, with a walking estimate that adds a third for the
street grid. Coordinates rounded to two decimal places — about a kilometer —
are flagged approximate rather than reported to the meter.
"""

from __future__ import annotations

import json
import math
from datetime import date
from typing import Any, Dict, List, Optional

from apps.trip import db, hours, rating, scope
from apps.trip.plan import place_view

WALK_M_PER_MIN = 80.0
DETOUR = 1.3
CLOSING_SOON = 45                 # minutes

# Ranking lives in rating.py so every screen agrees; the names stay here for
# the callers and tests that reach them through this module.
KINDS = rating.KINDS
friends = rating.friends
endorsements = rating.endorsements
ENDORSEMENT_CREDIT = rating.ENDORSEMENT_CREDIT
endorsement = rating.endorsement
_rank = rating.rank
_credit = rating.credit


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in meters."""
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def walk_minutes(meters: float) -> int:
    return max(1, round(meters * DETOUR / WALK_M_PER_MIN))


def _coarse(value: Optional[float]) -> bool:
    return value is not None and round(value, 2) == value


def search(lat: float, lon: float, on: date, minute: int, kind: str = "all",
           open_only: bool = False, radius_m: float = 1500, limit: int = 25,
           conn=None, trip_id: Optional[str] = None) -> Dict[str, Any]:
    own = conn is None
    conn = conn or db.connect()
    try:
        rows = conn.execute("SELECT id, url, props FROM pages WHERE source = 'places' AND trip_id = ?",
                            (scope.resolve(trip_id),)).fetchall()
    finally:
        if own:
            conn.close()

    wanted = KINDS.get(kind)
    found: List[Dict[str, Any]] = []
    for r in rows:
        place = place_view(r["id"], json.loads(r["props"]), r["url"])
        if place["lat"] is None or place["lon"] is None:
            continue
        if (place.get("status") or "").lower() == "skip":
            continue
        if wanted is not None and place.get("type") not in wanted:
            continue
        meters = distance_m(lat, lon, place["lat"], place["lon"])
        schedule = hours.parse(place["hours"])
        check = hours.check(schedule, on, (minute, minute + 1), exact=True)
        left = hours.minutes_left(schedule, on, minute) if check.status == "open" else None
        if open_only and check.status != "open":
            continue
        found.append({
            **place,
            "endorsement": endorsement(place),
            "distance_m": round(meters),
            "walk_min": walk_minutes(meters),
            "approximate": _coarse(place["lat"]) or _coarse(place["lon"]),
            "open": {"status": check.status, "detail": check.detail, "minutes_left": left,
                     "closing_soon": left is not None and left <= CLOSING_SOON},
            "rank": _rank(place),
        })

    # The radius widens rather than returning a nearly empty list: three
    # results in a quiet block is a worse answer than ten a little further.
    inside = [p for p in found if p["distance_m"] <= radius_m]
    used = radius_m
    while len(inside) < min(8, len(found)) and used < 6000:
        used *= 2
        inside = [p for p in found if p["distance_m"] <= used]
    # Walking time, with credit for who recommended a place and how strongly
    # it is rated: something all three friends named, a little further away,
    # beats an unremarked place around the corner.
    # Credit rather than walking bands — with bands, 4 and 5 minutes fell on
    # opposite sides of an edge and the edge decided, not the place.
    # And a place known to be shut sinks below everything else, whatever its
    # rating: at eleven at night the Must taquería that closed at six is the
    # last thing to walk towards.
    shut = ("closed", "outside", "not-listed")
    inside.sort(key=lambda p: (p["open"]["status"] in shut,
                               p["walk_min"] - _credit(p), p["rank"], p["distance_m"]))
    return {"radius_m": used, "count": len(inside), "places": inside[:limit],
            "approximate": any(p["approximate"] for p in inside[:limit])}


# ── The map ──────────────────────────────────────────────────────────────────

def plan_visits(stop_rows, trip_id: Optional[str] = None) -> Dict[str, List[Dict[str, Any]]]:
    """For each place, the stops that visit it: day, time, name, booked.

    What the explorer's "In the plan" says, and what the map colors by day.
    Days are on the trip's own clock (see when.py).
    """
    from apps.trip import when

    visits: Dict[str, List[Dict[str, Any]]] = {}
    for r in stop_rows:
        props = json.loads(r["props"]) if isinstance(r["props"], str) else r["props"]
        day, begins, _ = when.span(props.get("Date"), trip_id)
        for pid in props.get("Place") or []:
            visits.setdefault(pid, []).append({
                "stop_id": r["id"], "stop": props.get("Stop") or "",
                "date": day.isoformat() if day else None,
                "time": props.get("Time") or "", "starts": begins,
                "booked": (props.get("Booking") or "").lower() == "booked",
                "optional": bool(props.get("Optional")),
            })
    for found in visits.values():
        found.sort(key=lambda v: (v["date"] or "9999", v["starts"] if v["starts"] is not None else 1e9))
    return visits


def map_places(on: date, minute: int, conn=None, trip_id: Optional[str] = None) -> Dict[str, Any]:
    """Every place with a position, for the map and the explorer.

    Each carries everything its sheet shows — friends' words, recognition,
    hours, how to book — so a tap opens at once. Skipped places are left off. Open-now is
    at the caller's minute on the trip's clock.
    """
    own = conn is None
    conn = conn or db.connect()
    try:
        trip = scope.resolve(trip_id)
        place_rows = conn.execute("SELECT id, url, props FROM pages WHERE source = 'places' AND trip_id = ?",
                                  (trip,)).fetchall()
        stop_rows = conn.execute("SELECT id, props FROM pages WHERE source = 'itinerary' AND trip_id = ?",
                                 (trip,)).fetchall()
    finally:
        if own:
            conn.close()

    visits = plan_visits(stop_rows, trip)
    out = []
    for r in place_rows:
        place = place_view(r["id"], json.loads(r["props"]), r["url"])
        if place["lat"] is None or place["lon"] is None:
            continue
        if (place.get("status") or "").lower() == "skip":
            continue
        schedule = hours.parse(place["hours"])
        check = hours.check(schedule, on, (minute, minute + 1), exact=True)
        planned = visits.get(place["id"], [])
        out.append({
            **place,
            "lat": round(place["lat"], 6), "lon": round(place["lon"], 6),
            # Which days, for the map's colors; the stops themselves the
            # sheet reads from the plan the phone already holds.
            "days": sorted({v["date"] for v in planned if v["date"]}),
            "booked": any(v["booked"] for v in planned),
            "open": check.status,
            # "no hours recorded" seven hundred times says nothing.
            "open_detail": check.detail if check.status != "unknown" else "",
        })
    return {"date": on.isoformat(), "minute": minute, "places": out}
