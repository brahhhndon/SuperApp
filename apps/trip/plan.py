"""The trip as one payload: days, stops, and what needs doing.

Everything here is computed from the last successful sync and today's date. No
network, no model, so it is cheap enough to compute on every page load and
there is no stored "plan" to go stale beside the snapshot it came from.

Three things are worked out per stop:

  * **places** — the Places rows its `Place` relation points at. A stop such as
    "Nightcap: Bijou or Hugo" relates to more than one, and each is checked.
  * **open** — whether each place is open at the planned time (`hours.py`).
  * **booking** — how urgent booking it is (`booking.py`), from the most
    urgent of its places' windows.

And three lists are drawn from them: what to book, in order of urgency; what
looks wrong about the hours; and the days.
"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any, Dict, List, Optional

from apps.trip import booking, db, hours, rating, reminders, research, scope, stay, template, when
from apps.trip import config as trip_config
from apps.trip.checks import plan_checks
from apps.trip.sync import last
from core import availability

# Open-check outcomes worth surfacing, worst first. `research` is a problem
# found online that Notion's note did not show — listed after the ones Notion
# itself reveals, because those are certain and this is one source's word.
PROBLEMS = ("closed", "outside", "not-listed", "conflict", "research")


def _coords(location: Any) -> Dict[str, Any]:
    """A Notion `place` value as what a map link needs.

    Shapes from developers.notion.com: `{lat, lon, name, address,
    google_place_id}`. The place id is what makes a directions link land on
    the business rather than on a point beside it.
    """
    if not isinstance(location, dict):
        return {"lat": None, "lon": None, "address": None, "google_place_id": None}
    def num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None
    return {"lat": num(location.get("lat")), "lon": num(location.get("lon")),
            "address": location.get("address") or None,
            "google_place_id": location.get("google_place_id") or None}


def unescape(value: Any) -> Any:
    """Notion text as a person wrote it: the research writes prices through a
    Markdown layer that sometimes leaves "\\$" behind ("MX\\$500"). The app
    guide says to strip it wherever text is shown. Strings inside lists and
    dicts are cleaned too; other values pass through."""
    if isinstance(value, str):
        return value.replace("\\$", "$")
    if isinstance(value, list):
        return [unescape(v) for v in value]
    if isinstance(value, dict):
        return {k: unescape(v) for k, v in value.items()}
    return value


_MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8,
           "sep": 9, "oct": 10, "nov": 11, "dec": 12}
_MONTH_DAY_RE = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})\b", re.I)


def closed_days(text: Any) -> List[str]:
    """"Closed Mon Oct 26, Mon Nov 2 (regular hours)" -> ["10-26", "11-02"].

    Month and day only: the column names trip days, and the year is the
    trip's. Anything else ("Open every trip day", "Hours unknown") is none.
    """
    if not isinstance(text, str) or not text.lower().startswith("closed"):
        return []
    head = text.split("(")[0]
    return ["{:02d}-{:02d}".format(_MONTHS[m.group(1).lower()[:3]], int(m.group(2)))
            for m in _MONTH_DAY_RE.finditer(head)]


def _date_only(value: Any) -> Optional[str]:
    return ((value or {}).get("start") or "")[:10] or None if isinstance(value, dict) else None


def place_view(page_id: str, props: Dict[str, Any], url: Optional[str]) -> Dict[str, Any]:
    """One Places row as the screen uses it. Shared with `nearby.py`.

    With its rating worked out once here (`rating.py`), so the plan, the map
    and the explorer show the same tier and the same friends for a place.
    """
    view = _fields(page_id, unescape(props), url)
    backing = rating.endorsement(view)
    view.update({
        "tier": rating.tier(view),
        "standout": rating.standout(view),
        "kind": rating.kind_of(view["type"]),
        "rec": backing["group"],
        "lists": backing["lists"],
    })
    return view


def _fields(page_id: str, props: Dict[str, Any], url: Optional[str]) -> Dict[str, Any]:
    return {
        "id": page_id,
        "url": url,
        "name": props.get("Name") or "",
        "type": props.get("Type"),
        "zone": props.get("Zone"),
        "neighborhood": props.get("Neighborhood") or "",
        "priority": props.get("Priority"),
        "pick": props.get("Pick"),
        "signals": props.get("Signals") or [],
        "tags": props.get("Tags") or [],
        "status": props.get("Status"),
        "hours": props.get("Hours") or "",
        "how_to_book": props.get("How to book") or "",
        "reserve": bool(props.get("Reserve")),
        "accolades": props.get("Accolades") or "",
        "notes": props.get("Notes") or "",
        # What the friends who know the city said, in their words. The most
        # useful sentence on a phone at the door, and why this is more than a map.
        "friends": [{"who": who, "said": props.get(who)} for who in rating.friends()
                    if (props.get(who) or "").strip()],
        "from": props.get("From") or [],
        "score": props.get("Score"),
        "walk_min": props.get("Walk (min)"),
        "km": props.get("Km"),
        "categories": props.get("Categories") or [],
        "shortlists": props.get("Lists") or [],
        "website": props.get("Website") or None,
        "phone": props.get("Phone") or None,
        "instagram": props.get("Instagram") or None,
        "booking_link": props.get("Booking link") or None,
        # Check now: whether this place's booking link can be asked what is
        # open (Resy, or OpenTable through Apify), and the latest answer.
        "live_check": availability.supported(props.get("Booking link")),
        "last_check": props.get("Last check") or "",
        "google_maps": props.get("Google Maps") or None,
        "rating": props.get("Google rating"),
        "reviews": props.get("Review count"),
        "price": props.get("Price") or None,
        "review_summary": props.get("Review summary") or "",
        "platform": props.get("Platform") or None,
        # Filled by the research pass of 2026-10-21 (Cowork), read-only here:
        # the app never writes these six. "Unknown" is the same as empty.
        "payment": _known(props.get("Payment")),
        "walk_in": _known(props.get("Walk-in")),
        "order_this": props.get("Order this") or "",
        # Free text for Oct 31 – Nov 2; never parsed as Hours. Empty is
        # "unconfirmed", not "regular hours".
        "holiday_hours": props.get("Holiday hours") or "",
        "verified": ((props.get("Verified") or {}).get("start") or "")[:10] or None,
        "verify_notes": props.get("Verify notes") or "",
        # The research pass of 2026-10-22, read-only like the six above.
        # Closed on trip days is a sentence; `closed_days` is the dates in it.
        "closed_on_trip_days": props.get("Closed on trip days") or "",
        "closed_days": closed_days(props.get("Closed on trip days")),
        "open_late": bool(props.get("Open late")),
        "good_for": props.get("Good for") or [],
        "michelin": props.get("Michelin 2026") or [],
        "fifty_best": props.get("50 Best 2026") or "",
        "price_pp": props.get("Price per person") or "",
        "dress_code": props.get("Dress code") or "",
        "reservation_window": props.get("Reservation window") or "",
        "typical_wait": props.get("Typical wait") or "",
        **_coords(props.get("Location")),
    }



def _known(choice: Any) -> Optional[str]:
    return None if not choice or choice == "Unknown" else choice


_place = place_view

# The Hours check column leads with one of five marks (app guide).
_MARKS = (("✅", "open"), ("⚠️", "warning"), ("⚠", "warning"), ("⛔", "closed"), ("❔", "unknown"),
          ("—", "none"))


def hours_mark(text: Any) -> Optional[Dict[str, str]]:
    """"⚠️ Closes 16:30 but planned ~18:00" -> {state: warning, text: "Closes…"}."""
    text = (text or "").strip() if isinstance(text, str) else ""
    if not text:
        return None
    for mark, state in _MARKS:
        if text.startswith(mark):
            return {"state": state, "text": text[len(mark):].lstrip(" \ufe0f")}
    return {"state": "unknown", "text": text}


def _deadline(value: Any, trip_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """A Notion date as a deadline on the trip's clock: its day, and its
    minute when it has a time. Notion stores a time in UTC (when.py)."""
    on, minute, _ = when.span(value, trip_id)
    if on is None:
        return None
    return {"date": on.isoformat(), "minute": minute}


def in_order(stops: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Each day in the Itinerary's own Order.

    For a while the Order column stopped matching the clock as bookings landed
    (Tuesday's Rosetta lunch at 14:45 was order 7, Baltra at 19:30 order 5),
    and the days were sorted by clock time instead. Order was fixed in Notion
    on 2026-10-22, and the app guide says to sort by it: it is the sequence a
    person wrote, where the clock is often a guess from words like "Late
    lunch after landing". A stop with no Order goes last, by its time.
    """
    def key(s: Dict[str, Any]):
        has = s["order"] is not None
        return (s["date"] or "9999", not has, s["order"] if has else 0,
                s["starts"] if s["starts"] is not None else 1e9, s["name"])
    return sorted(stops, key=key)


def _load(conn, trip_id: Optional[str] = None) -> Dict[str, List[Dict[str, Any]]]:
    # Every source the snapshot holds for this trip — the guide's four as well
    # as the two the plan is built from — each a list, empty when never read.
    out: Dict[str, List[Dict[str, Any]]] = {"itinerary": [], "places": []}
    # `ORDER BY rowid`: the order the rows were written in, which an unscoped scan of the table always gave.
    for r in conn.execute("SELECT source, id, url, props FROM pages WHERE trip_id = ? ORDER BY rowid",
                          (scope.resolve(trip_id),)):
        out.setdefault(r["source"], []).append({"id": r["id"], "url": r["url"],
                                                "props": unescape(json.loads(r["props"]))})
    return out


def _muertos(cfg, start: Optional[str], end: Optional[str]) -> bool:
    try:
        return cfg.muertos_season(date.fromisoformat(start[:10]) if start else None,
                                  date.fromisoformat(end[:10]) if end else None)
    except ValueError:
        return bool(cfg.is_default)


def wants_booking(stop: Dict[str, Any], today: date) -> bool:
    """Whether a stop belongs on the Book tab. One whose Booking is blank, at places that say
    nothing about booking (a flight, a coffee), counted as something still to book."""
    status = stop["booking"]["status"]
    if status in ("booked", "none-needed", "cancelled"):
        return False
    if status != "unknown":
        return True
    if stop["date"] and stop["date"] < today.isoformat():
        return False
    return bool((stop["booking_state"] or "").strip() or stop["reservation"]["status"]
                or any(p["reserve"] or p["how_to_book"].strip() for p in stop["places"]))


def still_a_problem(stop: Dict[str, Any], place: Dict[str, Any], finding: Dict[str, Any]) -> str:
    """What the hours found online mean for this stop on the day it has now, or "". The finding was
    made for the days planned then: "closed that day" followed a stop moved to an open day."""
    time_text = "{:02d}:{:02d}".format(stop["starts"] // 60, stop["starts"] % 60) if stop["exact"] else stop["time"]
    status, why = research.compare(place.get("hours") or "", finding.get("found") or "", [
        {"date": date.fromisoformat(stop["date"]), "time": time_text, "stop": stop["name"]}])
    if status == "unreadable":
        return finding["detail"].get("why") or "an online source disagrees"
    return why if status == "problem" else ""


def build(today: Optional[date] = None, conn=None, trip_id: Optional[str] = None) -> Dict[str, Any]:
    """The plan of one trip (Mexico City's when none is named)."""
    trip = scope.resolve(trip_id)
    today = today or when.now(trip).date()
    own = conn is None
    conn = conn or db.connect()
    try:
        # The trip's own zone, meal times and pin (config.py), read through this connection.
        cfg = trip_config.get(trip, conn)
        syncs = last(conn, trip)
        if not syncs["last_success"]:
            return {"synced": False, "sync": syncs, "today": today.isoformat()}
        rows = _load(conn, trip)
        found = research.latest_findings(conn, trip)
        created = conn.execute("SELECT value FROM settings WHERE key = ?",
                               (scope.setting_key("created_stops", trip),)).fetchone()
        added_here = set(json.loads(created["value"])) if created else set()
        made = conn.execute("SELECT value FROM settings WHERE key = ?",
                            (scope.setting_key("created_places", trip),)).fetchone()
        places_added_here = set(json.loads(made["value"])) if made else set()
        # The trip's own dates, for a trip with no stops yet (an empty plan still has its days).
        row = conn.execute("SELECT name, start_date, end_date, city, where_ FROM trips WHERE id = ?", (trip,)).fetchone()
        trip_row = {"name": row["name"], "start": row["start_date"], "end": row["end_date"],
                    "city": row["where_"] or row["city"]} if row else {}
    finally:
        if own:
            conn.close()

    places = {p["id"]: _place(p["id"], p["props"], p["url"]) for p in rows["places"]}
    for pid in places_added_here:
        # Only where it is true, so a trip with none keeps the payload it always had.
        if pid in places:
            places[pid]["added_here"] = True
    for pid, finding in found["hours"].items():
        if pid in places:
            places[pid]["finding"] = finding

    stops: List[Dict[str, Any]] = []
    for row in rows["itinerary"]:
        props = row["props"]
        # The day and any time come from the Date, converted to the trip's
        # zone first — Notion stores times in UTC (see when.py). A time there
        # is structured and wins over the Time text; an end is the real length.
        on, begins, ends = when.span(props.get("Date"), trip)
        if begins is not None:
            window, exact = (begins, ends if ends else begins + 60), True
        else:
            window, exact = hours.stop_window(props.get("Time"), cfg.meals)
        linked = [places[i] for i in (props.get("Place") or []) if i in places]

        checks = []
        bookings = []
        for place in linked:
            schedule = hours.parse(place["hours"])
            open_check = (hours.check(schedule, on, window, exact) if on
                          else hours.Check("unknown", "no date on this stop"))
            checks.append({"place": place["name"], **open_check.as_dict()})
            win = booking.read_window(place["how_to_book"], place["hours"], props.get("Notes"))
            bookings.append((place["name"], booking.check(props.get("Booking"), on, win, today,
                                                          props.get("Confirmation"),
                                                          props.get("Reservation status"))))
        if not linked:
            win = booking.read_window(props.get("Notes"))
            bookings.append((None, booking.check(props.get("Booking"), on, win, today,
                                                 props.get("Confirmation"),
                                                 props.get("Reservation status"))))

        urgent = booking.most_urgent(b for _, b in bookings)
        urgent_place = next((name for name, b in bookings if b is urgent), None)

        stops.append({
            "id": row["id"],
            "url": row["url"],
            "name": props.get("Stop") or "",
            "date": on.isoformat() if on else None,
            "day": props.get("Day"),
            "time": props.get("Time") or "",
            "order": props.get("Order"),
            "kind": props.get("Kind"),
            "address": props.get("Address") or "",
            "link": props.get("Link"),
            "notes": props.get("Notes") or "",
            "cost": props.get("Cost") or "",
            "optional": bool(props.get("Optional")),
            # Minutes from midnight, so the phone can say "now" and "next"
            # against its own clock — which in Mexico City is not the server's.
            "starts": window[0] if window else None,
            "ends": window[1] if window else None,
            "exact": exact,
            "tickets": len(props.get("Tickets") or []),
            # Added from the app, so the app may take it back out (edits.py).
            "added_here": row["id"] in added_here,
            "booking_state": props.get("Booking"),
            "confirmation": props.get("Confirmation") or "",
            "categories": props.get("Categories") or [],
            # The reservation, field by field (Oct 18). Confirmation keeps the
            # whole note; these are what a booking card shows at the door.
            "reservation": {
                "status": props.get("Reservation status") or None,
                "number": props.get("Confirmation #") or "",
                "platform": props.get("Platform") or None,
                "party": props.get("Party size"),
                "name": props.get("Name on booking") or "",
                "deposit": props.get("Deposit") or "",
                "policy": props.get("Cancellation policy") or "",
                "contact": props.get("Booking contact") or "",
                "manage": props.get("Manage booking") or None,
                "cancel_by": _deadline(props.get("Cancel by"), trip),
                "reconfirm_by": _deadline(props.get("Reconfirm by"), trip),
            },
            # The research pass of 2026-10-22 (app guide), read-only.
            "who": props.get("Who") or [],
            "hours_check": hours_mark(props.get("Hours check")),
            "getting_there": props.get("Getting there") or "",
            "calendar_clash": (props.get("Calendar clash") or "").strip(),
            "setting": props.get("Indoor/outdoor") or None,
            "verified": _date_only(props.get("Verified")),
            "duration": props.get("Duration (min)"),
            "bring": [b.strip() for b in (props.get("Bring") or "").split(";") if b.strip()],
            "backup": props.get("Backup") or "",
            "places": linked,
            "open": checks,
            "booking": {**urgent.as_dict(), "place": urgent_place},
        })

    stops = in_order(stops)

    days: List[Dict[str, Any]] = []
    for stop in stops:
        key = stop["date"] or "undated"
        if not days or days[-1]["date"] != key:
            days.append({"date": key, "label": stop["day"] or key, "stops": []})
        days[-1]["stops"].append(stop)
    # Every day of the trip, with or without a stop on it: the plan is added to from its days. The trip's own
    # dates, stretched by a stop just outside them (trips.span); a stop far outside keeps its own day only.
    from apps.trip import trips

    dated = [s["date"] for s in stops if s["date"]]
    start, end = trips.span(trip_row.get("start") or None, trip_row.get("end") or None, dated)
    if trip_row.get("start") and trip_row.get("end"):
        try:
            whole = [d.isoformat() for d in template.days_between(date.fromisoformat(start), date.fromisoformat(end))]
        except ValueError:                              # longer than the app plans: the days that have stops
            whole = []
        have = {d["date"] for d in days}
        days += [{"date": d, "label": template.day_label(date.fromisoformat(d)), "stops": []}
                 for d in whole if d not in have]
        days.sort(key=lambda d: (d["date"] == "undated", d["date"]))
    to_book = sorted(
        (s for s in stops if wants_booking(s, today)),
        key=lambda s: (s["booking"]["rank"], s["date"] or "9999", s["booking"]["by"] or ""),
    )
    issues = []
    for s in stops:
        for check in s["open"]:
            place = next((p for p in s["places"] if p["name"] == check["place"]), {})
            finding = place.get("finding")
            base = {"stop": s["name"], "stop_id": s["id"], "date": s["date"], "day": s["day"],
                    "time": s["time"], "finding": finding}
            if check["status"] in PROBLEMS:
                issues.append({**base, **check})
            elif finding and finding["status"] == "problem" and s["date"] and s["date"] >= today.isoformat():
                why = still_a_problem(s, place, finding)
                if why:
                    issues.append({**base, "place": check["place"], "status": "research", "detail": why})
    issues.sort(key=lambda i: (PROBLEMS.index(i["status"]), i["date"] or ""))
    contradictions = plan_checks(stops)

    upcoming = reminders.collect(stops, today)

    # Headlines, warnings, what else is near each day, the season and the
    # crawls (guide.py). Imported here: guide reaches plan through nearby.
    from apps.trip import guide

    extra = guide.build([d for d in days if d["date"] != "undated"], places, today, rows, trip)
    for d in days:
        d.setdefault("title", "")
        d.setdefault("warnings", [])
        d.setdefault("also_near", [])

    success = syncs["last_success"]
    return {
        "synced": True,
        "today": today.isoformat(),
        "sync": syncs,
        "trip": {
            "name": success.get("trip_name") or (trip_row.get("name") if not stops else None) or "Trip",
            "start": start,
            "end": end,
            "days_until": (date.fromisoformat(start) - today).days if start else None,
            # The phone works out "now" in this zone, not its own.
            "timezone": cfg.timezone,
            # Where we're staying (stay.py): the address, and the home pin.
            "stay": stay.with_pin(success.get("stay"), trip),
        },
        "counts": {
            "stops": len(stops),
            "places": len(places),
            "booked": sum(1 for s in stops if s["booking"]["status"] == "booked"),
            "to_book": len(to_book),
            "issues": len(issues),
        },
        "to_book": to_book,
        "issues": issues,
        # Itinerary fields that contradict each other (checks.py); read-only.
        "plan_checks": contradictions,
        "days": days,
        "reminders": upcoming,
        "events": found["events"],
        "guide": extra,
        # What the trip's own money and map are (config.py): the web reads these, not Mexico City's.
        # `map_city` ends a maps search of a place: where the trip is, in words, and None when nothing says (`city`
        # then falls back to the trip's name, which no map knows).
        "config": {"city": cfg.city, "map_city": cfg.local_city if cfg.is_default else trip_row.get("city"), "timezone": cfg.timezone, "currency": cfg.currency,
                   "currency_word": cfg.currency_word, "currency_symbol": cfg.currency_symbol,
                   "fx_quote": cfg.fx_quote, "home": {"lat": cfg.home[0], "lon": cfg.home[1], "label": cfg.home_label},
                   "is_default": cfg.is_default,
                   # What the trip's language and country call for (country.py): the menu reader, the driver
                   # card and the Day of the Dead notes follow `language` and `country`, not `is_default`;
                   # units, the emergency number and the plug are shown as the trip's essentials.
                   "language": cfg.language, "country": cfg.country, "units": cfg.units,
                   "emergency": cfg.emergency, "plug": cfg.plug,
                   # The friends whose lists the places carry (TRIP_FRIENDS), the lead first.
                   "friends": list(rating.friends()),
                   # Día de Muertos is this trip's (Mexico, Oct 31 to Nov 2): the Muertos tab is shown for it.
                   # Judged on the trip's own dates (Travel Plans), else the span of its stops.
                   "muertos": _muertos(cfg, trip_row.get("start") or start, trip_row.get("end") or end)},
    }
