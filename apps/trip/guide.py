"""The trip as a guide: what each day is about, what to watch for, what is
also good nearby, the Día de Muertos season, and routes to drop into a free
afternoon.

Two kinds of thing, kept apart on purpose:

  * **Written in Notion** — the Trip days database (a Headline and a Warning
    per day, and which are Día de Muertos days), Día de Muertos events (a
    timeline with a Status and Can't miss), and Crawls with their Crawl
    stops. sync.py finds them beside the Itinerary and reads them with it.
  * **Worked out from the plan** — "also good near" each day, "worth booking
    if a night opens up", and an early start tomorrow on a day whose Warning
    is empty. These follow Notion with nothing to keep in step.

The rules for the two worked-out lists are the ones written in Notion's "App
guide: data model & features" page, which is the spec.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Dict, List, Optional, Set

from apps.trip import hours, rating, when
from apps.trip.nearby import distance_m, walk_minutes
from core import clock

NEAR_M = 1200            # "near today's stops": 1.2 km, the spec's radius
NEAR_LIMIT = 5
NEAR_PER_KIND = 2
NEAR_KM_PENALTY = 3      # the spec ranks by Score − 3 × km
EARLY = 7 * 60           # a first stop before 7am is an early start
WORTH_LIMIT = 12
EAT_DRINK = {"Tacos & street food", "Restaurants", "Cafés", "Panaderías & sweets", "Mercados",
             "Bars & cantinas", "Music & dancing"}
DONE = {"skip", "been"}
# The spec's broad categories, for at-most-two-of-a-kind.
BROAD = {
    "Tacos & street food": "eat", "Restaurants": "eat", "Cafés": "eat", "Panaderías & sweets": "eat",
    "Mercados": "eat", "Bars & cantinas": "drink", "Music & dancing": "drink",
    "Sights & museums": "see", "Parks & plazas": "see", "Shops": "shop",
}


class Index:
    """The Places rows, by id."""

    def __init__(self, places: Dict[str, Dict[str, Any]]):
        self.by_id = places


def _ids(value: Any) -> List[str]:
    return [v for v in value or [] if isinstance(v, str)]


# ── Days ─────────────────────────────────────────────────────────────────────

def _first_start(stops: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    timed = [s for s in stops if s.get("starts") is not None and not s.get("optional")]
    return min(timed, key=lambda s: s["starts"]) if timed else None


def early_start(next_day: Optional[Dict[str, Any]]) -> Optional[str]:
    """'Early start tomorrow' when the next day's first stop is before 7am.

    Worked out rather than written, so a pickup moved in Notion moves the
    warning with it.
    """
    if not next_day:
        return None
    first = _first_start(next_day["stops"])
    if first is None or first["starts"] >= EARLY:
        return None
    return "Early start tomorrow: {} at {}.".format(first["name"], clock.minutes(first["starts"]))


def also_near(day: Dict[str, Any], index: Index, planned: Set[str],
              shown: Optional[Set[str]] = None) -> List[Dict[str, Any]]:
    """Up to five well-rated places near the day's stops that aren't in the plan.

    The spec's rules: a place 🥉 or better, or ⭐; not Skip; not a day trip;
    within 1.2 km of one of the day's non-optional stops; ranked by Score less
    three points a kilometer; at most two of a broad kind. Two of this app's
    own on top: nothing known to be shut that weekday, and a place already
    suggested on an earlier day goes to the back — home is in every day, and
    without that the same five Condesa bars were every day's five.
    """
    try:
        on = date.fromisoformat(day["date"])
    except (TypeError, ValueError):
        return []
    anchors = []
    for stop in day["stops"]:
        # An optional stop is not where the day goes: "Pujol / Quintonil:
        # fully booked" put Polanco's suggestions on a Coyoacán day.
        if stop.get("optional"):
            continue
        for p in stop.get("places") or []:
            if p.get("lat") is not None and p.get("lon") is not None:
                anchors.append((stop["name"], p["lat"], p["lon"]))
    if not anchors:
        return []
    found = []
    for pid, p in index.by_id.items():
        if pid in planned or p.get("lat") is None or p.get("lon") is None:
            continue
        if (p.get("status") or "").lower() in DONE or p.get("type") == "Day trips":
            continue
        if p.get("tier") == "none" and not p.get("standout"):
            continue
        near, meters = min(((name, distance_m(lat, lon, p["lat"], p["lon"])) for name, lat, lon in anchors),
                           key=lambda pair: pair[1])
        if meters > NEAR_M:
            continue
        check = hours.check(hours.parse(p.get("hours")), on, None)
        if check.status in ("closed", "not-listed"):
            continue
        found.append({"place_id": pid, "near": near, "distance_m": round(meters),
                      "walk_min": walk_minutes(meters),
                      "value": rating.score(p) - NEAR_KM_PENALTY * meters / 1000.0,
                      "kind": BROAD.get(p.get("type") or "", "other")})
    shown = shown if shown is not None else set()
    found.sort(key=lambda f: (f["place_id"] in shown, -f["value"], f["distance_m"]))
    picked, per_kind = [], {}
    for f in found:
        if per_kind.get(f["kind"], 0) >= NEAR_PER_KIND:
            continue
        per_kind[f["kind"]] = per_kind.get(f["kind"], 0) + 1
        picked.append({k: v for k, v in f.items() if k not in ("value", "kind")})
        if len(picked) == NEAR_LIMIT:
            break
    shown.update(f["place_id"] for f in picked)
    return picked


def trip_days(rows: List[Dict[str, Any]], trip_id: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
    """Trip days rows by their date on the trip's clock."""
    out = {}
    for r in rows:
        props = r["props"]
        on, _, _ = when.span(props.get("Date"), trip_id)
        if on:
            out[on.isoformat()] = {"title": props.get("Headline") or "",
                                   "warning": (props.get("Warning") or "").strip(),
                                   "muertos": bool(props.get("Día de Muertos day")),
                                   "weather": _weather(props),
                                   "notes": {k: (props.get(col) or "").strip() for k, col in DAY_NOTES}}
    return out


# Written into Trip days by the research pass of 2026-10-22, shown under the
# Warning in this order. Empty or "None announced" is shown as nothing.
DAY_NOTES = (("bookings", "Bookings"), ("events", "Events"), ("closures", "Closures"),
             ("calendar", "Calendar"))
_SUN_RE = re.compile(r"(\d{1,2}:\d{2})\s*/\s*(\d{1,2}:\d{2})(\s*\(calc\.\))?")


def _num(value: Any) -> Optional[float]:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _weather(props: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The day's forecast as Notion has it: °F, rain %, and sunrise/sunset.

    "06:34 / 18:08 (calc.)" is computed rather than published; `sun_calc`
    keeps that so the strip can say so.
    """
    sun = _SUN_RE.search(props.get("Sunrise / sunset") or "")
    out = {"high": _num(props.get("High (°F)")), "low": _num(props.get("Low (°F)")),
           "rain": _num(props.get("Rain chance (%)")),
           "forecast": (props.get("Forecast") or "").strip(),
           "sunrise": sun.group(1) if sun else None, "sunset": sun.group(2) if sun else None,
           "sun_calc": bool(sun and sun.group(3))}
    return out if any(v for k, v in out.items() if k != "sun_calc") else None


def annotate_days(days: List[Dict[str, Any]], index: Index, planned: Set[str],
                  written: Dict[str, Dict[str, Any]]) -> None:
    """Give each day its headline, its warning and what else is near it.

    An early start tomorrow is worked out only for a day with no Warning of
    its own: Notion's "Early night: the balloon pickup is ~4:30am tomorrow"
    says it already, and saying it twice is noise.
    """
    shown: Set[str] = set()
    for i, day in enumerate(days):
        own = written.get(day["date"]) or {}
        notes = [own["warning"]] if own.get("warning") else []
        nxt = days[i + 1] if i + 1 < len(days) else None
        if not notes and nxt and _next_date(day["date"]) == nxt["date"]:
            early = early_start(nxt)
            if early:
                notes.append(early)
        day["title"] = own.get("title") or ""
        day["warnings"] = notes
        day["muertos"] = bool(own.get("muertos"))
        day["weather"] = own.get("weather")
        day["notes"] = {k: v for k, v in (own.get("notes") or {}).items()
                        if v and v.lower().rstrip(".") not in ("none", "none announced")}
        day["also_near"] = also_near(day, index, planned, shown)


def _next_date(iso: str) -> Optional[str]:
    try:
        return date.fromordinal(date.fromisoformat(iso).toordinal() + 1).isoformat()
    except (TypeError, ValueError):
        return None


# ── The season ───────────────────────────────────────────────────────────────

STATUS_2026 = {"Confirmed for 2026": "confirmed", "Not announced yet": "unannounced",
               "Sources conflict": "conflict"}
SEASON_STATES = {"booked": "booked", "in the plan": "planned", "optional": "optional", "skipped": "skipped"}


def muertos(rows: List[Dict[str, Any]], stops: List[Dict[str, Any]], index: Index,
            today: date, trip_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """The Día de Muertos events database as a timeline, in its own Order."""
    by_id = {s["id"]: s for s in stops}
    out = []
    for r in rows:
        props = r["props"]
        value = props.get("Date") if isinstance(props.get("Date"), dict) else {}
        start, minute, _ = when.span(value, trip_id)
        end, _ = when.local(value.get("end"), value.get("time_zone"), trip_id) if value else (None, None)
        stop = next((by_id[i] for i in _ids(props.get("Itinerary")) if i in by_id), None)
        frm = start.isoformat() if start else None
        to = (end or start).isoformat() if start else None
        out.append({
            "id": r["id"], "url": r.get("url"),
            "name": props.get("Event") or "",
            "when": props.get("When") or "",
            "time": props.get("Time") or "",
            "from": frm, "to": to, "minute": minute,
            "note": props.get("Notes") or "",
            "address": props.get("Address") or "",
            "state": SEASON_STATES.get((props.get("Status") or "").lower(), ""),
            "big": bool(props.get("Can't miss")),
            "order": props.get("Order"),
            "place_ids": [i for i in _ids(props.get("Place")) if i in index.by_id],
            "stop": ({"id": stop["id"], "date": stop["date"], "time": stop["time"], "name": stop["name"],
                      "starts": stop.get("starts")} if stop else None),
            "on_now": bool(frm and frm <= today.isoformat() <= (to or frm)),
            # The research pass of 2026-10-22 (app guide), read-only.
            "status_2026": STATUS_2026.get(props.get("2026 status") or "", None),
            "sources": props.get("Sources") or "",
            "verified": ((props.get("Verified") or {}).get("start") or "")[:10] or None
                        if isinstance(props.get("Verified"), dict) else None,
            "cost": props.get("Cost") or "",
            "getting_there": props.get("Getting there") or "",
            "best_time": props.get("Best time") or "",
        })
    out.sort(key=lambda e: (e["order"] if isinstance(e["order"], (int, float)) else 1e9,
                            e["from"] or "9999", e["name"]))
    return out


# ── Crawls ───────────────────────────────────────────────────────────────────

def crawls(crawl_rows: List[Dict[str, Any]], stop_rows: List[Dict[str, Any]], index: Index) -> List[Dict[str, Any]]:
    """Crawls in their Order, each with its Crawl stops by Step."""
    stops_of: Dict[str, List[Dict[str, Any]]] = {}
    for r in stop_rows:
        props = r["props"]
        for crawl_id in _ids(props.get("Crawl")):
            stops_of.setdefault(crawl_id, []).append(r)
    out = []
    for r in crawl_rows:
        props = r["props"]
        steps = sorted(stops_of.get(r["id"], []),
                       key=lambda s: s["props"].get("Step") if isinstance(s["props"].get("Step"), (int, float)) else 1e9)
        stops = []
        for s in steps:
            place_id = next((i for i in _ids(s["props"].get("Place")) if i in index.by_id), None)
            # The title is "1. Parque México"; the place's own name is better.
            name = (index.by_id[place_id]["name"] if place_id
                    else re.sub(r"^\s*\d+\.\s*", "", s["props"].get("Stop") or ""))
            stops.append({"name": name, "tip": s["props"].get("Tip") or "", "place_id": place_id})
        out.append({"id": r["id"], "url": r.get("url"), "name": props.get("Name") or "",
                    "emoji": props.get("Emoji") or "", "when": props.get("When") or "",
                    "order": props.get("Order"), "stops": stops})
    out.sort(key=lambda c: (c["order"] if isinstance(c["order"], (int, float)) else 1e9, c["name"]))
    return out


# ── Booking, if a night opens up ─────────────────────────────────────────────

_RESERVABLE = re.compile(r"opentable|reserv|\btock\b|resy|covermanager", re.I)
_WALK_IN_ONLY = re.compile(r"walk[- ]in only|no reservations", re.I)


def worth_booking(index: Index, planned: Set[str]) -> List[str]:
    """The spec's list: 🥇/🥈 places that take reservations, not in the plan,
    eating or drinking; the top twelve, "Book ahead" first, then by Score.

    Whether a place takes reservations is the Places "Walk-in" column where
    the research pass checked it ("Walk-in only" is out; "Book ahead" and
    "Either" are in). Where it says nothing ("Unknown" arrives as None), the
    old reading stands: Reserve, a booking link, or How to book saying so,
    and How to book not saying walk-in only.
    """
    found = []
    for pid, p in index.by_id.items():
        if pid in planned or p.get("tier") not in ("must", "worth") or p.get("type") not in EAT_DRINK:
            continue
        if (p.get("status") or "").lower() in DONE:
            continue
        walk_in = p.get("walk_in")
        if walk_in == "Walk-in only":
            continue
        if walk_in not in ("Book ahead", "Either"):
            how = p.get("how_to_book") or ""
            if _WALK_IN_ONLY.search(how) or not (p.get("reserve") or _RESERVABLE.search(how) or p.get("booking_link")):
                continue
        found.append(p)
    order = list(rating.GROUPS)
    found.sort(key=lambda p: (p.get("walk_in") != "Book ahead", -rating.score(p),
                              order.index(p.get("rec") or "research"), p["name"]))
    return [p["id"] for p in found[:WORTH_LIMIT]]


# ── All of it ────────────────────────────────────────────────────────────────

def build(days: List[Dict[str, Any]], places: Dict[str, Dict[str, Any]], today: date,
          rows: Optional[Dict[str, List[Dict[str, Any]]]] = None, trip_id: Optional[str] = None) -> Dict[str, Any]:
    """Annotate `days` in place and return the guide's own lists.

    Lists refer to places by id; `place_index` carries each place once, so a
    sheet opened from a crawl or a suggestion has everything it shows.
    """
    rows = rows or {}
    index = Index(places)
    stops = [s for d in days for s in d["stops"]]
    planned = {p["id"] for s in stops for p in s.get("places") or []}
    annotate_days(days, index, planned, trip_days(rows.get("days") or [], trip_id))
    season = muertos(rows.get("muertos") or [], stops, index, today, trip_id)
    routes = crawls(rows.get("crawls") or [], rows.get("crawl_stops") or [], index)
    worth = worth_booking(index, planned)

    used: Set[str] = set(worth)
    used |= {f["place_id"] for d in days for f in d["also_near"]}
    used |= {pid for e in season for pid in e["place_ids"]}
    used |= {s["place_id"] for c in routes for s in c["stops"] if s["place_id"]}
    return {
        "muertos": season,
        "crawls": routes,
        "worth_booking": worth,
        "place_index": {pid: places[pid] for pid in sorted(used)},
    }
