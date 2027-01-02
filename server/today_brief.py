"""The briefing that ends, the mode's lead card and the evening shutdown
(docs/specs/today.md: "Phone, top to bottom", "Brief generation", "Shutdown").

This is the phase-3 brief: deterministic cards in the slots the model will
fill in phase 4, built from the facts every screen already reads. No model.

  Top of mind (at most 3)   a card qualifies when it needs action today
                            (a table release, tonight's table not confirmed,
                            something Needs-you marks now or today), changes
                            a decision (a show that clashes with dinner, a
                            trip warning), or carries over (yesterday's
                            shutdown skipped)
  Looking ahead (at most 2) the one anticipation card ("Lisbon in 12 days")
                            and the next plan this week
  End card                  "That's it for today" and what tomorrow's brief
                            will look at

What a person told Today (server/today_store.py) is applied here: a card
done or dismissed today folds into "Done and dismissed"; one dismissed in the
last 7 days, or marked "Less like this", stays away; and every "Less like
this" on a kind of card ranks that kind lower for 30 days.

A surprise night is never in a card for the partner: her nights arrive as
seen.night_view draws them ("Busy", locked, no time and no place), and a
locked night makes no card at all, here or in tomorrow's preview.

Pure: main.py gathers the facts, this file words them, and
server/tests/test_today_brief.py tests the wording without a database.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, tzinfo
from typing import Any, Dict, List, Optional

from core.clock import minutes as clock_minutes
from server.attention import link_of
from server.brief import BUSY_BLOCKS
from server.home import DINNER_MINUTES, NEEDS_OPEN, OFF, clock, short_date, start_minutes, trip_phase, until, when_label

TOP = 3
AHEAD = 2
AHEAD_KINDS = ("anticipation", "plan-ahead")
URGENT = 95                   # the score of something that needs you now
DISMISS_DAYS = 7
LESS_DAYS = 30
LESS_PENALTY = 25
ANTICIPATION_DAYS = 30
ITEM_MINUTES = 60             # a stop or event with no end is an hour

THATS_IT = "That's it for today"
NOTHING = "Nothing needs you today."

def _cut(text: Any, size: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= size else text[:size - 1].rstrip() + "…"


def card(cid: str, kind: str, section: str, headline: str, *, why: str = "", facts: str = "",
         action: Optional[Dict[str, str]] = None, sources: Optional[List[Dict[str, str]]] = None,
         score: int = 0, slot: str = "top", primary: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """One card: headline ≤ 60, fact first; one why line ≤ 120; one action."""
    return {"id": cid, "kind": kind, "section": section, "slot": slot,
            "headline": _cut(headline, 60), "facts": facts, "why": _cut(why, 120),
            "action": action, "primary": primary, "sources": sources or [], "score": score, "state": "new"}


def _live_night(night: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    return night if night and night.get("status") != "cancelled" else None


# ── Today's items, by the clock ──────────────────────────────────────────────


def items(day: Dict[str, Any], drops: List[Dict[str, Any]], now: datetime) -> List[Dict[str, Any]]:
    """Everything fixed on the day, each {title, start, end, place, href,
    kind}, timed ones in clock order and the untimed after. Drops count as
    items: a release at 10:00am is a fixed thing in the morning."""
    out: List[Dict[str, Any]] = []
    trip = day.get("trip") or {}
    for stop in trip.get("stops") or []:
        # /api/day gives a stop's booking as its status alone, not the {status, ...} home.happening()
        # reads: calling that here failed on every day with a stop, and took Today's brief with it.
        if stop.get("booking") in OFF:
            continue
        start = stop.get("starts")
        out.append({"kind": "trip", "title": stop.get("name") or "A stop", "start": start,
                    "end": None if start is None else start + ITEM_MINUTES,
                    "place": stop.get("place") or stop.get("area") or "", "href": "/trip#plan"})
    night = _live_night((day.get("dining") or {}).get("planned"))
    if night and not night.get("locked"):
        start = start_minutes(night.get("time"))
        out.append({"kind": "dining", "title": "Dinner at {}".format(night.get("name") or "a restaurant"),
                    "start": start, "end": None if start is None else start + DINNER_MINUTES,
                    "place": night.get("name") or "", "href": "/dining"})
    elif night:
        out.append({"kind": "dining", "title": "Evening taken", "start": None, "end": None,
                    "place": "", "href": "/dining"})
    for meal in (day.get("kitchen") or {}).get("meals") or []:
        out.append({"kind": "kitchen", "title": "Cooking {}".format(meal.get("title") or "at home"),
                    "start": None, "end": None, "place": "", "href": "/kitchen#week"})
    for event in (day.get("city") or {}).get("saved") or []:
        start = start_minutes(event.get("time"))
        out.append({"kind": "city", "title": event.get("title") or "An event", "start": start,
                    "end": None if start is None else start + ITEM_MINUTES,
                    "place": event.get("venue") or "", "href": "/city"})
    for drop in drops:
        at = _at(drop.get("at"), now.tzinfo)
        start = _drop_minute(at, now.date())
        if at is None or start is None:
            continue
        out.append({"kind": "release", "title": drop.get("title") or "A table releases", "start": start,
                    "end": start, "place": "", "href": link_of(drop, "/dining#board")})
    timed = sorted((i for i in out if i["start"] is not None), key=lambda i: i["start"])
    return timed + [i for i in out if i["start"] is None]


def _at(value: Any, zone: Optional[tzinfo] = None) -> Optional[datetime]:
    """A moment, on `zone`'s clock when both it and the moment have one."""
    try:
        at = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return at.astimezone(zone) if zone is not None and at.tzinfo is not None else at


def _drop_minute(at: Optional[datetime], today: date) -> Optional[int]:
    """A release's minute of `today`. One in the hour after midnight is still
    tonight's (attention.dining_drops), so it is counted on: 12:00am is 1440,
    after everything else in the evening. None for another day's."""
    if at is None:
        return None
    minute = (at.date() - today).days * 1440 + at.hour * 60 + at.minute
    return minute if 0 <= minute < 1440 + 60 else None


def _drop_facts(value: Any, zone: Optional[tzinfo], minute: int, today: date) -> str:
    """A release's time and countdown on the clock Today is on: "10:00am · in
    40 min". Away from New York the title still says New York's time, so this
    one says whose it is: "3:00pm here · in 40 min"."""
    said, at = _at(value), _at(value, zone)
    start = _drop_minute(at, today)
    if said is None or at is None or start is None:
        return ""
    here = " here" if (said.hour, said.minute) != (at.hour, at.minute) else ""
    return _join(clock_minutes(start) + here, until(start, minute))


def last_item_end(found: List[Dict[str, Any]]) -> Optional[int]:
    """The minute the day's last plan ends, for Evening's "the day's last plan
    has passed"; None when that can't be known. A plan with no clock (dinner
    not yet given a time, a meal to cook, a stop with no hour) is still ahead,
    so any one of them means None, and Evening waits for 5:30pm. A drop is a
    moment, not a plan, and never ends the day by itself."""
    plans = [i for i in found if i.get("kind") != "release"]
    if any(i.get("start") is None for i in plans):
        return None
    ends = [i["end"] for i in plans if i.get("end") is not None]
    return max(ends) if ends else None


def next_item(found: List[Dict[str, Any]], minute: int) -> Optional[Dict[str, Any]]:
    """The next fixed item with a clock still ahead (or under way), with its
    countdown."""
    for item in found:
        if item["start"] is None:
            continue
        if item["start"] >= minute or (item.get("end") or item["start"]) > minute:
            return {**item, "time": clock_minutes(item["start"]), "countdown": until(item["start"], minute)}
    return None


def first_item(found: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """A day's first item: the earliest by the clock, else the first untimed."""
    if not found:
        return None
    item = found[0]
    return {**item, "time": clock_minutes(item["start"]) if item["start"] is not None else ""}


# ── The candidates ───────────────────────────────────────────────────────────


def _clash(night: Optional[Dict[str, Any]], saved: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """A saved show that starts during dinner (Today.jsx overlapNote's rule)."""
    if not night or night.get("locked"):
        return None
    dinner = start_minutes(night.get("time"))
    if dinner is None:
        return None
    for event in saved:
        at = start_minutes(event.get("time"))
        if at is not None and dinner - 30 <= at < dinner + DINNER_MINUTES:
            return event
    return None


def candidates(*, today: date, minute: int, day: Dict[str, Any], attention: Optional[Dict[str, Any]],
               built: Dict[str, Any], missing_today: Optional[Dict[str, Any]],
               upcoming_nights: List[Dict[str, Any]], upcoming_saved: List[Dict[str, Any]],
               shutdown_skipped: bool, zone: Optional[tzinfo] = None) -> List[Dict[str, Any]]:
    iso = today.isoformat()
    out: List[Dict[str, Any]] = []

    if shutdown_skipped:
        yesterday = today - timedelta(days=1)
        out.append(card("shutdown:{}".format(yesterday.isoformat()), "shutdown", "today",
                        "Yesterday ended without a wrap-up",
                        why="Tonight's dinner and tomorrow's first plan are checked in the evening wrap-up.",
                        action={"label": "Look at today", "href": "/today"}, score=100))

    for entry in (attention or {}).get("items") or []:
        eid = str(entry.get("id") or "")
        if not eid:
            continue
        if entry.get("section") == "dining" and eid.startswith("drop:"):
            out.append(card(eid, "release", "dining", entry.get("title") or "A table releases today",
                            why=entry.get("detail") or "", facts=_drop_facts(entry.get("at"), zone, minute, today),
                            action={"label": "Book", "href": link_of(entry, "/dining#board")},
                            sources=[{"label": "Date Night", "href": "/dining"}], score=90))
            continue
        if entry.get("level") not in ("now", "today"):
            continue
        link = next((a for a in entry.get("actions") or [] if a.get("href")), None)
        section = re.sub(r"[^a-z]", "", str(entry.get("section") or "today").lower()) or "today"
        out.append(card(eid, "needs-" + section, section, entry.get("title") or "Something needs you",
                        why=entry.get("detail") or "",
                        action={"label": link.get("label") or "Open", "href": link["href"]} if link else
                        {"label": "Open Needs you", "href": NEEDS_OPEN},
                        score=95 if entry.get("level") == "now" else 60))

    night = _live_night((day.get("dining") or {}).get("planned"))
    saved = (day.get("city") or {}).get("saved") or []
    clash = _clash(night, saved)
    if clash:
        out.append(card("clash:{}".format(iso), "clash", "city",
                        "{} clashes with dinner".format(clash.get("title") or "A show"),
                        why="{} starts at {}, during dinner at {} ({}).".format(
                            clash.get("title") or "It", clock(clash.get("time")), night.get("name") or "the table",
                            clock(night.get("time"))),
                        action={"label": "Open NYC Today", "href": "/city"},
                        sources=[{"label": "Date Night", "href": "/dining"}, {"label": "NYC Today", "href": "/city"}],
                        score=85))

    if night and not night.get("locked") and night.get("status") == "planned" and night.get("id") is not None:
        out.append(card("confirm:{}".format(night["id"]), "confirm", "dining",
                        "Tonight at {} isn't confirmed".format(night.get("name") or "the restaurant"),
                        why="It's still a plan: confirm it once the table is booked.",
                        facts=clock(night.get("time")),
                        action={"label": "Open Date Night", "href": "/dining"},
                        primary={"label": "Confirm", "op": "confirm-night", "night": night["id"]},
                        sources=[{"label": "Date Night", "href": "/dining"}], score=80))

    for warning in (day.get("trip") or {}).get("warnings") or []:
        key = re.sub(r"[^A-Za-z0-9]+", "-", str(warning)).strip("-").lower()[:60] or "warning"
        out.append(card("trip-warning:{}:{}".format(iso, key), "trip-warning", "trip", warning,
                        action={"label": "Open the trip", "href": "/trip#plan"}, score=75))

    shop = shopping_line(missing_today)
    if shop:
        out.append(card("shop:{}".format(iso), "shopping", "kitchen", shop["headline"], why=shop["why"],
                        action={"label": "Shopping list", "href": "/kitchen#week"},
                        sources=[{"label": "Recipe Box", "href": "/kitchen#week"}], score=70))

    # Looking ahead: the one anticipation card, then the next plan this week.
    if trip_phase(built, today) == "upcoming":
        trip = built.get("trip") or {}
        try:
            days = (date.fromisoformat(str(trip.get("start"))[:10]) - today).days
        except ValueError:
            days = None
        if days is not None and 0 < days <= ANTICIPATION_DAYS:
            to_book = ((built.get("counts") or {}).get("to_book")) or 0
            name = trip.get("name") or "The trip"
            out.append(card("trip-soon:{}".format(trip.get("start")), "anticipation", "trip",
                            "{} tomorrow".format(name) if days == 1 else "{} in {} days".format(name, days),
                            why="{} still to book.".format(_plural(to_book, "stop")) if to_book else "Everything is booked.",
                            action={"label": "Open the trip", "href": "/trip#plan"}, slot="ahead", score=50))
    nxt = next((n for n in upcoming_nights
                if str(n.get("date"))[:10] > iso and _live_night(n) and not n.get("locked")), None)
    if nxt:
        on = date.fromisoformat(str(nxt["date"])[:10])
        out.append(card("night:{}".format(nxt.get("id")), "plan-ahead", "dining",
                        "{}: {}".format(when_label(on, today, evening=True), nxt.get("name") or "Date night"),
                        facts=_join(clock(nxt.get("time")), "Confirmed" if nxt.get("status") == "confirmed" else "Not confirmed yet"),
                        action={"label": "Open Date Night", "href": "/dining"}, slot="ahead", score=40))
    event = next((s for s in upcoming_saved if str(s.get("date"))[:10] > iso), None)
    if event:
        on = date.fromisoformat(str(event["date"])[:10])
        out.append(card("event:{}:{}".format(event["date"], _slug(event.get("title"))), "plan-ahead", "city",
                        "{}: {}".format(when_label(on, today), event.get("title") or "An event"),
                        facts=_join(clock(event.get("time")), event.get("venue")),
                        action={"label": "Open NYC Today", "href": "/city"}, slot="ahead", score=30))
    return out


def _slug(text: Any) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", str(text or "")).strip("-").lower()[:40] or "event"


def _plural(n: int, one: str) -> str:
    return "{} {}{}".format(n, one, "" if n == 1 else "s")


def _join(*parts: Any) -> str:
    return " · ".join(str(p) for p in parts if p)


def shopping_line(missing: Optional[Dict[str, Any]]) -> Optional[Dict[str, str]]:
    """From the Recipe Box's shopping list for one day (kitchen planner.shopping_list)."""
    found = (missing or {}).get("items") or []
    if not found:
        return None
    meals = []
    for item in found:
        for meal in item.get("forMeals") or []:
            if meal not in meals:
                meals.append(meal)
    names = [i.get("item") or "" for i in found]
    return {"headline": "{} to buy for {}".format(_plural(len(found), "thing"), meals[0] if meals else "tonight"),
            "why": ", ".join(names[:3]) + (" and {} more".format(len(names) - 3) if len(names) > 3 else ""),
            "items": names}


# ── Feedback applied, and the slots filled ───────────────────────────────────


def triaged(cards: List[Dict[str, Any]], rows: List[Dict[str, Any]], today: date) -> Dict[str, Any]:
    """Fill the slots: {top, ahead, handled, total, handled_count, end}.

    A handled card keeps its slot for the day. The slots used to fill again
    behind each one, so a morning with nine things due was three cards, three
    times over, and "3 of 6 handled" went backwards: the brief is the one that
    ends. What was not shown is still in Needs you. One thing does get in after:
    something that needs you now."""
    iso = today.isoformat()
    today_rows = {r["card_id"]: r for r in rows if r["day"] == iso}
    hide_since = (today - timedelta(days=DISMISS_DAYS)).isoformat()
    less_since = (today - timedelta(days=LESS_DAYS)).isoformat()
    hidden = {r["card_id"] for r in rows if r["day"] != iso and (
        (r["action"] == "dismiss" and r["day"] >= hide_since) or (r["action"] == "less" and r["day"] >= less_since))}
    less_kinds: Dict[str, int] = {}
    for r in rows:
        if r["action"] == "less" and r["day"] >= less_since and r.get("kind"):
            less_kinds[r["kind"]] = less_kinds.get(r["kind"], 0) + 1

    live, handled = [], []
    for c in cards:
        row = today_rows.get(c["id"])
        if row is not None:
            handled.append({**c, "state": "done" if row["action"] == "done" else "dismissed",
                            "action_taken": row["action"], "reason": row.get("reason") or ""})
            continue
        if c["id"] in hidden:
            continue
        live.append({**c, "score": c["score"] - LESS_PENALTY * less_kinds.get(c["kind"], 0)})

    def used(slot: str) -> int:
        """Slots taken by what was handled today. A card that is gone since (a night
        confirmed is no longer unconfirmed) is counted by its kind."""
        shown = {c["id"] for c in cards}
        return sum(c["slot"] == slot for c in handled) + sum(
            (r.get("kind") in AHEAD_KINDS) == (slot == "ahead") for cid, r in today_rows.items() if cid not in shown)

    def best(slot: str, size: int) -> List[Dict[str, Any]]:
        ranked = sorted((c for c in live if c["slot"] == slot), key=lambda c: -c["score"])
        room = max(0, size - used(slot))
        return [c for i, c in enumerate(ranked[:size]) if i < room or c["id"] in urgent]

    urgent = {c["id"] for c in cards if c["score"] >= URGENT}
    top, ahead = best("top", TOP), best("ahead", AHEAD)
    # The anticipation card is the one allowed: at most one per brief.
    seen_anticipation = False
    kept = []
    for c in ahead:
        if c["kind"] == "anticipation":
            if seen_anticipation:
                continue
            seen_anticipation = True
        kept.append(c)
    total = len(top) + len(kept) + len(handled)
    return {"top": top, "ahead": kept, "handled": handled, "total": total, "handled_count": len(handled),
            "empty": NOTHING if not top and not kept and not handled else ""}


# ── The end card and tomorrow ────────────────────────────────────────────────


def tomorrow_preview(tomorrow: Optional[Dict[str, Any]], on: date) -> Dict[str, Any]:
    """What tomorrow's brief will look at, a line each."""
    lines: List[str] = []
    tomorrow = tomorrow or {}
    trip = tomorrow.get("trip") or {}
    if trip.get("stops"):
        lines.append("{}{}".format(trip.get("name") or "The trip",
                                   ": " + trip["title"] if trip.get("title") else ""))
    night = _live_night((tomorrow.get("dining") or {}).get("planned"))
    if night and night.get("locked"):
        lines.append("Evening taken")
    elif night:
        when = clock(night.get("time"))
        lines.append("Dinner {}at {}".format(when + " " if when else "", night.get("name") or "a restaurant"))
    else:
        meal = next(iter((tomorrow.get("kitchen") or {}).get("meals") or []), None)
        if meal:
            lines.append("Cooking {}".format(meal.get("title") or "at home"))
        if ((tomorrow.get("dining") or {}).get("block") or {}).get("type") in BUSY_BLOCKS:
            lines.append("Busy in the evening")             # that it is, never what it is (server/brief.py)
    for event in (tomorrow.get("city") or {}).get("saved") or []:
        lines.append(_join(event.get("title") or "An event", clock(event.get("time"))))
    return {"title": THATS_IT, "label": "Tomorrow, {} {}".format(on.strftime("%a"), short_date(on)),
            "lines": lines or ["Nothing planned here yet"]}


def lead(mode: str, *, now: datetime, today_items: List[Dict[str, Any]], drop: Optional[Dict[str, Any]],
         day: Dict[str, Any], missing_today: Optional[Dict[str, Any]],
         tomorrow_items: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The mode's lead card (today.md, the Modes table's "Leads with"), or None with nothing to lead with."""
    minute = now.hour * 60 + now.minute
    if mode == "release" and drop:
        return {"kind": "release", "eyebrow": "Release", "title": drop.get("title") or "A table releases",
                "facts": _drop_facts(drop.get("at"), now.tzinfo, minute, now.date()), "why": drop.get("detail") or "",
                "action": {"label": "Open Drop mode", "href": link_of(drop, "/dining#board")}}
    if mode == "travel":
        trip = day.get("trip") or {}
        nxt = next_item([i for i in today_items if i["kind"] == "trip"], minute)
        if nxt:
            return {"kind": "trip", "eyebrow": "Next stop", "title": nxt["title"],
                    "facts": _join(nxt["time"], nxt["countdown"], nxt["place"]), "why": "",
                    "action": {"label": "Open the trip", "href": "/trip#plan"}}
        return {"kind": "trip", "eyebrow": "Travel", "title": trip.get("name") or "On the trip",
                "facts": "Nothing else timed today", "why": "", "action": {"label": "Open the trip", "href": "/trip#plan"}}
    if mode == "day":
        nxt = next_item(today_items, minute)
        if nxt:
            return {"kind": nxt["kind"], "eyebrow": "Next", "title": nxt["title"],
                    "facts": _join(nxt["time"], nxt["countdown"], nxt["place"] if nxt["place"] not in nxt["title"] else ""),
                    "why": "", "action": {"label": "Open", "href": nxt["href"]}}
        # Nothing ahead by the clock: the first plan with no time ("Dinner at Lilia") is still ahead.
        later = next((i for i in today_items if i["start"] is None), None)
        if later:
            return {"kind": later["kind"], "eyebrow": "Later today", "title": later["title"], "facts": "", "why": "",
                    "action": {"label": "Open", "href": later["href"]}}
        return None
    if mode == "evening":
        night = _live_night((day.get("dining") or {}).get("planned"))
        shop = shopping_line(missing_today)
        if night and night.get("locked"):
            return {"kind": "dining", "eyebrow": "Tonight", "title": "Evening taken", "facts": "", "why": "",
                    "action": None}
        if night:
            return {"kind": "dining", "eyebrow": "Tonight", "title": "Dinner at {}".format(night.get("name") or "a restaurant"),
                    "facts": _join(clock(night.get("time")), until(start_minutes(night.get("time")), minute)),
                    "why": "", "action": {"label": "Open Date Night", "href": "/dining"}}
        meal = next(iter((day.get("kitchen") or {}).get("meals") or []), None)
        if meal:
            return {"kind": "kitchen", "eyebrow": "Tonight", "title": "Cooking {}".format(meal.get("title") or "at home"),
                    "facts": shop["headline"] if shop else "Everything is on hand",
                    "why": shop["why"] if shop else "", "missing": shop["items"] if shop else [],
                    "action": {"label": "Shopping list" if shop else "Open the week", "href": "/kitchen#week"}}
        return None
    if mode == "closed":
        first = first_item(tomorrow_items)
        return {"kind": "today", "eyebrow": "Done for the day", "title": first["title"] if first else "Nothing planned here tomorrow",
                "facts": _join("Tomorrow", first["time"] if first else "", first["place"] if first and first["place"] not in first["title"] else ""),
                "why": "", "action": None}
    return None


def shutdown(*, minute: int, today_items: List[Dict[str, Any]], brief: Dict[str, Any], tomorrow: Optional[Dict[str, Any]],
             tomorrow_items: List[Dict[str, Any]], missing_tomorrow: Optional[Dict[str, Any]],
             list_exists: bool, done_at: Optional[str]) -> Dict[str, Any]:
    """The Evening card (today.md "Shutdown"): what happened today → confirm
    tomorrow's dinner and the missing ingredients → tomorrow's first item →
    "Done for the day".

    Only a plan whose time has ended has happened. One still ahead or under
    way, or with no time (a dinner to cook), is `planned`: the app can't say
    it happened, and dropping it would hide it.

    `quiet` when nothing was planned today and nothing is tomorrow: Today then
    draws no wrap-up, and tomorrow's brief doesn't ask after it (wrap_up_due)."""
    plans = [i for i in today_items if i["kind"] != "release"]
    over = [i.get("end") is not None and i["end"] <= minute for i in plans]
    happened = [i["title"] for i, done in zip(plans, over) if done]
    planned = [_join(i["title"], clock_minutes(i["start"]) if i.get("start") is not None else "")
               for i, done in zip(plans, over) if not done]
    if brief.get("total"):
        happened.insert(0, "Brief · {} of {} handled".format(brief.get("handled_count") or 0, brief["total"]))

    tomorrow = tomorrow or {}
    night = _live_night((tomorrow.get("dining") or {}).get("planned"))
    dinner: Optional[Dict[str, Any]] = None
    if night and night.get("locked"):
        dinner = {"kind": "taken", "title": "Evening taken"}
    elif night:
        dinner = {"kind": "night", "id": night.get("id"), "title": "Dinner at {}".format(night.get("name") or "a restaurant"),
                  "time": clock(night.get("time")), "confirmed": night.get("status") == "confirmed",
                  "can_confirm": night.get("status") == "planned" and night.get("id") is not None}
    else:
        meal = next(iter((tomorrow.get("kitchen") or {}).get("meals") or []), None)
        if meal:
            shop = shopping_line(missing_tomorrow)
            dinner = {"kind": "meal", "title": "Cooking {}".format(meal.get("title") or "at home"),
                      "missing": shop["items"] if shop else [],
                      # The Recipe Box's list is worked out from the week's plan and the pantry, so a planned
                      # meal's ingredients are on it already; there is no separate list to send them to.
                      "list": "on" if list_exists else "none", "href": "/kitchen#week"}
    first = first_item(tomorrow_items)
    return {"happened": happened or ["Nothing yet" if planned else "Nothing was planned here today"],
            "planned": planned, "dinner": dinner,
            "first": {"title": first["title"], "time": first["time"], "href": first["href"]} if first else None,
            "quiet": not plans and dinner is None and first is None and not tomorrow.get("errors"),
            "done": bool(done_at), "done_at": done_at}


def wrap_up_due(that_day: List[Dict[str, Any]], next_day: List[Dict[str, Any]]) -> bool:
    """Whether a day had a wrap-up to finish, from its own plans and the next day's (`quiet`, above)."""
    return any(i["kind"] != "release" for i in that_day) or first_item(next_day) is not None
