"""The phone's Home: one live line per section, and one thing up next.

docs/specs/navigation-and-objects.md, "Home". On a phone the app opens here
instead of on a section, and Home replaces the dock as the way between them.

Each tile is worded the way Apple asks widgets to be (HIG, Widgets, "Best
practices"): timely content rather than a copy of the app's icon, content that
changes through the day, and a tap that lands where the line points rather
than at the section's front. A tile with nothing to say still appears, dimmer
(`quiet`), because a tile that comes and goes is a control that moves (NN/g);
the trip's tile is there between trips too, as the owner asked (2026-10-26).

The hero is one card, the one thing the screen leads with (Material 3
Expressive: emphasis on one element per screen). During a trip it is the next
stop, the way a Live Activity follows something with a start and an end.

Pure: main.py gathers the facts, since it is the only file that may reach
every section, and this file words them. The wording is tested without a
database (server/tests/test_home.py).
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import quote

from apps.trip.booking import OFF
from core.clock import minutes, twelve_hour
from server.attention import link_of

WEEK = 7


def tile(line: str, href: str, more: str = "", quiet: bool = False) -> Dict[str, Any]:
    return {"line": line, "more": more, "href": href, "quiet": quiet}


def plural(n: int, one: str, many: Optional[str] = None) -> str:
    return "{} {}".format(n, one if n == 1 else (many or one + "s"))


def short_date(on: date) -> str:
    return "{} {}".format(on.strftime("%b"), on.day)


def when_label(on: date, today: date, evening: bool = False) -> str:
    """Tonight / Tomorrow / Thu / Nov 12: as near as the thing is."""
    days = (on - today).days
    if days == 0:
        return "Tonight" if evening else "Today"
    if days == 1:
        return "Tomorrow"
    if 1 < days < WEEK:
        return on.strftime("%a")
    return short_date(on)


def clock(text: Optional[str]) -> str:
    """Any time a section stored, as the app writes one: "19:30", "7:30 PM"
    and "8pm" all become "7:30pm" or "8:00pm"."""
    return twelve_hour(text) or ""


def _iso(value: Any) -> Optional[date]:
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _join(*parts: Optional[str]) -> str:
    return " · ".join(p for p in parts if p)


# ── Trip ─────────────────────────────────────────────────────────────────────


def trip_phase(built: Dict[str, Any], today: date) -> str:
    """none | upcoming | active | past."""
    trip = (built or {}).get("trip") or {}
    start, end = _iso(trip.get("start")), _iso(trip.get("end"))
    if not built or not built.get("synced") or not start:
        return "none"
    if today < start:
        return "upcoming"
    if end and today > end:
        return "past"
    return "active"


def trip_day(built: Dict[str, Any], today: date) -> Dict[str, Any]:
    """Day N of M, and today's stops."""
    trip = built["trip"]
    start, end = _iso(trip["start"]), _iso(trip.get("end")) or _iso(trip["start"])
    found = next((d for d in built.get("days") or [] if d.get("date") == today.isoformat()), {})
    return {
        "n": (today - start).days + 1,
        "of": (end - start).days + 1,
        "title": found.get("title") or "",
        "stops": found.get("stops") or [],
    }


def happening(stops: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The day's stops less the canceled and sold-out ones, as alerts, the
    digest and the calendar already read them (apps/trip/booking.py)."""
    return [s for s in stops if (s.get("booking") or {}).get("status") not in OFF]


def _ends(stop: Dict[str, Any]) -> int:
    return stop["ends"] if stop.get("ends") is not None else stop["starts"] + 60


def running_late(built: Dict[str, Any], today: date) -> List[Dict[str, Any]]:
    """Last night's stops that run past midnight, on today's clock (a bar from 11pm to
    2am starts at -60 and ends at 120). They were yesterday's, so at 12:00am the bar you
    were in left the card (review, Dec 24 2026)."""
    was = (today - timedelta(days=1)).isoformat()
    found = next((d for d in built.get("days") or [] if d.get("date") == was), {})
    return [dict(s, starts=s["starts"] - 1440, ends=_ends(s) - 1440) for s in found.get("stops") or []
            if s.get("starts") is not None and _ends(s) > 1440]


def now_and_next(stops: List[Dict[str, Any]], minute: int):
    """(now, next, after), the Trip screen's own rule (nowAndNext in
    web/src/sections/trip/lib.js) so the two never disagree: by the clock,
    not Notion's Order; a stop is "now" until it ends (an hour when the
    Time column gives no end); a planned stop is "next" before an optional
    one. Past the last clock, the first untimed stop after it ("Dinner",
    "Late") is next, rather than calling the day done. `after` is what
    follows next, for the card's "Then" line."""
    live = happening(stops)
    timed = [s for s in live if s.get("starts") is not None]
    current = [s for s in timed if s["starts"] <= minute < _ends(s)]
    now = max(current, key=lambda s: s["starts"]) if current else None
    later = sorted((s for s in timed if s["starts"] > minute and s is not now), key=lambda s: s["starts"])
    nxt = next((s for s in later if not s.get("optional")), later[0] if later else None)

    def untimed_after(anchor: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        start = live.index(anchor) + 1 if anchor in live else 0
        return next((s for s in live[start:] if s.get("starts") is None), None)

    if nxt is None:
        passed = [s for s in timed if s["starts"] <= minute]
        nxt = untimed_after(now or (max(passed, key=lambda s: s["starts"]) if passed else None))
    if nxt is None:
        return now, None, None
    rest = [s for s in later if s is not nxt]
    return now, nxt, rest[0] if rest else untimed_after(nxt)


def next_stop(stops: List[Dict[str, Any]], minute: int) -> Optional[Dict[str, Any]]:
    return now_and_next(stops, minute)[1]


def _first_tomorrow(built: Dict[str, Any], today: date) -> Optional[Dict[str, Any]]:
    """Tomorrow's first stop by the clock (planned before optional), if the
    trip goes on tomorrow."""
    tomorrow = (today + timedelta(days=1)).isoformat()
    day = next((d for d in built.get("days") or [] if d.get("date") == tomorrow), None)
    return now_and_next((day or {}).get("stops") or [], -1)[1] if day else None


_TWELVE = re.compile(r"(\d{1,2})(?::(\d{2}))?\s*([AaPp])\.?[Mm]")
_TWENTY_FOUR = re.compile(r"^\s*(\d{1,2}):(\d{2})\b")


def start_minutes(text: Any) -> Optional[int]:
    """Minutes past midnight from "7:30pm", "7:30 PM" or "19:30" (Today.jsx's
    startMinutes), or None."""
    text = str(text or "")
    m = _TWELVE.search(text)
    if m:
        hour = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0)
        return hour * 60 + int(m.group(2) or 0)
    m = _TWENTY_FOUR.match(text)
    if m and int(m.group(1)) <= 23 and int(m.group(2)) <= 59:
        return int(m.group(1)) * 60 + int(m.group(2))
    return None


def by_clock(rows: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Saved events by day, then by the clock, the ones with no time after. A
    saved event's time is the text its source gave, and SQL sorted that text:
    10pm came before 2pm."""
    def key(row: Dict[str, Any]):
        start = start_minutes(row.get("time"))
        return (str(row.get("date") or ""), start is None, start or 0, str(row.get("title") or ""))
    return sorted(rows, key=key)


EVENT_MINUTES = 180                   # a saved event with no end is taken as three hours
DINNER_MINUTES = 105                  # a table or a meal, as Today.jsx's overlapNote
DINNER_AT = 19 * 60                   # where a dinner with no time stands among the day's timed plans
EVENING = 17 * 60                     # a table from here on is "Tonight"


def _still_on(event: Dict[str, Any], today: date, minute: int) -> bool:
    """Not one of today's that has finished."""
    start = start_minutes(event.get("time"))
    return event.get("date") != today.isoformat() or start is None or minute < start + EVENT_MINUTES


def until(starts: Optional[int], minute: int) -> str:
    """"in 40 min" / "in 2 hr 5 min" while it is under three hours away; "now"
    in its first minute; nothing further out or with no clock."""
    if starts is None or starts < minute:
        return ""
    gap = starts - minute
    if gap == 0:
        return "now"
    if gap >= 180:
        return ""
    hours, mins = divmod(gap, 60)
    if not hours:
        return "in {} min".format(mins)
    return "in {} hr {} min".format(hours, mins) if mins else "in {} hr".format(hours)


def _stop_place(stop: Dict[str, Any]) -> str:
    places = stop.get("places") or []
    return (places[0].get("name") or "") if places else ""


def _stop_time(stop: Dict[str, Any]) -> str:
    if stop.get("starts") is not None:
        return minutes(stop["starts"])
    return clock(stop.get("time"))


def trip_tile(built: Dict[str, Any], today: date, minute: int,
              weather: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    phase = trip_phase(built, today)
    href = "/trip#plan"
    if phase == "none":
        if built and built.get("synced"):
            return tile((built.get("trip") or {}).get("name") or "Trip", href, "No dates yet", quiet=True)
        if built and built.get("no_trip"):
            # No current trip (the last one is over, none is planned): the tile stays (it is always
            # there, 2026-10-26) and says so quietly, with the way to the trips list.
            return tile("No trip planned", "/trip", "Trips live in Notion's Travel Plans", quiet=True)
        return tile("No trip synced", "/trip", "Plans come from Notion", quiet=True)

    trip = built["trip"]
    name = trip.get("name") or "Trip"
    counts = built.get("counts") or {}
    to_book = counts.get("to_book") or 0

    if phase == "upcoming":
        days = (_iso(trip["start"]) - today).days
        line = "{} tomorrow".format(name) if days == 1 else "{} in {}".format(name, plural(days, "day"))
        more = plural(to_book, "stop") + " to book" if to_book else plural(counts.get("booked") or 0, "booking") + " made"
        return tile(line, href, more)

    if phase == "past":
        return tile(name, "/trip", "Ended " + short_date(_iso(trip.get("end") or trip["start"])), quiet=True)

    day = trip_day(built, today)
    ahead = [s for s in happening(day["stops"]) if s.get("starts") is None or _ends(s) > minute]
    more = (plural(len(ahead), "stop") + " left today") if ahead else "Done for today"
    if to_book:
        more = _join(more, "{} to book".format(to_book))
    out = tile("Day {} of {}".format(day["n"], day["of"]), href, more)
    low = (weather or {}).get("low") if isinstance(weather, dict) else None
    high = (weather or {}).get("high") if isinstance(weather, dict) else None
    if low is None:
        low = day.get("low")
    if high is None:
        high = day.get("high")
    if isinstance(low, (int, float)) and isinstance(high, (int, float)):
        out["weather_low"] = round(float(low))
        out["weather_high"] = round(float(high))
    return out


# ── The other sections ───────────────────────────────────────────────────────


def today_tile(attention: Optional[Dict[str, Any]], review_due: bool = False) -> Dict[str, Any]:
    counts = (attention or {}).get("counts") or {}
    now, today = counts.get("now") or 0, counts.get("today") or 0
    if now:
        line = "1 thing needs you now" if now == 1 else "{} things need you now".format(now)
        return tile(line, "/today", "{} more today".format(today) if today else "")
    # The weekly check-in (server/review.py), after anything that needs you now.
    if review_due:
        return tile("Weekly check-in ready", "/review", "Your money this week")
    if today:
        return tile(plural(today, "thing") + " for today", "/today")
    return tile("Nothing needs you", "/today", "See the whole day", quiet=True)


# A tile never repeats the hero (Apple: show what is not already in front of
# you). When the hero is tonight's table, meal or event, that section's tile
# moves on to the next one, and counts the hero's in its total.


NEEDS_OPEN = "/today?needs=1"        # Today with the bell's list open (web/src/shared/Bell.jsx)


def releases(attention: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Today's table releases for starred restaurants, from Needs-you."""
    return [i for i in (attention or {}).get("items") or []
            if i.get("section") == "dining" and str(i.get("id", "")).startswith("drop:")]


def dining_tile(nights: Iterable[Dict[str, Any]], today: date, total: Optional[int] = None,
                drops: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """`nights`: planned nights from today on, in date order, less the hero's.
    `drops`: today's table releases, which are the news when nothing is planned
    and a count under the plan when something is."""
    nights = [n for n in nights if n.get("status") != "cancelled"]
    drops = drops or []
    total = len(nights) if total is None else total
    if not nights:
        if drops:
            more = "{} more today".format(len(drops) - 1) if len(drops) > 1 else "Book from Date Night"
            return tile(drops[0].get("title") or "A table releases today", link_of(drops[0], "/dining#board"), more)
        if total:
            return tile("Nothing else planned", "/dining", "Find a free evening", quiet=True)
        return tile("No nights planned", "/dining", "Find a free evening", quiet=True)
    night = nights[0]
    line = _join(when_label(_iso(night["date"]), today, evening=True), night.get("name") or "Planned")
    more = _join(clock(night.get("time")), "confirmed" if night.get("status") == "confirmed" else "")
    if not more and drops:
        more = plural(len(drops), "release") + " today"
    return tile(line, "/dining", more or "{} planned".format(total))


def kitchen_tile(meals: Iterable[Dict[str, Any]], today: date, total: Optional[int] = None,
                 pantry_coverage: Optional[tuple] = None) -> Dict[str, Any]:
    """`meals`: planned meals from today to a week out, in date order, less the hero's."""
    meals = [m for m in meals if _iso(m.get("date"))]
    total = len(meals) if total is None else total
    if not meals:
        if total:
            out = tile("Nothing else planned", "/kitchen#week", "{} this week".format(total), quiet=True)
        else:
            out = tile("Nothing planned", "/kitchen#week", "Plan a night in", quiet=True)
    else:
        meal = meals[0]
        line = _join(when_label(_iso(meal["date"]), today, evening=True), meal.get("title") or "A meal")
        out = tile(line, "/kitchen#week", "{} this week".format(total))
    if pantry_coverage and len(pantry_coverage) == 2 and (pantry_coverage[1] or 0) > 0:
        out["pantry_matched"] = int(pantry_coverage[0])
        out["pantry_total"] = int(pantry_coverage[1])
    return out


def city_tile(saved: Iterable[Dict[str, Any]], today: date, total: Optional[int] = None) -> Dict[str, Any]:
    """`saved`: saved events from today to a week out, in date order, less the hero's."""
    saved = [s for s in saved if _iso(s.get("date"))]
    total = len(saved) if total is None else total
    if not saved:
        if total:
            return tile("Nothing else saved", "/city", "See what's on", quiet=True)
        return tile("Nothing saved", "/city", "See what's on", quiet=True)
    first = saved[0]
    line = _join(when_label(_iso(first["date"]), today), first.get("title") or "An event")
    more = _join(clock(first.get("time")), first.get("venue") or "")
    return tile(line, "/city", more or "{} this week".format(total))


def career_tile(stats: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    stats = stats or {}
    waiting = stats.get("to_review") or 0
    record = _join(plural(stats.get("achievements") or 0, "achievement"),
                   plural(stats.get("talks") or 0, "talk"))
    if waiting:
        return tile(plural(waiting, "claim") + " to review", "/career#history", record)
    return tile(record, "/career", "Up to date", quiet=True)


def money_tile(money: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Safe to spend and the next thing leaving (apps/money/safe.py), or how
    to start when no bank is connected. Private purchases never reach it:
    safe.py's lines are bills and statements, named by account."""
    if not money or not money.get("connected"):
        return tile("Connect a bank", "/money", "Safe to spend, bills and cards", quiet=True)
    amount = money.get("safe") or 0
    line = "${:,.0f} safe to spend".format(amount) if amount >= 0 else "Short before payday"
    # Not a private shop's charge, even unnamed: Home is outside Money, and
    # "A private purchase Sun" says that one exists (review, Nov 5).
    coming = next((x for x in money.get("leaving") or [] if not x.get("private")), None)
    more = ""
    if coming:
        on = _iso(coming.get("date"))
        more = "{} {}".format(coming.get("name") or "", on.strftime("%a") if on else "").strip()
    if money.get("short"):
        more = "${:,.0f} short on {}".format(money["short"], short_date(_iso(money["low"]["date"])))
    out = tile(line, "/money", more or "Nothing leaving before payday")
    # The checking balances under the figure that are old, as Money's own card names them (apps/money/freshness.py).
    old = [{"name": a["name"], "since": a["as_of"]} for a in money.get("checking") or [] if a.get("as_of")]
    if old:
        out["old_checking"] = old
    checking = float(money.get("checking_total") or 0)
    cushion = float(money.get("cushion") or 0)
    pool = max(0.0, checking - cushion)
    ratio = max(0.0, min(1.0, float(amount) / pool)) if pool > 0 else (1.0 if amount > 0 else 0.0)
    days_list = money.get("days") or []
    days_left = max(1, len(days_list) - 1) if len(days_list) > 1 else None
    pacing = {
        "ratio": round(ratio, 3),
        "days_left": days_left,
        "per_day": money.get("per_day"),
        "short": bool(money.get("short")),
    }
    raw_series = money.get("series")
    if isinstance(raw_series, list):
        clean_series = [
            {"date": p["date"], "balance": float(p["balance"])}
            for p in raw_series
            if isinstance(p, dict) and p.get("date") and isinstance(p.get("balance"), (int, float))
        ]
        if len(clean_series) >= 2:
            pacing["series"] = clean_series
    out["pacing"] = pacing
    return out


def _without(rows: List[Dict[str, Any]], shown: Dict[str, Any], kind: str, name: str,
             today: date) -> List[Dict[str, Any]]:
    """`rows` less the one the hero shows, if the hero is this section's."""
    if shown.get("kind") != kind:
        return rows
    for i, row in enumerate(rows):
        if row.get("date") == today.isoformat() and (row.get(name) or "") == shown.get("title"):
            return rows[:i] + rows[i + 1:]
    return rows


# ── The hero ─────────────────────────────────────────────────────────────────


def _day_plans(nights: List[Dict[str, Any]], meals: List[Dict[str, Any]], saved: List[Dict[str, Any]],
               iso: str) -> List[Dict[str, Any]]:
    """The day's own plans, each {card, starts, ends, timed}: its table, else its
    meal, and its saved events. A dinner with no time stands at DINNER_AT, so a
    noon show comes before it and a late one after; it never says "Now". An event
    with no time has no place on the clock (starts None)."""
    out: List[Dict[str, Any]] = []
    night = next((n for n in nights if n.get("date") == iso and n.get("status") != "cancelled"), None)
    at = start_minutes(night.get("time")) if night else None
    if night:
        # Never the night's notes: they hold confirmation numbers and plans,
        # and this card is also the Home Screen widget's (server/widgets.py).
        out.append({"card": {"kind": "dining", "label": "Today" if at is not None and at < EVENING else "Tonight",
                             "title": night.get("name") or "Planned", "time": clock(night.get("time")), "detail": "",
                             "href": "/dining", "section": "dining"},
                    "starts": DINNER_AT if at is None else at, "timed": at is not None, "lasts": DINNER_MINUTES})
    meal = next((m for m in meals if m.get("date") == iso), None)
    # A table at dinnertime is the dinner; one at lunch leaves the evening to the meal.
    if meal and (night is None or (at is not None and at + DINNER_MINUTES <= DINNER_AT)):
        # Straight to the recipe when the meal is one (Recipe Box opens
        # ?open=<id> as a sheet); a free-text meal has only the week to show.
        recipe = meal.get("recipeId")
        out.append({"card": {"kind": "kitchen", "label": "Tonight", "title": meal.get("title") or "A meal",
                             "time": "", "detail": "Cooking at home",
                             "href": "/kitchen?open={}".format(quote(str(recipe), safe="")) if recipe else "/kitchen#week",
                             "section": "kitchen"},
                    "starts": DINNER_AT, "timed": False, "lasts": DINNER_MINUTES})
    for event in saved:
        if event.get("date") != iso:
            continue
        at = start_minutes(event.get("time"))
        out.append({"card": {"kind": "city", "label": "Today", "title": event.get("title") or "An event",
                             "time": clock(event.get("time")), "detail": event.get("venue") or "",
                             "href": "/city", "section": "city"},
                    "starts": at, "timed": at is not None, "lasts": EVENT_MINUTES})
    return [{**p, "ends": None if p["starts"] is None else p["starts"] + p["lasts"]} for p in out]


def _day_hero(plans: List[Dict[str, Any]], minute: int) -> Optional[Dict[str, Any]]:
    """What comes next today, by the clock and as a trip's stops go (now_and_next):
    a plan under way is "Now" until it ends or the next one starts, with what
    follows under it. Then the next plan; then one with no time; then the dinner
    that is over, which stays for the rest of the evening.

    `changes` is the minute this card stops being the right one, for a screen
    left open (build() adds `changes_at`)."""
    on = [p for p in plans if p["starts"] is not None]
    under_way = [p for p in on if p["starts"] <= minute < p["ends"]]
    ahead = sorted((p for p in on if p["starts"] > minute), key=lambda p: p["starts"])
    now = max(under_way, key=lambda p: p["starts"]) if under_way else None
    plan = now or (ahead.pop(0) if ahead else None)
    if plan is None:
        plan = next((p for p in plans if p["starts"] is None), plans[0] if plans else None)
        return dict(plan["card"]) if plan else None
    out = dict(plan["card"])
    if now and now["timed"]:
        out["label"] = "Now"
    then = ahead[0]["card"] if ahead else None
    if then:
        out["then"] = _join(then["title"], then["time"])
        out["then_title"] = then["title"]
    out["changes"] = min([now["ends"]] + [p["starts"] for p in ahead[:1]]) if now else plan["starts"]
    return out


def hero(*, built: Dict[str, Any], today: date, minute: int, attention: Optional[Dict[str, Any]],
         nights: List[Dict[str, Any]], meals: List[Dict[str, Any]],
         saved: List[Dict[str, Any]]) -> Dict[str, Any]:
    """The one thing up next, in this order: the trip's next stop while it
    runs; something that needs you now; the day's own plans by the clock
    (_day_hero: a noon show, then dinner; the owner, 2027-01-01); the trip's
    countdown when it is under two weeks out; else a quiet card."""
    phase = trip_phase(built, today)
    if phase == "active":
        day = trip_day(built, today)
        # Less any already over, so "next" still follows today's own order.
        late = [s for s in running_late(built, today) if s["ends"] > minute]
        now, nxt, after = now_and_next(late + day["stops"], minute)
        stop = now or nxt
        if stop:
            out = {"kind": "trip", "label": "Now" if now else "Next", "title": stop.get("name") or "Stop",
                   "time": _stop_time(stop), "detail": _stop_place(stop),
                   "href": "/trip#plan", "section": "trip"}
            # As a Live Activity would: how long until it, and what comes
            # after. `soon` is the wording as of this answer; the phone counts
            # down itself from `starts` (build() adds `starts_at`).
            if not now:
                out["soon"] = until(stop.get("starts"), minute)
                out["starts"] = stop.get("starts")
            following = nxt if now else after
            if following:
                name, when = following.get("name") or "", _stop_time(following)
                out["then"] = _join(name, when if when.lower() != name.lower() else "")
            return out
        # Nothing left today: in the evening, what matters is tomorrow's start.
        first = _first_tomorrow(built, today)
        if first:
            return {"kind": "trip", "label": "Tomorrow", "title": first.get("name") or "Stop",
                    "time": _stop_time(first), "detail": _stop_place(first),
                    "href": "/trip#plan", "section": "trip"}
        return {"kind": "trip", "label": "Day {} of {}".format(day["n"], day["of"]),
                "title": "That's the day", "time": "", "detail": day["title"],
                "href": "/trip#plan", "section": "trip"}

    first_now = next((i for i in (attention or {}).get("items") or [] if i.get("level") == "now"), None)
    if first_now:
        return {"kind": "needs", "label": "Needs you", "title": first_now.get("title") or "",
                "time": "", "detail": first_now.get("detail") or "",
                # Its own page, or the open bell: "/today" is the page this card is already on.
                "href": link_of(first_now, NEEDS_OPEN),
                "section": first_now.get("section") or ""}

    plan = _day_hero(_day_plans(nights, meals, saved, today.isoformat()), minute)
    if plan:
        return plan

    if phase == "upcoming":
        trip = built["trip"]
        days = (_iso(trip["start"]) - today).days
        if days <= 14:
            return {"kind": "trip", "label": "Coming up", "title": trip.get("name") or "Trip",
                    "time": "", "detail": "Tomorrow" if days == 1 else "In {}".format(plural(days, "day")),
                    "href": "/trip", "section": "trip"}

    return {"kind": "none", "label": "Tonight", "title": "Nothing planned", "time": "",
            "detail": "", "href": "/today", "section": "", "quiet": True}


def build(*, today: date, minute: int, built: Dict[str, Any], attention: Optional[Dict[str, Any]],
          nights: List[Dict[str, Any]], meals: List[Dict[str, Any]], saved: List[Dict[str, Any]],
          career: Optional[Dict[str, Any]], errors: Optional[Dict[str, str]] = None,
          at: Optional[datetime] = None, review_due: bool = False,
          money: Optional[Dict[str, Any]] = None,
          pantry_coverage: Optional[tuple] = None,
          trip_weather: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The whole answer for `/api/home`. A section that could not be read
    still has its tile, saying so, rather than a line that looks like news.

    `at` is the moment answered for, in the zone `minute` is in. With it the
    answer says when it was true (`at`) and when the hero's stop starts
    (`hero.starts_at`), so a phone showing a saved copy on the Metro can
    count down itself and say how old the rest is, and when the day's next
    plan takes the card over (`hero.changes_at`), so an open screen asks again."""
    errors = dict(errors or {})
    total_saved = len(saved)
    saved = [s for s in saved if _still_on(s, today, minute)]
    lead = hero(built=built, today=today, minute=minute, attention=attention,
                nights=nights, meals=meals, saved=saved)
    live = [n for n in nights if n.get("status") != "cancelled"]
    other_meals = _without(meals, lead, "kitchen", "title", today)
    # The coverage is tonight's meal's: with that meal in the hero, the tile names
    # tomorrow's, and tonight's ring under it read as tomorrow's.
    if len(other_meals) != len(meals) or not any(m.get("date") == today.isoformat() for m in meals[:1]):
        pantry_coverage = None
    tiles = {
        "today": today_tile(attention, review_due),
        "trip": trip_tile(built, today, minute, weather=trip_weather),
        "dining": dining_tile(_without(live, lead, "dining", "name", today), today, len(live),
                              releases(attention)),
        "kitchen": kitchen_tile(other_meals, today, len(meals),
                                pantry_coverage=pantry_coverage),
        "city": city_tile(_without(saved, lead, "city", "title", today), today, total_saved),
        "career": career_tile(career),
        "money": money_tile(money),
    }
    for section in errors:
        if section in tiles:
            tiles[section] = tile("Couldn't load", tiles[section]["href"], "Open it to try again", quiet=True)
            tiles[section]["error"] = True
    phase = trip_phase(built, today)
    out = {
        "date": today.isoformat(),
        "trip": None,
        "hero": lead,
        "tiles": tiles,
    }
    if phase == "active":
        day = trip_day(built, today)
        out["trip"] = {"name": built["trip"].get("name") or "Trip", "n": day["n"], "of": day["of"]}
    if at is not None:
        out["at"] = at.replace(microsecond=0).isoformat()
        midnight = at.replace(hour=0, minute=0, second=0, microsecond=0)
        for key in ("starts", "changes"):
            if lead.get(key) is not None:
                lead[key + "_at"] = (midnight + timedelta(minutes=lead[key])).isoformat()
    if errors:
        out["errors"] = errors
    return out

