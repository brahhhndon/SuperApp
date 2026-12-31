"""What a listing says about one event: sold out or not, when, and for how much.

Pure: text in, values out. The fetchers in city.py and the ranking in ranking.py
both read listings through here.
"""

import re
from typing import Optional

# What a listing says about the event itself, apart from the price: sold out,
# cancelled, or moved (postponed or rescheduled: a new date, time or venue).
# None is the ordinary case, on sale or not said. Until 2026-11-06 "sold out"
# stood for all three — Ticketmaster's cancelled and postponed and
# Eventbrite's `is_cancelled` were folded into `tickets_sold_out` — so a show
# the venue had cancelled was starred, saved and shown as merely sold out
# (docs/specs/smart-states.md, §2.3).
EVENT_STATUSES = ("sold_out", "cancelled", "moved")
# When two listings of one event disagree, the graver word stands: a show one
# source has cancelled is cancelled, whatever another still says.
_STATUS_RANK = {"sold_out": 1, "moved": 2, "cancelled": 3}


def _status_from_word(word) -> Optional[str]:
    """A source's own status word as one of EVENT_STATUSES, or None.

    Ticketmaster's `dates.status.code` (onsale, offsale, cancelled, canceled,
    postponed, rescheduled) and schema.org's eventStatus (EventCancelled,
    EventPostponed, EventRescheduled, EventMovedOnline, EventScheduled).
    "offsale" is Ticketmaster's: no longer on sale, which this app has always
    read as sold out.
    """
    w = re.sub(r"[^a-z]", "", str(word or "").lower())
    if "cancel" in w:
        return "cancelled"
    if "postpone" in w or "reschedul" in w or "movedonline" in w:
        return "moved"
    if "offsale" in w or "soldout" in w:
        return "sold_out"
    return None


def event_status(ev: dict) -> Optional[str]:
    """One event's status: its own `event_status`, else sold out when its
    tickets are, else None. The one reading of the two fields, for search
    results and saved rows alike."""
    status = (ev or {}).get("event_status")
    if status in EVENT_STATUSES:
        return status
    return "sold_out" if (ev or {}).get("tickets_sold_out") is True else None


def _merge_status(winner: dict, loser: dict) -> None:
    """Carry the graver status across a merge of two listings of one event."""
    theirs = loser.get("event_status")
    if _STATUS_RANK.get(theirs, 0) > _STATUS_RANK.get(winner.get("event_status"), 0):
        winner["event_status"] = theirs


# No listing's time runs longer than this; a cap, so a broken one costs nothing.
TIME_TEXT_MAX = 120
# Single spaces only: `_clock_span` closes them up first, so a run of blanks can't
# be split between the parts of a pattern in every possible way.
_NOON_WORD = r"(?: ?\((?:noon|midnight)\))?"
_SPAN_12_RE = re.compile(
    r"(?<!\d)(\d{1,2})(?::(\d{2}))? ?([ap])?(?:\.?m\b\.?)?" + _NOON_WORD + r" ?(?:-|–|—|to|until|till) ?"
    r"(\d{1,2})(?::(\d{2}))? ?([ap])\.?m\b", re.I)
# The day of a date just before a span's first number: "Dec 12 - 8pm", "12/12 - 8pm", "2026-12-12 - 8pm".
_DAY_BEFORE_RE = re.compile(
    r"(?:\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?"
    r"|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.? |\d/|\d-\d{1,2}-)$", re.I)
_CLOCK_12_RE = re.compile(r"(?<!\d)(\d{1,2})(?::(\d{2}))? ?([ap])\.?m\b", re.I)
_SPAN_24_RE = re.compile(r"(\d{1,2}):(\d{2})\b(?: ?(?:-|–|—|to) ?(\d{1,2}):(\d{2})\b)?")


def _clock_span(text) -> tuple:
    """(start, end) in minutes past midnight, each None when not stated. An end
    past midnight is over 1440.

    Both clocks, because the sources disagree: most write "8:00pm", NYC Parks
    "20:00". In "7-9pm" the pm belongs to both, so it starts at 7pm (it was
    read as 9pm); in "11-1pm" the start is the morning."""
    text = " ".join(str(text or "")[:TIME_TEXT_MAX].split())

    def at(hour, minute, half):
        return int(hour) % 12 * 60 + int(minute or 0) + (720 if half.lower() == "p" else 0)

    one = _CLOCK_12_RE.search(text)
    span = _SPAN_12_RE.search(text)
    while span and _DAY_BEFORE_RE.search(text[:span.start()]):
        span = _SPAN_12_RE.search(text, span.end(1))
    if span and int(span.group(1)) <= 12 and (not one or span.start() <= one.start()):
        h1, m1, half1, h2, m2, half2 = span.groups()
        end = at(h2, m2, half2)
        start = at(h1, m1, half1 or half2)
        if not half1 and start > end:
            start = (start + 720) % 1440
        return start, end + 1440 if end < start else (end if end > start else None)
    if one:
        return at(*one.groups()), None
    # 24-hour, and anchored so it cannot match the "11" in "September 11".
    day = _SPAN_24_RE.match(text)
    if day and int(day.group(1)) <= 23 and int(day.group(2)) <= 59:
        start = int(day.group(1)) * 60 + int(day.group(2))
        if day.group(3) and int(day.group(3)) <= 23 and int(day.group(4)) <= 59:
            end = int(day.group(3)) * 60 + int(day.group(4))
            return start, end + 1440 if end < start else (end if end > start else None)
        return start, None
    return None, None


def _classify_time(time_str: str) -> str:
    start, _end = _clock_span(time_str)
    if start is None or not re.search(r"[ap]\.?m", (time_str or "")[:TIME_TEXT_MAX], re.I):
        return "All Day"
    hour = start // 60
    if hour < 14:
        return "Morning"
    elif hour < 17:
        return "Afternoon"
    return "Evening"


_LINK_MARK = re.compile(r"\s?\[link \d+\]", re.I)


def _explicitly_free(raw: str) -> bool:
    """A stated price of nothing: "0", "0.00", "$0", "Free". Empty is unknown."""
    text = (raw or "").strip().lower().lstrip("$").strip()
    if text == "free":
        return True
    try:
        return text != "" and float(text) == 0
    except ValueError:
        return False


# An amount of money, less one that is only suggested.
_AMOUNT_RE = re.compile(r"\$\s*(\d+(?:\.\d+)?)|\b(\d+(?:\.\d+)?)\s*(?:dollars|bucks)\b", re.I)
_SUGGESTED_RE = re.compile(r"\b(suggested|donations?|pay what you|optional)\b", re.I)
# Free for some people, or for some of the night.
_FREE_FOR_SOME_RE = re.compile(
    r"\bfree\s+(?:admission\s+|entry\s+)?(?:for|to|before|until|till|with (?:purchase|membership|a? ?ticket))\b"
    r"(?!\s+(?:all|everyone|everybody|the public|kids and adults|attend|enter|join)\b)", re.I)


def _stated_price(raw) -> tuple:
    """(what the card says, whether it is free) for a price as a post wrote it.

    "Free" anywhere used to make it free, so "$20 (free for members)" was."""
    text = " ".join(_LINK_MARK.sub("", str(raw or "")[:300]).split())
    if not text:
        return "Unknown", False
    amounts = [float(a or b) for a, b in _AMOUNT_RE.findall(text)]
    costs = any(amounts) and not _SUGGESTED_RE.search(text)
    says_free = bool(re.search(r"\bfree\b", text, re.I)) and not _FREE_FOR_SOME_RE.search(text)
    if _explicitly_free(text) or (says_free and not costs):
        return "Free", True
    return text[:80], False
