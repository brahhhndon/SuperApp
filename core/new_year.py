"""The year of a date somebody wrote without one.

"Arriving Jan 5" in an email of Dec 30 is next year's, and a model asked for
YYYY-MM-DD often answers with this year's: a date almost a year in the past
(Dec 30 2026: Claude Haiku, 4 made-up emails of 5). So a date a model read is
checked here against the day the words were written.

Only the year ever moves, by one, and never when the words give that date with
the year it has: "Jan 5, 2026" in an old receipt is 2026.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Optional

# More than half a year off: the same day in the next year (or the one before) is nearer.
HALF_A_YEAR = 183

_MONTHS = ("jan(?:uary)?", "feb(?:ruary)?", "mar(?:ch)?", "apr(?:il)?", "may", "june?", "july?", "aug(?:ust)?",
           "sep(?:t(?:ember)?)?", "oct(?:ober)?", "nov(?:ember)?", "dec(?:ember)?")
_ANY_MONTH = "(?:{})".format("|".join(_MONTHS))
_TH = r"(?:st|nd|rd|th)?"
# The rest of a range, whose year is written once, at its end: "Jan 3 - 5, 2026", "Jan 3 to Sun, Feb 1, 2026".
_TO = (r"(?:\s*(?:-|–|—|to|through|until)\s*(?:[a-z]{{3,9}}\.?,?\s+)?(?:{month}\.?\s+)?\d{{1,2}}{th}"
       r"(?:\s+{month}\.?)?)?").format(month=_ANY_MONTH, th=_TH)

_TO_DAY = r"(?:\s*(?:-|–|—|to|through|until)\s*\d{{1,2}}{})?".format(_TH)


def _written(day: date, text: str) -> bool:
    """Whether `text` gives this day with its year."""
    month, short = _MONTHS[day.month - 1], "{:02d}".format(day.year % 100)
    m, d, y = "0?{}".format(day.month), "0?{}".format(day.day), day.year
    year = r",?\s+{}(?!\d)".format(y)
    return re.search("|".join((
        r"\b{}\b\.?\s+{}(?!\d){}{}{}".format(month, d, _TH, _TO, year),             # January 5th, 2026
        r"(?<!\d){}{}{}\s+(?:of\s+)?{}\b\.?{}{}".format(
            d, _TH, _TO_DAY, month, _TO, year),                                     # 5 January 2026, 5 - 8 Jan 2026
        r"(?<!\d){}-{}-{}(?!\d)".format(y, m, d),                                   # 2026-01-05
        r"(?<![\d/.-])(?:{m}([/.-]){d}\1|{d}([/.-]){m}\2)(?:{y}|{short})(?!\d)".format(
            m=m, d=d, y=y, short=short),                                            # 1/5/26, 05.01.2026
    )), text or "", re.I) is not None


def _day(value: str) -> Optional[date]:
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _moved(value: str, day: date, years: int) -> Optional[str]:
    try:
        return day.replace(year=day.year + years).isoformat() + value[10:]
    except ValueError:                                # Feb 29 in a year without one
        return None


def ahead(value: str, written_on: Optional[date], text: str, late: int = HALF_A_YEAR) -> str:
    """A date that is still to come when it is written (a delivery, a booking, a show): next year's when `value`
    is more than `late` days before the words. `value` is YYYY-MM-DD, with or without a time after it; anything
    else, or words from an unknown day, comes back as it was."""
    day = _day(value)
    if day is None or written_on is None or (written_on - day).days <= late or _written(day, text):
        return value
    moved = _moved(value, day, 1)
    # Still long past a year later: not this fault, so not ours to change.
    return moved if moved and moved[:10] >= (written_on - timedelta(days=late)).isoformat() else value


def behind(value: str, written_on: Optional[date], text: str) -> str:
    """A date already past when it is written (the day of an order): "Dec 30" in an email of Jan 2 is last year's."""
    day = _day(value)
    if day is None or written_on is None or (day - written_on).days <= HALF_A_YEAR or _written(day, text):
        return value
    moved = _moved(value, day, -1)
    return moved if moved and moved[:10] <= written_on.isoformat() else value
