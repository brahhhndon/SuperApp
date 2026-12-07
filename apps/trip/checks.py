"""Plan checks: what in the Itinerary contradicts itself. Read-only.

Two checks the hours check (`plan.py`'s `issues`, "Hours to check") does not
make, asked for on 2026-10-21 after a research pass found stops whose fields
disagreed:

  * **Booking says one thing, the reservation another.** A stop marked
    "No booking needed" whose Reservation status is "Sold out" or
    "Requested" — one of the two is out of date.
  * **Two stops at once.** On the same day, two stops with real clock times
    (from the Date, so "Morning" never counts) whose windows overlap, where
    each is either not optional or already booked: an optional idea next to
    a plan is not a clash, a booked table is. A stop's window ends at its
    Date's end, or an hour after it starts when the Date has no end.

Two more since 2026-10-22, read from columns the research pass writes (the
Notion app guide asks for both here):

  * **The research's hours check says no.** A stop whose Hours check leads
    with ⚠️ or ⛔, with the research's sentence as the detail.
  * **A calendar clash.** Any stop whose Calendar clash is not empty.

Nothing here writes anywhere; the list is for a person to fix in Notion.
"""

from __future__ import annotations

from typing import Any, Dict, List

from core import clock

MISMATCHED = ("Sold out", "Requested")


def _base(stop: Dict[str, Any]) -> Dict[str, Any]:
    return {"stop": stop["name"], "stop_id": stop["id"], "date": stop["date"], "day": stop.get("day"),
            "time": stop.get("time") or ""}


def _counts(stop: Dict[str, Any]) -> bool:
    booked = (stop.get("booking") or {}).get("status") == "booked"
    return stop.get("exact") and stop.get("starts") is not None and (not stop.get("optional") or booked)


def plan_checks(stops: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for stop in stops:
        status = (stop.get("reservation") or {}).get("status")
        if stop.get("booking_state") == "No booking needed" and status in MISMATCHED:
            out.append({**_base(stop), "kind": "booking",
                        "detail": 'Booking says "No booking needed" but Reservation status is "{}".'.format(status)})

    for stop in stops:
        mark = stop.get("hours_check") or {}
        if mark.get("state") in ("warning", "closed"):
            out.append({**_base(stop), "kind": "hours", "severity": mark["state"],
                        "detail": mark.get("text") or ""})
        if stop.get("calendar_clash"):
            out.append({**_base(stop), "kind": "calendar", "detail": stop["calendar_clash"]})

    by_day: Dict[str, List[Dict[str, Any]]] = {}
    for stop in stops:
        if stop.get("date") and _counts(stop):
            by_day.setdefault(stop["date"], []).append(stop)
    for day in sorted(by_day):
        timed = sorted(by_day[day], key=lambda s: s["starts"])
        for i, a in enumerate(timed):
            for b in timed[i + 1:]:
                if b["starts"] >= a["ends"]:
                    continue
                out.append({**_base(a), "kind": "overlap", "other": b["name"], "other_id": b["id"],
                            "detail": "{} ({}–{}) overlaps {} ({}–{}).".format(
                                a["name"], clock.minutes(a["starts"]), clock.minutes(a["ends"]),
                                b["name"], clock.minutes(b["starts"]), clock.minutes(b["ends"]))})
    out.sort(key=lambda c: (c["date"] or "9999", c["kind"]))
    return out
