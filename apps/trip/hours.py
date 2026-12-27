"""Is a place open when the itinerary says you will be there?

The `Hours` column in the trip's Places database is free text, written by
whoever researched the place, and it is the only record of opening hours there
is. It comes in a handful of shapes:

    Mon-Sat 13:00-17:30 & 18:30-23:00 · Closed: Sun
    Tue–Thu 3–11pm; Fri–Sat 2pm–midnight; Sun 2–9pm (MICHELIN 2026) · Closed: Monday
    Sun-Thu 18:00-01:00; Fri-Sat 18:00-02:00
    Wed–Mon 1–11pm; seatings Mon/Wed/Thu 1:30, 4:30, 8:30pm …
    Sources conflict. Chilango (Dec 2023): Tue-Wed 13:30-00:00, … AAA: Mon-Sat 14:00-23:00.

This module turns that into intervals per weekday and answers one question per
stop. **It is allowed to say "I don't know"**, and does so whenever the text
does not parse — an answer of "open" on a sentence it could not read is worse
than no answer, because it will be believed on the day.

Four outcomes, and the difference between the last two matters:

  * ``open``       the planned time falls inside the listed hours
  * ``closed``     the text names this weekday as closed
  * ``outside``    the day has hours, and the planned time misses them
  * ``not-listed`` the text lists other days and not this one — probably
                   closed, but nothing *says* so
  * ``conflict``   the text itself says its sources disagree
  * ``unknown``    nothing to check against

Times past midnight are kept as minutes past 24:00 on the day they started, so
`Fri-Sat 18:00-02:00` is Friday 1080–1560, and a 01:00 nightcap on Saturday
is checked against Friday's spill as well as Saturday's own hours.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, List, Mapping, Optional, Set, Tuple

DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_DAY_KEYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

Interval = Tuple[int, int]          # minutes from 00:00; end may pass 1440

# A day name in any of the spellings the research used: Mon, Tues, Thurs,
# Monday, Mondays. Anchored on a word boundary so "Sunday" is a day and "sunset" is not.
_DAY = r"(?:mon|tue|wed|thu|fri|sat|sun)(?:day|s|rs|nesday|rsday|urday|sday)?s?\.?"
_DAY_RE = re.compile(r"\b(" + _DAY + r")\b", re.I)
_DASH = r"\s*(?:[-–—]|to)\s*"
_DAY_RANGE = _DAY + r"(?:" + _DASH + _DAY + r")?"
_DAY_SPEC = r"(?:daily|every\s+day|" + _DAY_RANGE + r"(?:\s*(?:&|,|and|/)\s*" + _DAY_RANGE + r")*)"

_TIME = r"(?:noon|midnight|\d{1,2}(?::\d{2})?\s*(?:am|pm|a\.m\.|p\.m\.)?)"
_TIME_RANGE = _TIME + r"\s*[-–—]\s*" + _TIME
_TIMES = _TIME_RANGE + r"(?:\s*(?:&|and|,)\s*" + _TIME_RANGE + r")*"

_GROUP_RE = re.compile(r"\b(" + _DAY_SPEC + r")\s*:?\s*(" + _TIMES + r")", re.I)
_TIME_RANGE_RE = re.compile(r"(" + _TIME + r")\s*[-–—]\s*(" + _TIME + r")", re.I)
_TIME_PARTS_RE = re.compile(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?", re.I)

# A closed day named beside the hours: "Daily 1pm-11pm, closed Mondays", "Daily 1pm-11pm except Mon".
_CLOSED_INLINE_RE = re.compile(r"\b(?:closed(?:\s+(?:on|every))?|except(?:\s+(?:on|for))?)\s*:?\s*("
                               + _DAY_RANGE + r"(?:\s*(?:&|,|and|/)\s*" + _DAY_RANGE + r")*)(?!\w)", re.I)
# Not every week: one date ("Closed Mon Oct 26"), part of a day ("Closed Mon lunch"), or one source's word
# ("closed Sun per AAA"). None of them closes that weekday.
_NOT_WEEKLY_RE = re.compile(r"\s*(?:\d|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d|per\b"
                            r"|(?:morning|lunch|brunch|afternoon|evening|dinner|night)s?\b|of\b)", re.I)
_BEFORE_CLOSED = ("am", "pm", "a.m.", "p.m.", "noon", "midnight", "and", "but", "daily", "day", "is")
_ONE_OF_THE_MONTH_RE = re.compile(r"\b(?:first|second|third|fourth|last|1st|2nd|3rd|4th|some|alternate)\s*$", re.I)

# Words that mean the text does not trust itself. Kept separate from parsing:
# a schedule can parse cleanly and still say "verify".
_CONFLICT_RE = re.compile(r"\bconflict|\bdisagree|\bconflicting\b", re.I)
_CAVEAT_RE = re.compile(r"\bverify\b|not confirmed|\bbelieved\b|unconfirmed", re.I)

# "Guided visits by appointment only … Bookstore Mon-Fri 11:00-17:00" — the only
# hours in that note are the shop's. Reading them as the house's would answer
# "open" for a visit that is decided by a booking, not a door.
_APPOINTMENT_RE = re.compile(r"by appointment", re.I)
_ALL_DAY_RE = re.compile(r"\b(?:open\s+)?(?:24\s*(?:hours|hrs|h)\b|24/7\b)", re.I)


@dataclass
class Schedule:
    raw: str
    intervals: Dict[int, List[Interval]] = field(default_factory=dict)
    closed: Set[int] = field(default_factory=set)
    conflict: bool = False
    caveat: bool = False
    appointment: bool = False
    # "Google Maps" when a "Sources conflict." note was read from its Google
    # Maps part alone; the other sources are still in `raw` for a person.
    basis: Optional[str] = None

    @property
    def parsed(self) -> bool:
        return bool(self.intervals) or bool(self.closed)


@dataclass
class Check:
    status: str
    detail: str

    def as_dict(self) -> dict:
        return {"status": self.status, "detail": self.detail}


def _day_index(token: str) -> Optional[int]:
    key = token.strip(" .").lower()[:3]
    return _DAY_KEYS.index(key) if key in _DAY_KEYS else None


def _days(spec: str) -> List[int]:
    """`Tue & Thu-Sun` -> [1, 3, 4, 5, 6]. Ranges wrap: `Wed–Mon` is six days."""
    spec = spec.strip()
    if re.match(r"daily|every\s+day", spec, re.I):
        return list(range(7))
    out: List[int] = []
    for part in re.split(r"\s*(?:&|,|\band\b|/)\s*", spec):
        ends = [_day_index(t) for t in re.split(_DASH, part) if t.strip()]
        ends = [e for e in ends if e is not None]
        if not ends:
            continue
        if len(ends) == 1:
            out.append(ends[0])
            continue
        first, last = ends[0], ends[-1]
        i = first
        while True:
            out.append(i)
            if i == last:
                break
            i = (i + 1) % 7
    return sorted(set(out))


def _one_by_one(spec: str) -> List[int]:
    """The days `spec` names by themselves, not inside a range: `Mon & Wed-Fri` -> [0]."""
    spec = spec.strip()
    if re.match(r"daily|every\s+day", spec, re.I):
        return []
    parts = re.split(r"\s*(?:&|,|\band\b|/)\s*", spec)
    return [d for part in parts if len(_days(part)) == 1 for d in _days(part)]


_DAY_RANGE_RE = re.compile(r"\b" + _DAY_RANGE + r"(?!\w)", re.I)


def _closed_spans(text: str, start: int = 0, end: Optional[int] = None) -> List[Tuple[int, int]]:
    """Where `text` ("Mondays", "Mon-Tue & Sun") names days closed every week."""
    return [m.span() for m in _DAY_RANGE_RE.finditer(text, start, len(text) if end is None else end)
            if not _NOT_WEEKLY_RE.match(text[m.end():]) and not _ONE_OF_THE_MONTH_RE.search(text[:m.start()])]


def _take_closed_asides(part: str, closed: Set[int]) -> str:
    """"Daily 1-11pm, closed Mondays": its days added to `closed`, and the text without them, so what is
    left reads as hours alone. "Bookstore closed Sun" is the shop's day, not the place's."""
    for aside in list(_CLOSED_INLINE_RE.finditer(part)):
        word = re.search(r"([a-z][a-z.']*)$", part[:aside.start()].rstrip(), re.I)
        if word and word.group(1).lower() not in _BEFORE_CLOSED:
            continue
        for start, end in _closed_spans(part, *aside.span(1)):
            closed.update(_days(part[start:end]))
            part = part[:start] + " " * (end - start) + part[end:]
    return part


def _clock(token: str) -> Tuple[Optional[int], Optional[int], Optional[str]]:
    """(hour, minute, meridiem) with meridiem one of 'am', 'pm', 'abs'."""
    token = token.strip().lower()
    if token == "noon":
        return 12, 0, "abs"
    if token == "midnight":
        return 24, 0, "abs"
    m = _TIME_PARTS_RE.fullmatch(token)
    if not m:
        return None, None, None
    mer = (m.group(3) or "").replace(".", "") or None
    return int(m.group(1)), int(m.group(2) or 0), mer


def _minutes(hour: int, minute: int, mer: Optional[str]) -> int:
    if mer == "abs" or mer is None:
        return hour * 60 + minute
    hour = hour % 12 + (12 if mer == "pm" else 0)
    return hour * 60 + minute


def _interval(start: str, end: str) -> Optional[Interval]:
    """One `13:00-17:30` or `5–11pm` or `2pm–midnight` as minutes.

    A bare start borrows the end's meridiem — `5–11pm` is five in the evening —
    unless that would put it after the end, as in `11–2pm`, which is a morning
    start. Two bare numbers are a 24-hour clock: that is how every such range
    in the research is written (`13:30-00:00`).
    """
    sh, sm, smer = _clock(start)
    eh, em, emer = _clock(end)
    if sh is None or eh is None:
        return None
    if smer is None and emer in ("am", "pm"):
        smer = emer
        if _minutes(sh, sm, smer) > _minutes(eh, em, emer) and emer == "pm":
            smer = "am"
    if emer is None and smer in ("am", "pm"):
        emer = smer
        if _minutes(eh, em, emer) <= _minutes(sh, sm, smer):
            emer = "pm" if smer == "am" else "am"
    s = _minutes(sh, sm, smer)
    e = _minutes(eh, em, emer)
    if e <= s:
        e += 1440                        # past midnight: belongs to the start day
    if s >= 1440 or e - s > 1440:
        return None
    return s, e


# Since 2026-10-22 a disputed note leads with Google Maps, then names the
# others: "Sources conflict. Google Maps: Mon-Sun 08:00-21:00. Time Out México
# (2012): Mon-Fri 08:00-22:00 …". The Notion guide says to read the Google
# Maps part only. Read whole, both sets of hours merged into one schedule.
_GOOGLE_RE = re.compile(r"^sources conflict\.\s*google maps(?:\s*\([^)]*\))?\s*:\s*", re.I)
# The next source starts after a full stop: ". Chilango (Apr 2025):",
# "). World's 50 Best (2026):", ". Venue site:".
_NEXT_SOURCE_RE = re.compile(r"\.\s+(?=[^.:·]{1,60}?:)")


def _google_part(raw: str) -> Optional[str]:
    lead = _GOOGLE_RE.match(raw)
    if not lead:
        return None
    rest = raw[lead.end():]
    cut = _NEXT_SOURCE_RE.search(rest)
    return (rest[:cut.start()] if cut else rest).strip()


# A real hours note is a line or two. The patterns above take time that grows with
# the square of the text, so no more of it than this is read.
MAX_CHARS = 2000


def parse(text: Optional[str]) -> Schedule:
    raw = (text or "").strip()
    schedule = Schedule(raw=raw)
    raw = raw[:MAX_CHARS]
    if not raw:
        return schedule
    google = _google_part(raw)
    read = google if google else raw
    schedule.basis = "Google Maps" if google else None
    schedule.conflict = not google and bool(_CONFLICT_RE.search(raw))
    schedule.caveat = bool(_CAVEAT_RE.search(read))
    # Any source saying "by appointment" decides it: the booking, not a door.
    schedule.appointment = bool(_APPOINTMENT_RE.search(raw))

    named: Set[int] = set()              # days given hours by name, not inside a range
    parts = re.split(r"\s*·\s*", read)
    while parts:
        part = parts.pop(0)
        closed = re.match(r"\s*closed\s*:?\s*(.*)", part, re.I)
        if closed:
            body = closed.group(1)
            # "Closed Mon; Tue-Sun 1-11pm": what follows is the hours, not more closed days.
            split = re.match(r"([^;.]*)[;.]\s*(.+)", body, re.S)
            if split and _GROUP_RE.search(split.group(2)):
                body = split.group(1)
                parts.insert(0, split.group(2))
            # "Closed: unknown (Mon per Chilango, Sun per AAA)" names days it is
            # *not* sure about. Taking them as closed would invent a fact.
            if re.search(r"unknown|conflict|omits|\?", body, re.I):
                continue
            body = re.sub(r"\([^)]*\)", " ", body)
            for start, end in _closed_spans(body):
                schedule.closed.update(_days(body[start:end]))
            continue

        part = _take_closed_asides(part, schedule.closed)
        # Parentheticals are sources and asides ("(MICHELIN 2026)", "(Thu 'Noche
        # Azul' 17:15-21:00)"). An aside's hours are an exception, not the
        # schedule, and reading them as one would open Casa Azul until nine.
        body = re.sub(r"\([^)]*\)", " ", part)
        body = body.replace("~", "")
        # "Open 24 hours" (Los Cocuyos) is midnight to midnight, every day
        # unless days are named. Read as unknown, it was the one place open
        # at 3am reported as maybe shut.
        if _ALL_DAY_RE.search(body):
            body = _ALL_DAY_RE.sub(" 00:00-24:00 ", body)
            if not _DAY_RE.search(body) and not re.search(r"\bdaily\b", body, re.I):
                body = "Daily " + body
        for group in _GROUP_RE.finditer(body):
            days = _days(group.group(1))
            for tr in _TIME_RANGE_RE.finditer(group.group(2)):
                span = _interval(tr.group(1), tr.group(2))
                if span is None:
                    continue
                named.update(_one_by_one(group.group(1)))
                for d in days:
                    schedule.intervals.setdefault(d, []).append(span)

    for d in schedule.intervals:
        schedule.intervals[d] = sorted(set(schedule.intervals[d]))
    # "Daily 1-11pm · Closed Mondays": the named closed day is the more specific
    # claim, and wins over a range it falls in (Daily, Mon-Sun). A day given hours
    # by its own name and also named closed is a contradiction; there the hours stand.
    schedule.closed -= named
    for d in schedule.closed:
        schedule.intervals.pop(d, None)
    return schedule


# Minutes a named part of the day must share with the opening hours.
MIN_OVERLAP = 60


def _fmt(minutes: int) -> str:
    minutes %= 1440
    return "{:02d}:{:02d}".format(minutes // 60, minutes % 60)


def _fmt_span(span: Interval) -> str:
    return "{}–{}".format(_fmt(span[0]), _fmt(span[1]))


def check(schedule: Schedule, on: date, window: Optional[Tuple[int, int]],
          exact: bool = False) -> Check:
    """Would this place be open for a stop on `on` during `window`?

    `window` is (start, end) in minutes; `exact=True` means the stop names a
    time ("20:00"), and the place must already be open at that minute. A named
    part of the day ("Dinner") only has to overlap. `None` checks the day alone.
    """
    if not schedule.raw:
        return Check("unknown", "no hours recorded")
    if schedule.conflict:
        return Check("conflict", "the hours note says its sources disagree")
    if schedule.appointment:
        return Check("unknown", "visits are by appointment — the booking decides")
    if not schedule.parsed:
        return Check("unknown", "hours could not be read")

    day = on.weekday()
    name = DAY_NAMES[day]
    if day in schedule.closed:
        return Check("closed", "closed on {}s".format(name))

    own = schedule.intervals.get(day, [])
    # Yesterday's hours that run past midnight, moved onto today's clock.
    spill = [(s - 1440, e - 1440) for s, e in schedule.intervals.get((day - 1) % 7, [])
             if e > 1440]
    if not own and not spill:
        if schedule.intervals:
            return Check("not-listed", "no hours listed for {}".format(name))
        return Check("unknown", "hours could not be read")

    caveat = " (the note says to verify)" if schedule.caveat else ""
    if schedule.basis:
        caveat += " (per {}; other sources disagree)".format(schedule.basis)
    listed = ", ".join(_fmt_span(s) for s in own) or "closed"
    if window is None:
        if not own:
            return Check("not-listed", "no hours listed for {}".format(name))
        return Check("open", "open {} {}{}".format(name, listed, caveat))

    start, end = window
    # A part of the day has to overlap the hours by enough to *be* that meal:
    # "Dinner" is 19:30–22:00, and a place shutting at 20:00 overlaps it by
    # half an hour. Plain overlap called that open. Contramar, Tuesday.
    need = min(MIN_OVERLAP, end - start)
    for s, e in own + spill:
        if exact and s <= start < e:
            return Check("open", "open {}{}".format(_fmt_span((s, e)), caveat))
        if not exact and min(end, e) - max(start, s) >= need:
            return Check("open", "open {}{}".format(_fmt_span((s, e)), caveat))

    if not own:
        return Check("not-listed", "no hours listed for {}".format(name))
    return Check("outside", "{} hours are {}; planned {}".format(
        name, listed, _fmt(start) if exact else _fmt_span(window)))


def minutes_left(schedule: Schedule, on: date, minute: int) -> Optional[int]:
    """Minutes until this place closes, if it is open at `minute` on `on`.

    None when it is not open then, or when that cannot be known. Yesterday's
    hours past midnight count, as they do in `check`.
    """
    if schedule.conflict or schedule.appointment or not schedule.intervals:
        return None
    day = on.weekday()
    spans = list(schedule.intervals.get(day, []))
    spans += [(s - 1440, e - 1440) for s, e in schedule.intervals.get((day - 1) % 7, []) if e > 1440]
    for s, e in spans:
        if s <= minute < e:
            return e - minute
    return None


# ── When is a stop? ──────────────────────────────────────────────────────────

# Parts of the day the itinerary uses instead of a clock time. Mexico City eats
# late — lunch is the main meal and runs into the afternoon — and these are set
# for that, so "Dinner" at a place that closes at 20:00 is flagged, correctly.
# Checked in this order, so the longer phrase wins: "late afternoon" before
# "late", "nightcap" before "night". Every phrase here is one the Mexico City
# itinerary actually uses; "Late afternoon" was being read as "Late" — ten at
# night — until the list was checked against the real column.
_NAMED = {
    "late afternoon": (16 * 60, 19 * 60),
    # "Late lunch after landing" is lunch, not ten at night.
    "late lunch": (14 * 60 + 30, 16 * 60 + 30),
    "late morning": (10 * 60 + 30, 12 * 60 + 30),
    "early evening": (17 * 60, 19 * 60),
    "nightcap": (22 * 60, 25 * 60),
    "late": (22 * 60, 25 * 60),
    "breakfast": (8 * 60 + 30, 10 * 60 + 30),
    "brunch": (10 * 60, 13 * 60),
    "morning": (9 * 60, 12 * 60),
    "midday": (12 * 60, 15 * 60),
    "lunch": (13 * 60 + 30, 16 * 60),
    "afternoon": (14 * 60, 18 * 60),
    "aperitivo": (18 * 60, 20 * 60),
    # Sunset in Mexico City at the end of October is a little after six, and
    # the city keeps no daylight saving, so it does not move with the US change.
    "sunset": (17 * 60 + 30, 19 * 60),
    "dusk": (18 * 60, 19 * 60 + 30),
    "evening": (18 * 60, 21 * 60),
    "dinner": (19 * 60 + 30, 22 * 60),
    "night": (21 * 60, 24 * 60),
}

_STOP_TIME_RE = re.compile(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", re.I)


def stop_window(time_text: Optional[str],
                meals: Optional[Mapping[str, Tuple[int, int]]] = None) -> Tuple[Optional[Tuple[int, int]], bool]:
    """`"~6:30pm"` -> ((1110, 1170), True); `"Dinner"` -> ((1170, 1320), False).

    Unrecognized text ("After", "Alt.") gives (None, False): the day can still
    be checked, the time cannot.

    `meals` is the trip's own windows (config.py), laid over the table above:
    a name the table has keeps its place in the order (the longer phrase has
    to be checked first), a name it has not is checked last.
    """
    text = (time_text or "").strip()[:MAX_CHARS].lower().lstrip("~").strip()
    if not text:
        return None, False
    table = {**_NAMED, **meals} if meals else _NAMED
    for name, span in table.items():
        if name in text:
            return span, False
    # "7–11pm", "8–10am": a span, with the meridiem borrowed the way opening
    # hours borrow it. Read as a single time, "7–11pm" was seven in the morning.
    ranged = _TIME_RANGE_RE.match(text)
    if ranged:
        span = _interval(ranged.group(1), ranged.group(2))
        if span:
            return span, False
    m = _STOP_TIME_RE.match(text)
    if not m:
        return None, False
    hour, minute, mer = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
    if mer:
        hour = hour % 12 + (12 if mer == "pm" else 0)
    if hour > 24 or minute > 59:
        return None, False
    start = hour * 60 + minute
    return (start, start + 60), True
