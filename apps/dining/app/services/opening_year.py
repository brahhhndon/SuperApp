"""The year of an opening date a model read in an article.

"Opens January 8" in an article of Dec 20 is next January's. A model can answer
with this January's instead, and then calls the place already open, because by
that date it would be (Dec 30 2026: one dated answer in seven).

core/new_year.py settles the same fault for a delivery, which is always still to
come. An opening is not: a December article can also be about a place that opened
last January. So the article's own words decide. A date most of a year before the
article moves to the next year only when the words say the place is still to open,
and one most of a year after it moves back only when they say it has opened. When
the words say neither, the model's own opening_status does.

Plain rules over text already in hand, like place_match.py.
"""

import re
from datetime import date as date_type
from typing import List, Optional, Tuple

from core import new_year

# "May" the month has a capital; "may open" is not a date.
_MONTHS = tuple("(?-i:May|MAY)" if month == "may" else month for month in new_year.MONTHS)
_WEEKDAY = "(?:mon|tues|wednes|thurs|fri|satur|sun)day"
# Timing with no month in it: "opens next week", "opening this spring", "opens Friday".
_RELATIVE = re.compile(
    r"\b(?:(?:next|this|coming|upcoming|last|past)\s+(?:coming\s+)?(?:week(?:end)?|month|year|winter|spring|summer|"
    r"fall|autumn)|(?:in|by)\s+(?:the\s+)?(?:new\s+year|(?:early\s+|late\s+)?(?:winter|spring|summer|fall|autumn))|"
    r"(?:coming|next\s+few)\s+(?:days|weeks|months)|tomorrow|{})\b".format(_WEEKDAY), re.I)

_OPEN = r"(?:(?:re|soft)-?\s?)?(?:open|debut|launch|arrive)"
_PLANNED = r"(?:set|slated|scheduled|expected|due|planned|supposed|meant|hoping|aiming)"
# What a sentence says about an opening. The kind named first wins a tie, so the
# longer readings ("was set to open", "since opening") come before the plain ones.
_SAYS = re.compile(
    # A plan that was: whether it happened is not said.
    r"(?P<unclear>\b(?:was|were|had\s+been)\s+(?:originally\s+|once\s+)?{planned}\b(?:\s+(?:to|for)\s+\w+)?|"
    r"\b(?:first|last|latest|newest)\s+to\s+{open}\b|\bwould\s+{open}\b|"
    r"\b(?:announced|signed|filed|leased|closed|closes|shuttered|reported)\b)|"
    r"(?P<opened>\b(?:since|after|following|from)\s+(?:(?:its|their|the|his|her)\s+)?(?:\w+\s+)?{open}(?:ing)?\b|"
    r"\b{open}e?d\b|\b(?:has|have)\s+been\s+(?:open|serving)\b|\b(?:open|serving)\s+since\b|\bsince\b)|"
    r"(?P<upcoming>\b(?:to|will|may|might|could|should|can)\s+(?:\w+ly\s+|soon\s+|also\s+|be\s+)?{open}(?:ing)?\b|"
    r"\b{open}e?s\b|(?<!\bits )(?<!\bthe )(?<!\btheir )\b{open}ing(?=,?\s+(?:in|on|this|next|early|late|mid|{when}|\d))|"
    r"\b{planned}\s+(?:to|for)\b|\bcoming\b|\bdoors\s+open\b)".format(
        open=_OPEN, planned=_PLANNED, when="|".join((_WEEKDAY,) + _MONTHS)), re.I)
# How far from a date its verb is looked for, in characters.
NEARBY = 200
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[\"'“‘(]?[A-Z0-9])|\n+")
# "Jan. 8" is not the end of a sentence.
_SHORT_MONTH = re.compile(r"\b(jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec)\.", re.I)


def _mentions(day: date_type, precision: Optional[str]) -> "re.Pattern[str]":
    """The date as an article writes it, with its year in group "year" when it has one."""
    month, year = _MONTHS[day.month - 1], r"(?:,?\s+(?:of\s+)?(?P<year>20\d\d)\b)?"
    if precision == "month":
        return re.compile(r"(?P<last>\b(?:last|this\s+past|back\s+in)\s+)?(?P<next>\b(?:next|this\s+coming)\s+)?"
                          r"\b{}\b(?:\s+\d{{1,2}}(?:st|nd|rd|th)?(?!\d))?{}".format(month, year), re.I)
    return re.compile(r"(?P<last>\blast\s+)?(?P<next>\bnext\s+)?(?:\b{m}\s+0?{d}(?:st|nd|rd|th)?(?!\d)|"
                      r"(?<!\d)0?{d}(?:st|nd|rd|th)?\s+(?:of\s+)?{m}\b|(?<![\d/]){n}/0?{d}(?![\d/])){y}".format(
                          m=month, d=day.day, n=day.month, y=year), re.I)


def _verdict(sentence: str, mention: "re.Match[str]") -> Optional[str]:
    """"opened" or "upcoming": what the words nearest this mention of the date say."""
    named = mention.groupdict()
    if named.get("last"):
        return "opened"
    if named.get("next"):
        return "upcoming"
    nearest, distance = None, NEARBY + 1
    for said in _SAYS.finditer(sentence, max(0, mention.start() - NEARBY), mention.end() + NEARBY):
        away = max(mention.start() - said.end(), said.start() - mention.end(), 0)
        if away < distance:
            nearest, distance = said.lastgroup, away
    return nearest


def _said(name: str, words: str, day: date_type, precision: Optional[str]) -> Tuple[Optional[str], bool]:
    """(what the words say about this date, whether they give it with the very year it has)."""
    sentences = [s for s in _SENTENCE.split(_SHORT_MONTH.sub(r"\1", words)) if s.strip()]
    folded = name.casefold()
    near: List[Optional[str]] = []
    everywhere: List[Optional[str]] = []
    for pattern in (_mentions(day, precision), _RELATIVE):
        for i, sentence in enumerate(sentences):
            for mention in pattern.finditer(sentence):
                year = mention.groupdict().get("year")
                if year and int(year) == day.year:
                    return None, True
                if year and abs(int(year) - day.year) > 1:
                    continue                                # another year's, so another date
                verdict = _verdict(sentence, mention)
                everywhere.append(verdict)
                # A roundup dates many places. This one's date is in the sentence that names it, or the next.
                if folded in sentence.casefold() or (i and folded in sentences[i - 1].casefold()):
                    near.append(verdict)
        if everywhere:
            break                                           # a written month says more than "this spring"
    said = set(near or everywhere) - {None}
    return (said.pop() if len(said) == 1 else None), False


def settle(
    name: str, day: Optional[date_type], precision: Optional[str], status: Optional[str],
    words: str, written_on: Optional[date_type], today: date_type,
) -> Tuple[Optional[date_type], Optional[str]]:
    """The opening date and status, with the date in the year the article means.

    `day` and `precision` are as stored: a month is its 1st, a year its Jan 1.
    Only the year moves, by one, and the status follows it: a place whose date
    moved ahead was called open only because of the wrong year. An article from
    an unknown day settles nothing."""
    if day is None or written_on is None or precision == "inferred":
        return day, status
    if precision == "year":
        # Nothing but the words can tell: "opening next year", read as this year.
        if day.year == written_on.year and re.search(r"\bnext\s+year\b", words, re.I) \
                and str(day.year) not in words and status in ("opening_soon", "future_announcement"):
            return day.replace(year=day.year + 1), status
        return day, status

    # A month is asked about by the end that is nearer the article (the 28th, which every year has).
    last = day.replace(day=28) if precision == "month" else day
    later = new_year.ahead(last.isoformat(), written_on, words)
    earlier = new_year.behind(day.isoformat(), written_on, words)
    if later == last.isoformat() and earlier == day.isoformat():
        return day, status                                  # near enough to the article to be right

    said, dated = _said(name, words, day, precision)
    if dated:
        return day, status
    if later != last.isoformat():
        if said == "upcoming" or (said is None and status in ("opening_soon", "future_announcement")):
            moved = day.replace(year=day.year + 1)
            still_to_come = date_type.fromisoformat(later) >= today
            return moved, "opening_soon" if still_to_come and status in (None, "already_open") else status
    elif said == "opened" or (said is None and status == "already_open"):
        return day.replace(year=day.year - 1), "already_open"
    return day, status
