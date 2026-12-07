"""Clock times as the app writes them: "8:00pm", "7:30pm", "12:00am (midnight)".

One way, everywhere (2026-10-29): 12-hour, lowercase, no space,
and always the minutes. Twelve o'clock on its own also says which it is,
"12:00am (midnight)" and "12:00pm (noon)"; inside a range ("12:00–2:00pm")
it does not. Before this, NYC and Date Night wrote "8:00 PM" while
Home and Today wrote "8pm", and each section had its own copy of the rule.
`web/src/shared/time.js` is the same rule for the browser, and the tests
hold the two to the same examples.

`twelve_hour` rewrites the times inside text someone else wrote (Notion, a
scraped listing, the research): "19:30", "7:30 PM", "8pm" and "7-9pm" all
come out the app's way. It leaves alone what it cannot be sure of: a bare
"8:30" in prose is usually already evening ("seatings Mon 1:30, 4:30, 8:30pm").
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Optional

_MERIDIEM = r"(am|pm|a\.m\.|p\.m\.)(?![a-z])"

# A 24-hour time: a two-digit hour ("09:00", "19:15") or any hour from 13.
# Not inside an ISO stamp (nor its zone, "…T02:40:00-04:00" or "…:17.5358-04:00"),
# not followed by seconds, not already am/pm, and not
# the start of a range whose end says am/pm ("10:00–11:00pm"). The research's
# "13:00h" and "13:00 hrs" lose the "h".
_CLOCK_24 = re.compile(
    r"(?<![\dT:.])(?<!:\d\d:\d\d[+-])(?<!\d\d\d[+-])(\d{1,2}):([0-5]\d)(?!\d|:\d)(?!\s?(?:am|pm|a\.m\.|p\.m\.))"
    r"(?!\s*[–-]\s*\d{1,2}(?::\d\d)?\s?(?:am|pm|a\.m\.|p\.m\.))(\s?h(?:rs?)?\b)?", re.I)
# "7-9pm", "11:30–1pm": the first time takes the second's half of the day
# unless that would put it after the second.
_RANGE_12 = re.compile(r"(?<![\d:.])(\d{1,2})(?::([0-5]\d))?(\s*[–-]\s*)(\d{1,2})(?::([0-5]\d))?\s?" + _MERIDIEM, re.I)
_CLOCK_12 = re.compile(r"(?<![\d:.])(\d{1,2})(?::([0-5]\d))?\s?" + _MERIDIEM, re.I)
# Twelve o'clock standing alone: not an end or start of a range, not already named.
_TWELVE_SHARP = re.compile(r"(?<![–-])(?<![–-]\s)(?<![\d:])12:00(am|pm)(?!\s*[–-]\s*\d)(?!\s*\((?:noon|midnight)\))")
_WORDS = {"am": "midnight", "pm": "noon"}


def twelve(hour: int, minute: int = 0, words: bool = True) -> str:
    """(20, 0) -> "8:00pm", (19, 15) -> "7:15pm", (0, 30) -> "12:30am",
    (12, 0) -> "12:00pm (noon)"; without `words`, a bare "12:00pm"."""
    hour %= 24
    half = "am" if hour < 12 else "pm"
    out = "{}:{:02d}{}".format(hour % 12 or 12, minute, half)
    return out + " ({})".format(_WORDS[half]) if words and minute == 0 and hour % 12 == 0 else out


def minutes(m: int) -> str:
    """Minutes after midnight: 1290 -> "9:30pm", 540 -> "9:00am"."""
    m = int(m) % 1440
    return twelve(m // 60, m % 60)


def at(when: datetime, words: bool = True) -> str:
    """A datetime's clock: "7:30pm"."""
    return twelve(when.hour, when.minute, words)


def span(start: datetime, end: Optional[datetime] = None) -> str:
    """"7:30pm", or "7:30pm – 10:00pm" with an end (a range: no "(noon)")."""
    if end is None:
        return at(start)
    return at(start, False) + " – " + at(end, False)


def moment(when: datetime) -> str:
    """A date and time: "Oct 22, 1:26pm"."""
    return "{} {}, {}".format(when.strftime("%b"), when.day, at(when))


_DAY = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
# Spelled out rather than strftime's %a and %b, which follow the locale.
_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def day(when, today=None) -> str:
    """A calendar day: "Sat Oct 24", and "Sat Jan 2, 2027" outside this year.

    Takes a date, a datetime, "YYYY-MM-DD" or an ISO stamp (its date as
    written). Anything else comes back as it was. web/src/shared/time.js
    `dayDate` is the same rule (tests/clock_examples.json)."""
    if isinstance(when, (date, datetime)):
        y, mo, d = when.year, when.month, when.day
    else:
        m = _DAY.match(when) if isinstance(when, str) else None
        if not m:
            return when if when is not None else ""
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        at_day = date(y, mo, d)
    except ValueError:
        return when
    if today is None:
        this_year = date.today().year
    elif isinstance(today, str):
        this_year = int(today[:4])
    else:
        this_year = today.year
    out = "{} {} {}".format(_WEEKDAYS[at_day.weekday()], _MONTHS[mo - 1], d)
    return out if y == this_year else "{}, {}".format(out, y)


def _pm(meridiem: str) -> bool:
    return meridiem.lower().startswith("p")


def twelve_hour(text: Optional[str]) -> Optional[str]:
    """Text with every time it is sure of written the app's way."""
    if not text:
        return text

    def from_24(m):
        hh, mm = m.group(1), int(m.group(2))
        hour = int(hh)
        if hour > 23 or (len(hh) < 2 and hour < 13 and not m.group(3)):
            return m.group(0)
        return twelve(hour, mm, False)

    def from_range(m):
        h1, h2 = int(m.group(1)), int(m.group(4))
        if not (1 <= h1 <= 12 and 1 <= h2 <= 12):
            return m.group(0)
        pm = _pm(m.group(6))
        end = h2 % 12 + (12 if pm else 0)
        start = h1 % 12 + (12 if pm else 0)
        m1, m2 = int(m.group(2) or 0), int(m.group(5) or 0)
        if start * 60 + m1 > end * 60 + m2:
            start = (start + 12) % 24
        first = twelve(start, m1, False)
        if (start < 12) == (end < 12):
            first = first[:-2]
        return first + m.group(3) + twelve(end, m2, False)

    def from_12(m):
        hour = int(m.group(1))
        if not 1 <= hour <= 12:
            return m.group(0)
        out = twelve(hour % 12 + (12 if _pm(m.group(3)) else 0), int(m.group(2) or 0), False)
        # "Doors at 7 p.m. Bring cash": the "p.m." was also the sentence's
        # stop. A time on its own ("9 a.m.") has no sentence to end.
        before, rest = m.string[:m.start()], m.string[m.end():]
        if m.group(3).endswith(".") and before.strip() and (not rest.strip() or re.match(r"\s+[A-Z]", rest)):
            out += "."
        return out

    text = _CLOCK_24.sub(from_24, text)
    text = _RANGE_12.sub(from_range, text)
    text = _CLOCK_12.sub(from_12, text)
    return _TWELVE_SHARP.sub(lambda m: "{} ({})".format(m.group(0), _WORDS[m.group(1)]), text)


__all__ = ["at", "minutes", "moment", "span", "twelve", "twelve_hour"]
