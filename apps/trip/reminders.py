"""Deadlines written into the trip's notes, pulled out where they can be seen.

The plan's most expensive instruction is a sentence in the middle of a note:
Em's kitchen counter, MX$4,000 deposit, non-refundable — *"RECONFIRM 48h
ahead (by Mon Oct 26)"*. Nothing in a list of stops shows that, and a missed
reconfirmation is a lost table.

**Only a deadline stated as a date counts** — "by Mon Oct 26", "by Oct 26".
Conditional rules ("cancel 24h ahead if plans change", "a fee for canceling
under 24h") are terms, not tasks; turning each into a reminder would bury the
one that is a task under five that are not. They stay in the stop's notes,
where they are read when they apply.

**The Cancel by and Reconfirm by columns come first** (Oct 18). They are dates
with times, written for this; a sentence in the notes saying the same thing on
the same day is the same deadline and is not shown twice. Notes still count
for stops whose columns are empty.

**A cancel-by is a term, not a task** — every booking has one, and it matters
only if plans change. It is listed (`task: False`) but not pushed: the digest
and the Plan tab carry tasks only, and its calendar event has no alert. One
that the notes also state as an instruction ("Cancel whichever isn't used by
Sat Oct 31") is a task, as it was before the column existed. A reconfirmation
is always a task, until Reservation status says Reconfirmed.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Dict, Iterable, List, Optional

_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")

_BY_DATE = re.compile(
    r"\bby\s+(?:(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?,?\s+)?"
    r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})\b",
    re.I,
)


def _sentences(text: str) -> List[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z(])", text or "") if s.strip()]


def _stop_day(text: Any) -> Optional[date]:
    try:
        return date.fromisoformat(str(text or "")[:10])
    except ValueError:
        return None


def extract(stop: Dict[str, Any], year: int) -> List[Dict[str, Any]]:
    """Every dated deadline in one stop's notes, confirmation and cost."""
    out = []
    seen = set()
    for field in ("notes", "confirmation", "cost"):
        for sentence in _sentences(stop.get(field) or ""):
            for m in _BY_DATE.finditer(sentence):
                month, day = _MONTHS.index(m.group(1).lower()[:3]) + 1, int(m.group(2))
                try:
                    due = date(year, month, day)
                except ValueError:
                    continue
                # A deadline comes before its stop: "Cancel by Dec 28" on a stop of Jan 3 is the December before,
                # not eleven months after the trip. (One a few days after its stop, a stay's, is left as written.)
                on = _stop_day(stop.get("date"))
                if on is not None and (due - on).days > 180:
                    try:
                        due = date(year - 1, month, day)
                    except ValueError:
                        continue
                # And the other way across New Year: "Return the car by Jan 2" on a stop of Dec 30 is days after it,
                # not a year before. Only that near: "Book by Feb 10" on a stop of November is that February.
                elif on is not None and (on - due).days > 330:
                    due = date(year + 1, month, day)
                key = (due, sentence)
                if key in seen:
                    continue
                seen.add(key)
                out.append({"stop": stop["name"], "stop_id": stop["id"], "stop_date": stop.get("date"),
                            "date": due.isoformat(), "text": sentence})
    return out


def structured(stop: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The stop's Cancel by and Reconfirm by, as deadlines."""
    res = stop.get("reservation") or {}
    status = (res.get("status") or "").lower()
    if status in ("cancelled", "not booked", "sold out", "walk-in", "not needed"):
        return []
    out = []
    base = {"stop": stop["name"], "stop_id": stop["id"], "stop_date": stop.get("date")}
    if res.get("reconfirm_by") and status != "reconfirmed":
        contact = (res.get("contact") or "").strip()
        out.append({**base, **res["reconfirm_by"], "kind": "reconfirm", "task": True,
                    "text": "Reconfirm the booking" + (": " + contact if contact else ".")})
    if res.get("cancel_by"):
        policy = (res.get("policy") or "").strip()
        out.append({**base, **res["cancel_by"], "kind": "cancel", "task": False,
                    "text": "Last moment to cancel or change without a fee." + (" " + policy if policy else "")})
    return out


def collect(stops: Iterable[Dict[str, Any]], today: date) -> List[Dict[str, Any]]:
    """Deadlines from today on, soonest first, each with days left."""
    out = []
    for stop in stops:
        written = structured(stop)
        year = int((stop.get("date") or str(today.year))[:4])
        notes = extract(stop, year)
        for r in written:
            said = [n["text"] for n in notes if n["date"] == r["date"]]
            if said:
                # The notes say it too, as an instruction: a task, in their words.
                r["task"] = True
                # Their words, plus what the column adds: the policy for a
                # cancel-by, the number to call for a reconfirmation.
                res = stop.get("reservation") or {}
                extra = ((res.get("policy") if r["kind"] == "cancel" else res.get("contact")) or "").strip()
                words = " ".join(said)
                r["text"] = words + (" " + extra if extra and extra not in words else "")
        taken = {r["date"] for r in written}
        noted = [{**r, "minute": None, "kind": "note", "task": True} for r in notes if r["date"] not in taken]
        for r in written + noted:
            due = date.fromisoformat(r["date"])
            if due >= today:
                out.append({**r, "days_left": (due - today).days})
    out.sort(key=lambda r: (r["date"], r["minute"] if r["minute"] is not None else 24 * 60, r["stop"]))
    return out
