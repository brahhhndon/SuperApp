"""When does each unbooked stop have to be booked by?

The Places database says how to book a place in a sentence — *"OpenTable;
30-day window"*, *"Weekend dinners fill 4–6 weeks out"*, *"book 1–2+ weeks
ahead for weekends"*. Those sentences describe two different things, and they
point in opposite directions:

  * a **lead time** says how far ahead a place fills up. Book *at least* that
    early, and past it you are on a waitlist. Rosetta's "4–6 weeks out" is
    this, and so is Pujol's "~3 months out".
  * a **release window** says how far ahead booking *opens*. Nothing can be
    booked before it. Contramar's "30-day window" is this, and so is Arena
    México's card being "posted about a week ahead".

Treating a release window as a lead time would report Contramar as late on the
day it became bookable. Treating a lead time as a release window would report
Pujol as "opens in six weeks" when it is already gone.

A lead time is read as its upper bound — "4–6 weeks" is six, "1–2+ weeks" is
two — because the question being answered is "am I too late?", and the
cautious end of a range is the honest answer to that.

Anything with no window in its text is reported as unknown rather than guessed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Dict, Iterable, Optional

_UNIT_DAYS = {"day": 1, "week": 7, "month": 30}
_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
          "six": 6, "few": 3, "couple": 2, "several": 4}

_NUM = r"(\d+|a|an|one|two|three|four|five|six|few|couple(?:\s+of)?|several)"
_UNIT = r"(day|week|month)s?"

# "30-day window", "30 day booking window", "a 60-day window"
_RELEASE_WINDOW = re.compile(r"(\d+)\s*-?\s*day\s+(?:booking\s+|reservation\s+)?window", re.I)
# "posted about a week ahead", "released 30 days in advance", "opens two weeks out"
_RELEASE_VERB = re.compile(
    r"(?:posted|released|opens?|go(?:es)?\s+on\s+sale|go(?:es)?\s+live)\s+"
    r"(?:about\s+|around\s+|roughly\s+|~\s*)?" + _NUM + r"\s+" + _UNIT +
    r"\s+(?:ahead|out|in\s+advance|before)", re.I)
# "4–6 weeks out", "1–2+ weeks ahead", "~3 months out", "a few days ahead"
_LEAD = re.compile(
    r"(?:about\s+|around\s+|roughly\s+|~\s*)?" + _NUM +
    r"(?:\s*[-–—]\s*(\d+))?\s*\+?\s+" + _UNIT +
    r"\s+(?:ahead|out|in\s+advance|before|early)", re.I)
_SAME_DAY = re.compile(r"same[-\s]day", re.I)
_SELLS_OUT = re.compile(r"sells?\s+out|sold\s+out|very\s+hard\s+to\s+get|book\s+early", re.I)


# "Free cancellation up to 7 days before arrival" is about changing a booking, not making one.
_NOT_BOOKING = re.compile(r"cancel|refund|reschedul|penalt", re.I)
_OF_THE_STAY = re.compile(r"\s+(?:your\s+|the\s+)?(?:arrival|arriving|check|stay|reservation|visit)", re.I)


def _about_booking(text: str, m: "re.Match[str]") -> bool:
    """Whether a window found in `text` says when to book: not one in a clause about
    canceling, or counted back from the visit itself ("7 days before arrival")."""
    clause = re.split(r"[.;,·\n()]", text[:m.start()])[-1] + m.group(0)
    counted_back = m.group(0).lower().endswith("before") and _OF_THE_STAY.match(text, m.end())
    return not _NOT_BOOKING.search(clause) and not (counted_back and "book" not in clause.lower())


def _count(token: str) -> int:
    token = token.lower().replace(" of", "").strip()
    return int(token) if token.isdigit() else _WORDS.get(token, 1)


@dataclass
class Window:
    kind: Optional[str]            # 'lead', 'release' or None
    days: Optional[int]
    phrase: str = ""
    sells_out: bool = False


def read_window(*texts: Optional[str]) -> Window:
    """The booking window stated anywhere in these texts.

    Several texts because the facts are scattered: the release window for a
    show is in the place's *Hours* note, not its *How to book*.
    """
    text = " ".join(t for t in texts if t)
    sells_out = bool(_SELLS_OUT.search(text))

    m = _RELEASE_WINDOW.search(text)
    if m:
        return Window("release", int(m.group(1)), m.group(0), sells_out)
    m = next((m for m in _RELEASE_VERB.finditer(text) if _about_booking(text, m)), None)
    if m:
        return Window("release", _count(m.group(1)) * _UNIT_DAYS[m.group(2).lower()],
                      m.group(0), sells_out)

    best: Optional[Window] = None
    for m in _LEAD.finditer(text):
        if not _about_booking(text, m):
            continue
        upper = m.group(2) or m.group(1)
        days = _count(upper) * _UNIT_DAYS[m.group(3).lower()]
        if best is None or days > best.days:
            best = Window("lead", days, m.group(0).strip(), sells_out)
    if best:
        return best
    if _SAME_DAY.search(text):
        return Window("lead", 0, "same-day", sells_out)
    return Window(None, None, "", sells_out)


# Lower is more urgent. A place that is bookable now goes before one with a
# deadline next week, because "now" is the only one of the two that can be
# lost by waiting.
RANK = {"late": 0, "due": 1, "open": 2, "upcoming": 3, "pending": 3, "unknown": 4, "sold-out": 5,
        "cancelled": 9,
        "opens": 5, "booked": 8, "none-needed": 9}

# How near a lead-time deadline has to be before it is "due" rather than
# "upcoming". Three days is a weekend plus a day.
DUE_WITHIN = 3


@dataclass
class BookingCheck:
    status: str
    detail: str
    by: Optional[date] = None      # book by (lead) / bookable from (release)
    phrase: str = ""

    @property
    def rank(self) -> int:
        return RANK.get(self.status, 4)

    def as_dict(self) -> dict:
        return {"status": self.status, "detail": self.detail,
                "by": self.by.isoformat() if self.by else None,
                "phrase": self.phrase, "rank": self.rank}


def _when(d: date, today: date) -> str:
    gap = (d - today).days
    if gap == 0:
        return "today"
    if gap == 1:
        return "tomorrow"
    return "{} {}".format(d.strftime("%a %b"), d.day)


# Notion's Reservation status, where it is set, says more than the three-way
# Booking column: a waitlist is not a lapse, a walk-in needs nothing, and a
# canceled stop is off the list. "Not booked" is left to the window rules.
RESERVATION = {
    "booked": ("booked", "booked"),
    "reconfirmed": ("booked", "booked and reconfirmed"),
    "requested": ("pending", "requested — waiting on a reply"),
    "waitlist": ("pending", "on the waitlist"),
    "walk-in": ("none-needed", "walk-in — no reservations"),
    "not needed": ("none-needed", "no booking needed"),
    "sold out": ("sold-out", "sold out"),
    "cancelled": ("cancelled", "cancelled"),
}


# Statuses that mean the stop is not happening as booked: nothing should
# remind, alert or hold a calendar slot for it.
OFF = ("cancelled", "sold-out")


def is_booked(stop: Dict[str, Any]) -> bool:
    """The stop's status, which already reads both columns with Reservation
    status winning; the Booking column alone only when there is no status.
    "Either says booked" kept a canceled Handshake on the calendar (Oct 25):
    its Booking column still said Booked."""
    status = (stop.get("booking") or {}).get("status")
    if status:
        return status == "booked"
    return (stop.get("booking_state") or "").strip().lower() == "booked"


def check(booking: Optional[str], on: Optional[date], window: Window, today: date,
          confirmation: Optional[str] = None, reservation: Optional[str] = None) -> BookingCheck:
    """One stop's booking state, from its Booking column and its place's window.

    A stop still "To book" with something written in Confirmation has been
    asked for and not answered — "Requested on WhatsApp Oct 15 … Awaiting
    reply". Reporting that as "past window" told you to do something you had
    already done; it is `pending`, and what is left is to chase the reply.
    """
    known = RESERVATION.get((reservation or "").strip().lower())
    if known:
        return BookingCheck(*known)
    state = (booking or "").strip().lower()
    if state == "booked":
        return BookingCheck("booked", "booked")
    if state.startswith("no booking"):
        return BookingCheck("none-needed", "no booking needed")
    if (confirmation or "").strip():
        return BookingCheck("pending", "requested — waiting on a reply")
    if on is None:
        return BookingCheck("unknown", "no date on this stop")

    days_left = (on - today).days
    if days_left < 0:
        return BookingCheck("unknown", "this date has passed")

    if window.kind == "release":
        opens = on - timedelta(days=window.days)
        if today >= opens:
            return BookingCheck("open", "bookable now", opens, window.phrase)
        return BookingCheck("opens", "booking opens {}".format(_when(opens, today)),
                            opens, window.phrase)

    if window.kind == "lead":
        by = on - timedelta(days=window.days)
        if today > by:
            return BookingCheck(
                "late",
                "usually fills {} ahead — {} left".format(_span(window.days), _span(days_left)),
                by, window.phrase)
        if (by - today).days <= DUE_WITHIN:
            return BookingCheck("due", "book by {}".format(_when(by, today)), by, window.phrase)
        return BookingCheck("upcoming", "book by {}".format(_when(by, today)), by, window.phrase)

    if window.sells_out:
        return BookingCheck("open", "sells out — no window stated, book now", None, "sells out")
    return BookingCheck("unknown", "no booking window stated")


def _span(days: int) -> str:
    if days == 0:
        return "same day"
    if days == 1:
        return "1 day"
    if days % 30 == 0 and days >= 60:
        return "{} months".format(days // 30)
    if days % 7 == 0 and days >= 14:
        return "{} weeks".format(days // 7)
    return "{} days".format(days)


def most_urgent(checks: Iterable[BookingCheck]) -> Optional[BookingCheck]:
    checks = list(checks)
    if not checks:
        return None
    return min(checks, key=lambda c: (c.rank, c.by or date.max))
