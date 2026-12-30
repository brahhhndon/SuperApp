"""What a restaurant's page says of it, for quick capture (server/capture.py).

Read by rule, never by a model: schema.org data, the MICHELIN Guide's own page,
and the booking links on it. Anything the page does not say, or says two ways,
is left blank for the person. No network.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import urlparse

from core import availability, geo_nyc, page_text

DAYS = ("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat")          # Sunday first, as Open days is kept
_FULL = ("sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday")
PRICES = ("$", "$$", "$$$", "$$$$")
BOROUGHS = ("Manhattan", "Brooklyn", "Queens", "Bronx", "Staten Island", "Westchester", "New Jersey")
STARS = {"★": "*", "★★": "**", "★★★": "***"}
MICHELIN = ("*", "**", "***", "Bib Gourmand", "Recommended")
GUIDE = "guide.michelin.com"
# A place open past this hour serves dinner, which is what Open days is about.
DINNER_ENDS_AFTER = 18 * 60


# ── The booking page ─────────────────────────────────────────────────────────

def booking_page(url: Optional[str]) -> str:
    """A link to a restaurant's own booking page, without its tracking, or ""
    for anything else: a guide, a website, a platform's search or sign-up page."""
    try:
        parsed = urlparse((url or "").strip())
        if parsed.scheme not in ("http", "https"):
            return ""
        resy = availability.resy_page(url) if availability.platform_of(url) == "resy" else None
        if resy:
            return "https://resy.com/cities/{city}/venues/{slug}".format(**resy)
        # By its name when it has one: a link's `restref` is the site it was put on.
        table = availability.opentable_page(parsed._replace(query="").geturl()) or availability.opentable_page(url)
        if table:
            return table
        tock = availability.tock_page(url)
        if tock:
            return "https://www.exploretock.com/{}".format(tock["slug"])
        rooms = availability.sevenrooms_page(url)
        if rooms and not re.search(r"/(?:subscription|waitlist|events?)\b", parsed.path, re.I):
            return "https://www.sevenrooms.com/explore/{}/reservations/create/search".format(rooms)
    except ValueError:                                 # an address nothing can read
        pass
    return ""


def booking_pages(html: str) -> List[str]:
    """Every booking page the page links to, each once, in order."""
    return list(dict.fromkeys(found for found in map(booking_page, page_text.with_links(html)[1]) if found))


# ── Hours ────────────────────────────────────────────────────────────────────

def _day(name: Any) -> Optional[int]:
    """"Mo", "Mon", "Monday" and "http://schema.org/Monday" are 1."""
    said = str(name or "").rsplit("/", 1)[-1].strip().lower()
    return next((i for i, full in enumerate(_FULL) if len(said) >= 2 and full.startswith(said)), None)


def _clock(text: Any) -> Optional[int]:
    """"17:00", "17:00:00" and "5:30 PM" in minutes."""
    m = re.fullmatch(r"\s*(\d{1,2})(?::(\d{2}))?(?::\d{2})?\s*([AP]M)?\s*", str(text or ""), re.I)
    if not m or int(m.group(1)) > 24:
        return None
    hour = int(m.group(1))
    if m.group(3):
        hour = hour % 12 + (12 if m.group(3).upper() == "PM" else 0)
    return hour * 60 + int(m.group(2) or 0)


def _dinner(opens: Any, closes: Any) -> bool:
    start, end = _clock(opens), _clock(closes)
    return start is not None and end is not None and (end > DINNER_ENDS_AFTER or end <= start)


def _named(days: Iterable[int]) -> str:
    """"Tue, Wed". Blank for every day, which is how the app keeps it, and for none:
    a place with no dinner is not one that is never open."""
    found = set(days)
    return "" if len(found) == 7 else ", ".join(DAYS[i] for i in sorted(found))


def _span(text: str) -> List[int]:
    """The days of "Mo-Fr" or "Mo,We"."""
    out: List[int] = []
    for part in text.split(","):
        names = re.split(r"\s*[-–]\s*", part.strip())
        ends = [day for day in map(_day, names) if day is not None]
        if len(ends) != len(names) or len(ends) > 2:
            return []
        first, last = ends[0], ends[-1]
        out += [(first + n) % 7 for n in range((last - first) % 7 + 1)]
    return out


def _schema_days(thing: Dict[str, Any]) -> str:
    dinners: Set[int] = set()
    written = thing.get("openingHours") or []
    for line in [written] if isinstance(written, str) else written if isinstance(written, list) else []:
        m = re.fullmatch(r"\s*([A-Za-z ,–-]+?)\s+(\d[\d:]*)\s*[-–]\s*(\d[\d:]*)\s*", str(line))
        if m and _dinner(m.group(2), m.group(3)):
            dinners.update(_span(m.group(1)))
    spec = thing.get("openingHoursSpecification") or []
    for row in [spec] if isinstance(spec, dict) else spec if isinstance(spec, list) else []:
        # Hours for one holiday are not the week's.
        if not isinstance(row, dict) or row.get("validFrom") or row.get("validThrough"):
            continue
        if _dinner(row.get("opens"), row.get("closes")):
            days = row.get("dayOfWeek")
            dinners.update(d for d in map(_day, days if isinstance(days, list) else [days]) if d is not None)
    return _named(dinners)


def _guide_days(lines: List[str]) -> str:
    """The Guide's own list: each day's name on a line, then "closed" or its hours.
    All seven, or none of it is taken."""
    week: Dict[int, List[str]] = {}
    at: Optional[int] = None
    for line in lines:
        if line.lower() in _FULL:
            at = _FULL.index(line.lower())
            if at in week:
                break
            week[at] = []
        elif at is not None:
            hours = re.findall(r"(\d{1,2}(?::\d{2})? [AP]M)\s*-\s*(\d{1,2}(?::\d{2})? [AP]M)", line)
            if not hours and line.lower() != "closed":
                if len(week) == 7:
                    break
                week, at = {}, None                    # a day named in the prose
                continue
            week[at] += ["dinner" if _dinner(*h) else "day" for h in hours] or ["closed"]
    if len(week) != 7 or not all(week.values()):
        return ""
    return _named(day for day, said in week.items() if "dinner" in said)


# ── The page ─────────────────────────────────────────────────────────────────

def _things(value: Any) -> List[Dict[str, Any]]:
    return [x for x in (value if isinstance(value, list) else [value]) if isinstance(x, dict)]


def _zip(thing: Dict[str, Any]) -> str:
    said = " ".join(str(a.get("postalCode") or "") for a in _things(thing.get("address")))
    m = re.match(r"\s*(\d{5})\b", said)
    return m.group(1) if m else ""


def _the_place(blocks: List[List[Dict[str, Any]]], is_place) -> Dict[str, Any]:
    """The one restaurant the page is about. A site for several places names them
    under its company: then the one in New York, if there is one only."""
    every = [thing for things in blocks for thing in things]
    own = [t for t in every if is_place(t)]
    if own:
        return own[0] if len({str(t.get("name")) for t in own}) == 1 else {}
    under = [s for t in every for s in _things(t.get("subOrganization")) if is_place(s) and geo_nyc.borough_of(zip_code=_zip(s))]
    return under[0] if len(under) == 1 else {}


def _guide(html: str) -> Dict[str, str]:
    """What the MICHELIN Guide says only in words: its distinction, the price in
    dollar signs, every cuisine and the hours."""
    head = page_text.head(html)
    said = head.meta.get("og:description") or head.meta.get("description") or ""
    m = re.search(r"[–-] an? (?:(One|Two|Three) Stars?\b|(Bib Gourmand)\b|(MICHELIN restaurant)\b)", said)
    stars = {"One": "*", "Two": "**", "Three": "***"}
    michelin = (stars.get(m.group(1) or "") or ("Bib Gourmand" if m.group(2) else "Recommended")) if m else ""
    lines = page_text.strip_html(html).split("\n")

    def after(label: str) -> str:
        return next((lines[i + 1] for i, line in enumerate(lines[:-1]) if line == label), "")

    price = after("Price:")
    return {"michelin": michelin, "price": price if price in PRICES else "", "cuisine": after("Cuisine:")[:100],
            "openDays": _guide_days(lines)}


def area_of(neighborhood: str) -> str:
    """The borough a neighborhood is in, or "" when it is not one known here."""
    key = geo_nyc.resolve_neighborhood(neighborhood)
    borough = geo_nyc.NEIGHBORHOOD_TO_BOROUGH.get(key or "")
    return geo_nyc.BOROUGHS[borough]["label"] if borough else ""


def read(html: str, url: str, blocks: List[List[Dict[str, Any]]], is_place) -> Tuple[Dict[str, str], str]:
    """(fields, note): what the page says, by capture's field names, and a line
    for the card when the booking page could not be told."""
    thing = _the_place(blocks, is_place)
    zip_code = _zip(thing)
    borough = geo_nyc.borough_of(zip_code=zip_code)
    near = geo_nyc.neighborhoods_of(zip_code=zip_code) if zip_code else []
    price = str(thing.get("priceRange") or "").strip()
    found = {
        "price": price if price in PRICES else "",
        "borough": geo_nyc.BOROUGHS[borough]["label"] if borough else "",
        # A zip shared by two neighborhoods does not say which.
        "neighborhood": (geo_nyc.neighborhood_label(near[0]) or "").split(",")[0] if len(near) == 1 else "",
        "openDays": _schema_days(thing),
    }
    if (urlparse(url).hostname or "").lower() == GUIDE:
        found.update({k: v for k, v in _guide(html).items() if v})
    own = booking_page(url)
    pages = [own] if own else booking_pages(html)
    if len(pages) == 1:
        found["bookingUrl"] = pages[0]
        return found, ""
    return found, ("This page links to {} booking pages, so none was picked.".format(len(pages)) if pages
                   else "No booking page was found on this link.")


# ── What a person may have typed ─────────────────────────────────────────────

def open_days(text: str) -> str:
    """The days in "Tue, Wed" that are days, in the app's own words."""
    return _named(d for d in map(_day, re.split(r"[\s,;]+", text or "")) if d is not None)


def open_days_numbers(text: str) -> Optional[List[int]]:
    """As Date Night keeps them (Sunday = 0); None when none is named."""
    return [DAYS.index(d) for d in open_days(text).split(", ") if d] or None


def one_of(value: str, allowed: Iterable[str]) -> str:
    return next((a for a in allowed if a.lower() == value.lower()), "")
