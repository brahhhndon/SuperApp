"""
NYC Today: the city's events for a day, from public listings.

FastAPI routes mounted by the merged server under /api/city. A search fans out
to the no-model sources (Dice, RA, Songkick, Do NYC, Ticketmaster, Eventbrite,
Luma, NYC Parks, NYC Open Data, Reddit) and two that a model reads (the skint
and the local blogs), then dedupes, ranks and caches the result. Also here:
saved events, digests, follows (follows.py) and venue pins (venue_geo.py).
"""

from fastapi import APIRouter, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response

import access_gate
import follows as followlib
import venue_geo as venuegeo
# Imported under its full name: `geo` is already a local variable inside
# _fetch_luma (Luma's geo_address_info blob), and two different things by
# that name in one file is a trap waiting for someone.
from core import clock
from core import fetch as corefetch
from core import geo_nyc
from core import new_year
from core import page as corepage
from core import page_text
from core.access import UNOBSERVED_PATHS
from core import access as coreaccess
from core import cooldown as corecooldown
from core import ics as coreics
from core import budget as corebudget
from core import llm as corellm

import backups
import sources_registry
import httpx
import html as ihtml
import json
import os
import re
import base64
import hashlib
import secrets
import sqlite3
import asyncio
import contextvars
import sys
import threading
import time as _time
from collections import Counter
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qs, urljoin, urlparse
from datetime import datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

NYC_TZ = ZoneInfo("America/New_York")

# FastAPI, not Flask. The scrapers became coroutines when the threading model
# was converted; this is the other half of that — a WSGI app cannot run them on
# a shared event loop, which is what Phase 4 needs when city, dining and kitchen
# become one process. Under WSGI the routes below drove `asyncio.run` per
# request; now they simply await.
app = FastAPI(
    title="NYC Today",
    description="What's actually happening in the neighborhood.",
    docs_url=None,
    redoc_url=None,
)

# --- Deployment config (env-driven so the container needs no code changes) ---
def _env_flag(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except Exception:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except Exception:
        return default


# Cloudflare Access sits in front of this app in the hosted setup and injects the
# authenticated user's email. That header is only trustworthy when the container
# is genuinely unreachable except through the tunnel, so trusting it is opt-in —
# anyone on the LAN could otherwise set it by hand and read another user's digests.
TRUST_CF_ACCESS_HEADER = _env_flag("TRUST_CF_ACCESS_HEADER", False)

DIGEST_ROOT      = os.environ.get("DIGEST_DIR") or os.path.join(os.path.dirname(__file__), "digests")
CACHE_TTL        = _env_int("CACHE_TTL_SECONDS", 900)       # 15 min
MAX_CONCURRENT   = _env_int("MAX_CONCURRENT_SEARCHES", 3)
RATE_LIMIT_MAX   = _env_int("RATE_LIMIT_SEARCHES", 20)      # per IP
RATE_LIMIT_WINDOW = _env_int("RATE_LIMIT_WINDOW_SECONDS", 300)

# Only same-origin in the hosted setup; the browser and API share a host.
if _env_flag("ALLOW_CORS", True):
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

# Flask needed a secret key to sign its session cookie. Nothing here uses a
# session — the only cookie is the anonymous digest id, which is set and read
# verbatim — so there is nothing left to sign.

# --- Config ---

# Everything borough-specific lives here. Each source used to hardcode its own
# Brooklyn test; they now all read from this table, so switching on another
# borough is filling in one entry and adding it to ENABLED_BOROUGHS — not
# touching eleven fetchers.
#
#   zips            postal codes, used to resolve an address to a borough
#   park_prefix     NYC Parks park IDs are borough-prefixed (B/M/Q/R/X)
#   open_data       value of event_borough in the city's permitted-events table
#   eventbrite      slug in eventbrite.com/d/<slug>/all-events/
#   dice_tokens     neighborhood words that appear in Dice event URL slugs
#   meetup_locality localities Meetup reports for venues in this borough
#   reddit_subs     subreddits worth searching for this borough
#   neighborhoods   the picker options, ordered
BOROUGHS = {
    "brooklyn": {
        "label": "Brooklyn",
        "enabled": True,
        "park_prefix": "B",
        "open_data": "Brooklyn",
        "dice_tokens": ("brooklyn", "williamsburg", "bushwick", "greenpoint",
                        "bed-stuy", "gowanus", "park-slope", "crown-heights"),
        "meetup_locality": {"brooklyn", "kings county", "kings"},
        "meetup_search": "us--ny--Brooklyn",
        "reddit_subs": ["brooklyn", "williamsburg", "bushwick", "greenpoint"],
    },

    # ── Not yet switched on ───────────────────────────────────────────────────
    # The plumbing reads these the same way it reads Brooklyn. To enable one:
    # fill in its neighborhoods, set "enabled": True, and add its key to the
    # ENABLED_BOROUGHS env var. No fetcher changes required.
    "manhattan": {
        "label": "Manhattan",
        "enabled": False,
        "park_prefix": "M",
        "open_data": "Manhattan",
        "dice_tokens": ("manhattan", "new-york", "lower-east-side", "east-village",
                        "west-village", "harlem", "chelsea", "soho"),
        "meetup_locality": {"manhattan", "new york", "new york county"},
        "meetup_search": "us--ny--New York",
        # Not "AskNYC": it is one of the two city-wide subs every borough gets
        # anyway, and listing it here made it count as both a borough-specific
        # sub and a generic one — so the rule that specific ones are polled
        # first could not be stated about Manhattan at all.
        "reddit_subs": ["nyc", "Manhattan"],
    },
    "queens": {
        "label": "Queens",
        "enabled": False,
        "park_prefix": "Q",
        "open_data": "Queens",
        "dice_tokens": ("queens", "astoria", "long-island-city", "ridgewood", "flushing"),
        "meetup_locality": {"queens", "queens county", "astoria", "long island city"},
        "meetup_search": "us--ny--Queens",
        "reddit_subs": ["Queens", "astoria", "LongIslandCity"],
    },
    "bronx": {
        "label": "The Bronx",
        "enabled": False,
        "park_prefix": "X",
        "open_data": "Bronx",
        "dice_tokens": ("bronx",),
        "meetup_locality": {"bronx", "bronx county"},
        "meetup_search": "us--ny--Bronx",
        "reddit_subs": ["bronx"],
    },
    "staten-island": {
        "label": "Staten Island",
        "enabled": False,
        "park_prefix": "R",
        "open_data": "Staten Island",
        "dice_tokens": ("staten-island",),
        "meetup_locality": {"staten island", "richmond county"},
        "meetup_search": "us--ny--Staten Island",
        "reddit_subs": ["statenisland"],
    },
}

# Which boroughs actually run. Defaults to whatever is marked enabled above;
# override with ENABLED_BOROUGHS=brooklyn,queens to switch more on.
_env_boroughs = [b.strip().lower() for b in os.environ.get("ENABLED_BOROUGHS", "").split(",") if b.strip()]
# Which subreddit covers a neighborhood. **Source naming, not geography** — it
# is how reddit names a place, exactly like a Dice token or an Eventbrite slug, so
# it stays here and `core/geo_nyc.py` knows nothing about reddit.
#
# It lived inside the neighborhood dicts until the geography moved out, and this
# is the better home anyway: the list is short, it changes when reddit changes
# rather than when the city does, and a missing entry is obvious at a glance.
#
# Every name was probed individually with `scripts/probe_subreddits.py`, never
# derived from the neighborhood name — deriving duplicated subs already listed
# and, for the two-name neighborhoods, invented "carrollgardens&redhook".
NEIGHBORHOOD_SUBS = {
    "greenpoint":         "greenpoint",
    "williamsburg":       "williamsburg",
    "bushwick":           "bushwick",
    "park-slope":         "parkslope",
    "crown-heights":      "crownheights",
    "bay-ridge":          "BayRidge",
    "sunset-park":        "sunsetpark",
    "gowanus":            "Gowanus",
    "east-village":       "EastVillage",
    "lower-east-side":    "LowerEastSide",
    "harlem":             "Harlem",
    "upper-east-side":    "UpperEastSide",
    "washington-heights": "washingtonheights",
    "midtown-west":       "HellsKitchen",
    "inwood":             "Inwood",
}


# ── Geography has one owner ───────────────────────────────────────────────────
# `core/geo_nyc.py` holds every borough's neighborhoods and their zips; the dict
# above holds only how each *source* names a place — Eventbrite slugs, Dice
# tokens, subreddits, park prefixes, open-data values.
#
# It used to hold both, and the copies had already diverged in the worst
# direction: identical for Brooklyn, and present *only* here for the other four.
# So geo_nyc could resolve all 179 zips to a borough and only Brooklyn's 40 to a
# neighborhood — and `_neighborhoods_of` reads geo_nyc. A Manhattan event
# therefore passed the borough filter and came out with no neighborhood at all,
# which means the picker offered 22 Manhattan neighborhoods and every one of them
# showed nothing. Four boroughs and 91 neighborhoods were affected.
for _bk, _bcfg in BOROUGHS.items():
    _bcfg["neighborhoods"] = (geo_nyc.BOROUGHS.get(_bk) or {}).get("neighborhoods") or {}
    # The zips too, for the same reason. geo_nyc is the geographer.
    _bcfg["zips"] = set((geo_nyc.BOROUGHS.get(_bk) or {}).get("zips") or ())

ENABLED_BOROUGHS = [b for b in _env_boroughs if b in BOROUGHS] or \
                   [k for k, v in BOROUGHS.items() if v.get("enabled")]
# `next(iter(BOROUGHS))` rather than the word, so the registry stays the only
# place a borough is named. Same value today; one less literal to drift.
DEFAULT_BOROUGH = ENABLED_BOROUGHS[0] if ENABLED_BOROUGHS else next(iter(BOROUGHS))


def _borough_cfg(key: str) -> dict:
    return BOROUGHS.get((key or "").lower()) or BOROUGHS[DEFAULT_BOROUGH]


def _active_boroughs(requested: str = "") -> list:
    """Borough keys this search should cover."""
    req = (requested or "").lower()
    if req in BOROUGHS and req in ENABLED_BOROUGHS:
        return [req]
    return list(ENABLED_BOROUGHS)


# Flattened views, rebuilt from the registry so nothing hardcodes Brooklyn.
NEIGHBORHOODS = {}       # key -> "Label, Borough, NY"
ZIP_NEIGHBORHOODS = {}   # zip -> short label
NEIGHBORHOOD_BOROUGH = {}  # key -> borough key, for anything scoped to one
NEIGHBORHOOD_SUBREDDIT = {}  # key -> its own subreddit, where one exists
for _bk in ENABLED_BOROUGHS:
    _blabel = BOROUGHS[_bk]["label"]
    for _nk, _nv in (BOROUGHS[_bk].get("neighborhoods") or {}).items():
        NEIGHBORHOODS[_nk] = f"{_nv['label']}, {_blabel}, NY"
        NEIGHBORHOOD_BOROUGH[_nk] = _bk
        if NEIGHBORHOOD_SUBS.get(_nk):
            NEIGHBORHOOD_SUBREDDIT[_nk] = NEIGHBORHOOD_SUBS[_nk]
        for _z in _nv.get("zips", []):
            ZIP_NEIGHBORHOODS[_z] = _nv.get("short") or _nv["label"]


def _scope_label(boroughs=None) -> str:
    """What a log line should call the area it just searched.

    Six fetchers printed "N Brooklyn events" from an f-string, which was true
    while Brooklyn was the only borough switched on and became a lie the moment a
    second was. Running with `ENABLED_BOROUGHS=brooklyn,manhattan` produced
    "[luma] 33 Brooklyn events" whose first venue was 224 W 4th St — the West
    Village. That is the worst kind of wrong message: it is most misleading during
    exactly the borough migration the reader is running it to watch.
    """
    keys = list(boroughs or _active_boroughs())
    return "+".join(keys) if keys else "no borough"


def _scope_labels(boroughs=None) -> str:
    """The same thing in prose, for anything a person reads outside a log."""
    keys = list(boroughs or _active_boroughs())
    labels = [BOROUGHS[k]["label"] for k in keys if k in BOROUGHS]
    if not labels:
        return "New York"
    if len(labels) == 1:
        return labels[0]
    return "{} & {}".format(", ".join(labels[:-1]), labels[-1])


def _boroughs_for_search(neighborhood: str = "") -> list:
    """Which boroughs a search is actually about.

    Most sources are asked for every enabled borough at once, which is right:
    they cost one request each however many boroughs it covers. Reddit is the
    exception — it is polled once *per subreddit*, anonymous RSS throttles at
    roughly ten requests a minute, and raising the cap from three to six
    already produced 429s on five of the six.

    So when a search names a neighborhood, the borough it is in is the honest
    scope. Without this, switching on all five boroughs took the configured
    subreddit list from six to thirteen against a cap of six — and the seven
    that got dropped included every Brooklyn one. Turning more boroughs on
    would have quietly made Brooklyn worse.
    """
    key = (neighborhood or "").strip().lower()
    borough = NEIGHBORHOOD_BOROUGH.get(key)
    if borough:
        return [borough]
    if key in BOROUGHS and key in ENABLED_BOROUGHS:
        return [key]
    return list(ENABLED_BOROUGHS)

CATEGORIES = ["Concerts & Music", "Food & Restaurants", "Meetups & Networking",
               "Arts & Culture", "Outdoor & Recreation", "Markets & Shopping",
               "Comedy & Theater", "Sports & Fitness"]



# ── Free search (no API key) ──────────────────────────────────────────────────

# Matched on word boundaries, and every category is scored rather than the
# first one winning. Plain substring matching filed "Block Party" under Arts
# (p-art-y) and "Brunch" under Outdoor (b-run-ch), and first-match-wins meant
# "Live Jazz Brunch" got Music purely because Music was listed first.
_CATEGORY_KEYWORDS = [
    ("Music",   ["music", "concert", "concerts", "band", "bands", "live music", "dj", "djs",
                 "jazz", "rock", "hip hop", "hip-hop", "rap", "folk", "open mic", "punk",
                 "techno", "house", "disco", "rave", "soul", "funk", "orchestra", "choir",
                 "singer", "songwriter", "acoustic", "karaoke", "shanty", "shanties",
                 "residency", "b2b", "vinyl", "soundsystem", "sound system", "gig", "tour"]),
    ("Food",    ["food", "drink", "drinks", "dining", "restaurant", "tasting", "brunch",
                 "beer", "wine", "cocktail", "cocktails", "supper", "dinner", "lunch",
                 "bakery", "coffee", "chef", "menu", "bbq", "barbecue", "feast", "happy hour",
                 "cookbook", "potluck", "baking", "pizza", "taco", "ramen"]),
    ("Outdoor", ["outdoor", "outdoors", "park", "garden", "gardens", "nature", "hike",
                 "hiking", "cleanup", "clean-up", "birding", "kayak", "beach", "waterfront",
                 "picnic", "camping", "stargazing", "foraging", "open street", "open streets"]),
    ("Market",  ["market", "markets", "craft fair", "vendor", "vendors", "flea", "bazaar",
                 "artisan", "artisans", "pop-up shop", "makers", "swap", "thrift", "vintage"]),
    ("Comedy",  ["comedy", "comedian", "standup", "stand-up", "improv", "sketch",
                 "open mic comedy", "roast"]),
    ("Sports",  ["sport", "sports", "fitness", "yoga", "pilates", "gym", "workout",
                 "basketball", "soccer", "baseball", "softball", "tennis", "pickleball",
                 "volleyball", "crossfit", "run", "runs", "running", "5k", "10k", "mile",
                 "race", "marathon", "ride", "cycling", "bike", "swim", "swimming",
                 "lap swim", "zumba", "dance fitness", "clinic", "bootcamp", "climbing"]),
    ("Meetup",  ["meetup", "network", "networking", "mixer", "tech", "startup", "founders",
                 "professional", "volunteer", "workshop", "seminar", "panel", "talk",
                 "lecture", "conference", "hackathon", "career", "coworking", "social club",
                 "book club", "book lovers", "job fair", "language exchange",
                 "speed dating", "singles", "meet and greet", "office hours"]),
    ("Arts",    ["art", "arts", "gallery", "exhibit", "exhibition", "film", "screening",
                 "cinema", "theater", "theater", "play", "dance performance", "ballet",
                 "performance", "poetry", "reading", "author", "literary", "museum",
                 "sculpture", "painting", "photography", "collage", "ceramics", "crafts",
                 "opening reception", "artist", "drawing", "flicks", "movie",
                 "storytime", "zine", "printmaking"]),
    ("Community", ["block party", "street fair", "parade", "festival", "fundraiser",
                   "benefit", "rally", "town hall", "community", "neighborhood",
                   "family day", "health fair", "resource fair", "cleanup drive",
                   "carnival", "kids", "family friendly", "all ages", "senior",
                   "town fair", "stoop sale"]),
]

# Compiled once. Multi-word phrases keep their internal spaces; boundaries stop
# "art" matching inside "party" and "run" inside "brunch".
_CATEGORY_PATTERNS = [
    (cat, [re.compile(r"\b" + re.escape(kw).replace(r"\ ", r"\s+") + r"\b", re.IGNORECASE)
           for kw in kws])
    for cat, kws in _CATEGORY_KEYWORDS
]

# schema.org already states the kind of event on several sources. That is a far
# stronger signal than guessing from words, so it is used directly where present.
# It also has to be explicit: word-boundary matching cannot see "Music" inside
# "MusicEvent", which the old substring matching did by accident.
_SCHEMA_TYPE_CATEGORY = {
    "musicevent": "Music",
    "comedyevent": "Comedy",
    "theaterevent": "Arts",
    "danceevent": "Arts",
    "screeningevent": "Arts",
    "visualartsevent": "Arts",
    "literaryevent": "Arts",
    "sportsevent": "Sports",
    "foodevent": "Food",
    "festival": "Community",
    "socialevent": "Community",
    "businessevent": "Meetup",
    "educationevent": "Meetup",
}


def _category_from_schema(schema_type) -> str:
    """Category implied by a schema.org @type, or "" if it says nothing useful."""
    if isinstance(schema_type, list):
        schema_type = schema_type[0] if schema_type else ""
    key = str(schema_type or "").strip().lower().replace(" ", "")
    return _SCHEMA_TYPE_CATEGORY.get(key, "")


# Only used to break an exact score tie, so the outcome is defined rather than
# dependent on dict ordering. More specific categories win over broader ones.
_CATEGORY_TIEBREAK = ["Comedy", "Sports", "Market", "Food", "Music",
                      "Community", "Meetup", "Arts", "Outdoor"]
_EMOJI_MAP = {
    "Music": "🎵", "Food": "🍽️", "Outdoor": "🌿", "Market": "🛍️",
    "Comedy": "🎭", "Sports": "🏃", "Meetup": "🤝", "Arts": "🎨", "Community": "👥",
    "Other": "📌",
}


def _safe_dig(obj, *keys):
    for k in keys:
        if not isinstance(obj, dict):
            return None
        obj = obj.get(k)
        if obj is None:
            return None
    return obj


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


def _guess_category(text: str, title: str = "") -> str:
    """Best-fitting category, or "Other" when nothing matches.

    Scores every category by how many distinct keywords hit, with matches in the
    title counting double — a word in the name of an event is a much stronger
    signal than one buried in a description. Returns "Other" rather than
    defaulting into a real category, so a failure to classify stays visible
    instead of quietly inflating Arts.
    """
    blob = text or ""
    head = title or ""
    if not blob.strip():
        return "Other"

    scores = {}
    for cat, patterns in _CATEGORY_PATTERNS:
        score = 0
        for pat in patterns:
            if pat.search(blob):
                score += 1
            if head and pat.search(head):
                score += 2
        if score:
            scores[cat] = score

    if not scores:
        return "Other"

    best = max(scores.values())
    winners = [c for c, v in scores.items() if v == best]
    if len(winners) == 1:
        return winners[0]
    for cat in _CATEGORY_TIEBREAK:
        if cat in winners:
            return cat
    return winners[0]


def _extract_date(raw: str) -> str:
    """Return YYYY-MM-DD from an ISO datetime string, or '' if unparseable."""
    if not raw:
        return ""
    try:
        return datetime.fromisoformat(str(raw)[:19].replace("Z", "")).strftime("%Y-%m-%d")
    except Exception:
        return ""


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


def _weekend_range(date_str: str):
    """Return (friday, monday) datetime objects for the weekend containing date_str."""
    date_obj = datetime.strptime(date_str, "%Y-%m-%d")
    wd = date_obj.weekday()  # Mon=0 … Sun=6
    if wd == 4:   fri = date_obj
    elif wd == 5: fri = date_obj - timedelta(days=1)
    elif wd == 6: fri = date_obj - timedelta(days=2)
    elif wd == 0: fri = date_obj - timedelta(days=3)
    else:         fri = date_obj + timedelta(days=(4 - wd))
    return fri, fri + timedelta(days=3)


def _schema_geo(location) -> tuple:
    """(latitude, longitude) from a schema.org Place's `geo`, or (None, None).
    Dice and Songkick both publish it; venue_geo.listing_coords judges it."""
    if isinstance(location, list):
        location = location[0] if location else {}
    geo = location.get("geo") if isinstance(location, dict) else None
    if isinstance(geo, list):
        geo = geo[0] if geo else None
    if not isinstance(geo, dict):
        return (None, None)
    return (geo.get("latitude"), geo.get("longitude"))


def _luma_coords(ev: dict, geo: dict) -> dict:
    """Luma's point, unless the host hid the address: an obfuscated event's
    `coordinate` is a neighborhood's middle, not the door."""
    if (geo or {}).get("mode") == "obfuscated":
        return {}
    point = ev.get("coordinate") or (geo or {}).get("place_coordinate") or {}
    if not isinstance(point, dict):
        return {}
    return venuegeo.listing_coords(point.get("latitude"), point.get("longitude"))


def _norm_eb_event(ev: dict) -> Optional[dict]:
    name = ev.get("name") or ev.get("title") or ""
    if isinstance(name, dict):
        name = name.get("text") or name.get("html") or ""
    name = re.sub(r"<[^>]+>", "", name).strip()
    if not name:
        return None

    venue_obj = ev.get("primary_venue") or ev.get("venue") or {}
    venue_name = venue_obj.get("name") or ""
    addr_obj = venue_obj.get("address") or {}
    address = addr_obj.get("localized_address_display") or addr_obj.get("address_1") or ""
    zip_code = addr_obj.get("postal_code") or ""

    start = ev.get("start_date") or ev.get("start") or {}
    end   = ev.get("end_date")   or ev.get("end")   or {}
    start_local = (start.get("local") or start.get("utc") or "") if isinstance(start, dict) else str(start)
    end_local   = (end.get("local")   or "")                      if isinstance(end,   dict) else str(end)

    time_str = ""
    if start_local:
        try:
            dt_s = datetime.fromisoformat(start_local[:19])
            time_str = clock.at(dt_s)
            if end_local:
                dt_e = datetime.fromisoformat(end_local[:19])
                time_str += f" – {clock.at(dt_e)}"
        except Exception:
            time_str = start_local[:16]

    logo_obj  = ev.get("logo") or {}
    image_url = (
        logo_obj.get("url")
        or (_safe_dig(logo_obj, "original", "url"))
        or ""
    )

    is_free = bool(ev.get("is_free"))
    ticket  = ev.get("ticket_availability") or {}
    sold_out = bool(ticket.get("is_sold_out") or ev.get("is_sold_out"))
    # The same flag the destination search below reads.
    cancelled = bool(ev.get("is_cancelled"))
    min_p = ticket.get("minimum_ticket_price") or {}
    if is_free:
        price = "Free"
    elif min_p:
        val = min_p.get("major_value") or min_p.get("value") or "?"
        price = f"${val}"
        max_p = ticket.get("maximum_ticket_price") or {}
        max_val = max_p.get("major_value") or max_p.get("value")
        if max_val and max_val != val:
            price += f"–${max_val}"
    else:
        price = "Unknown"

    tags_raw = ev.get("tags") or []
    tag_str  = " ".join(
        (t.get("display_name") or t.get("tag") or str(t)) if isinstance(t, dict) else str(t)
        for t in tags_raw
    )
    summary = ev.get("summary") or ev.get("description") or ""
    if isinstance(summary, dict):
        summary = summary.get("text") or ""
    category = _guess_category(f"{name} {tag_str} {summary}", name)

    return {
        "title": name,
        "category": category,
        "venue": venue_name,
        "address": address,
        **venuegeo.listing_coords(addr_obj.get("latitude"), addr_obj.get("longitude")),
        "time": time_str,
        # The venue's own city before the searched scope. "in Brooklyn." was
        # shown to the reader for every event with no summary.
        "description": (summary[:200] if summary
                        else f"{name} in {addr_obj.get('city') or _scope_labels()}."),
        "price": price,
        "url": ev.get("url") or ev.get("link") or "",
        "emoji": _EMOJI_MAP.get(category, "📍"),
        "indoor_outdoor": "Indoor",
        "is_free": is_free,
        "zip_code": zip_code,
        "tickets_sold_out": sold_out and not cancelled,
        "event_status": "cancelled" if cancelled else ("sold_out" if sold_out else None),
        "source": "Eventbrite",
        "event_date": None,
        "time_of_day": _classify_time(time_str),
        "_event_date": _extract_date(start_local),
        "image_url": image_url,
    }


# How many Eventbrite result pages to walk. Each is 20 events; the site
# advertises far more, but Brooklyn density falls off and every page is a
# request, so this is the tuning knob between coverage and politeness.
EVENTBRITE_MAX_PAGES = _env_int("EVENTBRITE_MAX_PAGES", 5)


def _eventbrite_page_count(html: str) -> int:
    """Total pages Eventbrite says the result set has, or 0 if it doesn't say."""
    m = re.search(r'window\.__SERVER_DATA__\s*=\s*(\{[^\n]+)', html)
    if not m:
        return 0
    try:
        sd = json.loads(m.group(1).rstrip(";"))
        return int(_safe_dig(sd, "search_data", "events", "pagination", "page_count") or 0)
    except Exception:
        return 0


def _eventbrite_page_events(html: str) -> list:
    """Pull the event list out of one Eventbrite search page."""
    m = re.search(r'window\.__SERVER_DATA__\s*=\s*(\{[^\n]+)', html)
    if m:
        try:
            sd = json.loads(m.group(1).rstrip(";"))
            found = _safe_dig(sd, "search_data", "events", "results")
            if isinstance(found, list):
                return found
        except Exception:
            pass

    # Legacy shape, kept as a fallback in case they revert.
    nd = re.search(r'<script[^>]*id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.DOTALL)
    if nd:
        try:
            data = json.loads(nd.group(1))
            found = (
                _safe_dig(data, "props", "pageProps", "serverPayload", "search", "events", "results")
                or _safe_dig(data, "props", "pageProps", "hydrationData", "eventSearch", "events")
                or _safe_dig(data, "props", "pageProps", "events")
            )
            if isinstance(found, list):
                return found
        except Exception:
            pass
    return []


# **Eventbrite is a citywide source, not a per-borough one.** `BOROUGHS` carried
# five slugs — ny--brooklyn, ny--queens, ny--bronx, ny--staten-island and
# ny--new-york — and four of them are a hard 301 to the fifth. Checked without
# following redirects, and then by comparing the event ids on each page: all five
# serve the same forty events, in the same order. Eventbrite consolidated its
# borough pages into one NYC page at some point and nothing here noticed, because
# the fetcher read `_active_boroughs()[0]` and the redirect quietly fixed it.
#
# That worked by accident and read like a bug — a fetcher ignoring every borough
# but the first. One slug, named once, and the zip narrowing downstream does the
# borough work, exactly as it does for Songkick and Resident Advisor.
_EVENTBRITE_PLACE = "ny--new-york"


async def _fetch_eventbrite(date_str: str, is_weekend: bool = False) -> list:
    try:
        date_obj = datetime.strptime(date_str, "%Y-%m-%d")
    except Exception:
        return []

    _bk_keys = _active_boroughs()

    if is_weekend:
        start_d, end_d = _weekend_range(date_str)
    else:
        start_d = end_d = date_obj

    base_url = (
        f"https://www.eventbrite.com/d/{_EVENTBRITE_PLACE}/all-events/"
        f"?start_date={start_d.strftime('%Y-%m-%d')}"
        f"&end_date={end_d.strftime('%Y-%m-%d')}"
    )
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "en-US,en;q=0.9",
    }

    # Eventbrite returns 20 results a page and advertises ~49 pages for a
    # Brooklyn day. Reading only the first was the single biggest coverage gap
    # in the app; deeper pages stay on the requested date, they just tail off in
    # relevance, so this walks a bounded number of them.
    async def _page(page: int) -> str:
        url = base_url + (f"&page={page}" if page > 1 else "")
        try:
            resp = await _http.get(url, headers=headers, timeout=15)
            resp.raise_for_status()
            return resp.text
        except Exception as exc:
            print(f"[eventbrite] page {page}: {exc}")
            return ""

    # Page 1 tells us how many there really are; the rest are fetched together
    # rather than in series, which keeps this from dominating the search.
    first = await _page(1)
    if not first:
        return []
    events_raw = _eventbrite_page_events(first)

    available = _eventbrite_page_count(first)
    last = min(EVENTBRITE_MAX_PAGES, available) if available else EVENTBRITE_MAX_PAGES
    if last > 1:
        # `gather_map` keeps the input order, which matters here: pages overlap
        # at their edges and the de-duplication below assumes a page's neighbors
        # are adjacent to it.
        for html in await corefetch.gather_map(
            _page, range(2, last + 1), label="eventbrite"
        ):
            if html:
                events_raw.extend(_eventbrite_page_events(html))

    # Pages overlap at their edges, so de-duplicate before normalizing.
    seen_ids = set()
    deduped = []
    for ev in events_raw:
        key = ev.get("id") or ev.get("eventbrite_event_id") or ev.get("name")
        if key in seen_ids:
            continue
        seen_ids.add(key)
        deduped.append(ev)
    events_raw = deduped

    if not events_raw:
        return []

    results = []
    for ev in events_raw:
        try:
            # ── New SERVER_DATA format ────────────────────────────────────────
            title = ev.get("name") or ""
            if not title:
                continue

            venue_obj  = ev.get("primary_venue") or {}
            venue_name = venue_obj.get("name") or ""
            addr_obj   = venue_obj.get("address") or {}
            address    = addr_obj.get("localized_address_display") or addr_obj.get("address_1") or ""
            zip_code   = addr_obj.get("postal_code") or ""

            if address and not _is_brooklyn(address, zip_code):
                continue

            start_date = ev.get("start_date") or ""   # "YYYY-MM-DD"
            start_time = ev.get("start_time") or ""   # "HH:MM"
            end_date   = ev.get("end_date")   or ""
            end_time   = ev.get("end_time")   or ""
            time_str   = ""
            if start_time:
                try:
                    dt_s = datetime.strptime(f"{start_date} {start_time}", "%Y-%m-%d %H:%M")
                    time_str = clock.at(dt_s)
                    if end_time:
                        dt_e = datetime.strptime(f"{end_date or start_date} {end_time}", "%Y-%m-%d %H:%M")
                        time_str += f" – {clock.at(dt_e)}"
                except Exception:
                    time_str = start_time

            tags_raw  = ev.get("tags") or []
            tag_str   = " ".join(t.get("display_name", "") for t in tags_raw if isinstance(t, dict))
            is_free   = bool(ev.get("is_free"))
            is_canceled = bool(ev.get("is_cancelled"))
            summary   = ev.get("summary") or ev.get("full_description") or ""
            category  = _guess_category(f"{title} {tag_str} {summary}", title)

            img_obj   = ev.get("image") or {}
            image_url = img_obj.get("url") or ""

            results.append({
                "title": title,
                "category": category,
                "venue": venue_name,
                "address": address,
                **venuegeo.listing_coords(addr_obj.get("latitude"), addr_obj.get("longitude")),
                "time": time_str,
                # The venue's own city first. This said "in Brooklyn." for every
                # event with no summary, which is a sentence shown to the reader
                # and was simply wrong for anywhere else.
                "description": (summary[:200] if summary
                                else f"{title} in {addr_obj.get('city') or _scope_labels()}."),
                "price": "Free" if is_free else "Unknown",
                "url": ev.get("url") or ev.get("tickets_url") or "",
                "emoji": _EMOJI_MAP.get(category, "📍"),
                "indoor_outdoor": "Indoor",
                "is_free": is_free,
                "zip_code": zip_code,
                # A cancelled event is not a sold-out one. This wrote
                # `is_cancelled` here until 2026-11-06, and nothing in this
                # listing says whether tickets remain.
                "tickets_sold_out": False,
                "event_status": "cancelled" if is_canceled else None,
                "source": "Eventbrite",
                "event_date": None,
                "time_of_day": _classify_time(time_str),
                "_event_date": start_date,   # already YYYY-MM-DD
                "image_url": image_url,
            })
        except Exception as exc:
            print(f"[eventbrite] normalize error: {exc}")

    print(f"[eventbrite] {len(results)} events")
    return results


# The city dataset is *permit applications*, not curated events. Most rows are
# field reservations (youth/adult sport bookings) that nobody can attend and that
# carry no link, image or description. Keep only the public-facing permit types.
_NYC_PUBLIC_EVENT_TYPES = (
    "Special Event",
    "Parade",
    "Farmers Market",
    "Health Fair",
    "Street Event",
    "Block Party",
    "Open Street Partner Event",
    "Plaza Partner Event",
)

# Even inside the public types, most "Special Event" rows are private gatherings
# filed under a generic label — a family barbecue still needs a park permit.
# Anything whose whole name is one of these is somebody's private booking.
_NYC_PRIVATE_NAMES = {
    "celebration", "barbecue", "bbq", "picnic", "birthday", "birthday party",
    "birthday barbecue", "family reunion", "reunion", "wedding", "baby shower",
    "memorial", "repast", "graduation", "anniversary", "gathering", "party",
    "photo shoot", "photoshoot", "film shoot", "private event", "meeting",
}


def _nyc_is_public(name: str) -> bool:
    n = re.sub(r"[^a-z ]", "", (name or "").lower()).strip()
    if not n:
        return False
    if n in _NYC_PRIVATE_NAMES:
        return False
    # "Smith Family Reunion", "John's Birthday Party" etc.
    if re.search(r"\b(family reunion|birthday|baby shower|wedding|repast)\b", n):
        return False
    # The permit desk's own bookings: "Cherry Lawn Closure", "Construction",
    # "2026 No Amplified Sound". Ten of the 25 shown for Dec 26 were these.
    if re.search(r"\b(closures?|closed|construction|no amplified sound|maintenance|load ?(in|out))\b", n):
        return False
    return True


# Rows shown per borough: they carry no link or picture, so a long tail of them
# buries the sources that do. Per borough, or the first one fills the list.
NYC_EVENTS_CAP = 25
NYC_EVENTS_CAP_SHARED = 15


async def _fetch_nyc_parks(date_str: str, is_weekend: bool = False) -> list:
    if is_weekend:
        fri, mon = _weekend_range(date_str)
        start_bound, end_bound = fri.strftime("%Y-%m-%d"), mon.strftime("%Y-%m-%d")
    else:
        start_bound = end_bound = date_str

    _bk_keys = _active_boroughs()
    _od_list = ", ".join("'{}'".format(_borough_cfg(k)["open_data"]) for k in _bk_keys)
    type_list = ", ".join("'{}'".format(t) for t in _NYC_PUBLIC_EVENT_TYPES)
    where = (
        f"start_date_time >= '{start_bound}T00:00:00' "
        f"AND start_date_time <= '{end_bound}T23:59:59' "
        f"AND event_borough IN ({_od_list}) "
        f"AND event_type IN ({type_list})"
    )
    try:
        resp = await _http.get(
            "https://data.cityofnewyork.us/resource/tvpp-9vvx.json",
            params={"$where": where, "$limit": 200},
            timeout=10,
        )
        resp.raise_for_status()
        raw = resp.json()
    except Exception as exc:
        print(f"[nyc-events] error: {exc}")
        return []

    results = []
    for ev in raw:
        try:
            title = ev.get("event_name") or ""
            if not _nyc_is_public(title):
                continue
            # `event_borough` before the scope label: the query filters on that
            # column, so every row has one, and defaulting a Manhattan permit
            # with no location string to "Brooklyn" mislabeled it outright.
            location  = (ev.get("event_location") or ev.get("event_borough")
                         or _scope_labels())
            evt_type  = ev.get("event_type") or "Special Event"
            category  = _guess_category(f"{title} {evt_type}", title)
            start_raw = ev.get("start_date_time") or ""
            end_raw   = ev.get("end_date_time") or ""
            time_str  = ""
            if start_raw:
                try:
                    dt_s = datetime.fromisoformat(start_raw[:19])
                    time_str = clock.at(dt_s)
                    if end_raw:
                        dt_e = datetime.fromisoformat(end_raw[:19])
                        time_str += f" – {clock.at(dt_e)}"
                except Exception:
                    time_str = start_raw[:16]
            results.append({
                "title": title,
                "category": category,
                "venue": location,
                "address": "",
                "time": time_str,
                "description": f"{evt_type} event at {location}.",
                "price": "Free",
                "url": "",
                "emoji": _EMOJI_MAP.get(category, "🌿"),
                "indoor_outdoor": "Outdoor",
                "is_free": True,
                "zip_code": "",
                "tickets_sold_out": False,
                "event_status": None,
                "source": "NYC Events",
                "event_date": None,
                "time_of_day": _classify_time(time_str),
                "_event_date": _extract_date(start_raw),
                "image_url": "",
                "_nyc_type": evt_type,
                "_start": start_raw,
                "_permit_borough": ev.get("event_borough") or "",
                # No zip on these rows; the community board is the only locator.
                "_nb_hint": _community_board_neighborhoods(
                    ev.get("community_board"), ev.get("event_borough")),
            })
        except Exception as exc:
            print(f"[nyc-events] normalize error: {exc}")

    # These rows carry no link, image or description, so a long tail of them
    # buries the sources that do. Surface the most publicly interesting types
    # first and cap the contribution.
    rank = {
        "Parade": 0, "Farmers Market": 1, "Health Fair": 2,
        "Open Street Partner Event": 3, "Plaza Partner Event": 3,
        "Street Event": 4, "Block Party": 5, "Special Event": 6,
    }
    results.sort(key=lambda e: (rank.get(e["_nyc_type"], 9), e["_start"], e["title"].lower()))
    cap = NYC_EVENTS_CAP if len(_bk_keys) < 2 else NYC_EVENTS_CAP_SHARED
    kept, capped = Counter(), []
    for e in results:
        borough = e.pop("_permit_borough")
        e.pop("_nyc_type"), e.pop("_start")
        kept[borough] += 1
        if kept[borough] <= cap:
            capped.append(e)
    print(f"[nyc-events] {len(capped)} events (of {len(results)} permits)")
    return capped


_ISO_DT_RE = re.compile(
    r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:[+-]\d{2}:?\d{2}|Z)?'
)



def _strip_html(fragment: str) -> str:
    """Markup out, text in.

    `_clean_description` does not do this — it only reformats ISO datetimes,
    which is easy to assume otherwise and was assumed here. The skint's body
    arrives as `content:encoded`, so the first version of this source handed
    the model 22,000 characters of which half were tags, including the footer's
    donation link. Stripping halves the prompt and removes an entire class of
    thing for the extraction to mistake for an event.
    """
    if not fragment:
        return ""
    return page_text.strip_html(fragment)

# "TUES-THURS, 9/1-3:" and "FRI-MON, 8/28-31:" — the post's own coverage window,
# stated in its title. Parsing this rather than asking the model which posts
# matter is the difference between one extraction per search and eleven.
_SKINT_RANGE = re.compile(
    r"^[A-Z]{3,4}S?\s*[-–]\s*[A-Z]{3,4}S?\s*,?\s*"     # TUES-THURS,  (12/4 had no comma)
    r"(\d{1,2})/(\d{1,2})"                                   # 9/1
    r"\s*[-–]\s*"
    r"(?:(\d{1,2})/)?(\d{1,2})",                              # -3  or  -9/2
    re.I,
)

# How many roundups one search may extract from. A single day is normally
# covered by exactly one post and a weekend by one more; the cap is here so a
# feed anomaly cannot turn into an unbounded number of model calls.
SKINT_MAX_POSTS = _env_int("SKINT_MAX_POSTS", 2)


# Roughly forty events at ~80 tokens each, plus room for the model to finish the
# array. Too low is not a smaller answer, it is a truncated one that fails to
# parse — which is how a 64-token probe once framed Groq for a failure that
# belonged to the probe.
SKINT_MAX_TOKENS = _env_int("SKINT_MAX_TOKENS", 4000)


def _skint_title_range(title: str, published: datetime):
    """The date window a roundup covers, from its own title.

    Returns (first, last) as dates, or None when the title is not a roundup.

    The year is never printed in these titles, so it comes from the post's
    publication date in New York: the year that puts the first day nearest to
    it. "1/1-3" published on 31 December is next year's, and "12/31-1/3" on
    1 January began last year. The end rolls over when its month is earlier.
    """
    match = _SKINT_RANGE.search(title or "")
    if not match:
        return None
    start_month, start_day, end_month, end_day = match.groups()
    start_month, start_day, end_day = int(start_month), int(start_day), int(end_day)
    end_month = int(end_month) if end_month else start_month
    posted = (published.astimezone(NYC_TZ) if published.tzinfo else published).date()
    firsts = []
    for year in (posted.year - 1, posted.year, posted.year + 1):
        try:
            firsts.append(datetime(year, start_month, start_day).date())
        except ValueError:      # no such day, or a 29 February in the wrong year
            continue
    if not firsts:
        return None
    first = min(firsts, key=lambda day: abs((day - posted).days))
    try:
        last = datetime(first.year + (1 if end_month < start_month else 0),
                        end_month, end_day).date()
    except ValueError:
        return None
    if last < first:
        return None
    return first, last


# A tag cut in half by a per-source truncation — "…doors at <sp" — leaves no
# closing bracket for the tag pattern to match, so it would survive stripping
# and show as a stray fragment.
_DANGLING_TAG_RE = re.compile(r"<[^<>]*$")


def _showable(text) -> str:
    """What a card may display: no markup, no half-eaten tag, trimmed."""
    if not text:
        return ""
    return _DANGLING_TAG_RE.sub("", _clean_description(str(text))).strip()[:200]


def _clean_description(text: str) -> str:
    """Source text made fit to show: markup out, raw timestamps humanised.

    It used to do only the second half, and every caller passed source-provided
    HTML believing otherwise — I made the same assumption writing the skint
    fetcher. Measured against a live Brooklyn day: 15 of 116 events carried
    tags into the card, 13 from Resident Advisor (whose feed uses custom
    `<artist id="…">` elements) and 2 from NYC Parks. They rendered as literal
    "<p>Volunteer with NYC Parks…" on screen.
    """
    if not text:
        return text
    text = _strip_html(text)
    def _fmt(m):
        try:
            raw = m.group(0)
            # Normalize timezone designator for fromisoformat
            raw_norm = re.sub(r'([+-]\d{2})(\d{2})$', r'\1:\2', raw.replace('Z', '+00:00'))
            dt = datetime.fromisoformat(raw_norm)
            return clock.at(dt)
        except Exception:
            return ""
    return _ISO_DT_RE.sub(_fmt, text).strip()


# Reddit asks for a unique, descriptive agent and explicitly says not to
# impersonate a browser. Overridable so a fork can identify itself rather than
# inheriting this one.
# ── The solver, for outlets that have started refusing ───────────────────────
#
# An anti-bot solver speaking FlareSolverr's API — byparr, FlareSolverr itself,
# or anything else that answers `POST /v1`. Empty disables it entirely and every
# fetch behaves exactly as it did before, which is the default.
#
# **This is a fallback on 403, not a transport.** A solver drives a headless
# browser: it is seconds per request where an ordinary fetch is milliseconds, and
# routing every feed through one would spend the whole source budget on outlets
# that never needed it. So the normal request runs first, and only a refusal —
# not a timeout, not a 404, not a quiet day — is worth a second attempt.
#
# Why it exists: Brooklyn Eagle was in the registry, admitted by a probe that
# answered yes, and began returning 403 to every user agent including this app's
# browser one. A blocked feed reports zero events, `source_health` records a
# zero, and a run of zeros becomes the baseline — so the source goes quiet and
# nothing ever says it stopped. More outlets will do this, not fewer.
#
# **Probe before trusting it.** `probe_feeds.py --solver <url>` asks whether a
# given feed actually comes back through the solver; an outlet only returns to
# the registry on the strength of that, the same rule every other source follows.
SOLVER_URL = (os.environ.get("CITY_SOLVER_URL") or "").strip().rstrip("/")
SOLVER_TIMEOUT_SECONDS = _env_float("CITY_SOLVER_TIMEOUT_SECONDS", 45.0)

# Statuses worth a second attempt. A 403 is the refusal this exists for; 503 is
# what a Cloudflare interstitial answers with. Everything else — 404, 500, a
# timeout — means the solver would fail the same way, slower.
SOLVER_RETRY_STATUSES = frozenset({403, 503})


async def _solver_get(url: str, timeout: Optional[float] = None) -> str:
    """Fetch one URL through the configured solver. Returns the page's HTML.

    Raises like any other fetch when there is no solver or it fails, so callers
    keep whatever failure handling they already had.
    """
    if not SOLVER_URL:
        raise RuntimeError("no solver configured")
    wait = SOLVER_TIMEOUT_SECONDS if timeout is None else timeout
    resp = await _http.post(
        SOLVER_URL + "/v1",
        json={
            "cmd": "request.get",
            "url": url,
            # FlareSolverr counts this in milliseconds, and it is the solver's
            # own budget rather than ours — ours is the client timeout below.
            "maxTimeout": int(wait * 1000),
        },
        timeout=wait + 5,
    )
    resp.raise_for_status()
    body = resp.json()
    solution = body.get("solution") or {}
    html = solution.get("response") or ""
    status = solution.get("status")
    if body.get("status") != "ok" or not html:
        raise RuntimeError(
            "solver did not solve it: {}".format(body.get("message") or body.get("status")))
    if status and int(status) >= 400:
        raise RuntimeError("solver reached it and got {}".format(status))
    return html


def _is_refusal(exc: Exception) -> bool:
    """Whether a failed fetch is the kind a solver could get past.

    Reads the status off httpx's own exception rather than the message, because
    the message is the vendor's sentence and has been known to carry no digits
    at all — the same reason `ProviderError` carries `status` in core/llm.py.
    """
    response = getattr(exc, "response", None)
    code = getattr(response, "status_code", None)
    return code in SOLVER_RETRY_STATUSES


# Descriptive, as Reddit asks, and naming no person and no repository: this
# went out on every request with the private repo's URL in it, which is the
# owner's handle sent to a third party (2026-11-14).
REDDIT_USER_AGENT = os.environ.get("REDDIT_USER_AGENT") or (
    "nyc-today/1.0 (personal neighborhood events aggregator)"
)

# **Reddit's anonymous RSS throttles at roughly ten requests a minute.**
#
# That figure was written down twice — in `.env.example` and in the note on
# `REDDIT_MAX_SUBS` below — and never once used. The gap's own comment reasoned
# about *latency* ("7.5 seconds added to a search") and the rate limit was
# nobody's job, so six subreddits spaced 1.5 seconds apart went out at **48
# requests a minute** against a limit of ten. On the deployment five of six came
# back 429, every run, and the source survived on cache alone.
# **Measured, twice, on two different IPs — it is not ten.** Ten was taken from
# the comments in this file, which took it from reddit's published API guidance.
# The anonymous RSS endpoints behave nothing like that. Pacing six subreddits
# 7.2s apart, which is ten a minute exactly, the first request answered 200 and
# every one after it 429'd — on the deployment and then identically from a
# laptop on a domestic line, which is what ruled out the server's IP reputation.
#
# Then measured directly, one request per interval after a cooldown:
#
#     after 75s   200
#     after 20s   429
#     after 30s   429
#     after 45s   200
#     after 60s   200
#
# So the allowance refills somewhere between 30 and 45 seconds: about **1.3
# requests a minute**, not ten. `new.rss` behaves the same as `search.rss`, so it
# is not the search endpoint being singled out.
#
# What follows is uncomfortable and correct: a 90-second search affords **one**
# reddit request. The cache is what turns that into coverage — each search spends
# its request on a subreddit that has none, and over several searches inside the
# 30-minute TTL the whole list fills in.
REDDIT_RATE_PER_MINUTE = _env_float("REDDIT_RATE_PER_MINUTE", 1.3)

# A **floor**, not the gap itself. `_reddit_plan` raises it to whatever the rate
# limit actually requires; setting it higher is how you slow things down further,
# setting it lower no longer buys a burst of 429s.
#
# **Zero disables pacing**, and that is load-bearing rather than a loophole: it
# is the seam the test suite already used to avoid sleeping through a real search
# (`replay.install` and test_cache_staleness both set it to 0). Making the gap
# derived without honoring that took city's suite from three seconds to over two
# minutes of genuine sleeping, which is how it was noticed.
REDDIT_REQUEST_GAP_SECONDS = _env_float("REDDIT_REQUEST_GAP_SECONDS", 1.5)

# Reddit does nothing else inside its source budget, so the margin is small —
# just the round trips themselves, which have their own timeouts.
REDDIT_HEADROOM_SECONDS = 5.0


def _reddit_plan() -> tuple:
    """How many subreddits to poll, and how far apart. Both derived.

    Three numbers had to agree and did not: reddit's rate limit, the gap between
    requests, and the per-source deadline the whole thing has to finish inside.

    The arithmetic. N requests spaced by `gap` span `(N-1) x gap` seconds, so the
    rate is `60N / ((N-1) x gap)`. Holding that at or under the limit gives a
    minimum gap of `60N / ((N-1) x rate)` — 7.2 seconds for six subs at ten a
    minute, not 1.5. Requiring the span to fit the budget as well reduces to a
    single bound that the `(N-1)` cancels out of:

        N <= budget x rate / 60

    So a 45-second source timeout affords five subreddits and a 90-second one
    affords thirteen, which `REDDIT_MAX_SUBS` then caps at six.

    The number returned is a budget of **requests**, not of subreddits. That
    distinction was a bug: the cap was applied to the candidate list before the
    cache was consulted, so a budget of one meant five subreddits were never
    looked at even when their answers were already in hand for free. A rate limit
    constrains what you *ask*, and a cache hit asks nothing.

    Spending the budget on subreddits that have no cached answer is also what
    rotates it: `_reddit_subs_for` puts the most local one first, so it is served
    first while cold, and once it is cached the next search's request goes to the
    next one down. Coverage accumulates instead of one subreddit being refreshed
    forever while the rest stay empty.
    """
    # Explicitly off. Nothing to pace and nothing to fit, so the cap is the cap.
    if REDDIT_REQUEST_GAP_SECONDS <= 0:
        return max(1, REDDIT_MAX_SUBS), 0.0

    budget = max(1.0, SOURCE_TIMEOUT_SECONDS - REDDIT_HEADROOM_SECONDS)
    rate = max(1.0, REDDIT_RATE_PER_MINUTE)
    affordable = int(budget * rate / 60.0)
    count = max(1, min(REDDIT_MAX_SUBS, affordable))

    def spacing(n: int) -> float:
        if n <= 1:
            return 0.0
        return max(REDDIT_REQUEST_GAP_SECONDS, 60.0 * n / ((n - 1) * rate))

    gap = spacing(count)
    # The rate-derived gap always fits — the `(N-1)` cancels, so the span is
    # `60N / rate`, which the bound above holds under the budget. A gap set
    # *explicitly* higher than the limit requires does not, so poll fewer rather
    # than overrun the deadline someone else is enforcing.
    while count > 1 and (count - 1) * gap > budget:
        count -= 1
        gap = spacing(count)
    return count, gap

# How many subreddits one search polls.
#
# This was a bare `[:3]` and Brooklyn's list is
# ["brooklyn", "williamsburg", "bushwick", "greenpoint", "AskNYC", "nycmeetups"],
# so **r/greenpoint was never queried at all** — it sits fourth and the slice
# stopped at three. Reddit is the best source there is for a neighborhood that
# runs on bars and walk-ins rather than ticketed events, and Greenpoint is
# exactly that sort of place, so the one sub most worth reading was the one
# being dropped.
#
# Six covers every sub in the registry: a borough's own, plus r/AskNYC and
# r/nycmeetups, which carry the "what is on tonight" threads that no ticketing
# platform lists.
#
# The cost is real and worth keeping in view. These are polled one at a time,
# spaced by REDDIT_REQUEST_GAP_SECONDS, so the arithmetic is (cap - 1) x gap
# added to a search — 7.5 seconds at the defaults, and this is the only source
# that works that way.
#
# What makes that affordable is the stale-while-revalidate cache: outside the
# first genuinely cold search of the day, a reader gets an answer immediately
# and the slow refresh happens behind it. Before that existed this cap could
# not have gone above three or four.
REDDIT_MAX_SUBS = _env_int("REDDIT_MAX_SUBS", 6)


def _reddit_subs_for(boroughs=None, neighborhood: str = "") -> list:
    """Subreddits to poll, most local first.

    The order is the whole point, because `REDDIT_MAX_SUBS` truncates it. A
    neighborhood that has its own subreddit gets it in the first slot, ahead of
    its borough's and well ahead of the citywide two — searching Bay Ridge and
    spending all six slots on r/brooklyn, r/williamsburg, r/bushwick,
    r/greenpoint, r/AskNYC and r/nycmeetups asks six places about somewhere none
    of them is.

    The subreddit is **declared per neighborhood and individually probed**, never
    derived from the name. Deriving produced duplicates of subs already listed
    and, for the two-name neighborhoods, invented ones that do not exist —
    "carrollgardens&redhook". Of fifteen candidates probed, one was a 404
    (r/ChinatownNYC) and four could not be reached past reddit's rate limit; only
    the twelve that answered with a real feed are in `BOROUGHS`.
    """
    # Appended in the order the boroughs are configured, not prepended.
    # Prepending reversed them, so the *last* enabled borough took the cap and
    # the first was truncated out: with brooklyn,manhattan,queens on, an
    # unscoped search asked Queens and Manhattan and never reached Brooklyn.
    # Nobody chose that — it was an artifact of building the list backwards.
    subs = []
    for k in (boroughs or _active_boroughs()):
        subs.extend(_borough_cfg(k).get("reddit_subs") or [])
    subs.extend(["AskNYC", "nycmeetups"])
    local = NEIGHBORHOOD_SUBREDDIT.get((neighborhood or "").strip().lower())
    if local:
        subs = [local] + subs
    seen, out = set(), []
    for s_ in subs:
        if s_.lower() not in seen:
            seen.add(s_.lower()); out.append(s_)
    return out
_EVENT_WORDS = re.compile(
    r'\b(event|tonight|this week|this weekend|happening|concert|show|open|pop.?up|trivia|'
    r'market|fair|meetup|rally|cleanup|workshop|class|performance|exhibit|screening|'
    r'festival|parade|party|session|forum|panel|lecture|tour|run|ride|walk|'
    r'opening|launch|celebrate|join us|free admission|tickets)\b',
    re.IGNORECASE,
)
_NON_EVENT_WORDS = re.compile(
    r'\b(roommate|sublet|sublease|apartment|looking for|where to stay|where to live|'
    r'moving|for rent|for sale|WTB|ISO|job|hiring|internship|nanny|babysit|'
    r'recommendation|suggest|advice|help me find|anyone know)\b',
    re.IGNORECASE,
)
_IMAGE_URL_RE = re.compile(
    r'^https?://(?:preview\.redd\.it|i\.redd\.it|i\.imgur\.com|.*\.(?:jpg|jpeg|png|gif|webp))(\?.*)?$',
    re.IGNORECASE,
)


# One subreddit's results, kept far longer than the search cache.
#
# Reddit is the only source polled once *per subreddit* rather than once per
# search, so its request count is the sub count multiplied by the search count —
# and anonymous RSS is throttled at roughly ten requests a minute. Six subs at
# 1.5s apart is six requests in 7.5 seconds, which is well over that: in
# testing, five of six came back 429 and only the first got through.
#
# The fix is not a longer gap — ten a minute would mean 30 seconds of sleeping
# inside every search. It is to stop tying request volume to search volume.
# These are threads from a 21-day window; they do not change in half an hour.
# So each subreddit is fetched at most once per REDDIT_SUB_TTL, and a search
# polls only the ones whose entry has gone stale. After the first warm-up a
# typical search makes zero Reddit requests, and all six subs stay covered.
REDDIT_SUB_TTL = _env_int("REDDIT_SUB_TTL_SECONDS", 1800)

_reddit_cache = {}
_reddit_cache_lock = threading.Lock()


def _reddit_cached(sub: str, query: str):
    """(entries, True) on a fresh hit, otherwise (None, False)."""
    with _reddit_cache_lock:
        hit = _reddit_cache.get((sub, query))
        if not hit:
            return None, False
        stored_at, entries = hit
        if _time.time() - stored_at > REDDIT_SUB_TTL:
            return None, False
        return entries, True


def _reddit_store(sub: str, query: str, entries: list) -> None:
    """Only a real answer is cached.

    A 429 or an HTML interstitial returns [] from `_reddit_rss`, and storing
    that would mean a single throttled moment blanked the subreddit for the
    next half hour — turning a transient block into a sustained one.
    """
    if not entries:
        return
    with _reddit_cache_lock:
        _reddit_cache[(sub, query)] = (_time.time(), entries)
        if len(_reddit_cache) > 48:
            for stale in sorted(_reddit_cache, key=lambda k: _reddit_cache[k][0])[:12]:
                _reddit_cache.pop(stale, None)


async def _reddit_rss(sub: str, query: str, headers: dict) -> list:
    """One RSS search against a single subreddit. Returns parsed entry dicts."""
    try:
        resp = await _http.get(
            f"https://www.reddit.com/r/{sub}/search.rss",
            params={"q": query, "restrict_sr": "1", "sort": "new",
                    "limit": 25, "t": "month"},
            headers=headers, timeout=10,
        )
        # Each of these means something different and they used to look
        # identical from outside: "0 posts", indistinguishable from a quiet
        # week. Reddit answers 429 to addresses it does not like, and serves an
        # HTML interstitial instead of a feed to some others — the difference
        # between "wait" and "this address is not getting in" is worth a line.
        if resp.status_code == 429:
            print(f"[reddit] r/{sub}: 429 rate limited by Reddit")
            return []
        resp.raise_for_status()
        if "xml" not in resp.headers.get("content-type", ""):
            print(f"[reddit] r/{sub}: not a feed — got "
                  f"{resp.headers.get('content-type', 'no content-type')!r}, "
                  "which is Reddit serving a page instead")
            return []
    except Exception as exc:
        print(f"[reddit] r/{sub}: {type(exc).__name__}: {exc}")
        return []

    entries = []
    for raw in re.findall(r"<entry>(.*?)</entry>", resp.text, re.DOTALL):
        def grab(tag):
            m = re.search(rf"<{tag}[^>]*>(.*?)</{tag}>", raw, re.DOTALL)  # noqa: B023 — called in this turn of the loop
            return ihtml.unescape(m.group(1)).strip() if m else ""
        link_m = re.search(r'<link[^>]*href="([^"]+)"', raw)
        entries.append({
            "title":   re.sub(r"<[^>]+>", "", grab("title")),
            "content": grab("content"),
            "updated": grab("updated"),
            "link":    ihtml.unescape(link_m.group(1)) if link_m else "",
            "sub":     sub,
        })
    return entries


async def _fetch_reddit(date_str: str, is_weekend: bool = False,
                        neighborhood: str = "") -> list:
    """Reddit's JSON API now 403s unauthenticated clients and old.reddit redirects
    to a login wall, but the per-subreddit Atom feeds are still open."""
    try:
        datetime.strptime(date_str, "%Y-%m-%d")
    except Exception:
        return []

    # An honest User-Agent, on purpose. This claimed to be Chrome 131 on a Mac
    # and Reddit answered 403 Blocked to every request — measured from two
    # different addresses, first request each time, before any rate limit could
    # apply. The same URL with a descriptive agent answers 200 with entries.
    #
    # Reddit's API guidelines ask for a unique descriptive agent and say not to
    # impersonate a browser, so the spoof was both the cause and against the
    # rules it was trying to slip past. Nothing else here pretends to be
    # something it is not; this was the one place, and it was the one source
    # returning nothing.
    headers = {
        "User-Agent": REDDIT_USER_AGENT,
        "Accept": "application/atom+xml,application/xml;q=0.9",
    }

    query = "events this weekend" if is_weekend else "events"

    # Most local first — see `_reddit_subs_for`. The neighborhood's own
    # subreddit is declared in BOROUGHS and individually probed, which is not the
    # thing that failed before: *deriving* one from the name produced duplicates
    # of subs already listed and invented ones that do not exist.
    subs = _reddit_subs_for(_boroughs_for_search(neighborhood), neighborhood)
    seen_subs = []
    for s in subs:
        if s and s not in seen_subs:
            seen_subs.append(s)

    # Spaced to the rate limit, and bounded by what fits the source deadline —
    # both derived together, because they constrain each other. See _reddit_plan.
    #
    # `request_budget` limits **requests**, and every candidate is still
    # considered: a cached answer costs nothing, so excluding it from the list
    # would discard a free one to protect a limit it does not touch.
    request_budget, gap = _reddit_plan()
    raw_entries = []
    asked = 0
    unasked = 0
    for sub in seen_subs[:REDDIT_MAX_SUBS]:
        cached, hit = _reddit_cached(sub, query)
        if hit:
            raw_entries.extend(cached)
            continue
        if asked >= request_budget:
            # Out of requests, not out of interest. The next search will spend
            # its budget here, because this one is still the first without a
            # cached answer.
            unasked += 1
            continue
        # The gap is between *requests*, not between subreddits — a cache hit
        # costs nothing and should not be paid for with a sleep.
        if asked:
            await asyncio.sleep(gap)
        asked += 1
        entries = await _reddit_rss(sub, query, headers)
        _reddit_store(sub, query, entries)
        raw_entries.extend(entries)
    if asked:
        # "rest from cache" with nothing in the rest is a line that contradicts
        # itself, and this is the source whose logs you read when it is being
        # rate limited — every one of its six subs 429'd on the deployment while
        # this said "asked 6 of 6 subreddits, rest from cache".
        considered = len(seen_subs[:REDDIT_MAX_SUBS])
        cached = considered - asked - unasked
        parts = [f"asked {asked} of {considered}"]
        if cached:
            parts.append(f"{cached} from cache")
        if unasked:
            parts.append(f"{unasked} left for the next search (budget {request_budget})")
        print("[reddit] " + ", ".join(parts))

    cutoff = _now_utc() - timedelta(days=21)
    results, seen_links = [], set()
    for e in raw_entries:
        try:
            title = e["title"]
            if not title or e["link"] in seen_links:
                continue
            # Require an event word in the title and no obvious non-event marker
            if not _EVENT_WORDS.search(title) or _NON_EVENT_WORDS.search(title):
                continue
            if e["updated"]:
                try:
                    if datetime.fromisoformat(e["updated"].replace("Z", "+00:00")) < cutoff:
                        continue
                except Exception:
                    pass
            seen_links.add(e["link"])

            body = re.sub(r"<[^>]+>", " ", e["content"])
            body = ihtml.unescape(re.sub(r"\s+", " ", body)).strip()

            img_m = re.search(
                r'https?://(?:preview|i)\.redd\.it/[^\s"\'<>]+', e["content"]
            )
            image_url = ihtml.unescape(img_m.group(0)) if img_m else ""

            time_m = re.search(
                r"\b(\d{1,2}(?::\d{2})?\s*(?:AM|PM|am|pm))\b", f"{title} {body}"
            )
            time_str = time_m.group(1).upper() if time_m else ""

            category  = _guess_category(f"{title} {body}", title)
            subreddit = f"r/{e['sub']}"
            # Image-only posts have a bare URL as their whole body, which makes
            # a useless description and an unbreakable line in the card.
            body_text = re.sub(r"https?://\S+", " ", body)
            body_text = re.sub(r"\s+", " ", body_text).strip()
            desc = _clean_description(body_text)[:200] or title

            results.append({
                "title": title,
                "category": category,
                "venue": subreddit,
                "address": "",
                "time": time_str,
                "description": desc,
                "price": "Unknown",
                "url": e["link"],
                "emoji": _EMOJI_MAP.get(category, "\U0001F4AC"),
                "indoor_outdoor": "Indoor",
                "is_free": False,
                "zip_code": "",
                "tickets_sold_out": None,
                "event_status": None,
                "source": "Reddit",
                "event_date": None,
                "time_of_day": _classify_time(time_str) if time_str else "All Day",
                "_event_date": "",   # discussion threads carry no reliable event date
                "image_url": image_url,
            })
        except Exception as exc:
            print(f"[reddit] normalize error: {exc}")

    print(f"[reddit] {len(results)} posts")
    return results[:12]



# ── Borough resolution ────────────────────────────────────────────────────────

# Kept for the Brooklyn-only paths that still reference it directly.
def _enabled_zips() -> set:
    """Every zip in the enabled boroughs.

    Replaces `_BROOKLYN_ZIPS`, which two fetchers tested directly rather than
    going through `_in_boroughs` — so enabling a second borough did not widen
    them, and a Manhattan event was dropped by a Brooklyn zip set while
    everything around it had already been made borough-generic.
    """
    zips = set()
    for key in _active_boroughs():
        zips |= BOROUGHS[key]["zips"]
    return zips


def _compose_address(street: str, locality: str = "", zip_code: str = "",
                     state: str = "NY") -> str:
    """Street plus city, state and zip, adding only the parts not already there.

    Do NYC's `streetAddress` is inconsistent: sometimes just the street
    ("125 E. 11th Street"), sometimes the whole thing already
    ("262 Starr St, Brooklyn, NY 11237"). Appending unconditionally produced
    "262 Starr St, Brooklyn, NY 11237, Brooklyn, NY, 11237" — which the previous
    code did too, in a shorter way, and which an address parser reads worse than
    either half alone.
    """
    street = (street or "").strip().rstrip(",")
    low = street.lower()
    parts = [street] if street else []
    if locality and locality.lower() not in low:
        parts.append(locality)
    tail = state if state and not re.search(r"\b%s\b" % re.escape(state), street, re.I) else ""
    if zip_code and zip_code not in street:
        tail = (tail + " " + zip_code).strip()
    if tail:
        parts.append(tail)
    return ", ".join(p for p in parts if p)


def _enabled_localities() -> set:
    """Borough labels, lowercased, as a source's own locality string spells them."""
    return {BOROUGHS[k]["label"].lower() for k in _active_boroughs()}

# zip -> borough key, built once from the registry (all boroughs, not just the
# enabled ones, so an address can be correctly identified and then rejected).
_ZIP_TO_BOROUGH = {}
for _bk, _cfg in BOROUGHS.items():
    for _z in _cfg["zips"]:
        _ZIP_TO_BOROUGH[_z] = _bk

# Borough labels, county names, and each borough's neighborhood tokens, so
# "TBA — Doll Quarry, Bushwick" resolves even without the word "Brooklyn".
# Longest first so "staten island" wins before a bare "island" ever could.
_BOROUGH_NAME_HINTS = sorted(
    [(cfg["label"].lower(), key) for key, cfg in BOROUGHS.items()] +
    [(tok.replace("-", " "), key)
     for key, cfg in BOROUGHS.items() for tok in cfg.get("dice_tokens", ())
     if tok != "new-york"] +
    [("the bronx", "bronx"), ("bronx", "bronx"), ("kings county", "brooklyn"),
     ("queens county", "queens"), ("richmond county", "staten-island"),
     ("new york county", "manhattan"), ("east new york", "brooklyn")],
    key=lambda p: -len(p[0]),
    # Last, after every other name: "7 Times Sq, New York" is Manhattan, but
    # "Bronx, New York" names the state, and the longer hint used to win.
) + [("new york", "manhattan")]


# A street named after a place says nothing about where it is: 1018 Manhattan
# Ave is in Brooklyn, and Greenpoint Ave runs into Queens.
_NAMED_STREET_RE = re.compile(
    r"\b(?:{}) (?:ave|avenue|av|blvd|boulevard|street|st|road|rd|parkway|pkwy|plaza|bridge|place|pl)\b".format(
        "|".join(re.escape(name) for name, _ in _BOROUGH_NAME_HINTS)))
# A street's own name still counts when nothing else places the address, except
# for a street that runs through another borough too.
_STREETS_ELSEWHERE = ("manhattan av",)


def _borough_of(address: str = "", zip_code: str = "") -> Optional[str]:
    """Best-effort borough key for an address, or None if undetermined."""
    if zip_code and zip_code in _ZIP_TO_BOROUGH:
        return _ZIP_TO_BOROUGH[zip_code]

    blob = (address or "").lower()
    if blob:
        for z in re.findall(r"\b\d{5}\b", address or ""):
            if z in _ZIP_TO_BOROUGH:
                return _ZIP_TO_BOROUGH[z]
        bare = blob
        for street in _STREETS_ELSEWHERE:
            bare = bare.replace(street, " ")
        for text in (_NAMED_STREET_RE.sub(" ", blob), bare):
            for name, key in _BOROUGH_NAME_HINTS:
                if name in text:
                    return key
    return None


# ── Neighborhood resolution ──────────────────────────────────────────────────
# The geography itself now lives in core/geo_nyc.py, shared with dining, which
# had no geocoder at all and was reduced to substring-matching one neighborhood
# name. What stays in BOROUGHS above is the part that is genuinely city's: how
# each event source names a place (Eventbrite slugs, Dice tokens, Meetup
# localities, subreddits, park-ID prefixes).
_ZIP_TO_NEIGHBORHOODS = geo_nyc.ZIP_TO_NEIGHBORHOODS
_NEIGHBORHOOD_NAME_HINTS = geo_nyc.NEIGHBORHOOD_NAME_HINTS


# The city's permit rows give a street segment and no zip, but they do carry a
# community board — which maps onto neighborhoods well enough to place them.
# The city's permit rows give a street segment and no zip, but they do carry a
# community board — see core/geo_nyc.py's COMMUNITY_BOARDS.


_OPEN_DATA_TO_BOROUGH = {
    cfg["open_data"].lower(): key for key, cfg in BOROUGHS.items() if cfg.get("open_data")
}


def _community_board_neighborhoods(raw: str, borough: str = "") -> list:
    """Values arrive as '14,' or '01,'. Anything outside 1–18 is a data quirk.

    The borough matters and used to be hardcoded to Brooklyn. Community board
    numbers restart in each borough, so a Manhattan permit on board 7 resolved to
    Brooklyn's CB7 — Sunset Park and Windsor Terrace — and the event was stamped
    into a neighborhood two boroughs from where it is.

    `core/geo_nyc.py` only has a table for Brooklyn, so any other borough returns
    an empty list. That is the right answer for now: no hint beats a wrong one,
    and the gap is visible here rather than silently mislabeling.
    """
    key = _OPEN_DATA_TO_BOROUGH.get(
        (borough or "").strip().lower(), borough or DEFAULT_BOROUGH)
    return geo_nyc.community_board_neighborhoods(raw, borough=key)


def _neighborhoods_of(address: str = "", zip_code: str = "", venue: str = "") -> list:
    """Every neighborhood an event might sit in, best-effort, most confident first."""
    z = (zip_code or "").strip()
    if z in _ZIP_TO_NEIGHBORHOODS:
        return list(_ZIP_TO_NEIGHBORHOODS[z])

    blob = f"{address} {venue}"
    for found in re.findall(r"\b\d{5}\b", blob):
        if found in _ZIP_TO_NEIGHBORHOODS:
            return list(_ZIP_TO_NEIGHBORHOODS[found])

    low = blob.lower()
    hits = []
    for name, key in _NEIGHBORHOOD_NAME_HINTS:
        if name in low and key not in hits:
            hits.append(key)
    return hits


def _in_boroughs(address: str = "", zip_code: str = "", boroughs=None) -> bool:
    """True if this address belongs to one of `boroughs`.

    A missing address is kept — plenty of listings are "TBA" or omit the venue,
    and dropping those loses real events. But an address that is present and
    cannot be placed in any NYC borough is rejected: Resident Advisor's NY-metro
    query happily returns Amsterdam and Manchester venues, and being permissive
    here lets them all through.
    """
    if not address and not zip_code:
        return True
    keys = list(boroughs or ENABLED_BOROUGHS)
    return _borough_of(address, zip_code) in keys


def _is_brooklyn(address: str = "", zip_code: str = "") -> bool:
    """Back-compat shim: now means 'in an enabled borough'."""
    return _in_boroughs(address, zip_code)


# ── Resident Advisor ──────────────────────────────────────────────────────────

RA_AREA_NEW_YORK = 8
RA_PAGE_SIZE = 50
RA_MAX_PAGES = 6

_BARE_STREET_RE = re.compile(
    r"\s*\d+[\w-]*,?\s+[^,]{2,60}\b(?:st|street|ave|avenue|av|blvd|boulevard|rd|road|pl|place|"
    r"ln|lane|dr|drive|ct|court|pkwy|parkway|ter|terrace|sq|square|broadway|bowery)\.?\s*", re.I)


def _is_bare_street(address: str) -> bool:
    """A number and a street and nothing else: no city, borough or zip."""
    return bool(_BARE_STREET_RE.fullmatch(address or "") or re.fullmatch(
        r"\s*\d+[\w-]*,?\s+(?:broadway|bowery)\s*", address or "", re.I)) and not _borough_of(address)


async def _fetch_ra(date_str: str, is_weekend: bool = False) -> list:
    """Resident Advisor GraphQL (no auth). New York metro → filtered to Brooklyn."""
    if is_weekend:
        fri, mon = _weekend_range(date_str)
        gte, lte = fri.strftime('%Y-%m-%d'), mon.strftime('%Y-%m-%d')
    else:
        gte = lte = date_str

    query = """
    query EventListings($filters: FilterInputDtoInput, $pageSize: Int, $page: Int) {
      eventListings(filters: $filters, pageSize: $pageSize, page: $page) {
        data {
          id
          event {
            id
            title
            date
            startTime
            endTime
            venue { name address }
            lineup
            cost
            contentUrl
            attending
            genres { name }
          }
        }
        totalResults
      }
    }
    """
    # `areas` takes an operator, like `listingDate` does. `{"id": 8}` was
    # silently ignored, so RA answered with the whole world's listings (London,
    # Barcelona, Detroit) and the borough filter below kept the few NYC ones
    # that happened to land on page 1. `{"eq": 8}` is New York (checked live
    # 2026-11-14: 94 NY events for a Saturday against 2,333 worldwide).
    listings: list = []
    page = 1
    while True:
        variables = {
            "filters": {
                "areas": {"eq": RA_AREA_NEW_YORK},
                "listingDate": {"gte": gte, "lte": lte},
            },
            "pageSize": RA_PAGE_SIZE,
            "page": page,
        }
        try:
            resp = await _http.post(
                "https://ra.co/graphql",
                json={"query": query, "variables": variables},
                headers={
                    "Content-Type": "application/json",
                    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
                    "Referer": "https://ra.co/events/us/newyork",
                },
                timeout=15,
            )
            resp.raise_for_status()
            data = resp.json()
        except Exception as exc:
            print(f"[ra] error on page {page}: {exc}")
            if page == 1:
                return []
            break                       # keep the pages already read
        batch = _safe_dig(data, "data", "eventListings", "data") or []
        listings.extend(batch)
        total = _safe_dig(data, "data", "eventListings", "totalResults") or 0
        # A Saturday is two pages; a weekend four or five. Stop at the total,
        # on a short page, or at the cap so a wrong total cannot loop.
        if not batch or len(batch) < RA_PAGE_SIZE or len(listings) >= total or page >= RA_MAX_PAGES:
            break
        page += 1
    results = []
    for listing in listings:
        try:
            ev = listing.get("event") or {}
            title = ev.get("title") or ""
            if not title:
                continue

            venue_obj  = ev.get("venue") or {}
            venue_name = venue_obj.get("name") or ""
            address    = venue_obj.get("address") or ""
            if isinstance(address, dict):          # future-proof if schema flips back
                address = address.get("default") or ""

            # RA is asked for New York only, so a bare street ("250 W 26TH ST")
            # is a New York room with its borough left out: kept unplaced, as
            # Do NYC's are, unless the venue table knows it.
            unplaced = _is_bare_street(address)
            if address and not unplaced and not _is_brooklyn(address):
                continue

            start_raw = ev.get("startTime") or ev.get("date") or ""
            end_raw   = ev.get("endTime") or ""
            time_str  = ""
            if start_raw:
                try:
                    dt_s = datetime.fromisoformat(start_raw[:19])
                    time_str = clock.at(dt_s)
                    if end_raw:
                        dt_e = datetime.fromisoformat(end_raw[:19])
                        time_str += f" – {clock.at(dt_e)}"
                except Exception:
                    time_str = start_raw[11:16] if len(start_raw) > 11 else ""

            # Free only when RA says so. An empty cost is "not stated", which
            # was about half of RA's ticketed nights (Nov 15 review).
            cost_raw = str(ev.get("cost") or "").strip()
            is_free  = _explicitly_free(cost_raw)
            price    = "Free" if is_free else (cost_raw or "Unknown")

            genres     = " ".join(g.get("name", "") for g in (ev.get("genres") or []))
            # lineup is now a plain string in the RA schema
            lineup_raw = ev.get("lineup") or ""
            if isinstance(lineup_raw, list):
                lineup_str = " ".join(
                    (l.get("details") or "") if isinstance(l, dict) else str(l)
                    for l in lineup_raw
                )
            else:
                lineup_str = str(lineup_raw)
            category = _guess_category(f"{title} {genres} {lineup_str}", title)

            url_path = ev.get("contentUrl") or ""
            url      = f"https://ra.co{url_path}" if url_path.startswith("/") else url_path

            # RA no longer returns images in this query
            ra_image_url = ""

            # RA's lineup strings carry its own markup — `<artist id="107527">
            # Adrian Mills</artist>` — which reached the card verbatim. This
            # was the last source still building a description without going
            # through _clean_description, and the only one whose tags are not
            # HTML, so a general strip is what catches them.
            desc_parts = [p for p in [lineup_str, genres] if p]
            description = _clean_description(
                f"{title} at {venue_name}. " + " · ".join(desc_parts[:1])
                if desc_parts else f"{title} at {venue_name}."
            )

            results.append({
                "title": title,
                "category": category,
                "venue": venue_name,
                "address": address,
                "time": time_str,
                "description": description[:200],
                "price": price,
                "url": url,
                "emoji": _EMOJI_MAP.get(category, "🎵"),
                "indoor_outdoor": "Indoor",
                "is_free": is_free,
                "zip_code": "",
                "tickets_sold_out": None,
                "event_status": None,
                "source": "Resident Advisor",
                "_popularity": _as_count(ev.get("attending")),
                "event_date": None,
                "time_of_day": _classify_time(time_str),
                "_event_date": _extract_date(start_raw),
                "image_url": ra_image_url,
                # Who is billed, for follows (follows._event_fields): RA often
                # names an act only here, not in the title ("ReSolute 19th
                # Anniversary"). Not `lineup`, which the card shows as merged
                # listings.
                "_artists": _ra_artists(lineup_str),
                **({"_area_unknown": True} if unplaced else {}),
            })
        except Exception as exc:
            print(f"[ra] normalize error: {exc}")
    results = _place_unknown(results)

    print(f"[ra] {len(results)} {_scope_label()} events (filtered from NY metro)")
    return results


def _ra_artists(lineup: str) -> list:
    """The acts in an RA line-up string: its `<artist>` tags, else its lines."""
    names = [ihtml.unescape(re.sub(r"<[^>]+>", "", n)).strip()
             for n in re.findall(r"<artist\b[^>]*>(.*?)</artist>", lineup or "", flags=re.S)]
    if not names:
        names = [ihtml.unescape(re.sub(r"<[^>]+>", "", line)).strip() for line in (lineup or "").splitlines()]
    out = []
    for name in names:
        if name and len(name) <= 120 and name not in out:
            out.append(name)
    return out[:40]


# ── Songkick ──────────────────────────────────────────────────────────────────

_SONGKICK_DAYS_PER_PAGE = 5.0   # measured: p1≈Jul28-Aug2, p4≈Aug13-18, p8≈Sep2-7


def _today():
    """Today in New York.

    A function rather than an inline `datetime.now()` so the replay suite can
    pin it. Songkick is the only fetcher whose *requests* depend on the current
    date — it walks ?page=N forward through time and estimates which page holds
    the target — so with a live clock the recorded fixtures stop matching as
    real days pass. That is not theoretical: the suite asked for pages 1-4 when
    the fixtures were recorded and pages 1-3 nine days later, and would have
    returned nothing at all once the target date went by.

    A characterization suite that quietly changes what it asks for is not
    offline and not deterministic, whatever it says on the tin.
    """
    return datetime.now(NYC_TZ).date()


def _now_utc():
    """Now, in UTC, and pinnable for the same reason as `_today`.

    reddit is the second fetcher whose *results* move with the clock: it drops
    posts older than 21 days, so a recorded set of six slowly becomes five and
    then four as the fixtures age, with nothing in the code having changed.
    Quieter than songkick's page window because the requests stay identical —
    only the parsing outcome drifts.
    """
    return datetime.now(timezone.utc)


async def _fetch_songkick(date_str: str, is_weekend: bool = False) -> list:
    """Songkick's metro listing ignores its own date filter params, but ?page=N
    walks forward through time at a steady rate. Estimate the page holding the
    target date, then scan a small window around it."""
    if is_weekend:
        fri, mon   = _weekend_range(date_str)
        min_d, max_d = fri.strftime('%Y-%m-%d'), mon.strftime('%Y-%m-%d')
    else:
        min_d = max_d = date_str

    try:
        today   = _today()
        first_d = datetime.strptime(min_d, "%Y-%m-%d").date()
        offset  = (first_d - today).days
    except Exception:
        return []
    if max_d < today.isoformat():
        return []
    # A weekend already under way starts on a page that is gone: page 1.
    offset = max(0, offset)

    # Page 1 starts today; each page advances ~5 days. Bias one page early and
    # scan forward so a drifting estimate still covers the window.
    est = max(1, int(offset / _SONGKICK_DAYS_PER_PAGE))
    pages = [p for p in range(max(1, est - 1), est + 3)]

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "en-US,en;q=0.9",
    }

    ld_blocks = []
    for pg in pages:
        try:
            resp = await _http.get(
                "https://www.songkick.com/metro-areas/7644-us-new-york",
                params={"page": pg}, headers=headers, timeout=15,
            )
            resp.raise_for_status()
        except Exception as exc:
            print(f"[songkick] page {pg} error: {exc}")
            continue
        blocks = re.findall(
            r'<script[^>]+type="application/ld\+json"[^>]*>(.*?)</script>',
            resp.text, re.DOTALL,
        )
        if not blocks:
            break
        ld_blocks.extend(blocks)
        # Stop early once this page has run past the window we care about.
        page_dates = re.findall(r'"startDate"\s*:\s*"(\d{4}-\d{2}-\d{2})', resp.text)
        if page_dates and min(page_dates) > max_d:
            break

    results = []
    for block in ld_blocks:
        try:
            raw    = json.loads(block.strip())
            events = raw if isinstance(raw, list) else [raw]
            for ev in events:
                if ev.get("@type") not in ("Event", "MusicEvent"):
                    continue
                title = ev.get("name") or ""
                if not title:
                    continue

                location  = ev.get("location") or {}
                venue_name = location.get("name") or ""
                addr_obj   = location.get("address") or {}
                if isinstance(addr_obj, str):
                    address  = addr_obj
                    zip_code = ""
                else:
                    address  = " ".join(filter(None, [
                        addr_obj.get("streetAddress"),
                        addr_obj.get("addressLocality"),
                        addr_obj.get("addressRegion"),
                    ]))
                    zip_code = addr_obj.get("postalCode") or ""

                if address and not _is_brooklyn(address, zip_code):
                    continue

                start_raw = ev.get("startDate") or ""
                end_raw   = ev.get("endDate")   or ""
                time_str  = ""
                # A date with no "T" states no time; reading it gave midnight.
                if "T" in start_raw:
                    try:
                        dt_s = datetime.fromisoformat(start_raw[:19])
                        time_str = clock.at(dt_s)
                        if "T" in end_raw:
                            dt_e = datetime.fromisoformat(end_raw[:19])
                            time_str += f" – {clock.at(dt_e)}"
                    except Exception:
                        time_str = start_raw[11:16]

                offers    = ev.get("offers") or {}
                if isinstance(offers, list):
                    offers = offers[0] if offers else {}
                # No `price` key (every Songkick listing, as recorded) is
                # "Unknown", not Free; free is an explicit zero or the word.
                raw_price = offers.get("price")
                price_raw = "" if raw_price is None else str(raw_price).strip()
                is_free   = _explicitly_free(price_raw)
                price     = "Free" if is_free else (f"${price_raw}" if price_raw else "Unknown")

                performers = ev.get("performer") or []
                if isinstance(performers, dict):
                    performers = [performers]
                perf_names = [
                    (p.get("name") or "").strip()
                    for p in performers if isinstance(p, dict) and (p.get("name") or "").strip()
                ]
                perf_str = ", ".join(perf_names[:3])
                desc = ev.get("description") or (
                    f"Live music at {venue_name}. {perf_str}".strip() if venue_name else title
                )

                # Songkick titles name one act ("Sara Landry @ Warsaw") while the
                # performer list holds the whole bill. Surface the rest as a
                # line-up instead of leaving it buried in the description.
                title_words = set(_title_key(title).split())
                sk_lineup = []
                for name in perf_names:
                    words = set(_title_key(name).split())
                    if words and not words.issubset(title_words) and name not in sk_lineup:
                        sk_lineup.append(name)

                category = (_category_from_schema(ev.get("@type"))
                            or _guess_category(f"{title} {desc}", title))

                sk_img_raw = ev.get("image") or ""
                sk_image_url = (
                    sk_img_raw[0] if isinstance(sk_img_raw, list)
                    else str(sk_img_raw)
                ) if sk_img_raw else ""

                results.append({
                    "title": title,
                    "category": category or "Music",
                    "venue": venue_name,
                    "address": address,
                    **venuegeo.listing_coords(*_schema_geo(location)),
                    "time": time_str,
                    "description": _clean_description(desc)[:200],
                    "price": price,
                    "url": ev.get("url") or "",
                    "emoji": _EMOJI_MAP.get(category, "🎸"),
                    "indoor_outdoor": "Indoor",
                    "is_free": is_free,
                    "zip_code": zip_code,
                    "tickets_sold_out": None,
                    "event_status": None,
                    "source": "Songkick",
                    "lineup": sk_lineup,
                    "event_date": None,
                    "time_of_day": _classify_time(time_str),
                    "_event_date": _extract_date(start_raw),
                    "image_url": sk_image_url,
                })
        except Exception as exc:
            print(f"[songkick] block error: {exc}")

    # Pages overlap at their boundaries, so de-dupe before returning.
    seen, deduped = set(), []
    for ev in results:
        key = (ev["title"].lower().strip(), ev.get("_event_date", ""))
        if key not in seen:
            seen.add(key)
            deduped.append(ev)

    print(f"[songkick] {len(deduped)} {_scope_label()} events "
          f"(pages {pages[0]}-{pages[-1]})")
    return deduped


# ── NYC Parks — official programming feed ─────────────────────────────────────
# Distinct from the permits dataset above: this is the curated calendar of park
# programming (classes, swims, volunteer days, concerts), all free and public.
# Park IDs are borough-prefixed — B = Brooklyn.

_PARKS_RSS = "https://www.nycgovparks.org/xml/events_300_rss.xml"
_PARKS_CATEGORY_MAP = [
    ("Sports",  ["fitness", "sports", "swimming", "aquatics", "yoga", "tennis",
                 "basketball", "running", "shape up"]),
    ("Outdoor", ["nature", "volunteer", "gardening", "birding", "hiking",
                 "it's my park", "urban park rangers", "environment"]),
    ("Arts",    ["arts", "crafts", "music", "performance", "film", "dance",
                 "theater", "storytelling"]),
    ("Meetup",  ["education", "workshop", "seminar", "computer", "senior"]),
]


# How many NYC Parks programs to keep per borough. Per borough rather than
# per search, so switching a borough on adds its parks instead of competing for
# one shared allowance with the boroughs already enabled.
PARKS_PER_BOROUGH = _env_int("PARKS_PER_BOROUGH", 15)


def _parks_rss_field(item: str, tag: str) -> str:
    return page_text.field(item, tag)


async def _fetch_nyc_parks_programs(date_str: str, is_weekend: bool = False) -> list:
    if is_weekend:
        fri, _mon = _weekend_range(date_str)
        valid = {(fri + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(4)}
    else:
        valid = {date_str}

    try:
        resp = await _http.get(
            _PARKS_RSS,
            # nyc-today, like the other four. This was the last string in the app
            # still identifying it by the repo's old name — the product has been
            # NYC Today since the boroughs stopped being one.
            headers={"User-Agent": "nyc-today/1.0 (neighborhood events app)"},
            timeout=25,
        )
        resp.raise_for_status()
    except Exception as exc:
        print(f"[parks-programs] error: {exc}")
        return []

    _prefixes = tuple(_borough_cfg(k)["park_prefix"] for k in _active_boroughs())

    results = []
    for item in re.findall(r"<item>(.*?)</item>", resp.text, re.DOTALL):
        try:
            park_ids = _parks_rss_field(item, "event:parkids")
            # Borough-prefixed park IDs; Brooklyn parks start with B.
            codes = [p.strip().upper() for p in park_ids.split(",") if p.strip()]
            if not any(c.startswith(_prefixes) for c in codes):
                continue
            # Which borough, kept for the cap below. These events carry no
            # address and no zip, so the park id prefix is the only borough
            # signal they have — _borough_of would put every one of them in the
            # default borough and the per-borough cap would do nothing at all.
            borough_of_event = next(
                (key for key in _active_boroughs()
                 if any(c.startswith(_borough_cfg(key)["park_prefix"]) for c in codes)),
                DEFAULT_BOROUGH,
            )

            start_date = _parks_rss_field(item, "event:startdate")
            if start_date not in valid:
                continue

            title = _parks_rss_field(item, "title")
            if not title:
                continue

            start_t = _parks_rss_field(item, "event:starttime")
            end_t   = _parks_rss_field(item, "event:endtime")
            time_str = start_t.upper()
            if start_t and end_t:
                time_str = f"{start_t.upper()} – {end_t.upper()}"

            location = _parks_rss_field(item, "event:location") or \
                _parks_rss_field(item, "event:parknames") or \
                "{} park".format(_scope_labels())
            cats_raw = _parks_rss_field(item, "event:categories")
            low = cats_raw.lower()
            category = next(
                (c for c, kws in _PARKS_CATEGORY_MAP if any(k in low for k in kws)),
                _guess_category(f"{title} {cats_raw}", title),
            )

            desc = _parks_rss_field(item, "description") or f"{title} at {location}."

            results.append({
                "title": title,
                "category": category,
                "venue": location,
                "address": "",
                **venuegeo.parse_pair(_parks_rss_field(item, "event:coordinates")),
                "time": time_str,
                "description": _clean_description(desc)[:200],
                "price": "Free",
                "url": _parks_rss_field(item, "link").replace("http://", "https://"),
                "emoji": _EMOJI_MAP.get(category, "\U0001F333"),
                "indoor_outdoor": "Outdoor",
                "is_free": True,
                "zip_code": "",
                "tickets_sold_out": False,
                "event_status": None,
                "source": "NYC Parks",
                "event_date": None,
                "time_of_day": _classify_time(time_str),
                "_event_date": start_date,
                "image_url": _parks_rss_field(item, "event:image"),
                # Popped by the cap below, so it never reaches a response.
                "_borough": borough_of_event,
            })
        except Exception as exc:
            print(f"[parks-programs] item error: {exc}")

    # The same program runs at many parks on the same day — five "Lap Swim"
    # entries are five real events, but they crowd out everything else. Keep a
    # couple of each, then cap.
    #
    # Two things about the cap, both of which used to be wrong in ways that
    # only showed up at volume:
    #
    #   * It is per borough, not per search. Brooklyn alone returns about seven
    #     of these a day, so a flat 15 never fired — but the feed carries every
    #     borough, and enabling the other four takes the same day to ninety-five.
    #     A flat cap would then have silently kept the first fifteen and dropped
    #     four boroughs' worth of parks with no indication anything was missing.
    #   * The sort is by start time, not by title. The old one sorted
    #     alphabetically, which is a fine way to group duplicates and a
    #     meaningless way to choose which events survive: it kept whatever
    #     started with "A" and dropped everything after roughly "C".
    per_title, trimmed = {}, []
    for ev in sorted(results, key=lambda e: e["title"].lower()):
        key = ev["title"].lower().strip()
        per_title[key] = per_title.get(key, 0) + 1
        if per_title[key] <= 2:
            trimmed.append(ev)

    per_borough, capped = {}, []
    for ev in sorted(trimmed, key=_start_minutes):
        borough = ev.pop("_borough", DEFAULT_BOROUGH)
        per_borough[borough] = per_borough.get(borough, 0) + 1
        if per_borough[borough] <= PARKS_PER_BOROUGH:
            capped.append(ev)

    where = "+".join(sorted(per_borough)) or "no borough"
    print(f"[parks-programs] {len(capped)} events across {where} (of {len(results)})")
    return capped


# ── The Skint (theskint.com) ─────────────────────────────────────────────────
#
# The one prose source. Every other fetcher here reads structured data — JSON,
# or HTML in a known shape — which is exactly why the hyperlocal layer was
# missing: the best neighborhood listings are written as sentences.
#
# Measured 2026-09-03: the twice-weekly roundups run 8,000–13,500 characters
# with 35–61 price-or-free mentions each, roughly forty distinct events per
# post, overwhelmingly small-venue and free. None of them appear in Eventbrite,
# Dice, RA or Songkick, because they are not ticketed through anything.
#
# So this source is an LLM extraction rather than a parser, borrowing dining's
# Discoveries discipline: a strict schema, and explicit instructions never to
# invent a date. An event whose date cannot be established is dropped rather
# than guessed onto today.

_SKINT_FEED = "https://www.theskint.com/feed/"

# Sponsored posts are single promoted events, not roundups, and they label
# themselves in the title. Cheap to drop before spending a single token.
_SKINT_SPONSORED = re.compile(r"\(\s*sponsored\s*\)", re.I)

# Everything below the newsletter's sign-off is boilerplate — a support appeal
# and a buy-me-a-coffee link — and it reads to a model like one more listing.
_SKINT_FOOTER = re.compile(
    r"(support us|if you enjoy this newsletter|buymeacoffee)", re.I)

def _skint_posts(xml_text: str, valid_dates: set, now: Optional[datetime] = None) -> list:
    """Roundup posts whose stated window overlaps the dates being searched.

    Sponsored posts are dropped by title. Posts with no parseable window are
    dropped too — rather than extracted on the chance they are relevant, which
    would spend a model call per unrelated post every single search.
    """
    now = now or _now_utc()
    wanted = {datetime.strptime(d, "%Y-%m-%d").date() for d in valid_dates}
    posts = []
    for item in page_text.feed_items(xml_text):
        title = _parks_rss_field(item, "title")
        if not title or _SKINT_SPONSORED.search(title):
            continue
        published = now
        raw_date = _parks_rss_field(item, "pubDate")
        if raw_date:
            try:
                published = parsedate_to_datetime(raw_date)
            except (TypeError, ValueError):
                pass
        window = _skint_title_range(title, published)
        if not window:
            continue
        first, last = window
        if not any(first <= day <= last for day in wanted):
            continue
        body = (_parks_rss_field(item, "content:encoded")
                or _parks_rss_field(item, "description"))
        text, links = page_text.with_links(body)
        # Drop the sign-off and everything after it.
        footer = _SKINT_FOOTER.search(text)
        if footer:
            text = text[:footer.start()].rstrip()
        if len(text) < 500:
            # A roundup is thousands of characters. Anything this short is a
            # teaser or a truncated feed, and extracting it spends a call to
            # learn nothing.
            continue
        posts.append({
            "title": title,
            "url": _parks_rss_field(item, "link"),
            "text": text,
            "links": links,
            "first": first,
            "last": last,
        })
    return posts[:SKINT_MAX_POSTS]


_LINK_MARK = re.compile(r"\s?\[link \d+\]", re.I)


def _said(raw, key: str) -> str:
    """One field of a model's answer as text, without the link markers it read."""
    return _LINK_MARK.sub("", _clean_description(str(raw.get(key) or ""))).strip()


def _post_link(raw, post: dict) -> str:
    """The link a model chose for an event, only if the post has it, else "".

    The model answers with a link's number. It used to be asked for an address
    after every address had been taken out of what it read, so any it gave was
    made up (Dec 24 review). An address is still taken when the post has it."""
    links = post.get("links") or []
    text = str(raw or "").strip()
    if text in links:
        return text
    number = re.fullmatch(r"\[?(?:link\s*)?(\d{1,4})\]?", text, re.I)
    at = int(number.group(1)) if number else 0
    return links[at - 1] if 1 <= at <= len(links) else ""


def _hint_key(neighborhood: str, boroughs: list) -> list:
    """`_nb_hint` for a neighborhood a post named: looked for in each borough
    being searched, not only the first (a Manhattan one was lost)."""
    for borough in boroughs:
        key = geo_nyc.resolve_neighborhood(neighborhood, borough) if neighborhood else None
        if key:
            return [key]
    return []


# The most of a post a prompt carries. A skint roundup is about 11,000 characters of text; one feed answering with a
# whole archive would be paid for, and crowd out what is asked.
POST_CHARS = 24_000
POST_TITLE_CHARS = 300


def _skint_prompt(post: dict, valid_dates: set) -> str:
    """The extraction prompt.

    Modeled on dining's Discoveries prompt, and for the same reason: the
    failure mode of an under-specified prompt is not an empty answer, it is a
    confident invented one. Every field says what to do when the text does not
    support it.
    """
    days = ", ".join(sorted(valid_dates))
    return (
        "Below is one post from the skint, a New York listings blog. It "
        "describes real events happening between {first} and {last}.\n\n"
        "Extract every distinct event you can find. Reply with ONLY a JSON "
        "array, no prose before or after.\n\n"
        "Each element must be an object with exactly these keys:\n"
        '  "title": the event name, as the post gives it\n'
        '  "date": the day it happens, as YYYY-MM-DD. The post is written for '
        "{first} to {last}, so resolve wording like \"tonight\", \"saturday\" "
        "or \"all weekend\" against that window. If an event runs several days, "
        "give the first day inside the window. If the text genuinely does not "
        "say which day, use null — never guess a date the post does not "
        "support.\n"
        '  "time": the start time exactly as written, such as "7pm" or '
        '"6:30pm", or null if unstated\n'
        '  "venue": the venue or place name, or null\n'
        '  "neighborhood": the neighborhood if named, or null\n'
        '  "price": what it costs, as written — "free", "$15", "$10-20" — or '
        "null if unstated\n"
        '  "description": one sentence describing the event, using only what '
        "the post says. Do not add detail that is not there.\n"
        '  "url": the number of the event\'s own link, as marked in the text '
        'after the linked words ("[link 3]" is 3), or null if it has none. '
        "Never write an address.\n\n"
        "Only these dates are being searched: {days}. Include events outside "
        "that set anyway — they will be filtered — but do not move an event's "
        "date to fit it.\n\n"
        "{data}\n\nPOST TITLE: {post_title}\n\n{body}"
    ).format(
        data=corellm.data_only("the post"),
        first=post["first"].isoformat(), last=post["last"].isoformat(),
        days=days, post_title=post["title"][:POST_TITLE_CHARS], body=post["text"][:POST_CHARS],
    )


def _norm_skint_event(raw, post: dict) -> Optional[dict]:
    """One extracted object into city's event shape, or None if unusable."""
    if not isinstance(raw, dict):
        return None
    title = _said(raw, "title")
    if not title or len(title) < 3:
        return None

    # "Jan 2" in a roundup of the last days of December is next year's.
    event_date = new_year.ahead(_extract_date(str(raw.get("date") or "")), post["first"],
                                "{}\n{}".format(post.get("title"), post.get("text")))
    if not event_date:
        # No date means no place in a day's listing. Dropping it is the whole
        # point of allowing null above: the alternative is a model that always
        # produces a date, which means one that sometimes invents it.
        return None

    price, is_free = _stated_price(raw.get("price"))

    venue = _said(raw, "venue")
    neighborhood = _said(raw, "neighborhood")
    description = _said(raw, "description")
    time_str = _said(raw, "time")

    category = _guess_category(f"{title} {description}", title)

    # The extraction is asked for a neighborhood by name, and this is the only
    # source that can offer one directly — its events carry no address and no
    # zip, so the central stamping downstream has nothing else to work from and
    # they would be invisible to every neighborhood filter. `_nb_hint` is the
    # channel for a fetcher that knows its own location; nyc-events already
    # uses it for community board numbers.
    hint = _hint_key(neighborhood, _active_boroughs())

    # Else the roundup itself: a reader can always find the item there, which
    # is better than a dead or invented link.
    url = _post_link(raw.get("url"), post) or post.get("url") or _SKINT_FEED

    return {
        "title": title,
        "category": category,
        "venue": venue or neighborhood or "See listing",
        "address": "",
        "time": time_str,
        "description": (description or f"{title}, via the skint.")[:200],
        "price": price,
        "url": url,
        "emoji": _EMOJI_MAP.get(category, "\U0001F4CD"),
        "indoor_outdoor": "Indoor",
        "is_free": is_free,
        "zip_code": "",
        "tickets_sold_out": False,
        "event_status": None,
        "source": "the skint",
        "event_date": None,
        "time_of_day": _classify_time(time_str),
        "_event_date": event_date,
        "image_url": "",
        "_nb_hint": hint,
    }


async def _fetch_skint(date_str: str, is_weekend: bool = False, extract=None) -> list:
    """Hyperlocal listings from the skint, via LLM extraction.

    `extract` is injected so tests can pin the model's answer. Every other
    fetcher here is deterministic given its bytes; this one would not be, and a
    characterization test that calls a live model tests the model.
    """
    # Checked before the request, not after: fetching a feed we cannot read is
    # a wasted round trip, and the failure belongs in the log as its own thing
    # rather than as an extraction error per post.
    if not corellm.LLMConfig.from_env().configured_providers():
        print("[skint] no LLM provider configured — skipping")
        return []

    if is_weekend:
        fri, _mon = _weekend_range(date_str)
        valid = {(fri + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(4)}
    else:
        valid = {date_str}

    try:
        resp = await _http.get(
            _SKINT_FEED,
            headers={"User-Agent": "nyc-today/1.0 (neighborhood events app)"},
            timeout=20,
        )
        resp.raise_for_status()
    except Exception as exc:
        print(f"[skint] error: {exc}")
        return []

    posts = await asyncio.to_thread(_skint_posts, resp.text, valid)
    if not posts:
        print("[skint] no roundup covers this date")
        return []

    extract = extract or _skint_extract
    results = []
    started = _time.monotonic()
    for post in posts:
        left = _llm_budget_left(started)
        if left <= 0:
            print("[skint] out of model budget — %d post(s) not read"
                  % (len(posts) - posts.index(post)))
            break
        try:
            # `to_thread`, because `call_free_provider` is synchronous and
            # this is a coroutine. Called directly it blocks the *event loop*,
            # so every other source in the fan-out freezes while this one works
            # through its provider failover — and with six providers, two posts
            # and a timeout apiece, that is minutes. It surfaced as a Cloudflare
            # 524: the whole search ran past the 100-second origin timeout.
            #
            # Latent since this source was written and invisible until it
            # started succeeding. While it returned early for want of a
            # configured provider there was nothing to block on.
            raw_events = await asyncio.to_thread(
                extract, _skint_prompt(post, valid), left)
        except corellm.ProviderError as exc:
            # Expected: rate limited, every provider down, a retired model.
            # One quiet day, not a broken source.
            print(f"[skint] no provider answered: {exc}")
            continue
        except Exception as exc:
            # Not expected. A fan-out must not let one source take the search
            # down, so this is still caught — but it reads as a bug rather than
            # as a quiet day, because the first version of this line said
            # "extraction failed" for an AttributeError in my own code and that
            # sat in the logs for three days looking like weather.
            print("[skint] BUG in the extractor, not the provider: %s: %s"
                  % (type(exc).__name__, exc))
            continue
        if not isinstance(raw_events, list):
            print("[skint] extraction returned %s, expected a list" % type(raw_events).__name__)
            continue
        for raw in raw_events:
            event = _norm_skint_event(raw, post)
            if event:
                results.append(event)

    print(f"[skint] {len(results)} events from {len(posts)} post(s)")
    return results


def _skint_extract(prompt: str, deadline: Optional[float] = None) -> list:
    """The real model call. Separated so `_fetch_skint` stays testable.

    Charged to city's share of the shared budget — the floors in core/budget.py
    exist so a long roundup cannot starve dining's Discoveries or kitchen's Make
    Something now that all three draw on one pot.
    """
    config = corellm.LLMConfig.from_env()
    if not config.configured_providers():
        raise corellm.ProviderError("no LLM provider is configured")
    _provider, events = corellm.call_free_provider(
        prompt,
        SKINT_MAX_TOKENS,
        config,
        # `within_budget`, not `allow`. `allow` is the method on the Budget
        # class; the module-level entry point is this. Getting it wrong raised
        # AttributeError on every single search since this source shipped, and
        # the except in _fetch_skint turned that into a quiet "0 events".
        within_budget=lambda name: corebudget.within_budget(name, feature="city"),
        # A roundup calls once per source, so a provider capped at fifty
        # *requests* a day is spent by lunchtime while a token cap of the same
        # nominal generosity is not. The city profile puts those last.
        feature="city",
        # The ladder has to finish inside the deadline this source is killed at.
        deadline=_llm_deadline() if deadline is None else deadline,
        # **A roundup always contains events — that is what makes it a roundup.**
        # So an empty array is a provider shrugging, not a quiet weekend, and the
        # ladder should keep going rather than accept it. Measured on the live
        # feed: "FRI-MON, 10/2-5: SKINT WEEKEND", 23,938 characters, 103
        # showtimes, 82 prices — and `[skint] 0 events from 1 post(s)`, with
        # eight providers untried because `[]` had parsed and counted as success.
        accept=bool,
    )
    return events


# ── Local blogs: the hyperlocal layer, ordered by sources_registry ────────────
#
# The skint above is one citywide roundup read by a model. This is the same idea
# made plural and scoped: `sources_registry` knows which outlet covers which
# neighborhood, and this reads the best few of them for the boroughs actually
# enabled. It is the only source here whose *identity* changes with the search.
#
# Two things it does that no structured fetcher can:
#
#   * **It reads sentences.** A neighborhood's real listings are written as
#     prose on a local blog, which is why there was no hyperlocal layer before
#     the skint and why one citywide blog was not enough once a second borough
#     came into range.
#   * **It knows where its events are without being told.** A Bushwick Daily
#     post is about Bushwick whether or not its text says so, so the registry's
#     own scope becomes the `_nb_hint`. Every other source needs an address or a
#     zip for that, and a blog listing carries neither — which is exactly how
#     the skint's events used to end up invisible to every neighborhood filter.

# Hard caps, because each post costs one model call from the pot dining and
# kitchen share. `select()` orders comprehensively; this takes a small slice off
# the top. Three sources at one post each is the default — on top of the skint's
# two, a search spends five.
# The skint's registry entry. It is read by `_fetch_skint`, which parses the
# coverage window out of each roundup's own title — better than this reader's
# publication-date guess — so the generic reader excludes it rather than
# extracting the same roundup twice and paying twice. Named once, because two
# string literals of it is one rename away from paying twice again.
SKINT_REGISTRY_KEY = "the-skint"

# **The label every blog event reports as, and it must equal the fan-out label.**
#
# `raw_source_counts` is keyed by the job's label in `jobs`; `shown` in
# check-sources.sh and every per-source number on screen is keyed by each event's
# own `source` field. Setting `source` to the outlet's name split one source into
# two halves that each looked broken:
#
#     Brooklyn Magazine         0       4
#     Local blogs              19       0
#
# — and "RETURNED NOTHING: Brooklyn Magazine" was raised for an outlet that had
# just returned four events. Worse quietly: `source_health` records telemetry under
# "Local blogs" and compares each source to its own history, so an outlet named
# only in events would never accumulate any, and the label that does would be
# compared against a yield that changes with which outlets a search selected.
#
# Every other fetcher already gets this right by using a literal that matches its
# label. The outlet is still named, in `source_detail` and in the description.
LOCAL_BLOGS_LABEL = "Local blogs"

LOCAL_BLOGS_MAX_SOURCES = _env_int("LOCAL_BLOGS_MAX_SOURCES", 3)
LOCAL_BLOGS_MAX_POSTS = _env_int("LOCAL_BLOGS_MAX_POSTS", 1)
# Candidates looked at beyond the cap, so a source whose best-scoring post turns
# out to be an article still gets a turn. Costs an HTTP request each, never a
# model call — the listing gate runs before the call.
LOCAL_BLOGS_EXTRA_CANDIDATES = _env_int("LOCAL_BLOGS_EXTRA_CANDIDATES", 2)
# How far back a post may have been published and still describe the day being
# searched. A weekly neighborhood paper writes Thursday about the weekend.
LOCAL_BLOGS_LOOKBACK_DAYS = _env_int("LOCAL_BLOGS_LOOKBACK_DAYS", 10)
LOCAL_BLOGS_MAX_TOKENS = _env_int("LOCAL_BLOGS_MAX_TOKENS", 4000)
# Below this the text is a teaser and extracting it spends a call to be told
# nothing. It applies after the page fetch too, so a paywalled article that
# returns a stub is dropped rather than read.
LOCAL_BLOGS_MIN_BODY = _env_int("LOCAL_BLOGS_MIN_BODY", 500)

# Boilerplate that reads to a model like one more listing. The skint has its own
# footer pattern; these are the ones common to the blogs in the registry.
_BLOG_FOOTER = re.compile(
    r"(share this:|related posts?:|subscribe to our newsletter|"
    r"leave a (reply|comment)|post navigation|you might also like|"
    r"sign up for our|filed under:|tags:\s*$)", re.I)

# An article page is mostly chrome, and two obvious ways to find the prose
# inside it both failed on real pages.
#
# Matching a content `<div>` by class cannot work: `entry-content` always
# contains nested divs and a non-greedy `(.*?)</div>` stops at the first inner
# closing tag, so it captured a fraction of the article. A regex cannot balance
# tags, so there is no version of that pattern worth keeping.
#
# Preferring `<article>` failed differently and more quietly. On Greenpointers
# the element is a 5.5KB *card* — mostly `img srcset` — holding 508 characters
# of text on a page carrying 4,033. Trusting it threw away seven eighths of the
# article and still cleared the length gate, so it read as a successful
# extraction of a post that happened to contain no events.
#
# So `page_text.article` strips the chrome, keeps everything else, and uses
# `<article>` only when it actually holds most of the page's text.
# Below this share of the page's text, an `<article>` match is a teaser card
# rather than the body, and the whole page is the better source — nav noise is a
# smaller problem for the extraction than losing most of the article.
_ARTICLE_MIN_SHARE = 0.4


# A listings post usually says so in its title, and the two strengths are worth
# separating — measured on the real feeds, one regex over both did the wrong
# thing in both directions. "NOR'EASTER: MTA moves to protect train yards ahead
# of weekend storm" matched on "weekend" and is news; Brooklyn Magazine's
# "Weekend Guide: A-Trak, The Do-Over…" is a genuine roundup written as prose,
# so it carries almost no times or prices and a weak title signal lost it.
_LISTING_TITLE_STRONG_RE = re.compile(
    r"(this week(end)?\b|things to do|what to do|what'?s on\b|"
    r"what'?s happening|to do in\b|weekend guide|week ahead|your week\b|"
    r"round-?up\b|best bets|don'?t miss|out and about|"
    r"(events?|weekend|holiday|weekly)\s+(guide|calendar|picks|roundup|agenda))",
    re.I)
_LISTING_TITLE_WEAK_RE = re.compile(
    r"\b(weekend|events?|happening|calendar|guide|picks|agenda|coming up)\b", re.I)

# Times and prices. The skint's roundups carry 35–61 price-or-free mentions
# each, measured — it is the most reliable signal that prose is a listing rather
# than an article about one.
_TIME_MENTION_RE = re.compile(r"\b\d{1,2}(:\d{2})?\s*(am|pm|a\.m\.|p\.m\.)\b", re.I)
# "$559 million" and "$2.4B" are news, not ticket prices.
_PRICE_MENTION_RE = re.compile(
    r"\bfree\b|\$\d[\d,.]*+(?!\s*(?:hundred|thousand|million|billion|trillion|[kmb]|mm|bn)\b)", re.I)

# Mentions per thousand characters, which is the discriminator — **not** the raw
# count. A 28,000-character artist profile picked up 3 times and 8 prices and so
# outscored an 818-character roundup on counts alone, which is how a Greenpoint
# search came to spend a call on it. Calibrated against 29 real posts: the
# skint's roundups run 4.9–6.9 per thousand, genuine neighborhood listings
# 2.0–3.7, and articles almost all below 1.5.
_LISTING_DENSITY_HIGH = 2.0
_LISTING_DENSITY_LOW = 1.0

# Below this a post is an article, not a listing. Three is a strong title, or a
# body dense enough in times and prices to be a list of things.
LOCAL_BLOGS_MIN_LISTING_SCORE = _env_int("LOCAL_BLOGS_MIN_LISTING_SCORE", 3)


def _blog_listing_score(title: str, text: str) -> int:
    """How much this post looks like a list of events, as arithmetic.

    Post selection is arithmetic and not a model call, for the same reason the
    skint parses its own title: deciding whether to spend a call must not itself
    cost one.

    It is needed because a blog's *newest* post is usually news. Measured on the
    real feeds, a Greenpoint search read a 19,000-character artist profile and a
    story about 311 policy — two of its three calls spent to be told, correctly,
    that neither contains an attendable event. Selecting by date alone is what
    made that the expected case rather than bad luck.
    """
    title = title or ""
    body = text or ""
    if _LISTING_TITLE_STRONG_RE.search(title):
        score = 3
    elif _LISTING_TITLE_WEAK_RE.search(title):
        score = 1
    else:
        score = 0

    if body:
        times = len(_TIME_MENTION_RE.findall(body))
        mentions = times + len(_PRICE_MENTION_RE.findall(body))
        per_thousand = mentions * 1000.0 / len(body)
        # With nothing in the title, prices alone are a story about money ("MTA
        # banks on raising the $3 fare"): a list of events has clock times too.
        if per_thousand >= _LISTING_DENSITY_HIGH and (score or times >= 2):
            score += 3
        elif per_thousand >= _LISTING_DENSITY_LOW:
            score += 1
    return score


def _blog_link(item: str) -> str:
    """The post's own URL, from RSS or Atom.

    Atom puts it in an attribute (`<link rel="alternate" href="...">`) rather
    than in the element text, so reading the element only works for RSS and
    returns "" for every Atom entry.
    """
    text = _parks_rss_field(item, "link")
    if text.startswith("http"):
        return text
    m = re.search(r"<link\b[^<>]{0,500}?href=[\"']([^\"']+)[\"']", item, re.I)
    return m.group(1) if m else ""


def _blog_published(item: str, now: datetime) -> datetime:
    """When the post went up. Falls back to now, which keeps it in the window.

    RSS says `pubDate` in RFC 2822; Atom says `published` or `updated` in ISO.
    Trying only the first shape reads every Atom entry as published today, which
    silently admits a two-year-old post to the window.
    """
    raw = _parks_rss_field(item, "pubDate")
    if raw:
        try:
            return parsedate_to_datetime(raw)
        except (TypeError, ValueError):
            pass
    for tag in ("published", "updated", "dc:date"):
        raw = _parks_rss_field(item, tag)
        if not raw:
            continue
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except (TypeError, ValueError):
            continue
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return now


def _blog_body_from_feed(item: str) -> str:
    for tag in ("content:encoded", "content", "description", "summary"):
        raw = _parks_rss_field(item, tag)
        if raw:
            return raw
    return ""


def _blog_article(html: str) -> tuple:
    """(prose, links) out of a fetched article page, less the sign-off."""
    text, links = page_text.article(html, _ARTICLE_MIN_SHARE)
    footer = _BLOG_FOOTER.search(text)
    if footer:
        text = text[:footer.start()].rstrip()
    return text, links


def _blog_posts(xml_text: str, valid_dates: set,
                now: Optional[datetime] = None) -> list:
    """Posts published close enough to the searched dates to be about them.

    Unlike the skint, a blog post does not state its coverage window — the skint
    puts it in the title ("TUES-THURS, 9/1-3") and nothing else here does. So
    the window is the *publication* date plus a lookback, and the prompt is told
    the publication date so the model can resolve "tonight" against the right
    day. Guessing a window from the body would be a model call spent deciding
    whether to spend a model call.
    """
    now = now or _now_utc()
    wanted = sorted(datetime.strptime(d, "%Y-%m-%d").date() for d in valid_dates)
    if not wanted:
        return []
    earliest = wanted[0] - timedelta(days=LOCAL_BLOGS_LOOKBACK_DAYS)
    # One day's grace after the last searched date: a post written late on the
    # night of an event still describes it, and timezones make "today" fuzzy.
    latest = wanted[-1] + timedelta(days=1)

    posts = []
    for item in page_text.feed_items(xml_text or ""):
        title = _parks_rss_field(item, "title")
        if not title:
            continue
        published = _blog_published(item, now)
        day = published.date()
        if not (earliest <= day <= latest):
            continue
        text, links = page_text.with_links(_blog_body_from_feed(item))
        posts.append({
            "title": title,
            "url": _blog_link(item),
            "text": text,
            "links": links,
            "published": day,
            # Provisional: for a page-read source this is scored from the teaser,
            # and `_fetch_local_blogs` scores it again on the full article before
            # spending a model call. An HTTP request is the cheap gate on the
            # expensive one, so the cheap one runs first and on less evidence.
            "score": _blog_listing_score(title, text),
        })
    # Most listing-like first, then newest. Ordering by date alone spent the
    # calls on whatever a blog happened to publish most recently, which is news.
    posts.sort(key=lambda p: (-p["score"], -p["published"].toordinal()))
    return posts


def _blog_prompt(post: dict, source, valid_dates: set) -> str:
    """The extraction prompt, modeled on `_skint_prompt`.

    Every field says what to do when the text does not support it, for the same
    reason: an under-specified prompt does not answer emptily, it answers
    confidently and wrongly.
    """
    days = ", ".join(sorted(valid_dates))
    where = source.name
    if source.neighborhoods:
        where = "{} (covers {})".format(
            source.name, ", ".join(n.replace("-", " ") for n in source.neighborhoods))
    return (
        "Below is one post from {where}, a New York neighborhood publication. "
        "It was published on {published}.\n\n"
        "Extract every distinct event you can find that a reader could attend. "
        "Reply with ONLY a JSON array, no prose before or after. If the post "
        "describes no attendable event — it is news, an opinion piece, a "
        "restaurant review with no event attached — reply with an empty "
        "array.\n\n"
        "Each element must be an object with exactly these keys:\n"
        '  "title": the event name, as the post gives it\n'
        '  "date": the day it happens, as YYYY-MM-DD. The post was published '
        "on {published}, so resolve wording like \"tonight\", \"tomorrow\", "
        "\"saturday\" or \"this weekend\" against that date. If an event runs "
        "several days, give the first. If the text genuinely does not say which "
        "day, use null — never guess a date the post does not support.\n"
        '  "time": the start time exactly as written, such as "7pm", or null\n'
        '  "venue": the venue or place name, or null\n'
        '  "neighborhood": the neighborhood if named, or null\n'
        '  "price": what it costs, as written — "free", "$15", "$10-20" — or '
        "null if unstated\n"
        '  "description": one sentence describing the event, using only what '
        "the post says. Do not add detail that is not there.\n"
        '  "url": the number of the event\'s own link, as marked in the text '
        'after the linked words ("[link 3]" is 3), or null if it has none. '
        "Never write an address.\n\n"
        "Only these dates are being searched: {days}. Include events outside "
        "that set anyway — they will be filtered — but do not move an event's "
        "date to fit it.\n\n"
        "{data}\n\nPOST TITLE: {title}\n\n{body}"
    ).format(data=corellm.data_only("the post"), where=where, published=post["published"].isoformat(),
             days=days, title=post["title"][:POST_TITLE_CHARS], body=post["text"][:POST_CHARS])


def _norm_blog_event(raw, post: dict, source) -> Optional[dict]:
    """One extracted object into city's event shape, or None if unusable."""
    if not isinstance(raw, dict):
        return None
    title = _said(raw, "title")
    if not title or len(title) < 3:
        return None

    # "January 9" in a post of December is next year's.
    event_date = new_year.ahead(_extract_date(str(raw.get("date") or "")), post["published"],
                                "{}\n{}".format(post.get("title"), post.get("text")))
    if not event_date:
        # Same rule as the skint: a null date is allowed by the prompt and
        # dropped here, because a model that always produces a date is one that
        # sometimes invents it.
        return None

    price, is_free = _stated_price(raw.get("price"))

    venue = _said(raw, "venue")
    neighborhood = _said(raw, "neighborhood")
    description = _said(raw, "description")
    time_str = _said(raw, "time")
    category = _guess_category("{} {}".format(title, description), title)

    # Which outlet said so, kept inside the 200-character cap. `source` has to be
    # the fan-out label for the accounting to work, so this is where attribution
    # lives — and it is worth keeping: "via Greenpointers" is most of why a
    # hyperlocal listing is believable.
    attribution = " \u00b7 via {}".format(source.name)
    body = description or "{}.".format(title)
    blurb = (body[:200 - len(attribution)].rstrip() + attribution
             if len(body) + len(attribution) > 200 else body + attribution)

    # The outlet's own scope is the fallback hint, and it is usually better than
    # what the text says: a Bushwick Daily listing rarely writes the word
    # "Bushwick", and with no address and no zip the central stamping has
    # nothing to work from — so the event would be invisible to every
    # neighborhood filter despite coming from that neighborhood's own paper.
    hint = (_hint_key(neighborhood, [source.borough] if source.borough else _active_boroughs())
            or list(source.neighborhoods))

    url = _post_link(raw.get("url"), post) or post.get("url") or source.feed

    return {
        "title": title,
        "category": category,
        "venue": venue or neighborhood or "See listing",
        "address": "",
        "time": time_str,
        "description": blurb,
        "price": price,
        "url": url,
        "emoji": _EMOJI_MAP.get(category, "\U0001F4CD"),
        "indoor_outdoor": "Indoor",
        "is_free": is_free,
        "zip_code": "",
        "tickets_sold_out": False,
        "event_status": None,
        "source": LOCAL_BLOGS_LABEL,
        # Which outlet, for a card that wants to name it and for anyone reading
        # the JSON. Deliberately *not* `source`: see LOCAL_BLOGS_LABEL.
        "source_detail": source.name,
        "event_date": None,
        "time_of_day": _classify_time(time_str),
        "_event_date": event_date,
        "image_url": "",
        "_nb_hint": hint,
    }


# An article link comes from the outlet's feed, so the feed decides what this
# server fetches. Only the outlet's own site, only public addresses (checked
# after DNS, on every hop of a redirect) and only so many bytes (Nov 15 review:
# a `<link>` to a LAN address would have been read and sent to the model).
_PAGE_MAX_BYTES = 2_000_000
_PAGE_MAX_REDIRECTS = 4
_REDIRECT_CODES = (301, 302, 303, 307, 308)


class UnsafeURL(Exception):
    """A URL this server will not fetch on a feed's say-so."""


def _site_of(url: str) -> str:
    host = (urlparse(url).hostname or "").lower().rstrip(".")
    return host[4:] if host.startswith("www.") else host


def _on_site(host: str, site: str) -> bool:
    host = host.lower().rstrip(".")
    return bool(site) and (host == site or host.endswith("." + site))


def _public_addresses(url: str) -> list:
    """The addresses `url` may be asked at, or `UnsafeURL` (core/page.py)."""
    try:
        return corepage.addresses_of(corepage.parse(url))
    except corepage.PageError as exc:
        raise UnsafeURL("{}: {}".format(url, exc)) from exc


async def _fetch_on_site(url: str, site: str, *, headers: dict, timeout: float) -> str:
    """The text of `url`, refusing anything off `site` or inside the network."""
    asked, cookies = "", httpx.Cookies()
    for _ in range(_PAGE_MAX_REDIRECTS + 1):
        parsed = urlparse(url)
        host = parsed.hostname or ""
        if parsed.scheme not in ("http", "https") or not host:
            raise UnsafeURL("not a web link: {}".format(url))
        if not _on_site(host, site):
            raise UnsafeURL("{} is not on {}".format(host, site))
        if host != asked:                # a cookie stays with the host that set it
            asked, cookies = host, httpx.Cookies()
        addresses = await asyncio.to_thread(_public_addresses, url)
        resp = await _http.get_capped(url, max_bytes=_PAGE_MAX_BYTES, addresses=addresses, cookies=cookies,
                                      headers=headers, timeout=timeout, follow_redirects=False)
        location = resp.headers.get("location") if resp.status_code in _REDIRECT_CODES else None
        if location:
            url = urljoin(url, location)
            continue
        resp.raise_for_status()
        return resp.text
    raise UnsafeURL("too many redirects from {}".format(url))


async def _blog_post_text(post: dict, source) -> str:
    """The prose for one post, from wherever this source keeps it.

    Some feeds carry the whole article and some a teaser, so a short body means
    the article page: one extra request, no extra model call. Judged by the text
    that arrived as well as the registry, because outlets change: Bushwick Daily
    went from whole articles to about 800 characters after it was measured.
    """
    if source.reads_from == "feed" and len(post["text"]) >= sources_registry.MIN_PROSE_CHARS:
        return post["text"]
    if not post["url"].startswith("http"):
        return post["text"]
    try:
        text = await _fetch_on_site(
            post["url"], _site_of(source.feed),
            headers={"User-Agent": "nyc-today/1.0 (neighborhood events app)"},
            timeout=20,
        )
    except Exception as exc:
        print("[blogs] {}: could not fetch {}: {}".format(source.key, post["url"], exc))
        return post["text"]
    # A thread, because a page may be 2 MB and this runs on the server's loop.
    article, links = await asyncio.to_thread(_blog_article, text)
    if len(article) < len(post["text"]):
        return post["text"]              # a page that says less than its feed did
    post["links"] = links
    return article


def _blog_outlets(boroughs, neighborhood: str = "") -> list:
    """The registry's outlets for a search, one from each borough in turn, then
    the citywide ones. In registry order the cap cut everything after the first
    borough: with two on, only Brooklyn's papers were ever read.

    The skint has its own fetcher and its own title-window parsing, which is
    better than a publication-date guess. Reading it here too would extract the
    same roundup twice and pay twice."""
    chosen = sources_registry.select(boroughs, (neighborhood or "").strip().lower() or None,
                                     exclude=(SKINT_REGISTRY_KEY,))
    seen = Counter()
    turns = []
    for source in chosen:
        turns.append((source.borough is None, seen[source.borough]))
        seen[source.borough] += 1
    return [source for _, source in sorted(zip(turns, chosen), key=lambda pair: pair[0])]


async def _fetch_local_blogs(date_str: str, is_weekend: bool = False,
                             neighborhood: str = "", extract=None) -> list:
    """The registry's top few outlets for this search, read through a model."""
    # Before the requests, not after: reading a feed we cannot extract from is a
    # wasted round trip per source, and "not configured" must not be recorded as
    # a source that returned zero — a run of zeros becomes source_health's
    # baseline and the real thing never looks wrong again.
    if not corellm.LLMConfig.from_env().configured_providers():
        print("[blogs] no LLM provider configured — skipping")
        return []

    if is_weekend:
        fri, _mon = _weekend_range(date_str)
        valid = {(fri + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(4)}
    else:
        valid = {date_str}

    # `_boroughs_for_search`, not `_active_boroughs`: this source costs a model
    # call per source, so it is scoped the way reddit is. A Greenpoint search
    # spends its budget on Brooklyn outlets rather than splitting it across
    # every borough switched on.
    boroughs = _boroughs_for_search(neighborhood)
    sources = _blog_outlets(boroughs, neighborhood)[:LOCAL_BLOGS_MAX_SOURCES]
    if not sources:
        print("[blogs] no registered source for %s" % (boroughs or "no borough"))
        return []

    extract = extract or _blog_extract
    results = []
    read = 0
    # One budget for the whole source, shared across every outlet and post it
    # reads — see `_llm_budget_left`. Three outlets each given the full budget
    # is three times the budget, which is how this source started being killed
    # at 90 seconds.
    started = _time.monotonic()
    for source in sources:
        # Before the feed request, not after. Breaking out of the inner loop
        # alone still fetched every remaining outlet's feed in order to discover
        # there was nothing left to spend on it.
        if _llm_budget_left(started) <= 0:
            print("[blogs] out of model budget — %d outlet(s) not read"
                  % (len(sources) - sources.index(source)))
            break
        feed_xml = ""
        try:
            resp = await _http.get(
                source.feed,
                headers={"User-Agent": "nyc-today/1.0 (neighborhood events app)"},
                timeout=20,
            )
            resp.raise_for_status()
            feed_xml = resp.text
        except Exception as exc:
            # A refusal is worth one more attempt; nothing else is. See
            # `SOLVER_URL` — the solver drives a browser, so it is seconds where
            # this was milliseconds, and spending that on a 404 or a timeout
            # would buy the same failure more slowly.
            if SOLVER_URL and _is_refusal(exc):
                try:
                    feed_xml = await _solver_get(source.feed)
                    print("[blogs] {}: refused, solved".format(source.key))
                except Exception as solver_exc:
                    print("[blogs] {}: refused, and the solver could not reach "
                          "it either: {}".format(source.key, solver_exc))
                    continue
            else:
                print("[blogs] {}: {}".format(source.key, exc))
                continue

        posts = await asyncio.to_thread(_blog_posts, feed_xml, valid)
        if not posts:
            print("[blogs] {}: nothing published in the window".format(source.key))
            continue

        # More candidates than the cap, and the cap counts posts actually
        # *extracted*. A source's best-scoring candidate can still turn out to be
        # an article once the full text is in hand, and the first version gave up
        # on the source at that point — so an outlet whose newest post was news
        # contributed nothing even when the post below it was a roundup.
        extracted = 0
        for post in posts[:LOCAL_BLOGS_MAX_POSTS + LOCAL_BLOGS_EXTRA_CANDIDATES]:
            if extracted >= LOCAL_BLOGS_MAX_POSTS:
                break
            post["text"] = await _blog_post_text(post, source)
            if len(post["text"]) < LOCAL_BLOGS_MIN_BODY:
                print("[blogs] {}: '{}' is {} chars — too short to read".format(
                    source.key, post["title"][:40], len(post["text"])))
                continue
            # Scored again on the full article, because for a page-read source
            # the first score saw only the teaser. This is the gate that keeps a
            # model call off a news story: an HTTP request is cheap, a call is
            # not, so the cheap one buys the evidence for the decision.
            post["score"] = _blog_listing_score(post["title"], post["text"])
            if post["score"] < LOCAL_BLOGS_MIN_LISTING_SCORE:
                print("[blogs] {}: '{}' scores {} — reads as an article, not a "
                      "listing".format(source.key, post["title"][:40], post["score"]))
                continue
            try:
                # `to_thread` for the same reason the skint needs it:
                # `call_free_provider` is synchronous, and called directly in a
                # coroutine it blocks the *event loop*, freezing every other
                # source in the fan-out through the whole provider failover.
                # That surfaced as a Cloudflare 524 once, and with several
                # sources here it would be worse.
                left = _llm_budget_left(started)
                if left <= 0:
                    print("[blogs] %s: out of model budget mid-outlet" % source.key)
                    break
                raw_events = await asyncio.to_thread(
                    extract, _blog_prompt(post, source, valid), left)
            except corellm.ProviderError as exc:
                print("[blogs] {}: no provider answered: {}".format(source.key, exc))
                continue
            except Exception as exc:
                # Reads as a bug rather than as a quiet day, deliberately: the
                # skint's version of this line said "extraction failed" for an
                # AttributeError in my own code and it sat in the logs for three
                # days looking like weather.
                print("[blogs] BUG in the extractor, not the provider: %s: %s"
                      % (type(exc).__name__, exc))
                continue
            read += 1
            extracted += 1
            if not isinstance(raw_events, list):
                print("[blogs] {}: extraction returned {}, expected a list".format(
                    source.key, type(raw_events).__name__))
                continue
            for raw in raw_events:
                event = _norm_blog_event(raw, post, source)
                if event:
                    results.append(event)

    print("[blogs] {} events from {} post(s) across {}".format(
        len(results), read, ", ".join(s.key for s in sources)))
    return results


def _accept_blog_answer():
    """An `accept` that rejects the first empty answer and believes the second.

    Stateful on purpose, and fresh per call — it is counting *this* post's
    attempts. A module-level counter would carry one post's shrugs into the
    next post's decision.
    """
    seen_empty = []

    def accept(answer) -> bool:
        if answer:
            return True
        seen_empty.append(True)
        return len(seen_empty) >= 2

    return accept


def _blog_extract(prompt: str, deadline: Optional[float] = None) -> list:
    """The real model call. Separated so `_fetch_local_blogs` stays testable."""
    config = corellm.LLMConfig.from_env()
    if not config.configured_providers():
        raise corellm.ProviderError("no LLM provider is configured")
    _provider, events = corellm.call_free_provider(
        prompt,
        LOCAL_BLOGS_MAX_TOKENS,
        config,
        # `within_budget`, the module-level entry point — not `allow`, which is
        # the method on the Budget class. Getting that wrong raised
        # AttributeError on every search for as long as the skint source had
        # shipped, and its own `except` turned it into a quiet "0 events".
        within_budget=lambda name: corebudget.within_budget(name, feature="city"),
        feature="city",
        deadline=_llm_deadline() if deadline is None else deadline,
        # **Two independent empties are an answer, not two shrugs.**
        #
        # This was `accept=bool`, borrowed from `_skint_extract` where it is
        # right: the skint publishes roundups, and a roundup always contains
        # events, so `[]` from it is a provider failing.
        #
        # A blog post is not a roundup. It got here by clearing a *density*
        # heuristic — times and prices per thousand characters — and a heuristic
        # is sometimes wrong. When it is, `accept=bool` makes every one of the
        # nine providers answer `[]`, be rejected, and be counted as a failure,
        # for a post that genuinely has nothing in it.
        #
        # Measured on the live deployment, 2026-10-12: brooklyn-magazine and
        # bushwick-daily each burned six or seven providers this way in a single
        # run. That is the expensive part — the budget is shared, and in the same
        # run the skint, which *did* have events, was skipped on eight of nine
        # rungs for want of time and returned zero. A wrong guess about one dull
        # blog post cost the one source that had something to say.
        #
        # So: reject the first empty, because one model returning nothing really
        # can be that model shrugging. Believe the second. Two providers are
        # picked in a random order from a nine-provider ladder, so agreement
        # between them is evidence about the post rather than about either model.
        accept=_accept_blog_answer(),
    )
    return events

# ── Luma (lu.ma) ──────────────────────────────────────────────────────────────

_LUMA_CATEGORY_HINTS = [
    ("Meetup",  ["founder", "startup", "vc", "pitch", "network", "hack", "ai ", "dev",
                 "engineer", "product", "demo day", "coworking", "build"]),
    ("Sports",  ["run", "yoga", "pilates", "fitness", "workout", "climb", "ride", "hike"]),
    ("Arts",    ["gallery", "art", "film", "screening", "poetry", "reading", "photo",
                 "exhibit", "craft", "workshop"]),
    ("Music",   ["dj", "concert", "live music", "party", "rave", "jazz", "set"]),
    ("Food",    ["dinner", "brunch", "tasting", "supper", "coffee", "cocktail", "food"]),
]


def _luma_category(name: str) -> str:
    low = (name or "").lower()
    for cat, kws in _LUMA_CATEGORY_HINTS:
        if any(kw in low for kw in kws):
            return cat
    return _guess_category(name, name)


async def _fetch_luma(date_str: str, is_weekend: bool = False) -> list:
    """Luma's public discover feed — no API key. Walks the cursor until the
    requested window is passed, then filters to Brooklyn."""
    if is_weekend:
        fri, _mon = _weekend_range(date_str)
        valid = {(fri + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(4)}
    else:
        valid = {date_str}
    last_day = max(valid)

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json",
    }

    results = []
    cursor = None
    for _page in range(12):          # hard ceiling; the loop normally breaks earlier
        params = {
            "period": "future",
            "pagination_limit": 100,
            "place_api_id": "place_nyc",
        }
        if cursor:
            params["pagination_cursor"] = cursor
        try:
            resp = await _http.get(
                "https://api.lu.ma/discover/get-paginated-events",
                params=params, headers=headers, timeout=12,
            )
            resp.raise_for_status()
            payload = resp.json()
        except Exception as exc:
            print(f"[luma] error: {exc}")
            break

        entries = payload.get("entries") or []
        if not entries:
            break

        past_window = False
        for entry in entries:
            try:
                ev = entry.get("event") or {}
                start_raw = ev.get("start_at") or ""
                if not start_raw:
                    continue

                # start_at is UTC — convert to New York before taking the date,
                # or a 9pm event reads as tomorrow.
                try:
                    dt_utc = datetime.fromisoformat(start_raw.replace("Z", "+00:00"))
                    dt_local = dt_utc.astimezone(NYC_TZ)
                except Exception:
                    continue
                day = dt_local.strftime("%Y-%m-%d")
                if day > last_day:
                    past_window = True
                if day not in valid:
                    continue

                geo = ev.get("geo_address_info") or {}
                # The address first (Luma says "New York" for Manhattan, never
                # the borough: half its events were dropped), then the names.
                where = str(geo.get("full_address") or "")
                names = ", ".join(str(geo.get(k)) for k in
                                  ("sublocality", "city", "city_state") if geo.get(k))
                borough = _borough_of(where) or _borough_of(names) or _borough_of(str(geo.get("city") or ""))
                if borough not in _active_boroughs():
                    continue

                name = (ev.get("name") or "").strip()
                if not name:
                    continue

                time_str = clock.at(dt_local)
                end_raw = ev.get("end_at") or ""
                if end_raw:
                    try:
                        dt_end = datetime.fromisoformat(
                            end_raw.replace("Z", "+00:00")
                        ).astimezone(NYC_TZ)
                        time_str += f" – {clock.at(dt_end)}"
                    except Exception:
                        pass

                ticket = entry.get("ticket_info") or {}
                is_free = bool(ticket.get("is_free"))
                price_val = ticket.get("price")
                if is_free:
                    price = "Free"
                elif isinstance(price_val, dict) and price_val.get("cents") is not None:
                    price = f"${price_val['cents'] / 100:.0f}"
                else:
                    price = "Unknown"

                venue = geo.get("address") or geo.get("short_address") or ""
                street = geo.get("full_address") or geo.get("address") or ""
                category = _luma_category(name)

                slug = ev.get("url") or ""
                url = slug if slug.startswith("http") else f"https://lu.ma/{slug}"

                results.append({
                    "title": name,
                    "category": category,
                    "venue": venue,
                    "address": street,
                    **_luma_coords(ev, geo),
                    "time": time_str,
                    "description": _clean_description(
                        f"{name} at {venue}." if venue else name
                    )[:200],
                    "price": price,
                    "url": url,
                    "emoji": _EMOJI_MAP.get(category, "✨"),
                    "indoor_outdoor": "Indoor",
                    "is_free": is_free,
                    "zip_code": "",
                    "tickets_sold_out": bool(ticket.get("is_sold_out")),
                    "event_status": None,
                    "source": "Luma",
                    "_popularity": _as_count(entry.get("guest_count")),
                    "event_date": None,
                    "time_of_day": _classify_time(time_str),
                    "_event_date": day,
                    "image_url": ev.get("cover_url") or "",
                })
            except Exception as exc:
                print(f"[luma] normalize error: {exc}")

        cursor = payload.get("next_cursor")
        if past_window or not payload.get("has_more") or not cursor:
            break

    print(f"[luma] {len(results)} {_scope_label()} events")
    return results


# ── Meetup ────────────────────────────────────────────────────────────────────
#
# **Dormant.** This source is registered but has no working fetch path, and it
# reports as "not configured" rather than "silent" until MEETUP_API_TOKEN is set
# and an API client is written behind it.
#
# The find page emits clean JSON-LD and honored an explicit date range, which
# is what this scraped until 2026-09. Then robots.txt was read properly. The
# request it made —
#
#   /find/?location=us--ny--Brooklyn&source=EVENTS&dateRange=custom&...
#
# — matches three separate Disallow rules for `User-agent: *`: `/*?location=*`,
# `/*?source=*` and `/*?dateRange=*`. The same standard already retired Dice's
# /api/ paths (see the Dice.fm comment below), so it retires this too.
#
# Nothing else Meetup publishes replaces it:
#
#   * `/gql*` is disallowed, which closes off the cursor pagination the find
#     page actually uses — the page ships only the first 10 events with
#     `hasNextPage: true` and a base64 cursor, so even the scrape only ever saw
#     one page of a citywide list that ignored the borough it was given. Two of
#     ten survived the locality filter on a good day. That, not an outage, is
#     why this read as silent for a fortnight.
#   * The advertised sitemaps ARE allowed, and they are what Dice.fm uses. They
#     do not work here: ~180k event URLs across twelve gzipped files whose slugs
#     carry a group name and an event id and nothing else. No city, no date, so
#     there is no way to narrow them without fetching all of them.
#
# api.meetup.com is a different host and not covered by these rules, but it is
# OAuth-only and its event search needs a paid Pro subscription. That is the
# revival path, and MEETUP_API_TOKEN is the flag reserved for it.
#
# The retired scrape's schema.org normalization (150 lines after an
# unconditional raise, Nov 15 review) was removed; it is in git history
# (`_fetch_meetup_from_schema_org`) for whoever writes the API client.

# Set when a Meetup API credential exists. Nothing reads it yet: with no client
# written, Meetup is "not configured" whether or not it is set (a token used to
# make it configured, so it always answered [] and the 09:10 check reported it
# as never producing).
MEETUP_API_TOKEN = os.environ.get("MEETUP_API_TOKEN", "").strip()
MEETUP_CLIENT_WRITTEN = False


def _meetup_configured() -> bool:
    return MEETUP_CLIENT_WRITTEN and bool(MEETUP_API_TOKEN)

async def _fetch_meetup(_date_str: str, _is_weekend: bool = False) -> list:
    """Always empty today. See the note above.

    The token gate is deliberately *not* wrapped around the old scrape: reviving
    this by setting an environment variable would revive a request robots.txt
    disallows. Setting the token says "a credential exists", and the API client
    that would use it still has to be written — so this says so out loud rather
    than returning a quiet zero that looks like a bad night for events.

    The arguments are underscored rather than dropped: the fan-out calls every
    fetcher with the same positional signature, and an API client written here
    later will need both back.
    """
    if MEETUP_API_TOKEN:
        print(
            "[meetup] MEETUP_API_TOKEN is set but no Meetup API client exists yet — "
            "the scrape it replaced was retired for robots.txt. Returning no events."
        )
    return []


# ── Dice.fm ───────────────────────────────────────────────────────────────────
# Dice's city pages load their listings client-side and their /api/ paths are
# disallowed in robots.txt for every agent, so neither is used here. What robots.txt
# *does* advertise is a set of sitemaps. Those carry ~21k event URLs whose slugs
# encode venue, city and date, so we filter down to the enabled boroughs on the
# requested day and fetch only that handful of pages, each of which publishes a
# proper schema.org Event block.

_DICE_SITEMAPS = [f"https://dice.fm/sitemaps/sitemap{i}.xml" for i in (1, 2, 3)]

# **Dice's sitemap is global, and the borough tokens are substrings.** That
# combination admitted events on three continents, because a neighborhood name
# is also a band name, a venue name and a place in England:
#
#   soho-comedy-house-londra          → London, matched Manhattan's "soho"
#   the-queens-hall-narberth          → Wales, matched Queens
#   brooklyn-rider-...-saugerties     → a string quartet upstate, matched Brooklyn
#   queens-of-the-klone-age-...-southampton
#
# Measured against the three sitemaps the app actually reads: of 1,830 URLs
# matching any borough token, **347 were not in New York** — 19%, and the
# sitemaps carry 6,285 London URLs, 1,007 Paris and 702 Manchester to draw from.
# Brooklyn contributed 106 of those on its own, so this was live rather than
# waiting for a second borough to be switched on.
#
# Every genuine NYC event slug ends `-new-york-tickets` or
# `-new-york-city-tickets`, so requiring the marker removes all 347 and loses
# nothing. Checked rather than assumed: no URL in the sitemaps carries the marker
# without also carrying a borough token.
_DICE_NYC_MARKER = re.compile(r"-new-york(-city)?-tickets/?$", re.I)
_DICE_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun",
                "jul", "aug", "sep", "oct", "nov", "dec")

# The sitemap is ~6MB and changes slowly, so it gets its own long-lived cache.
_DICE_SITEMAP_TTL = 3600
DICE_MAX_EVENTS = 100
_dice_sitemap_cache = {"fetched_at": 0.0, "urls": []}
# The thread lock guards only the dict reads and writes, never an await. It was
# once held across the three sitemap downloads: a second search on the same
# event loop then blocked the loop's only thread on `with`, so the first could
# never resume to release it and the whole process stopped answering (Nov 15).
# One download at a time is kept by sharing an in-flight task per event loop
# (the scheduler's jobs run their own loops through `asyncio.run`).
_dice_sitemap_lock = threading.Lock()
_dice_sitemap_inflight: dict = {}
_DICE_HOSTS = ("dice.fm", "www.dice.fm")


def _dice_sitemap_fresh():
    with _dice_sitemap_lock:
        fresh = (_time.time() - _dice_sitemap_cache["fetched_at"]) < _DICE_SITEMAP_TTL
        if fresh and _dice_sitemap_cache["urls"]:
            return _dice_sitemap_cache["urls"]
    return None


def _is_dice_event_url(url: str) -> bool:
    """A sitemap `<loc>` is fetched later, so only Dice's own event pages count."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    return (parsed.scheme == "https" and (parsed.hostname or "") in _DICE_HOSTS
            and "/event/" in parsed.path)


async def _dice_download_sitemaps(headers: dict) -> list:
    urls = []
    for sm in _DICE_SITEMAPS:
        try:
            resp = await _http.get(sm, headers=headers, timeout=25)
            resp.raise_for_status()
            urls.extend(re.findall(r"<loc>(.*?)</loc>", resp.text))
        except Exception as exc:
            print(f"[dice] sitemap {sm[-13:]}: {exc}")
    urls = [u.strip() for u in urls if _is_dice_event_url(u.strip())]
    if urls:
        with _dice_sitemap_lock:
            _dice_sitemap_cache["urls"] = urls
            _dice_sitemap_cache["fetched_at"] = _time.time()
    return urls


async def _dice_event_urls(headers: dict) -> list:
    cached = _dice_sitemap_fresh()
    if cached is not None:
        return cached
    loop = asyncio.get_running_loop()
    with _dice_sitemap_lock:
        # Drop tasks of loops that have finished (a scheduler job's loop).
        for other in [lp for lp in _dice_sitemap_inflight if lp.is_closed()]:
            _dice_sitemap_inflight.pop(other, None)
        task = _dice_sitemap_inflight.get(loop)
        if task is None or task.done():
            task = loop.create_task(_dice_download_sitemaps(headers))
            _dice_sitemap_inflight[loop] = task
    try:
        # Shielded: one caller timing out must not cancel the download the
        # others are waiting on.
        return await asyncio.shield(task)
    finally:
        if task.done():
            with _dice_sitemap_lock:
                if _dice_sitemap_inflight.get(loop) is task:
                    _dice_sitemap_inflight.pop(loop, None)


def _dice_date_tokens(day: str) -> list:
    """Slugs spell the date as '1st-aug' / '23rd-sep'."""
    try:
        d = datetime.strptime(day, "%Y-%m-%d")
    except Exception:
        return []
    n = d.day
    if 11 <= n <= 13:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return [f"-{n}{suffix}-{_DICE_MONTHS[d.month - 1]}-"]


async def _dice_parse_event(url: str, headers: dict, valid: set) -> Optional[dict]:
    try:
        resp = await _http.get(url, headers=headers, timeout=12)
        resp.raise_for_status()
    except Exception:
        return None

    for block in re.findall(
        r'<script[^>]+type="application/ld\+json"[^>]*>(.*?)</script>',
        resp.text, re.DOTALL,
    ):
        try:
            raw = json.loads(block.strip())
        except Exception:
            continue
        for ev in (raw if isinstance(raw, list) else [raw]):
            if not isinstance(ev, dict) or ev.get("@type") not in ("Event", "MusicEvent"):
                continue

            title = (ev.get("name") or "").strip()
            start_raw = ev.get("startDate") or ""
            day = _extract_date(start_raw)
            if not title or day not in valid:
                continue

            location = ev.get("location") or {}
            if isinstance(location, list):
                location = location[0] if location else {}
            venue = location.get("name") or ""
            addr_obj = location.get("address") or {}
            if isinstance(addr_obj, dict):
                street   = addr_obj.get("streetAddress") or ""
                locality = addr_obj.get("addressLocality") or ""
                zip_code = addr_obj.get("postalCode") or ""
                address  = ", ".join(p for p in [street, locality] if p)
            else:
                address, zip_code = str(addr_obj), ""

            if not _is_brooklyn(address, zip_code):
                continue

            time_str = ""
            if start_raw:
                try:
                    dt_s = datetime.fromisoformat(start_raw[:19])
                    time_str = clock.at(dt_s)
                    end_raw = ev.get("endDate") or ""
                    if end_raw:
                        dt_e = datetime.fromisoformat(end_raw[:19])
                        time_str += f" – {clock.at(dt_e)}"
                except Exception:
                    pass

            # Dice publishes an empty offers array, so there is no price to read —
            # "Unknown" here is accurate, not a parse failure. Sold-out state is
            # only exposed in the slug and in eventStatus.
            offers = ev.get("offers") or {}
            if isinstance(offers, list):
                offers = offers[0] if offers else {}
            price_raw = str(offers.get("price") or "") if isinstance(offers, dict) else ""
            status = str(ev.get("eventStatus") or "").lower()
            sold_out = (
                "sold-out" in url.lower()
                or "soldout" in str(offers.get("availability", "")).lower().replace("_", "")
                or "soldout" in status.replace("_", "")
            )
            # schema.org's eventStatus also says cancelled, postponed and
            # rescheduled; those are their own statuses, not sold out.
            dice_status = _status_from_word(status) or ("sold_out" if sold_out else None)
            is_free = price_raw in ("0", "0.00")
            if is_free:
                price = "Free"
            elif price_raw:
                try:
                    price = f"${float(price_raw):.0f}"
                except Exception:
                    price = f"${price_raw}"
            else:
                price = "Unknown"

            img = ev.get("image") or ""
            if isinstance(img, list):
                img = img[0] if img else ""
            if isinstance(img, dict):
                img = img.get("url") or ""

            desc = ev.get("description") or f"{title} at {venue}."
            desc = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", str(desc))).strip()
            category = _guess_category(f"{title} {desc}", title)

            return {
                "title": title,
                "category": category,
                "venue": venue,
                "address": address,
                **venuegeo.listing_coords(*_schema_geo(location)),
                "time": time_str,
                "description": _clean_description(desc)[:200],
                "price": price,
                "url": ev.get("url") or url,
                "emoji": _EMOJI_MAP.get(category, "\U0001F3B5"),
                "indoor_outdoor": "Indoor",
                "is_free": is_free,
                "zip_code": zip_code,
                "tickets_sold_out": True if sold_out else None,
                "event_status": dice_status,
                "source": "Dice.fm",
                "event_date": None,
                "time_of_day": _classify_time(time_str),
                "_event_date": day,
                "image_url": str(img),
            }
    return None


async def _fetch_dice(date_str: str, is_weekend: bool = False) -> list:
    if is_weekend:
        fri, _mon = _weekend_range(date_str)
        days = [(fri + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(4)]
    else:
        days = [date_str]
    valid = set(days)

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "en-US,en;q=0.9",
    }

    _tokens = tuple(t for k in _active_boroughs() for t in _borough_cfg(k)["dice_tokens"])

    urls = await _dice_event_urls(headers)
    if not urls:
        return []

    date_tokens = []
    for d in days:
        date_tokens.extend(_dice_date_tokens(d))
    if not date_tokens:
        return []

    candidates = [
        u for u in urls
        if any(tok in u for tok in date_tokens)
        and _DICE_NYC_MARKER.search(u)
        and any(bk in u.lower() for bk in _tokens)
    ]
    # Bound the work regardless of how the slug filter behaves. 100 holds the
    # busiest single day (69 on New Year's Eve 2026); it was 40.
    found = len(candidates)
    candidates = candidates[:DICE_MAX_EVENTS]
    if not candidates:
        print("[dice] 0 candidates in sitemap")
        return []

    results = []
    for ev in await corefetch.gather_map(
        lambda u: _dice_parse_event(u, headers, valid), candidates, label="dice"
    ):
        if ev:
            results.append(ev)

    seen, deduped = set(), []
    for ev in results:
        key = (ev["title"].lower().strip(), ev["_event_date"])
        if key not in seen:
            seen.add(key)
            deduped.append(ev)

    print(f"[dice] {len(deduped)} {_scope_label()} events "
          f"(read {len(candidates)} of {found} candidates)")
    return deduped


# ── Retired sources ───────────────────────────────────────────────────────────
# Time Out — dropped __NEXT_DATA__; the only JSON-LD left is a WebPage descriptor,
#            not event data. Its sitemap, RSS path and search API all 404/400.
#            It supplied undated editorial links that leaked into every date's
#            results, so it is retired rather than repointed.
# Reddit   — ended RSS for subreddits in November 2026 (404 since the 17th), and
#            its JSON API refuses unauthenticated clients. `_fetch_reddit` above is
#            no longer asked by a search or the nightly probe.
RETIRED_SOURCES = {"Reddit"}

# ── Do NYC ────────────────────────────────────────────────────────────────────

# Do NYC (DoStuff Media) was rebuilt on SvelteKit around 2026-10-29. The HTML no
# longer carries `ds-listing event-card` markup, which is how the old scraper
# came to return nothing for weeks while every request answered 200. The page's
# data now comes from SvelteKit's own loader, `/events/YYYY/M/D/__data.json`,
# which takes `page` and `page_size` (50 at most) and says how many pages there
# are. A venue carries an `area_name` (one of the site's own location filters:
# "Brooklyn", "Chelsea", "Midtown Manhattan"...) and sometimes a
# `district_name` ("Gowanus"); there is no street or zip in the listing.
DONYC_PAGE_SIZE = 50
DONYC_MAX_PAGES = 8              # a Saturday was 334 events, 7 pages
_DONYC_AREA_BOROUGH = {
    "brooklyn": "brooklyn",
    "chelsea": "manhattan", "east village / noho": "manhattan", "greenwich village": "manhattan",
    "harlem": "manhattan", "lower manhattan": "manhattan", "midtown manhattan": "manhattan",
    "upper east side": "manhattan", "upper west side": "manhattan", "washington heights": "manhattan",
    "queens": "queens", "the bronx": "bronx", "staten island": "staten-island",
    # Long Island, New Jersey and "Suburbs North" are Do NYC areas outside the city.
}
# About a quarter of Do NYC's listings carry no area at all (73 of 293 on
# 2026-11-21), and they are many of the city's main nightlife rooms: Elsewhere,
# House of Yes, Nowadays, The Sultan Room. They are kept and placed another way
# (`_donyc_unknown_area`, `_place_unknown`). Some of them are the site's
# out-of-town listings, which carry no area either; these words in a venue's
# name mark one, measured from the recording of 2026-11-14 (Westbury, the Tilles
# Center, the Stone Pony, the Paramount in Huntington, Daryl's House in Pawling).
_DONYC_OUTSIDE_WORDS = (
    "westbury", "tilles center", "talkhouse", "stone pony", "hudson valley", "boulton center",
    "daryl s house", "at the cap", "hard rock hotel", "casino", "klein memorial",
    "long island", "new jersey", "hoboken", "jersey city", "asbury park", "huntington",
    "port chester", "bethel woods", "yonkers", "white plains", "montclair", "newark", "atlantic city",
)
_DONYC_OUTSIDE_VENUES = {"the paramount", "paramount"}
_DONYC_CATEGORY_MAP = {
    "music": "Music", "dj / parties": "Music", "comedy": "Comedy",
    "theatre & performing arts": "Arts", "film": "Arts", "art": "Arts", "arts": "Arts",
    "burlesque": "Arts", "sports": "Sports", "food & drink": "Food",
    "other/fun/deals": "Community",
}


def _devalue(flat: list):
    """Rebuild a SvelteKit `devalue` payload: every value is an index into one flat list.

    Negative indices are devalue's markers for undefined, holes, NaN and the
    like; none of them mean anything to a listing, so they read as None. A list
    whose first item is a string is one of devalue's typed values (a Date, a
    Map) rather than an array of indices, and is returned as it is.
    """
    def at(i):
        if not isinstance(i, int) or i < 0 or i >= len(flat):
            return None
        v = flat[i]
        if isinstance(v, list):
            if v and isinstance(v[0], str):
                return v
            return [at(x) for x in v]
        if isinstance(v, dict):
            return {k: at(x) for k, x in v.items()}
        return v
    return at(0) if flat else None


def _donyc_browse(payload) -> dict:
    """The `browse` block of a `__data.json` answer, or {} if it is not there."""
    for node in (payload or {}).get("nodes") or []:
        if isinstance(node, dict) and node.get("type") == "data" and isinstance(node.get("data"), list):
            value = _devalue(node["data"])
            if isinstance(value, dict) and isinstance(value.get("browse"), dict):
                return value["browse"]
    return {}


def _donyc_event(ev: dict, day: str) -> Optional[dict]:
    """One Do NYC listing as an event, or None when it is not in an enabled borough."""
    title = ihtml.unescape(str(ev.get("title") or "")).strip()
    if not title:
        return None
    venue_obj = ev.get("venue") or {}
    venue = ihtml.unescape(str(venue_obj.get("title") or "")).strip()
    area = str(venue_obj.get("area_name") or "").strip()
    district = str(venue_obj.get("district_name") or "").strip()
    unplaced = False
    if area:
        borough = _DONYC_AREA_BOROUGH.get(area.lower())
    else:
        borough, unplaced = _donyc_unknown_area(venue)
        if borough is None and not unplaced:
            return None                                  # out of town
    if unplaced:
        # Kept with no address: the pipeline leaves its borough and
        # neighborhood blank, so it shows in the day's results and drops out
        # once a neighborhood is picked. _place_unknown may place it.
        address = ""
    else:
        # Do NYC also lists Long Island and New Jersey (areas of their own).
        # Keep only what is in a borough being searched.
        if borough not in _active_boroughs():
            return None
        label = BOROUGHS[borough]["label"]
        place = district or (area if area and area.lower() != label.lower() else "")
        address = ", ".join(p for p in (place, label, "NY") if p)

    time_str = ""
    start = ev.get("tz_adjusted_begin_time") or ""
    if start:
        try:
            time_str = clock.at(datetime.fromisoformat(str(start)[:19]))
        except ValueError:
            time_str = ""

    raw_category = str(ev.get("category") or "")
    category = _DONYC_CATEGORY_MAP.get(raw_category.lower()) or _guess_category(
        "{} {}".format(title, " ".join(ev.get("genres") or [])), title)
    perma = str(ev.get("permalink") or "")
    if perma.startswith("/"):
        perma = "https://donyc.com" + perma
    return {
        "title": title,
        "category": category,
        "venue": venue,
        "address": address,
        "time": time_str,
        "description": _clean_description(f"{title} at {venue}." if venue else title)[:200],
        "price": "Unknown",
        "url": perma,
        "emoji": _EMOJI_MAP.get(category, "\U0001F4CD"),
        "indoor_outdoor": "Indoor",
        "is_free": False,
        "zip_code": "",
        "tickets_sold_out": None,
        "event_status": None,
        "source": "Do NYC",
        "_popularity": 0,
        "event_date": None,
        "time_of_day": _classify_time(time_str),
        # The URL is date-addressed and a multi-day listing's begin_time is the
        # series start, so the day asked for is the event's date.
        "_event_date": str(ev.get("occurrence_date") or day)[:10],
        "image_url": str(ev.get("image_url") or ""),
        **({"_area_unknown": True} if unplaced else {}),
    }


def _donyc_unknown_area(venue: str) -> tuple:
    """(borough, unplaced) for a Do NYC venue that came with no area.

    The venue's own name may say ("Greenpoint Comedy Club", "The Brooklyn
    Monarch"): that borough. A name marking an out-of-town room: (None, False),
    dropped. Anything else: (None, True), kept unplaced."""
    folded = venuegeo._fold(venue)
    if folded in _DONYC_OUTSIDE_VENUES or any(
            re.search(r"\b{}\b".format(re.escape(w)), folded) for w in _DONYC_OUTSIDE_WORDS):
        return None, False
    borough = geo_nyc.resolve_borough(venue)
    if not borough:
        nb = geo_nyc.resolve_neighborhood(venue)
        borough = geo_nyc.NEIGHBORHOOD_TO_BOROUGH.get(nb) if nb else None
    return (borough, False) if borough else (None, True)


def _known_venues(names: list) -> dict:
    """{venue_key: row} from the venue table, for venues other sources have
    placed (a Dice or Songkick listing's own address). {} when the table is not
    there yet; never creates it."""
    if not os.path.exists(SAVED_DB):
        return {}
    conn = _venues_conn()
    if conn is None:
        return {}
    try:
        rows = venuegeo._rows(conn, [venuegeo.venue_key(n) for n in names])
        return {k: dict(r) for k, r in rows.items()}
    finally:
        conn.close()


def _place_unknown(events: list, known=None) -> list:
    """Place the listings that came with no area (Do NYC's, and Resident Advisor's
    bare streets) by what other sources' listings said about the venue, and drop
    the ones that turn out to be in a borough not being searched. Never raises:
    an unplaced listing is kept."""
    unknown = [ev for ev in events if ev.get("_area_unknown")]
    if not unknown:
        return events
    try:
        known = known if known is not None else _known_venues([ev["venue"] for ev in unknown])
    except Exception as exc:                      # noqa: BLE001
        print(f"[venues] venue table unavailable: {exc}")
        known = {}
    active = _active_boroughs()
    out = []
    for ev in events:
        if not ev.pop("_area_unknown", False):
            out.append(ev)
            continue
        row = known.get(venuegeo.venue_key(ev.get("venue"))) or {}
        # Only a listing's own word places it: a searched (osm) pin was looked
        # up inside the city's box, so it proves nothing about the borough.
        if row.get("origin") == "listing":
            address = str(row.get("address") or "")
            borough = _borough_of(address)
            if borough and borough not in active:
                continue
            if borough:
                ev["address"] = address
            if row.get("lat") is not None:
                ev["lat"], ev["lon"] = row["lat"], row["lon"]
        out.append(ev)
    return out


async def _fetch_donyc(date_str: str, is_weekend: bool = False) -> list:
    """Do NYC's listings for a day (or a weekend), kept to the enabled boroughs."""
    if is_weekend:
        fri, _mon = _weekend_range(date_str)
        target_dates = [(fri + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(4)]
    else:
        target_dates = [date_str]

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json",
        "Accept-Language": "en-US,en;q=0.9",
    }

    results = []
    listed = 0
    for day in target_dates:
        try:
            d = datetime.strptime(day, "%Y-%m-%d")
        except ValueError:
            continue
        url = f"https://donyc.com/events/{d.year}/{d.month}/{d.day}/__data.json"
        for page in range(1, DONYC_MAX_PAGES + 1):
            try:
                resp = await _http.get(url, params={"page": page, "page_size": DONYC_PAGE_SIZE},
                                       headers=headers, timeout=12)
                resp.raise_for_status()
                browse = _donyc_browse(resp.json())
            except Exception as exc:
                print(f"[donyc] {day} p{page} error: {exc}")
                break
            groups = browse.get("data") or []
            events = [ev for g in groups if isinstance(g, dict) for ev in (g.get("events") or [])]
            if not browse:
                # A 200 with no listing block is the site changing shape again,
                # not a quiet day: say so where the logs will show it.
                print(f"[donyc] {day} p{page}: no listings block in the page data")
                break
            listed += len(events)
            for ev in events:
                try:
                    made = _donyc_event(ev, day) if isinstance(ev, dict) else None
                except Exception as exc:
                    print(f"[donyc] listing error: {exc}")
                    continue
                if made:
                    results.append(made)
            meta = browse.get("_meta") or {}
            if not events or not meta.get("has_next"):
                break

    results = _place_unknown(results)
    seen = set()
    deduped = []
    for ev in results:
        key = (ev["title"].lower(), ev["_event_date"])
        if key not in seen:
            seen.add(key)
            deduped.append(ev)

    print(f"[donyc] {len(deduped)} {_scope_label()} events (of {listed} listed)")
    return deduped


# ── Ticketmaster ──────────────────────────────────────────────────────────────

# The API's largest page, and it refuses past the thousandth event.
TICKETMASTER_PAGE_SIZE = 200
TICKETMASTER_MAX_PAGES = 5


def _ticketmaster_key() -> str:
    """The server's Ticketmaster key (TICKETMASTER_API_KEY), read when asked.

    The key used to come only from the browser (`tm_key` in the search body),
    and the screen that collected it was removed, so Ticketmaster had not run
    since. With no key the source is reported as not configured, which the
    source chips show, rather than as a quiet day."""
    return (os.environ.get("TICKETMASTER_API_KEY") or "").strip()


def _ticketmaster_window(date_str: str, is_weekend: bool) -> tuple:
    """`startDateTime` and `endDateTime` for a New York day (or weekend), in UTC.

    The API reads both as UTC. This sent midnight *UTC* to midnight UTC, which
    in New York is 7pm (8pm in summer) the evening before until 7pm on the day:
    every show starting after 7pm was asked about on the wrong day, which is
    most concerts. Local midnight to local midnight, converted.
    """
    first = datetime.strptime(date_str, "%Y-%m-%d")
    last = first
    if is_weekend:
        first, last = _weekend_range(date_str)
    start = datetime(first.year, first.month, first.day, tzinfo=NYC_TZ)
    end = datetime(last.year, last.month, last.day, tzinfo=NYC_TZ) + timedelta(days=1)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    return start.astimezone(timezone.utc).strftime(fmt), end.astimezone(timezone.utc).strftime(fmt)


async def _fetch_ticketmaster(tm_key: str, date_str: str, is_weekend: bool = False) -> list:
    """Ticketmaster Discovery API — free key from developer.ticketmaster.com."""
    tm_key = (tm_key or "").strip() or _ticketmaster_key()
    if not tm_key:
        return []
    try:
        start_dt, end_dt = _ticketmaster_window(date_str, is_weekend)
    except Exception:
        return []

    _bk_keys = _active_boroughs()

    # Every active borough, asked for the way a venue's own city is written:
    # Ticketmaster files Manhattan's rooms under "New York".
    cities = [_borough_cfg(k)["label"] for k in _bk_keys]
    if _borough_of("New York") in _bk_keys:
        cities.append("New York")
    events_raw = []
    for page in range(TICKETMASTER_MAX_PAGES):
        try:
            resp = await _http.get(
                "https://app.ticketmaster.com/discovery/v2/events.json",
                params={
                    "apikey":        tm_key,
                    "city":          cities,        # httpx repeats it, which the API accepts
                    "stateCode":     "NY",
                    "countryCode":   "US",
                    "startDateTime": start_dt,
                    "endDateTime":   end_dt,
                    "size":          TICKETMASTER_PAGE_SIZE,
                    "page":          page,
                    "sort":          "date,asc",
                },
                timeout=15,
            )
            resp.raise_for_status()
            raw = resp.json()
        except Exception as exc:
            # The exception text can carry the request URL, and with it the key.
            print(f"[ticketmaster] page {page + 1} error: {type(exc).__name__}")
            break                       # keep the pages already read
        events_raw.extend(_safe_dig(raw, "_embedded", "events") or [])
        if page + 1 >= (_safe_dig(raw, "page", "totalPages") or 1):
            break

    results    = []
    for ev in events_raw:
        try:
            title = ev.get("name") or ""
            if not title:
                continue

            venues     = _safe_dig(ev, "_embedded", "venues") or []
            venue_obj  = venues[0] if venues else {}
            venue_name = venue_obj.get("name") or ""
            addr_obj   = venue_obj.get("address") or {}
            address    = addr_obj.get("line1") or ""
            zip_code   = venue_obj.get("postalCode") or ""
            city_name  = _safe_dig(venue_obj, "city", "name") or ""

            # TM sometimes returns venues outside the city it was asked about.
            # The set is every active borough's label: hardcoding "brooklyn" meant
            # a Manhattan venue fell through to the address check, and with
            # Ticketmaster only ever *asked* about the first borough, Manhattan
            # events were refused twice over.
            _tm_cities = {c.lower() for c in cities}
            if city_name and city_name.lower() not in _tm_cities:
                if not _is_brooklyn(address, zip_code):
                    continue

            dates      = ev.get("dates") or {}
            start      = dates.get("start") or {}
            local_date = start.get("localDate") or date_str
            local_time = start.get("localTime") or ""
            time_str   = ""
            if local_time:
                try:
                    dt_s = datetime.strptime(f"{local_date} {local_time}", "%Y-%m-%d %H:%M:%S")
                    time_str = clock.at(dt_s)
                except Exception:
                    time_str = local_time[:5]

            price_ranges = ev.get("priceRanges") or []
            if price_ranges:
                pr = price_ranges[0]
                mn, mx = pr.get("min"), pr.get("max")
                if not mn and not mx:
                    # Zero is free; no figure at all is not stated.
                    is_free = mn == 0
                    price   = "Free" if is_free else "Unknown"
                elif not mn:
                    price, is_free = f"Up to ${mx:.0f}", False
                else:
                    price   = f"${mn:.0f}" + (f"–${mx:.0f}" if mx and mx != mn else "")
                    is_free = False
            else:
                price, is_free = "Unknown", False

            cls_list    = ev.get("classifications") or [{}]
            cls         = cls_list[0]
            segment     = _safe_dig(cls, "segment",  "name") or ""
            genre       = _safe_dig(cls, "genre",    "name") or ""
            sub_genre   = _safe_dig(cls, "subGenre", "name") or ""
            category    = _guess_category(f"{title} {segment} {genre} {sub_genre}", title)

            # offsale is sold out; cancelled and postponed (and rescheduled)
            # are their own statuses. All three were "sold out" until 2026-11-06.
            status_code = _safe_dig(ev, "dates", "status", "code") or ""
            tm_status   = _status_from_word(status_code)
            sold_out    = tm_status == "sold_out"

            tm_imgs     = ev.get("images") or []
            tm_image_url = next(
                (img["url"] for img in tm_imgs if img.get("ratio") == "16_9" and img.get("width", 0) >= 640),
                next((img["url"] for img in tm_imgs if img.get("ratio") == "16_9"), "")
            )

            desc_parts  = [p for p in [genre, sub_genre] if p and p.lower() != "undefined"]
            description = f"{title} at {venue_name}." + (
                " " + " · ".join(desc_parts) if desc_parts else ""
            )

            results.append({
                "title": title,
                "category": category,
                "venue": venue_name,
                # `city_name` from the venue, not the word "Brooklyn". This wrote
                # a *wrong address* — "…, Brooklyn, NY 10001" for a Manhattan
                # venue — and the address is what neighborhood stamping reads, so
                # the error did not stay cosmetic.
                "address": f"{address}, {city_name or _scope_labels()}, NY {zip_code}".strip(", "),
                "time": time_str,
                "description": description[:200],
                "price": price,
                "url": ev.get("url") or "",
                "emoji": _EMOJI_MAP.get(category, "🎟️"),
                "indoor_outdoor": "Indoor",
                "is_free": is_free,
                "zip_code": zip_code,
                "tickets_sold_out": sold_out,
                "event_status": tm_status,
                "source": "Ticketmaster",
                "event_date": None,
                "time_of_day": _classify_time(time_str),
                "_event_date": local_date,
                "image_url": tm_image_url,
            })
        except Exception as exc:
            print(f"[ticketmaster] normalize error: {exc}")

    print(f"[ticketmaster] {len(results)} events")
    return results


# ── Ranking & de-duplication ──────────────────────────────────────────────────

# Sources vary in how much they know about an event. A listing with a photo, a
# ticket link and a real venue is more useful than a bare permit row, so rank on
# how much each record actually carries. Nothing is dropped — only ordered.
def _as_count(value) -> int:
    """Non-negative integer from whatever a source hands over, else 0."""
    try:
        n = int(float(str(value).replace(",", "").strip()))
        return n if n > 0 else 0
    except Exception:
        return 0


def _completeness_score(ev: dict) -> int:
    score = 0
    if ev.get("image_url"):                       score += 4
    if ev.get("url"):                             score += 3
    if (ev.get("venue") or "").strip():           score += 2
    if (ev.get("time") or "").strip():            score += 1
    desc = (ev.get("description") or "").strip()
    if len(desc) > 60:                            score += 2
    elif desc:                                    score += 1
    if (ev.get("price") or "Unknown") != "Unknown":
        score += 1
    if (ev.get("address") or "").strip():         score += 1
    return score


def _keep_rank(ev: dict) -> tuple:
    """Which of two copies of one event the card is built on. A model's reading
    of prose never displaces a listing: its link is a roundup, not the tickets."""
    return (ev.get("source") not in MODEL_READ_SOURCES, _completeness_score(ev))


UNTIMED = 24 * 60 + 1


def _start_minutes(ev: dict) -> int:
    """Minutes past midnight for the event's start, for chronological sorting.
    Undated/all-day items sort to the end of their tier."""
    start, _end = _clock_span(ev.get("time"))
    return UNTIMED if start is None else start


def _sort_key(ev: dict):
    """Rich, well-attended listings lead, but stay chronological among events
    that score alike so the day still reads in order."""
    rank = _completeness_score(ev) + POPULARITY_WEIGHT * ev.get("_pop_score", 0.5)
    # Bucketed so near-identical scores don't shuffle the running order; within
    # a bucket the day still reads chronologically.
    return (-round(rank, 1), ev.get("_event_date", ""), _start_minutes(ev))


# How much a top-popularity event can outrank a bottom one, in the same units as
# the completeness score (which tops out around 14).
#
# Only three of twelve sources publish attendance, so this trades a real signal
# against crowding out the seven that don't. Measured on a Brooklyn weekend,
# where signal-bearing sources are 43% of all results, their share of the top 20
# went: weight 0 → 55%, 4 → 70%, 6 → 90%, 8 → 100%. Eight erases everything
# else; four lifts genuinely popular events while leaving room for the rest.
POPULARITY_WEIGHT = _env_float("POPULARITY_WEIGHT", 4.0)


def _apply_popularity(events: list) -> None:
    """Turn raw popularity counts into a comparable 0–1 score, in place.

    The raw numbers are not comparable across sources: Resident Advisor reports
    thousands attending, Luma reports tens of RSVPs, and Do NYC's counts reflect
    its own userbase rather than the size of the event — J. Cole at Barclays
    shows 67 there while a jazz brunch shows 676. So each event is ranked against
    others *from the same source*, and the percentile is what gets used.

    Sources that publish nothing get a neutral 0.5 rather than 0, otherwise
    ranking would collapse into "which platform reports RSVPs".
    """
    by_source = {}
    for ev in events:
        raw = ev.get("_popularity")
        if isinstance(raw, int) and raw > 0:
            by_source.setdefault(ev.get("source", ""), []).append(raw)

    ladders = {src: sorted(vals) for src, vals in by_source.items()}

    for ev in events:
        raw = ev.get("_popularity")
        ladder = ladders.get(ev.get("source", ""))
        if not isinstance(raw, int) or raw <= 0 or not ladder:
            ev["_pop_score"] = 0.5           # no signal — sit in the middle
            continue
        if len(ladder) == 1:
            ev["_pop_score"] = 0.75          # only datapoint; mildly favor it
            continue
        below = sum(1 for v in ladder if v < raw)
        ev["_pop_score"] = below / (len(ladder) - 1)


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


_TITLE_NOISE = re.compile(
    r"\b(tickets?|presents?|live|official|tour|the|a|an|at|w/|with|feat\.?|"
    r"featuring|dj set|21\+|18\+|free|sold out)\b",
    re.IGNORECASE,
)


def _title_key(title: str) -> str:
    """Normalize a title enough that the same show from two sources collides."""
    t = " ".join(ihtml.unescape((title or "")[:300]).lower().split())
    t = re.split(r"\s+[@|·–—]\s+", t)[0]        # drop "… @ Venue" / "… | Venue"
    t = _TITLE_NOISE.sub(" ", t)
    t = re.sub(r"[^a-z0-9 ]", " ", t)
    return " ".join(t.split())


def _dedupe_events(events: list) -> list:
    """Merge records that describe the same event, keeping the richest one.

    Two events collide when their normalized titles match on the same date. The
    survivor is whichever carries more detail, topped up with any fields the
    other one had and it lacked.
    """
    best = {}
    order = []
    for ev in events:
        title_key = (_title_key(ev.get("title", "")), ev.get("_event_date", ""))
        if not title_key[0]:
            title_key = (ev.get("title", "").lower().strip(), ev.get("_event_date", ""))
        # Same title and date is not enough: "Open Mic Night" at two bars on one
        # night is two events, and merging them put one bar's address, time and
        # pin on the other's card (Nov 15 review). They merge only when their
        # places agree, or one of them names no place.
        slot = 0
        while (title_key, slot) in best and not _places_agree(best[(title_key, slot)], ev):
            slot += 1
        key = (title_key, slot)
        if key not in best:
            best[key] = ev
            order.append(key)
            continue

        incumbent = best[key]
        winner, loser = (
            (ev, incumbent)
            if _keep_rank(ev) > _keep_rank(incumbent)
            else (incumbent, ev)
        )
        # Backfill anything the winner is missing from the record it displaced.
        for field in ("image_url", "url", "venue", "address", "time", "zip_code"):
            if not winner.get(field) and loser.get(field):
                winner[field] = loser[field]
        # A point moves as a pair: one listing's latitude with another's
        # longitude is a place neither named.
        if winner.get("lat") is None and loser.get("lat") is not None:
            winner["lat"], winner["lon"] = loser.get("lat"), loser.get("lon")
        if len((loser.get("description") or "")) > len((winner.get("description") or "")):
            winner["description"] = loser["description"]
        if winner.get("price") in (None, "", "Unknown") and loser.get("price") not in (None, "", "Unknown"):
            winner["price"] = loser["price"]
            winner["is_free"] = loser.get("is_free", winner.get("is_free"))
        if loser.get("tickets_sold_out") is True:
            winner["tickets_sold_out"] = True
        _merge_status(winner, loser)
        best[key] = winner

    return _merge_title_prefixes([best[k] for k in order])


def _venue_tokens(venue: str) -> set:
    return {w for w in re.findall(r"[a-z]{4,}", (venue or "").lower())}


# Words half the city's rooms share, so sharing one is not being one place.
_PLACE_WORDS = {w for name, _key in _BOROUGH_NAME_HINTS for w in name.split()}
_COMMON_VENUE_WORDS = frozenset(_PLACE_WORDS | {
    "city", "village", "east", "west", "north", "south", "upper", "lower",
    "comedy", "music", "jazz", "dance", "theater", "theatre", "cinema", "museum", "gallery", "library",
    "club", "hall", "room", "stage", "studio", "studios", "house", "center", "centre", "space", "lounge",
    "cafe", "coffee", "brewery", "brewing", "restaurant", "kitchen", "hotel", "rooftop", "garden", "gardens",
    "park", "plaza", "square", "street", "avenue", "church", "school", "store", "shop", "books", "bookstore",
    "company", "social", "public", "with", "from", "events", "event", "venue",
})


def _venues_agree(a: str, b: str) -> bool:
    """Whether two venue names share a word of their own. "Brooklyn Steel" and
    "Brooklyn Bowl" share only a common one; a name made of nothing else
    ("The Comedy Club") agrees when one holds all of the other."""
    ta, tb = _venue_tokens(a), _venue_tokens(b)
    if not ta or not tb:
        return False
    own_a, own_b = ta - _COMMON_VENUE_WORDS, tb - _COMMON_VENUE_WORDS
    if own_a and own_b:
        return bool(own_a & own_b)
    return ta <= tb or tb <= ta


def _places_agree(a: dict, b: dict) -> bool:
    """Whether two listings can be at one place: either names none, the
    addresses (or venue names) reduce to the same key, or the venue names
    share a word of their own."""
    pa, pb = _place_key(a), _place_key(b)
    if not pa or not pb or pa == pb:
        return True
    sa, sb = _street_key(a.get("address")), _street_key(b.get("address"))
    if sa and sb:
        return sa == sb
    return _venues_agree(a.get("venue"), b.get("venue"))


def _merge_title_prefixes(events: list) -> list:
    """Second pass for the same event listed under differently-worded titles —
    e.g. "Sammy Virji" on one source and "Sammy Virji North America Tour 2026"
    on another. Deliberately conservative: same date, one title a prefix of the
    other, and venues that actually corroborate each other.
    """
    keyed = [(_title_key(ev.get("title", "")), ev) for ev in events]
    dropped = set()

    for i, (key_a, ev_a) in enumerate(keyed):
        if id(ev_a) in dropped or len(key_a) < 10:
            continue
        for j in range(i + 1, len(keyed)):
            key_b, ev_b = keyed[j]
            if id(ev_b) in dropped or len(key_b) < 10:
                continue
            if ev_a.get("_event_date") != ev_b.get("_event_date"):
                continue

            short, long_ = (key_a, key_b) if len(key_a) <= len(key_b) else (key_b, key_a)
            if not long_.startswith(short + " "):
                continue

            # Require the venues to agree before collapsing two distinct titles.
            ta, tb = _venue_tokens(ev_a.get("venue")), _venue_tokens(ev_b.get("venue"))
            if ta and tb and not _venues_agree(ev_a.get("venue"), ev_b.get("venue")):
                continue

            winner, loser = (
                (ev_a, ev_b)
                if _keep_rank(ev_a) >= _keep_rank(ev_b)
                else (ev_b, ev_a)
            )
            for field in ("image_url", "url", "venue", "address", "time", "zip_code"):
                if not winner.get(field) and loser.get(field):
                    winner[field] = loser[field]
            if winner.get("price") in (None, "", "Unknown") and loser.get("price") not in (None, "", "Unknown"):
                winner["price"] = loser["price"]
                winner["is_free"] = loser.get("is_free", winner.get("is_free"))
            if loser.get("tickets_sold_out") is True:
                winner["tickets_sold_out"] = True
            _merge_status(winner, loser)
            dropped.add(id(loser))

    return _merge_same_bill([ev for ev in events if id(ev) not in dropped])


_VENUE_NOISE = re.compile(
    r"\b(the|at|bar|club|lounge|rooftop|hotel|nyc|brooklyn|ny|usa|venue|hall|room)\b",
    re.IGNORECASE,
)


def _venue_key(venue: str) -> str:
    v = re.sub(r"[^a-z0-9 ]", " ", (venue or "").lower())
    v = _VENUE_NOISE.sub(" ", v)
    return " ".join(v.split())


# Street-type suffixes, dropped so "96 Wythe Ave" and "96 Wythe Avenue" are one
# place. Only the suffix — the *name* is what identifies the street.
_STREET_TYPE = re.compile(
    r"^(street|st|avenue|ave|av|road|rd|boulevard|blvd|place|pl|drive|dr|lane|ln|"
    r"court|ct|parkway|pkwy|square|sq|terrace|ter|way|highway|hwy|plaza|circle|cir)$"
)


def _street_key(address: str) -> str:
    """A street address reduced to number + street name, or "" if there is none.

    "880 Flushing Avenue, Brooklyn, NY 11206" -> "880 flushing"

    This is the strongest identity signal available for a place, and much
    stronger than the venue *name*: ten Eventbrite listings for one party wrote
    the venue identically, but across sources the same building arrives as
    "Arlo Hotel Williamsburg" and "Rooftop at Arlo Williamsburg" while the
    address is "96 Wythe Ave" both times.

    Only the part before the first comma is read — everything after it is
    borough, state and zip, which are the same for half of Brooklyn. A leading
    house number is required: without one this is a neighborhood or a park
    name, which identifies an area rather than an address, and "Prospect Park"
    would collapse every event in it into one card.
    """
    first = (address or "").split(",")[0]
    words = re.sub(r"[^a-z0-9 ]", " ", first.lower()).split()
    if len(words) < 2 or not words[0].isdigit():
        return ""
    out = [words[0]]
    for word in words[1:]:
        if _STREET_TYPE.match(word):
            break                      # the suffix and anything after it
        out.append(word)
    return " ".join(out) if len(out) > 1 else ""


def _place_key(ev: dict) -> str:
    """Where an event is, preferring the address over the venue name."""
    return _street_key(ev.get("address")) or _venue_key(ev.get("venue"))


# How many other titles a merged card lists before it starts counting instead.
_LINEUP_SHOWN = 4


# A place named only this way is an area or nothing at all: two events "at" one
# are not at one place.
_VAGUE_VENUE_RE = re.compile(
    r"^(?:see listing|tba|tbd|to be announced|various.*|multiple.*|online.*|virtual.*|location.*|secret.*|"
    r"new york.*|{})$|\b(?:park|beach|waterfront)$".format(
        "|".join(re.escape(name) for name, _key in _BOROUGH_NAME_HINTS)), re.I)
_GENERIC_TITLE_WORDS = _PLACE_WORDS | set(
    "and with for from nyc show shows night nights day party presents event events "
    "music comedy film films movie screening class workshop tour open early late vol part series special free "
    "january february march april may june july august september october november december "
    "monday tuesday wednesday thursday friday saturday sunday".split())


def _title_words(ev: dict) -> set:
    # All of it: `_title_key` stops at the first "|" or ":", and a second
    # listing is often named for the part after one.
    return {w for w in re.findall(r"\w+", ihtml.unescape((ev.get("title") or "")[:300]).lower())
            if len(w) > 2 and not w.isdigit() and w not in _GENERIC_TITLE_WORDS}


def _one_bill(a: dict, b: dict) -> bool:
    """Whether two listings at one named place and time, with no street address
    to go by, are one event. Two sources wording one show differently are. One
    source listing two is a bill when both are music (a gig's acts); otherwise
    it is two things on at once (a cinema's eight screenings were one card)."""
    if a.get("source") != b.get("source") or a.get("category") == b.get("category") == "Music":
        return True
    return bool(_title_words(a) & _title_words(b))


def _bills(group: list) -> list:
    """A venue-and-time group split into the events it really holds."""
    if len(group) < 2 or any(_street_key(ev.get("address")) for ev in group):
        return [group]
    bills = []
    # Each source against itself first, so another source's one listing cannot
    # tie a cinema's whole evening together.
    for source in dict.fromkeys(ev.get("source") for ev in group):
        own = []
        for ev in (e for e in group if e.get("source") == source):
            joined = [b for b in own if any(_one_bill(ev, other) for other in b)]
            own = [b for b in own if b not in joined] + [[e for b in joined for e in b] + [ev]]
        if not bills:
            bills = own
            continue
        alone = len(bills) == 1 and len(own) == 1
        for bill in own:
            words = set().union(*map(_title_words, bill))
            home = next((b for b in bills if alone or words & set().union(*map(_title_words, b))), None)
            if home is None:
                bills.append(bill)
            else:
                home.extend(bill)
    return bills


def _merge_same_bill(events: list) -> list:
    """Collapse several acts on one bill into a single card.

    A gig with three performers is listed by Do NYC as three separate events at
    the same venue and start time, which reads as duplicates. Grouping on
    venue + date + start time also catches the same show described differently by
    two sources ("Metric @ Brooklyn Paramount" vs "ALL THE FEELINGS TOUR with
    METRIC…"), which title matching alone misses.
    """
    groups = {}
    order = []
    passthrough = []

    for ev in events:
        venue = (ev.get("venue") or "").strip()
        pkey  = _place_key(ev)
        start = _start_minutes(ev)
        # A subreddit is not a venue, and "all day" is not a start time — both
        # would group unrelated things together.
        if (not pkey or venue.lower().startswith("r/") or start > 24 * 60
                or (not _street_key(ev.get("address")) and _VAGUE_VENUE_RE.search(venue))):
            passthrough.append(ev)
            continue
        # Deliberately *not* keyed on category.
        #
        # Category is a guess — `_guess_category` reads the title — and two
        # listings for one party get guessed differently: ten Eventbrite
        # listings for the same Labor Day event at MAMATACO came back as seven
        # "Food" and three "Music", so they formed two groups that could never
        # see each other. Where and when are facts; what kind of thing it is
        # is an opinion, and an opinion has no business in an identity key.
        key = (pkey, ev.get("_event_date", ""), start)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(ev)

    merged = []
    for bill in (b for key in order for b in _bills(groups[key])):
        # Every bill merges now, however large.
        #
        # This used to pass a bill of more than six through untouched, on the
        # theory that it was a venue with several rooms rather than one event.
        # The effect was the exact opposite of what was wanted: a promoter
        # posting the same party ten times under ten titles — which is the
        # worst duplication this app sees, and the case a reader most needs
        # collapsed — sailed straight past the guard *because* there were so
        # many. Seven cards for one party on one screen.
        #
        # The size is handled where it belongs, in what gets displayed: the
        # line-up is capped below, so a group of ten reads as one card and a
        # count rather than a wall of near-identical titles.
        if len(bill) == 1:
            merged.extend(bill)
            continue

        bill.sort(key=lambda e: (*_keep_rank(e), len(e.get("title", ""))), reverse=True)
        primary, others = bill[0], bill[1:]

        primary_words = set(_title_key(primary.get("title", "")).split())
        lineup = []
        for other in others:
            for field in ("image_url", "url", "address", "zip_code", "neighborhood"):
                if not primary.get(field) and other.get(field):
                    primary[field] = other[field]
            if len((other.get("description") or "")) > len((primary.get("description") or "")):
                primary["description"] = other["description"]
            if primary.get("price") in (None, "", "Unknown") and other.get("price") not in (None, "", "Unknown"):
                primary["price"] = other["price"]
                primary["is_free"] = other.get("is_free", primary.get("is_free"))
            if other.get("tickets_sold_out") is True:
                primary["tickets_sold_out"] = True
            _merge_status(primary, other)

            # Only list an act whose name isn't already covered by the headline —
            # otherwise "Metric" appears twice under a title that already says it.
            other_words = set(_title_key(other.get("title", "")).split())
            title = (other.get("title") or "").strip()
            if title and other_words and not other_words.issubset(primary_words):
                if title not in lineup:
                    lineup.append(title)

        # If a line-up entry actually contains the headline act, the two are the
        # same show named differently by two sources rather than a shared bill.
        # Promote the fuller name and drop the terse one instead of listing both.
        for candidate in list(lineup):
            cand_words = set(_title_key(candidate).split())
            if primary_words and primary_words < cand_words:
                primary["title"] = candidate
                primary_words = cand_words
                lineup.remove(candidate)

        # A handful of names is useful; eleven is a wall. Past the cap the rest
        # become a count, which is the honest summary of "a promoter listed this
        # nine more times".
        if len(lineup) > _LINEUP_SHOWN:
            extra = len(lineup) - _LINEUP_SHOWN
            lineup = lineup[:_LINEUP_SHOWN] + [
                "and {} more listing{}".format(extra, "" if extra == 1 else "s")
            ]

        if lineup:
            primary["lineup"] = lineup
        else:
            primary.pop("lineup", None)
        merged.append(primary)

    return merged + passthrough


# ── Result cache ──────────────────────────────────────────────────────────────
# Event listings don't change minute to minute, so a short TTL makes repeat
# searches instant and costs nothing. With several people using one deployment
# this is also the main thing keeping outbound request volume down: two users
# asking for the same neighborhood and day share one set of upstream fetches.
_CACHE_TTL_SECONDS = CACHE_TTL
_cache = {}
_cache_lock = threading.Lock()

# One search makes ~20 outbound requests. Several at once would multiply that
# into hundreds of connections from a single IP, which is how you get
# rate-limited or blocked by Reddit, Dice and Meetup. Cap how many searches may
# be in flight at once.
#
# An asyncio semaphore, not a threading one. That is not a tidy-up: a
# `threading.BoundedSemaphore` acquired inside a coroutine blocks the *event
# loop* while it waits, so the fourth concurrent search would stall every other
# request in the process — including, after Phase 4, dining's. The whole point
# of the async conversion is that waiting yields.
#
# Built lazily per running loop for the same reason `core/fetch.py` does it: on
# Python 3.9 an `asyncio.Semaphore` binds to a loop at construction, and this
# module is imported long before one exists.
#
# One per loop, kept side by side: the scheduler's jobs run on loops of their
# own, and a single slot rebuilt whenever the loop changed handed the main
# loop a fresh semaphore each time a job ran, so the cap stopped holding.
_search_slot_state: dict = {}


def _search_slots():
    loop = asyncio.get_running_loop()
    for other in [lp for lp in _search_slot_state if lp.is_closed()]:
        _search_slot_state.pop(other, None)
    sem = _search_slot_state.get(loop)
    if sem is None:
        sem = _search_slot_state[loop] = asyncio.Semaphore(MAX_CONCURRENT)
    return sem

# One pooled async client for every outbound scrape, replacing the per-call
# connections `requests` opened and dropped. Module-level on purpose: the
# connection pool is most of what the conversion buys, and rebuilding it per
# search would throw that away. Constructing it here touches no event loop —
# `core/fetch.py` builds its per-host semaphores on first use, in whichever loop
# is running.
#
# Timeouts stay per call. These sources disagree by an order of magnitude about
# what "slow" means — the Dice sitemap is 6MB and gets 25s, Luma's JSON gets 12 —
# and flattening them here would either give up on the slow ones or wait on the
# fast ones.
# While the follows harvest runs a source, the requests it makes that fail
# are noted here. Nearly every fetcher catches its own errors and returns [],
# so without this a refused source read as an empty date, and the date was
# marked seen for a follow that never heard from that source (Nov 15 review).
_fetch_failures: "contextvars.ContextVar[Optional[list]]" = contextvars.ContextVar(
    "city_fetch_failures", default=None)


def _note_fetch_failure(url: str, what) -> None:
    bucket = _fetch_failures.get()
    if bucket is not None:
        bucket.append("{} {}".format(what, url[:120]))


class _CityFetcher(corefetch.AsyncFetcher):
    async def request(self, method, url, **kwargs):
        try:
            resp = await super().request(method, url, **kwargs)
        except Exception as exc:
            _note_fetch_failure(url, type(exc).__name__)
            raise
        # A 404 is an answer (a page past the end of a listing), not a refusal.
        if resp.status_code >= 400 and resp.status_code != 404:
            _note_fetch_failure(url, resp.status_code)
        return resp


# A scheduler job (the probe, the follows harvest, the roundup) runs on an
# event loop of its own through `run_job`, and gets a client of its own there:
# the shared client's pooled connections belong to the loop that opened them,
# so one used from a second loop failed with "attached to a different loop"
# and the fetcher's own `except` turned it into a zero (Nov 15 review).
_job_http: "contextvars.ContextVar[Optional[corefetch.AsyncFetcher]]" = contextvars.ContextVar(
    "city_job_http", default=None)


class _HttpForThisLoop:
    """`_http`: the job's client while a job runs, else the shared one."""

    def __init__(self, shared):
        self._shared = shared

    def __getattr__(self, name):
        return getattr(_job_http.get() or self._shared, name)


_http = _HttpForThisLoop(_CityFetcher(per_host=6))


def run_job(make_coro):
    """`asyncio.run` for a scheduler thread, with a client made, used and
    closed on that loop."""
    async def main():
        own = _CityFetcher(per_host=6)
        token = _job_http.set(own)
        try:
            return await make_coro()
        finally:
            _job_http.reset(token)
            await own.aclose()
    return asyncio.run(main())

# Crude per-IP rate limit. Cloudflare Access already gates who reaches the app,
# so this is about preventing accidental hammering rather than hostile traffic.
_rate_hits = {}
_rate_lock = threading.Lock()


def _rate_limited(ip: str) -> bool:
    now = _time.time()
    with _rate_lock:
        hits = [t for t in _rate_hits.get(ip, []) if now - t < RATE_LIMIT_WINDOW]
        if len(hits) >= RATE_LIMIT_MAX:
            _rate_hits[ip] = hits
            return True
        hits.append(now)
        _rate_hits[ip] = hits
        if len(_rate_hits) > 512:                      # bound the bookkeeping
            for stale in [k for k, v in _rate_hits.items() if not v or now - max(v) > RATE_LIMIT_WINDOW]:
                _rate_hits.pop(stale, None)
        return False


def _client_ip(request: "Request") -> str:
    """The caller's address, preferring what Cloudflare says it is.

    Takes the request rather than reading a thread-local: these helpers used
    Flask's request global, which has no equivalent under ASGI — a coroutine can
    be suspended and resumed on a different task, so there is no "current
    request" to look up. Passing it explicitly is the conversion, and it is also
    what makes these testable without a client.
    """
    headers = request.headers
    fwd = headers.get("Cf-Connecting-Ip") or headers.get("X-Forwarded-For", "")
    if fwd:
        return fwd.split(",")[0].strip()
    return (request.client.host if request.client else None) or "unknown"


# How old a cached answer may be and still be *served* while a fresh one is
# fetched behind it. Past this it is not shown at all — last night's listings
# are worse than a wait.
_STALE_MAX_SECONDS = _env_int("CACHE_STALE_MAX_SECONDS", 6 * 3600)

# Keys with a refresh already in flight, so ten page-loads inside one stale
# window produce one harvest rather than ten.
_refreshing = set()
_refresh_tasks = set()


# Harvests a reader is waiting on, by cache key: a second identical search
# waits for the first one's answer instead of asking every source again.
_harvests = {}


def _cache_peek(key):
    """(payload, age in seconds), or (None, None). Never evicts."""
    with _cache_lock:
        hit = _cache.get(key)
        if not hit:
            return None, None
        stored_at, payload = hit
        return payload, _time.time() - stored_at


def _cache_get(key):
    with _cache_lock:
        hit = _cache.get(key)
        if not hit:
            return None
        stored_at, payload = hit
        if _time.time() - stored_at > _CACHE_TTL_SECONDS:
            _cache.pop(key, None)
            return None
        return payload


def _cache_put(key, payload):
    with _cache_lock:
        _cache[key] = (_time.time(), payload)
        if len(_cache) > 64:          # bounded; drop the oldest entries
            for stale in sorted(_cache, key=lambda k: _cache[k][0])[:16]:
                _cache.pop(stale, None)


# ── Source health ─────────────────────────────────────────────────────────────
# Ten scrapers against sites that change without warning, and every fetcher fails
# silently by design — which is right for resilience and useless for maintenance,
# because a dead source looks exactly like a quiet Tuesday. Recording what each
# one returned turns that into something checkable.

HEALTH_DB = os.environ.get("HEALTH_DB") or os.path.join(
    os.path.dirname(DIGEST_ROOT.rstrip("/")) or ".", "source_health.db"
)
# Below this many recorded runs a source is reported as unknown rather than
# broken — otherwise a fresh deployment flags everything on its first search.
HEALTH_MIN_RUNS = _env_int("HEALTH_MIN_RUNS", 5)

# Only searches this close to today count toward health. Several sources cover
# a limited window by design — Luma's feed is proximity-sorted and thins out
# after about three weeks, the Parks RSS runs a fortnight ahead — so a September
# search legitimately returns nothing from them. Recording those would report
# perfectly healthy scrapers as dead.
HEALTH_MAX_DATE_OFFSET_DAYS = _env_int("HEALTH_MAX_DATE_OFFSET_DAYS", 14)

_health_lock = threading.Lock()
_health_ready = False


def _health_conn():
    """Connection with the schema ensured. Returns None if the path isn't
    writable — health tracking must never be able to break a search."""
    global _health_ready
    try:
        conn = sqlite3.connect(HEALTH_DB, timeout=5)
        if not _health_ready:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS source_runs (
                    ts        REAL    NOT NULL,
                    source    TEXT    NOT NULL,
                    count     INTEGER NOT NULL,
                    date_str  TEXT,
                    weekend   INTEGER
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_runs ON source_runs(source, ts)")
            # What the nightly probe saw beyond the count: how many of a
            # source's events were somewhere else (`off_city`), and whether
            # the fetch itself failed.
            conn.execute("""
                CREATE TABLE IF NOT EXISTS source_probes (
                    ts        REAL    NOT NULL,
                    source    TEXT    NOT NULL,
                    count     INTEGER NOT NULL,
                    off_city  INTEGER NOT NULL DEFAULT 0,
                    error     TEXT
                )
            """)
            conn.commit()
            _health_ready = True
        return conn
    except Exception as exc:
        print(f"[health] unavailable ({exc})")
        return None


def _record_source_counts(counts: dict, date_str: str, is_weekend: bool) -> None:
    # A far-future search is not a fair test of whether a scraper works.
    try:
        target = datetime.strptime(date_str, "%Y-%m-%d").date()
        offset = (target - datetime.now(NYC_TZ).date()).days
        if offset < 0 or offset > HEALTH_MAX_DATE_OFFSET_DAYS:
            return
    except Exception:
        return

    now = _time.time()
    rows = [(now, src, int(n), date_str, 1 if is_weekend else 0) for src, n in counts.items()]
    if not rows:
        return
    with _health_lock:
        conn = _health_conn()
        if not conn:
            return
        try:
            conn.executemany(
                "INSERT INTO source_runs (ts, source, count, date_str, weekend) "
                "VALUES (?, ?, ?, ?, ?)", rows,
            )
            # Keep the table small; 30 days is plenty to spot a trend.
            conn.execute("DELETE FROM source_runs WHERE ts < ?", (now - 30 * 86400,))
            conn.commit()
        except Exception as exc:
            print(f"[health] write failed: {exc}")
        finally:
            conn.close()


def _median(values: list) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[mid])
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def source_health(recent_hours: int = 24, baseline_days: int = 14) -> dict:
    """Per-source yield now against its own recent history.

    Compares each source to itself rather than to the others, because their
    normal volumes differ by an order of magnitude — 25 permit rows and 2 Meetup
    events are both healthy.
    """
    conn = _health_conn()
    if not conn:
        return {"success": False, "error": "health database unavailable"}

    now = _time.time()
    recent_from = now - recent_hours * 3600
    base_from = now - baseline_days * 86400
    try:
        # One-day runs only. A weekend search asks four days and the nightly
        # probe one, so mixing them inflated the baseline and a normal night
        # read "degraded" (Nov 15 review).
        rows = conn.execute(
            "SELECT source, count, ts FROM source_runs WHERE ts >= ? AND COALESCE(weekend, 0) = 0",
            (base_from,),
        ).fetchall()
    except Exception as exc:
        conn.close()
        return {"success": False, "error": str(exc)}
    conn.close()

    # The two windows do not overlap. They used to: every row went into the
    # baseline and the recent ones went into both, so a source was partly
    # compared against itself. With the defaults that is a 24-hour slice of a
    # 14-day baseline and barely matters — but the route accepts hours up to
    # 720 and days up to 90, so `?hours=720&days=14` made the two sets
    # identical, every median equal to itself, and every source "ok" including
    # a dead one.
    recent, baseline, last_seen = {}, {}, {}
    for src, count, ts in rows:
        if ts >= recent_from:
            recent.setdefault(src, []).append(count)
        else:
            baseline.setdefault(src, []).append(count)
        if count > 0:
            last_seen[src] = max(last_seen.get(src, 0), ts)

    probes = _latest_probes(since=base_from)

    report = []
    # A retired source's old rows would read as silent until they age out.
    for src in sorted((set(baseline) | set(recent)) - RETIRED_SOURCES):
        r_vals = recent.get(src, [])
        b_vals = baseline.get(src, [])
        r_med, b_med = _median(r_vals), _median(b_vals)

        # A handful of samples cannot distinguish a dead scraper from a quiet
        # day, and several sources legitimately return nothing some days. Say so
        # rather than raising an alarm on a fresh install.
        if len(b_vals) < HEALTH_MIN_RUNS:
            # Also what a recent window wider than the baseline produces: there
            # is no earlier period to compare against, and saying so is better
            # than comparing a set to itself and calling the result healthy.
            status = "not enough history"
        elif not r_vals:
            status = "no recent runs"
        elif src not in last_seen:
            # Not one non-zero row anywhere in the window. Checked before the
            # medians, because a source silent for most of the baseline drags
            # its own median to zero and the old order then reported years of
            # working history as "never returned anything".
            status = "never returned anything"
        elif r_med == 0:
            status = "silent"                      # was producing, now zero
        elif b_med == 0:
            status = "ok"                          # was silent, producing again
        elif r_med < b_med * 0.5:
            status = "degraded"                    # less than half its usual
        else:
            status = "ok"
        probe = probes.get(src)
        if (status in ("ok", "degraded", "not enough history") and probe and probe["count"]
                and probe["off_city"] >= max(1, probe["count"] * PROBE_OFF_CITY_SHARE)):
            # Producing, but somewhere else: Resident Advisor's area filter
            # once returned London and Detroit, and a count alone read as fine.
            status = "off-city"

        report.append({
            "source": src,
            "status": status,
            "recent_median": round(r_med, 1),
            "baseline_median": round(b_med, 1),
            "recent_runs": len(r_vals),
            "baseline_runs": len(b_vals),
            "last_nonzero": (
                datetime.fromtimestamp(last_seen[src], NYC_TZ).isoformat(timespec="seconds")
                if src in last_seen else None
            ),
            "last_probe": probe,
        })

    # "No recent runs" is not health, it is the absence of a measurement. It
    # was reported as healthy, so on a week nobody searched, every source
    # (Do NYC dead for a fortnight among them) read as fine and the 09:10
    # alert could never fire. A source the nightly probe asks is expected to
    # have a run every day; one asked only by a search (the skint, the local
    # blogs, which cost a model call) is shown as not checked but not accused.
    def stale(r):
        return r["status"] == "no recent runs" and r["source"] in PROBED_SOURCES

    unhealthy = [r for r in report
                 if r["status"] in ("silent", "degraded", "never returned anything", "off-city") or stale(r)]
    measured = [r for r in report if r["recent_runs"]]
    not_measured = not measured
    note = ""
    if not_measured:
        note = ("No source has been asked in the last {} hours, so there is nothing to judge: "
                "the nightly probe has not run.".format(recent_hours)
                if report else "No source has ever been recorded, so there is nothing to judge yet.")
    return {
        "success": True,
        "window": {"recent_hours": recent_hours, "baseline_days": baseline_days},
        # Unknown is not healthy: no data reads as a problem, never as fine.
        "healthy": not unhealthy and not not_measured,
        "stale": not_measured,
        "note": note,
        "needs_attention": [r["source"] for r in unhealthy],
        "sources": report,
    }


def _latest_probes(since: float) -> dict:
    """The latest probe row per source since `since`: {source: {count, off_city, error, at}}."""
    conn = _health_conn()
    if not conn:
        return {}
    try:
        rows = conn.execute(
            "SELECT source, count, off_city, error, ts FROM source_probes WHERE ts >= ? ORDER BY ts",
            (since,)).fetchall()
    except Exception:
        return {}
    finally:
        conn.close()
    out = {}
    for src, count, off_city, error, ts in rows:
        out[src] = {"count": count, "off_city": off_city, "error": error,
                    "at": datetime.fromtimestamp(ts, NYC_TZ).isoformat(timespec="seconds")}
    return out


# ── The nightly probe ─────────────────────────────────────────────────────────
# Health judges runs, and since opening the tab stopped searching (2026-11-06)
# there were only a handful a week: seven in thirty days. So health had nothing
# to judge and Do NYC sat at zero from Oct 29 with nothing saying so. The probe
# asks every source that costs no model call for tomorrow, once a night, and
# records what came back exactly as a search does, so the 09:10 check always
# has a fresh run per source. The skint and the local blogs are left out: they
# spend the model budget, and a probe must cost nothing but a few requests.

# The labels the probe asks (from `_source_jobs`); the others are model-backed.
PROBE_SKIPPED = {"the skint", LOCAL_BLOGS_LABEL}
PROBED_SOURCES = {
    "Eventbrite", "NYC Events", "NYC Parks", "Resident Advisor", "Luma",
    "Meetup", "Do NYC", "Dice.fm", "Songkick", "Ticketmaster",
}
# A source whose events are at least this share somewhere outside the
# searched boroughs is producing the wrong city, not producing.
PROBE_OFF_CITY_SHARE = 0.25


def _is_off_city(ev: dict) -> bool:
    """Whether an event is placeably outside the boroughs being searched.

    An event with no address is not counted (plenty are "TBA"); one whose
    address or zip puts it in another borough, or names a place with no New
    York in it at all, is."""
    address = (ev.get("address") or "").strip()
    zip_code = (ev.get("zip_code") or "").strip()
    if not address and not zip_code:
        return False
    borough = _borough_of(address, zip_code)
    if borough:
        return borough not in _active_boroughs()
    low = address.lower()
    return not any(word in low for word in ("new york", ", ny", " ny ", "nyc"))


async def probe_sources(date_str: Optional[str] = None) -> dict:
    """Ask each no-model source for one day and record what it returned.

    Returns {label: {"count", "off_city", "error"}}. Every count is written to
    `source_runs` as a search's would be, and the detail to `source_probes`.
    A source that raises is recorded as zero with its error: to the probe a
    fetch that fails and a fetch that finds nothing are both a source not
    producing, and saying which is what the error column is for.
    """
    day = date_str or (_today() + timedelta(days=1)).isoformat()
    tm_key = _ticketmaster_key()
    jobs = [job for job in _source_jobs(day, False, "", tm_key) if job[0] not in PROBE_SKIPPED]
    if not tm_key:
        jobs = [job for job in jobs if job[0] != "Ticketmaster"]      # not configured: not asked
    if not _meetup_configured():
        jobs = [job for job in jobs if job[0] != "Meetup"]

    errors = {}

    def report(label, exc):
        errors[label] = "gave up after {:.0f}s".format(SOURCE_TIMEOUT_SECONDS) \
            if isinstance(exc, asyncio.TimeoutError) else "{}: {}".format(type(exc).__name__, exc)[:200]

    batches = await corefetch.gather_labeled(jobs, on_error=report, timeout=SOURCE_TIMEOUT_SECONDS)
    results = {}
    for label, _fn, _args in jobs:
        batch = batches.get(label) or []
        results[label] = {
            "count": len(batch),
            "off_city": sum(1 for ev in batch if isinstance(ev, dict) and _is_off_city(ev)),
            "error": errors.get(label),
        }

    _record_source_counts({k: v["count"] for k, v in results.items()}, day, False)
    now = _time.time()
    with _health_lock:
        conn = _health_conn()
        if conn:
            try:
                conn.executemany(
                    "INSERT INTO source_probes (ts, source, count, off_city, error) VALUES (?, ?, ?, ?, ?)",
                    [(now, k, v["count"], v["off_city"], v["error"]) for k, v in results.items()])
                conn.execute("DELETE FROM source_probes WHERE ts < ?", (now - 30 * 86400,))
                conn.commit()
            except Exception as exc:
                print(f"[probe] write failed: {exc}")
            finally:
                conn.close()
    return results


# ── Follows: who announced what (follows.py) ──────────────────────────────────
#
# An artist or a venue a person follows, matched against what the no-model
# ticketed sources list. Two ways in: every fresh search is matched as it
# lands (free: the events are already here), and a nightly look asks the
# music sources for a slice of the weeks ahead, so a show announced for a
# night nobody searched is still found. Only the nightly look marks a date
# seen for a follow and pushes; a search only records.

# The sources whose events are a model's reading of prose.
MODEL_READ_SOURCES = ("the skint", LOCAL_BLOGS_LABEL)
# The sources a show gets announced on; the rest are parks, meetups and blogs.
FOLLOW_SOURCES = ("Resident Advisor", "Dice.fm", "Do NYC", "Songkick", "Ticketmaster")
# Each night asks FOLLOWS_DAYS_PER_NIGHT dates out of the next
# FOLLOWS_WINDOW_DAYS, a different slice each night, so every date in the
# window is asked about once every window/per-night nights (a week, by
# default). Dice reads up to 40 event pages a date, so asking all 56 every
# night would be a couple of thousand requests at dawn.
FOLLOWS_WINDOW_DAYS = max(1, int(_env_float("FOLLOWS_WINDOW_DAYS", 56)))
FOLLOWS_DAYS_PER_NIGHT = max(1, int(_env_float("FOLLOWS_DAYS_PER_NIGHT", 8)))
# More news than this for one person in one night is not that many
# announcements: it is a source coming back from a quiet spell, or a listing
# changing shape, and every show in it was very likely on sale already. It is
# kept as known, not pushed.
FOLLOWS_FLOOD_LIMIT = 30


def _follows_conn():
    return followlib.connect(SAVED_DB)


def _match_follows(events: list) -> None:
    """Record what a fresh search found for anyone's follows. Never raises: a
    search is never worse for a follow."""
    try:
        conn = _follows_conn()
        if conn is None:
            return
        try:
            followlib.match_and_record(conn, events, _today(), window=FOLLOWS_WINDOW_DAYS,
                                       rotation=_follows_rotation())
        finally:
            conn.close()
    except Exception as exc:                      # noqa: BLE001
        print(f"[follows] search match failed: {exc}")


def _follows_rotation() -> int:
    """How many nights it takes to ask about every date in the window once."""
    return -(-FOLLOWS_WINDOW_DAYS // min(FOLLOWS_DAYS_PER_NIGHT, FOLLOWS_WINDOW_DAYS))


def follow_days(today=None) -> list:
    """Tonight's slice of the window: FOLLOWS_DAYS_PER_NIGHT dates, rotating."""
    today = today or _today()
    n = today.toordinal()
    count = min(FOLLOWS_DAYS_PER_NIGHT, FOLLOWS_WINDOW_DAYS)
    offsets = sorted({1 + ((n * count + i) % FOLLOWS_WINDOW_DAYS) for i in range(count)})
    return [(today + timedelta(days=k)).isoformat() for k in offsets]


async def _watched(label, fn, args, report):
    """Run one source, reporting it as failed when a request it made failed,
    even if the fetcher swallowed that and returned what it had."""
    bucket: list = []
    token = _fetch_failures.set(bucket)
    try:
        result = await fn(*args)
    finally:
        _fetch_failures.reset(token)
    if bucket:
        report(label, RuntimeError("{} request(s) failed: {}".format(len(bucket), bucket[0])))
    return result


async def harvest_for_follows(days: Optional[list] = None) -> dict:
    """Ask the music sources about each date in `days` (tonight's slice).

    Returns {"events": [...], "asked": n, "errors": {label: message}}. The same
    `_source_jobs` the search and the probe use, so a source added there and
    named in FOLLOW_SOURCES is asked here too. Nothing is written to source
    health: these are dates weeks out, not the day a search or the probe asks.
    """
    tm_key = _ticketmaster_key()
    events, errors, asked = [], {}, 0
    for day in days if days is not None else follow_days():
        jobs = [job for job in _source_jobs(day, False, "", tm_key) if job[0] in FOLLOW_SOURCES]
        if not tm_key:
            jobs = [job for job in jobs if job[0] != "Ticketmaster"]

        def report(label, exc, day=day):
            errors["{} {}".format(label, day)] = "{}: {}".format(type(exc).__name__, exc)[:200]

        jobs = [(label, _watched, (label, fn, args, report)) for label, fn, args in jobs]
        batches = await corefetch.gather_labeled(jobs, on_error=report, timeout=SOURCE_TIMEOUT_SECONDS)
        asked += len(jobs)
        for label, _fn, _args in jobs:
            for ev in batches.get(label) or []:
                if not isinstance(ev, dict):
                    continue
                if ev.get("time"):
                    ev["time"] = clock.twelve_hour(ev["time"])
                ev.setdefault("_event_date", day)
                ev["event_key"] = _event_key(ev.get("title", ""), ev.get("_event_date", ""), ev.get("venue", ""))
                events.append(ev)
    return {"events": events, "asked": asked, "errors": errors}


# ── Free search orchestrator ──────────────────────────────────────────────────

# ── Telling other sections what we just fetched ──────────────────────────────
#
# city parses hundreds of venues per search and spends no tokens doing it. That
# is useful to dining, whose discovery pipeline pays a model to find restaurant
# names in prose — so a fresh search publishes its events and anything that
# cares can read them.
#
# A plain list of callables rather than an import, because city must not know
# dining exists. `server/main.py` is what connects the two, and only the merged
# app does: standalone, nothing subscribes and nothing changes.
EVENT_LISTENERS: list = []


def _publish_events(events: list, date_str: str) -> None:
    """Hand a completed search to whatever is listening.

    Every listener is wrapped: a subscriber's failure is its own problem and
    must never turn a working search into a 500. This runs after the payload is
    built, and only on a fresh search — a cache hit has already been published.
    """
    for listener in EVENT_LISTENERS:
        try:
            listener(events, date_str)
        except Exception as exc:                  # noqa: BLE001
            print(f"[events] listener {getattr(listener, '__name__', listener)} failed: {exc}")


# The longest any one source may take before the search gives up on it.
#
# There is a hard ceiling above this that is not ours: Cloudflare returns 524 to
# the reader if the origin takes more than 100 seconds, and the whole search has
# to fit inside that. Sources run concurrently, so the search costs roughly the
# slowest one — which makes a per-source deadline the right place to enforce it.
#
# 45 seconds is generous for an HTTP fetch and tight for the skint, which is the
# only source that calls a model and can spend a provider failover getting
# there. Losing it is the correct trade: eleven sources and a page of events
# beats a timeout and none.
SOURCE_TIMEOUT_SECONDS = _env_float("SOURCE_TIMEOUT_SECONDS", 45.0)

# The model call is not the only thing a prose source does: it fetches a feed,
# and for a page-read outlet an article too, before spending a token. Both have
# their own timeouts, so the ladder cannot be given the whole source budget.
LLM_LADDER_HEADROOM_SECONDS = 10.0


def _llm_budget_left(started: float) -> float:
    """What is left of this source's model budget, for the next call.

    `_llm_deadline` is a budget for the *source*, and a prose source makes one
    model call per post — up to three for Local blogs. Handing each call the
    whole budget meant three posts could spend three times it, and that is
    exactly what happened the moment an empty answer started triggering
    failover instead of being accepted:

        [the skint] gave up after 90s
        [Local blogs] gave up after 90s
        RuntimeWarning: The executor did not finishing joining its threads

    Before that change the first `[]` was accepted and the source returned
    nothing, quickly. After it, each post worked down a ladder of nine
    providers, and nine times up to 75 seconds is not a budget anyone set.

    So the budget shrinks as it is spent. A post that burns it leaves nothing
    for the posts after it, which is the right shape: better one extraction
    finished than three killed.
    """
    return max(0.0, _llm_deadline() - (_time.monotonic() - started))


def _llm_deadline() -> float:
    """How long the provider ladder may run inside one source's deadline.

    `core/llm.py`'s own ceiling is 75 seconds, sized for Cloudflare abandoning a
    request at 100 — which is the right number for a whole HTTP request and the
    wrong one inside a source this module has already promised to kill sooner.
    A ladder allowed more time than its caller has is killed mid-failover, and
    that is all `[the skint] gave up after 45s` ever meant: nine providers to
    try, 75 seconds of permission, 45 seconds of actual life.

    Derived rather than configured, so the two numbers cannot drift apart again.
    Raising SOURCE_TIMEOUT_SECONDS now raises this with it.
    """
    return max(10.0, SOURCE_TIMEOUT_SECONDS - LLM_LADDER_HEADROOM_SECONDS)


async def _gather_sources(jobs: list) -> dict:
    """Run every source concurrently; return the batches that succeeded.

    A source that raises is logged and omitted rather than aborting the search —
    one site being down is an ordinary Saturday, and the other ten still have a
    page's worth of events. Note the distinction the caller depends on: a source
    missing from this dict *failed*, while one mapping to `[]` ran and found
    nothing. `raw_source_counts` treats those differently, because a source that
    genuinely had no events is not a broken source.

    A source that runs long is treated the same as one that raises. Without the
    deadline the search is only as fast as its slowest member, and one source
    hanging takes the page down for every other — which is exactly what happened
    when the skint started making real model calls.
    """
    def report(label, exc):
        if isinstance(exc, asyncio.TimeoutError):
            print(f"[{label}] gave up after {SOURCE_TIMEOUT_SECONDS:.0f}s")
        else:
            print(f"[{label}] fetch failed: {exc}")

    return await corefetch.gather_labeled(
        jobs, on_error=report, timeout=SOURCE_TIMEOUT_SECONDS
    )


def _start_refresh(cache_key, neighborhood, date_str, is_weekend, tm_key) -> None:
    """Harvest in the background, once per key.

    Without the in-flight set, ten page loads inside one stale window would
    start ten full harvests — the stampede the cache exists to prevent, arriving
    by a different door.
    """
    if cache_key in _refreshing:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return                      # no loop to schedule on; the next request refetches

    _refreshing.add(cache_key)

    async def refresh():
        try:
            await search_events_free(
                neighborhood, date_str, is_weekend=is_weekend, tm_key=tm_key,
                _bypass_cache=True,
            )
        except Exception as exc:
            # A failed background refresh must not become an unhandled task
            # exception, and must not be louder than the stale answer already
            # served: the reader got results either way.
            print(f"[cache] background refresh failed: {type(exc).__name__}: {exc}")
        finally:
            _refreshing.discard(cache_key)

    task = loop.create_task(refresh())
    # Held so the loop cannot garbage-collect a task nobody awaits.
    _refresh_tasks.add(task)
    task.add_done_callback(_refresh_tasks.discard)


def _source_jobs(date_str: str, is_weekend: bool, neighborhood: str = "", tm_key: str = "") -> list:
    """Every source a search asks, as (label, fetcher, args), in merge order.

    One list for the search and for the nightly probe (`probe_sources`), so a
    source added here is probed too."""
    return [
        ("Eventbrite",       _fetch_eventbrite,          (date_str, is_weekend)),
        ("NYC Events",       _fetch_nyc_parks,           (date_str, is_weekend)),
        ("NYC Parks",        _fetch_nyc_parks_programs,  (date_str, is_weekend)),
        ("Resident Advisor", _fetch_ra,                  (date_str, is_weekend)),
        ("Luma",             _fetch_luma,                (date_str, is_weekend)),
        ("Meetup",           _fetch_meetup,              (date_str, is_weekend)),
        ("Do NYC",           _fetch_donyc,               (date_str, is_weekend)),
        ("Dice.fm",          _fetch_dice,                (date_str, is_weekend)),
        ("Songkick",         _fetch_songkick,            (date_str, is_weekend)),
        ("the skint",        _fetch_skint,               (date_str, is_weekend)),
        # After the skint and before the ticketing APIs on purpose. Sources
        # merge in this order and `_dedupe_events` keeps the first of a pair, so
        # position is an editorial choice: a blog listing carries the better
        # neighborhood, a Dice or RA listing the better link and price. For a
        # show that appears in both, the ticketed copy should win.
        #
        # Scoped to the searched borough rather than every enabled one (see
        # `_boroughs_for_search`), because it costs a model call per source.
        (LOCAL_BLOGS_LABEL,  _fetch_local_blogs,         (date_str, is_weekend, neighborhood)),
        ("Ticketmaster",     _fetch_ticketmaster,        (tm_key, date_str, is_weekend)),
    ]


def _cache_key(neighborhood: str, date_str: str, is_weekend: bool, tm_key: str) -> tuple:
    """What a search's answer depends on, and nothing more.

    Keyed on borough rather than neighborhood: most sources are queried
    borough-wide and neighborhood filtering happens in the browser, so two
    neighborhoods on the same day produced all but identical result sets and
    paid for a full ten-source harvest each time.

    But the local blogs are scoped to the searched neighborhood
    (`_boroughs_for_search`), so the outlets they were asked are in the key
    too. Without it a Greenpoint search filled the cache
    with Greenpoint's outlets, and a Park Slope or Upper West Side search on the
    same date was served those for the cache's life (review of 2026-11-20, L5).
    Two neighborhoods that ask the same outlets still share.
    """
    scoped = _boroughs_for_search(neighborhood)
    outlets = _blog_outlets(scoped, neighborhood)[:LOCAL_BLOGS_MAX_SOURCES]
    return (tuple(_active_boroughs()), date_str, bool(is_weekend), bool(tm_key),
            tuple(o.key for o in outlets))


async def search_events_free(
    neighborhood: str, date_str: str, is_weekend: bool = False, tm_key: str = "",
    _bypass_cache: bool = False, _cached_only: bool = False,
) -> dict:
    """Search for events using public sources — no API key required.

    **Seven parameters were removed from here, not deprecated.** `categories`,
    `outdoor_only`, `indoor_only`, `free_only`, `paid_only`, `zip_codes` and
    `time_of_day` were accepted, plumbed through the route, given defaults, and
    read by nothing at all — filtering moved to the browser (`filterEvents` in
    `web/src/sections/city/lib.js`) so a chip could take effect without another
    twenty-source fan-out, and the arguments stayed behind.

    An ignored filter is worse than an absent one: `free_only=True` returned
    every paid event with no error anywhere, and the only way to find that out
    was to read the body. If server-side filtering is ever wanted again it
    should be written deliberately, not inherited from a signature.
    """
    # The label the results are headed with. The fallback used to be
    # `neighborhood + ", Brooklyn, NY"`, which produced a leading comma the
    # moment the client stopped sending a neighborhood — and it stopped when
    # filtering moved to the browser, so the request now asks for the whole
    # borough. It also said Brooklyn regardless of which borough was searched.
    #
    # With more than one borough on, one harvest covers them all (the browser
    # narrows it to the picked one), so naming the first was wrong too: every
    # Manhattan search came back headed "Brooklyn, NY" (Dec 8, 2026).
    _keys = _active_boroughs()
    _scope = _borough_cfg(_keys[0])["label"] if len(_keys) == 1 else "New York"
    if neighborhood:
        neighborhood_full = NEIGHBORHOODS.get(
            neighborhood.lower(), f"{neighborhood}, {_scope}, NY")
    else:
        neighborhood_full = f"{_scope}, NY"

    # The server's key when the browser sends none, which it no longer does.
    tm_key = (tm_key or "").strip() or _ticketmaster_key()
    cache_key = _cache_key(neighborhood, date_str, is_weekend, tm_key)
    if _cached_only:
        # What opening the tab asks (2026-11-06: "didn't run until I
        # told it to"): the answer already here, of any age short of too old,
        # and never a source asked, not even the refresh behind a stale one.
        cached, age = _cache_peek(cache_key)
        if cached is None or age > _STALE_MAX_SECONDS:
            return {"success": True, "data": {"not_searched": True, "events": [],
                                              "neighborhood": neighborhood_full}}
        served = dict(cached)
        served["data"] = dict(cached.get("data") or {})
        if age > _CACHE_TTL_SECONDS:
            served["data"]["stale_seconds"] = int(age)
        served["data"]["refreshing"] = False
        return served
    if not _bypass_cache:
        cached, age = _cache_peek(cache_key)
        if cached is not None and age <= _CACHE_TTL_SECONDS:
            print(f"[cache] hit for {'+'.join(_active_boroughs())} {date_str}")
            return cached
        if cached is not None and age <= _STALE_MAX_SECONDS:
            # Serve what we have and fetch behind it.
            #
            # The TTL is fifteen minutes and a full harvest is twelve sources
            # over the network, so *every* visit outside that window paid the
            # whole wait — which is most visits, because nobody opens this app
            # four times an hour. A scheduled pre-warm would have helped for
            # fifteen minutes a day; this makes only the first search of the
            # day slow and every one after it instant.
            #
            # Bounded by _STALE_MAX_SECONDS because there is an age past which
            # a stale answer is worse than a wait: last night's listings shown
            # as tonight's is a wrong answer, not a fast one.
            print(f"[cache] stale hit ({int(age)}s) for "
                  f"{'+'.join(_active_boroughs())} {date_str}, refreshing behind it")
            _start_refresh(cache_key, neighborhood, date_str, is_weekend, tm_key)
            served = dict(cached)
            # A copy: the cached payload is shared, and marking the original
            # would make every later hit claim to be stale.
            served["data"] = dict(cached.get("data") or {})
            served["data"]["stale_seconds"] = int(age)
            served["data"]["refreshing"] = True
            return served

    running = _harvests.get(cache_key)
    if running is None or running.done() or running.get_loop() is not asyncio.get_running_loop():
        running = asyncio.ensure_future(_harvest(
            cache_key, neighborhood, neighborhood_full, date_str, is_weekend, tm_key, _bypass_cache))
        _harvests[cache_key] = running
        running.add_done_callback(
            lambda task: _harvests.pop(cache_key, None) if _harvests.get(cache_key) is task else None)
    # Shielded: one reader closing the page must not cancel it for the others.
    return await asyncio.shield(running)


async def _harvest(cache_key: tuple, neighborhood: str, neighborhood_full: str, date_str: str,
                   is_weekend: bool, tm_key: str, _bypass_cache: bool) -> dict:
    """Ask every source, and merge, place and cache what they said."""
    previous, previous_age = _cache_peek(cache_key)
    try:
        date_obj = datetime.strptime(date_str, "%Y-%m-%d")
        if is_weekend:
            fri, mon = _weekend_range(date_str)
            date_formatted = (
                f"{fri.strftime('%A, %B %d')} through {mon.strftime('%A, %B %d, %Y')}"
            )
        else:
            date_formatted = date_obj.strftime("%A, %B %d, %Y")
    except Exception:
        date_formatted = date_str

    # Every fetcher is independent network I/O, so run them concurrently —
    # wall time becomes the slowest source rather than the sum of all of them.
    jobs = _source_jobs(date_str, is_weekend, neighborhood, tm_key)

    # A source that was never asked has no yield to record. Writing a zero for
    # one would report "not configured" as "broken", and source_health compares
    # each source to its own history — a run of zeros becomes its baseline.
    _unconfigured = set()
    if not tm_key:
        _unconfigured.add("Ticketmaster")
    if not corellm.LLMConfig.from_env().configured_providers():
        _unconfigured.add("the skint")
        _unconfigured.add(LOCAL_BLOGS_LABEL)
    if not _meetup_configured():
        _unconfigured.add("Meetup")
    raw_source_counts = {
        label: 0 for label, _fn, _args in jobs if label not in _unconfigured
    }
    all_events = []
    async with _search_slots():
        # Someone may have populated the cache while this request queued for a
        # slot — cheaper to serve that than to refetch everything.
        queued_hit = None if _bypass_cache else _cache_get(cache_key)
        if queued_hit is not None:
            print(f"[cache] hit after queue for {'+'.join(_active_boroughs())} {date_str}")
            return queued_hit

        # The whole fan-out on the caller's loop, replacing eleven threads and,
        # briefly, an `asyncio.run` per request. Now that the route is a
        # coroutine this is just an await — which is what lets city share a
        # process with dining without a slow Songkick page stalling its calendar.
        batches = await _gather_sources(jobs)

        # Sources are merged in `jobs` order now, not completion order. That is
        # a real change and a deliberate one: `_dedupe_events` keeps the first of
        # a duplicate pair, so under threads *which* copy survived depended on
        # which site answered first, and two identical searches could return
        # differently-attributed events. It is deterministic now.
        for label, _fn, _args in jobs:
            batch = batches.get(label)
            if batch is None:
                continue
            if label in raw_source_counts:
                raw_source_counts[label] = len(batch)
            if batch:
                all_events.extend(batch)

    # Recorded before filtering: a source that returned rows we then discarded
    # for being the wrong date is working, and should not read as broken.
    try:
        _record_source_counts(raw_source_counts, date_str, is_weekend)
    except Exception as exc:
        print(f"[health] skipped: {exc}")

    # ── Date filter ───────────────────────────────────────────────────────────
    # Build the set of valid YYYY-MM-DD dates for this request
    try:
        if is_weekend:
            fri, mon = _weekend_range(date_str)
            valid_dates = {
                (fri + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(4)
            }
        else:
            valid_dates = {date_str}
    except Exception:
        valid_dates = {date_str}

    date_filtered = []
    for ev in all_events:
        ev_date = ev.get("_event_date", "")
        # If the source gave us a concrete date, enforce it; otherwise pass through
        if ev_date and ev_date not in valid_dates:
            continue
        date_filtered.append(ev)
    all_events = date_filtered

    # Stamp borough and neighborhood centrally rather than in each fetcher, so a
    # source that doesn't know its own location still gets labeled from whatever
    # address text it did provide.
    for ev in all_events:
        # Descriptions are cleaned here rather than in each fetcher. Seven
        # sources build one and only some passed it through the cleaner, so a
        # live day carried tags into 15 of 116 cards. Doing it per-fetcher
        # means every new source has to remember; doing it once here means
        # none of them do.
        ev["description"] = _showable(ev.get("description"))
        bk = _borough_of(ev.get("address", ""), ev.get("zip_code", ""))
        nbs = _neighborhoods_of(
            ev.get("address", ""), ev.get("zip_code", ""), ev.get("venue", "")
        ) or ev.pop("_nb_hint", None) or []
        ev.pop("_nb_hint", None)
        ev["neighborhood_keys"] = nbs       # all candidates, for client filtering
        # A post that named only the neighborhood still says which borough.
        if not bk and len({NEIGHBORHOOD_BOROUGH.get(nb) for nb in nbs}) == 1:
            bk = NEIGHBORHOOD_BOROUGH.get(nbs[0])
        ev["borough"] = _borough_cfg(bk)["label"] if bk else ""
        if nbs:
            cfg = (BOROUGHS.get(bk) or BOROUGHS[DEFAULT_BOROUGH]).get("neighborhoods") or {}
            first = cfg.get(nbs[0]) or {}
            ev["neighborhood"] = first.get("short") or first.get("label") or ""
        else:
            ev["neighborhood"] = ""

    # Every source's clock the app's way: "8 PM", "20:00" and "8pm" all read
    # "8:00pm" (2026-10-29), and the dedupe compares like with like.
    for ev in all_events:
        if ev.get("time"):
            ev["time"] = clock.twelve_hour(ev["time"])

    unique = _dedupe_events(all_events)
    _apply_popularity(unique)
    unique.sort(key=_sort_key)

    # Raw counts are meaningless to the client across sources; the normalized
    # score is what ordering used, and the client re-uses it for "most popular".
    for ev in unique:
        ev["popularity"] = round(ev.pop("_pop_score", 0.5), 3)
        ev.pop("_popularity", None)
        # Stamped here rather than derived in the browser. It is a sha1 of a
        # normalized title, date and venue, and the client needs the *same*
        # answer to know whether a card is already saved — two implementations
        # of one hash is the duplication that was just removed for .ics files,
        # and this one would fail silently by simply never matching.
        ev["event_key"] = _event_key(
            ev.get("title", ""), ev.get("_event_date", ""), ev.get("venue", "")
        )

    count = len(unique)

    # Build summary from post-filter, post-dedup events so counts are accurate
    src_counts = Counter(ev.get("source", "Unknown") for ev in unique)
    final_source_summary = [f"{n} from {s}" for s, n in src_counts.most_common()]

    tips = [
        "Results pulled directly from Luma, Eventbrite, Do NYC, Dice.fm, Resident "
        "Advisor, NYC Parks, Songkick, Meetup, and city open data — "
        "no AI generation.",
        "Add an OpenRouter API key to have AI rank these results and pick out "
        "the highlights — it reorders what's here, it doesn't invent events.",
    ]
    if tm_key:
        tips[0] = tips[0].replace("and city open data", "city open data, and Ticketmaster")
    else:
        tips.append(
            "Add a free Ticketmaster API key (developer.ticketmaster.com) "
            "to include major venue events from Barclays Center, Brooklyn Steel, and more."
        )

    # Sources are searched borough-wide, so name the borough here. Saying
    # "191 events in Greenpoint" when the neighborhood filter then shows 11
    # reads as a bug rather than a filter doing its job.
    # Every active borough, not just the first — "across Brooklyn" was wrong the
    # moment a second was on, and this is the sentence at the top of the screen.
    scope_label = _scope_labels()
    summary = (
        f"Found {count} event{'s' if count != 1 else ''} across {scope_label} "
        f"from {len(final_source_summary)} source{'s' if len(final_source_summary) != 1 else ''} "
        f"({', '.join(final_source_summary)}). "
        f"Pick neighborhoods above to narrow it down."
        if count else
        # The old copy here suggested "enabling AI-powered search with an
        # OpenRouter key", which pointed at the caller-supplied-key path that
        # was deleted with the merge. Nothing to enable now: a genuinely empty
        # day is a day, and a broken scraper is what the health endpoint is for.
        "No events found for this date across "
        f"{len(final_source_summary) or 'any'} source"
        f"{'s' if len(final_source_summary) != 1 else ''}. "
        "Try another day — or check /api/city/health/sources if this looks wrong."
    )

    payload = {
        "success": True,
        "data": {
            "neighborhood": neighborhood_full,
            "date": date_formatted,
            "summary": summary,
            "events": unique,
            "neighborhood_vibe": "",
            "tips": tips,
            # What every source returned, including the zeros.
            #
            # The UI derived its source chips from the events themselves, which
            # cannot show a source that returned nothing — the one case worth
            # seeing. Reddit was 403 for three days and the interface looked
            # identical to a quiet Tuesday; it was found by curling the health
            # endpoint. `unconfigured` is separate on purpose: a source nobody
            # gave a key to has not failed, and reporting it as zero is how
            # "not set up" starts reading as "broken".
            "sources": {
                "counts": raw_source_counts,
                "unconfigured": sorted(_unconfigured),
            },
        },
    }
    if not unique:
        # A dozen sources with nothing between them is an outage far more often
        # than an empty day, and it used to replace a good answer for as long as
        # the cache lives. The last good one stays, marked with its age.
        if previous and (previous.get("data") or {}).get("events") and previous_age <= _STALE_MAX_SECONDS:
            print("[cache] every source came back empty; keeping the last answer")
            return {**previous, "data": {**previous["data"], "stale_seconds": int(previous_age),
                                         "refreshing": False}}
        if any(label not in batches for label in raw_source_counts):
            return payload              # a source failed: ask again next time
    _cache_put(cache_key, payload)
    # A model's reading of prose (the skint, the local blogs) is not a listing:
    # its title, venue and link are whatever the model wrote, so it neither
    # becomes a Date Night candidate nor a follow's "announcement" (Nov 15
    # review). Follows match only the sources the nightly look asks, too, so a
    # search's Eventbrite or Parks rows are not news the baseline never saw.
    _publish_events([e for e in unique if e.get("source") not in MODEL_READ_SOURCES], date_str)
    # A thread: hundreds of follows against hundreds of events held up everyone.
    await asyncio.to_thread(_match_follows, [e for e in unique if e.get("source") in FOLLOW_SOURCES])
    _place_events(unique, look_up=True)
    return payload


# ── AI enrichment (optional key) ──────────────────────────────────────────────



# --- Routes ---

# Every API route hangs off this rather than off `app`, and the `/api` prefix is
# applied when it is included below. That is what lets the merged app in Phase 4
# mount exactly these under `/api/city` without any handler knowing where it
# ended up — the same shape dining and kitchen now use.
#
# `/` and `/healthz` stay on `app`: the first serves the hand-written page that
# the merged frontend replaces, and the second is the container healthcheck,
# which must answer at a fixed path wherever this is mounted.
api_router = APIRouter()

@app.middleware("http")
async def _observe_access(request: Request, call_next):
    """Hand every gateable request to the shared gate, which decides nothing.

    city has no access gate today, so this is pure observation — see
    access_gate.py. Returning None lets the request proceed exactly as before.

    UNOBSERVED_PATHS is skipped. That is not tidiness — it is what makes the
    number mean anything:

      * /healthz is hit by the container healthcheck every 30 seconds from
        127.0.0.1, with no Access token and from an untrusted address. Observing
        it recorded a would-be refusal twice a minute forever.
      * /api/access-shadow is the report itself. Counting a read of the report
        inside the report means the instrument measures itself, and every check
        adds a refusal.

    Either one alone stops would_refuse ever reaching zero, which is the single
    number that gates turning enforcement on.
    """
    if request.url.path not in UNOBSERVED_PATHS:
        access_gate.observe(
            ip=request.client.host if request.client else None,
            token=request.headers.get("Cf-Access-Jwt-Assertion"),
            path=request.url.path,
        )
    # The gate decides nothing while it is in shadow, so the request always
    # proceeds. Under Flask this was `return None`; under ASGI it is calling the
    # next handler, and forgetting to would silently drop every request.
    return await call_next(request)


@api_router.get("/backups")
def get_backups():
    """What has been backed up, and when it last ran.

    city had no backups at all until now, and the saved digests are the one
    thing here a person actually made — everything else can be rebuilt by
    asking the twelve sources again.
    """
    store = backups.store()
    return {
        "directory": store.directory,
        "targets": sorted(store.targets),
        "schedule": backups.describe(),
        "files": [
            {"name": f.name, "target": f.target, "size_bytes": f.size_bytes,
             "created_at": f.created_at.isoformat()}
            for f in store.list()
        ],
    }


@api_router.post("/backups")
def post_backup():
    """Run a backup now. Never 500s on a backup failure — the body says which
    target failed and why, which is more useful than a stack trace."""
    return {"message": backups.run_backup()}


@api_router.get("/access-shadow")
def get_access_shadow():
    """What the shared gate would decide, over real traffic.

    'would_refuse' is the number to read: since city allows everything today,
    each one is a request that works now and would stop working the moment the
    gate is enforced.
    """
    return access_gate.report()


@app.get("/")
def index():
    """The hand-written page, still what production serves.

    It is replaced by `web/`'s React section in Phase 4; until then this route
    is the only reason index.html is still in the repo.
    """
    return FileResponse(os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html"))


@api_router.get("/boroughs")
def get_boroughs():
    """Borough list for the picker, so the UI never hardcodes what's available."""
    return {
        "success": True,
        "default": DEFAULT_BOROUGH,
        "boroughs": [
            {
                "key": key,
                "label": cfg["label"],
                "enabled": key in ENABLED_BOROUGHS,
                "neighborhoods": [
                    {"key": nk, "label": nv.get("short") or nv["label"],
                     "zips": nv.get("zips", [])}
                    for nk, nv in (cfg.get("neighborhoods") or {}).items()
                ],
            }
            for key, cfg in BOROUGHS.items()
        ],
    }

@api_router.get("/sources")
def get_sources(neighborhood: str = ""):
    """Which outlets a search of this neighborhood would read, and what else exists.

    The registry is otherwise invisible: `select()` decides which few of 32
    outlets get a model call, and nothing on screen said which, or why one
    neighborhood's search reads its own paper and another's does not. "Why did
    Bay Ridge find nothing" has an answer and it should be readable.

    `absent` is deliberately included. Half the value of the repository is the
    outlets that are *not* in it with the reason — a feed that returns 200 with
    items 460 days old, a site with no feed at any of four paths — so the next
    person to think of one spends a read here rather than a probe.
    """
    key = (neighborhood or "").strip().lower() or None
    boroughs = _boroughs_for_search(neighborhood)
    selected = _blog_outlets(boroughs, neighborhood)
    would_read = selected[:LOCAL_BLOGS_MAX_SOURCES]

    def describe(source, reading: bool) -> dict:
        return {
            "key": source.key,
            "name": source.name,
            "feed": source.feed,
            "borough": source.borough,
            "neighborhoods": list(source.neighborhoods),
            "tier": source.tier,
            # Why it is or is not read, in the terms the ordering actually uses.
            "covers_this_neighborhood": bool(key and key in source.neighborhoods),
            "reads_from": source.reads_from,
            "body_chars": source.body_chars,
            "probed": source.probed,
            "note": source.note,
            "would_be_read": reading,
        }

    reading_keys = {s.key for s in would_read}
    return {
        "success": True,
        "neighborhood": key,
        "boroughs": boroughs,
        "reads": [describe(s, True) for s in would_read],
        "eligible": [describe(s, s.key in reading_keys) for s in selected],
        "registered": [describe(s, s.key in reading_keys) for s in sources_registry.SOURCES],
        "absent": [{"name": n, "reason": r}
                   for n, r in sorted(sources_registry.KNOWN_ABSENT.items())],
        # The caps, so the count above is explicable rather than mysterious.
        "caps": {
            "sources_per_search": LOCAL_BLOGS_MAX_SOURCES,
            "posts_per_source": LOCAL_BLOGS_MAX_POSTS,
            "per_borough": sources_registry.DEFAULT_PER_BOROUGH,
            "citywide": sources_registry.DEFAULT_CITYWIDE,
            "min_listing_score": LOCAL_BLOGS_MIN_LISTING_SCORE,
        },
    }


@api_router.post("/events")
async def get_events(request: Request):
    # `silent=True` was Flask's way of saying "a malformed body is an empty
    # one". Starlette raises instead, and every field below has a default, so
    # the same behavior is one try/except.
    try:
        data = await request.json()
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    # `cached_only: true` answers from what is already here and asks no
    # source, so it costs nothing and isn't counted as a search.
    cached_only = bool(data.get("cached_only"))
    if not cached_only and _rate_limited(_client_ip(request)):
        return JSONResponse(status_code=429, content={
            "success": False,
            "error": "Too many searches from this connection. Give it a minute and try again.",
        })
    neighborhood = data.get("neighborhood", "williamsburg")
    if not isinstance(neighborhood, str):
        neighborhood = "williamsburg"
    # `_today()`, not `datetime.now()`. Two reasons, and the second is the one
    # that bites: a bare now() is naive *container* local time, so with TZ unset
    # it is UTC — and after 8pm in New York, UTC is already tomorrow, so an
    # evening search with no explicit date silently asks for the wrong day.
    # Compose sets TZ, but nothing makes that a property of the code. _today()
    # is also the seam the replay suite pins, so this line was the one place the
    # clock could not be held still.
    date_str     = data.get("date") or _today().isoformat()
    # Checked here: the single-day path puts the date into NYC Open Data's
    # SoQL filter, so "2026-11-15' OR ..." rewrote it (Nov 15 review).
    if _valid_date(date_str) is None:
        return JSONResponse(status_code=400, content={
            "success": False, "error": "That is not a date (YYYY-MM-DD)."})
    is_weekend   = bool(data.get("is_weekend", False))
    tm_key       = str(data.get("tm_key") or "").strip()
    # `refresh: true` asks the sources again instead of answering from cache.
    #
    # Only a diagnostic wants this. A cached answer is the right one for a
    # reader — it is the same listings, fifteen minutes fresher makes no
    # difference to them — but it is the wrong one for "are the sources
    # working", because a cache hit reports what the sources said earlier and
    # says nothing about whether they would answer now.
    refresh      = bool(data.get("refresh"))
    # Pulling down on NYC Today asks every source again. His always does; hers (2026-11-11) does
    # no more than once a minute, a pull inside it being answered from the cache like any other
    # search, normally, so her screen shows nothing wrong (core/cooldown.py).
    if refresh and not cached_only:
        if coreaccess.is_partner():
            if corecooldown.hold("city-refresh"):
                refresh = False
        else:
            corecooldown.note("city-refresh")
    # `categories`, `outdoor_only`, `indoor_only`, `free_only`, `paid_only`,
    # `zip_codes` and `time_of_day` are still accepted in the body and still
    # ignored — an older client sends them, and unknown keys are simply not
    # read. They were never applied; see search_events_free's docstring.
    borough      = (data.get("borough") or "").strip().lower()

    # A borough that isn't switched on yet is a client/server mismatch, not a
    # silent fallback — say so rather than quietly returning another borough.
    if borough and borough not in ENABLED_BOROUGHS:
        label = BOROUGHS.get(borough, {}).get("label", borough.title())
        return JSONResponse(status_code=400, content={
            "success": False,
            "error": f"{label} isn't available yet — only "
                     f"{', '.join(BOROUGHS[b]['label'] for b in ENABLED_BOROUGHS)} "
                     f"{'is' if len(ENABLED_BOROUGHS) == 1 else 'are'} switched on.",
        })

    # `api_key`, `model` and `ai_mode` used to select between two paths that
    # took a caller-supplied OpenRouter key: one where the model did the
    # finding, one where it ranked what the free sources found. Both were
    # removed when the merge was made permanent — the web client never sent
    # any of the three, so neither path had a live caller, and both used a
    # synchronous client inside a coroutine and spent outside core/budget.py.
    #
    # Ranking is worth rebuilding on core/llm.py, where it would be async and
    # inside the budget, and would need no key from the caller at all. Removing
    # this implementation is not a decision against that feature.
    result = await search_events_free(
        neighborhood, date_str, is_weekend=is_weekend, tm_key=tm_key,
        _bypass_cache=refresh and not cached_only, _cached_only=cached_only,
    )
    # Pins for the map, from the venue table, on every answer (a cached one
    # too: a venue looked up since it was cached has a pin now).
    if isinstance(result, dict):
        _place_events((result.get("data") or {}).get("events") or [])
    return result


# ── Per-user identity ─────────────────────────────────────────────────────────
# There is no login in this app. Behind Cloudflare Access the tunnel supplies a
# verified email, which gives real per-person separation for free. Without it we
# fall back to an anonymous per-browser id so two people on the same LAN still
# don't clobber each other's saved digests.

_ANON_COOKIE = "bk_uid"


def _jwt_subject(token: str) -> str:
    """The `sub` claim from an Access JWT — a stable per-user id independent of
    which identity provider was used.

    The signature is not verified, and deliberately so: this value is only used
    to name a digest directory, and it is read under exactly the same trust
    assumption as the email header beside it — that the request genuinely came
    through the tunnel. Anything able to forge one can forge the other, so
    verifying here would buy nothing while adding a key-fetching dependency.
    Never use this to decide *whether* someone may enter; Access already did.
    """
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)          # restore base64 padding
        claims = json.loads(base64.urlsafe_b64decode(payload).decode("utf-8"))
        sub = str(claims.get("sub") or "").strip()
        return sub
    except Exception:
        return ""


def _current_user_key(request: "Request") -> str:
    """Stable, filesystem-safe id for whoever is making this request.

    Tries the *verified* Access token first (core/access.py checks the
    signature, audience and issuer), then falls back to the header-trusting
    paths below. Same derivation either way, so a user with saved digests keeps
    them whichever path resolves.

    The fallbacks exist only while the shared gate is still in shadow and
    refuses nothing — a request with no token has to resolve to something. They
    go when enforcement lands, along with the anonymous cookie.
    """
    verified = access_gate.verified_user_key(
        ip=request.client.host if request.client else None,
        token=request.headers.get("Cf-Access-Jwt-Assertion"),
    )
    if verified:
        return verified

    if TRUST_CF_ACCESS_HEADER:
        # Email is the friendliest identifier and is what most providers give.
        email = (request.headers.get("Cf-Access-Authenticated-User-Email") or "").strip().lower()
        if email:
            return user_key_for(email)

        # Not every provider exposes one — GitHub accounts can keep their address
        # private. The JWT subject is present regardless, so social logins don't
        # silently fall back to a per-browser cookie and lose their saved digests.
        sub = _jwt_subject(request.headers.get("Cf-Access-Jwt-Assertion") or "")
        if sub:
            return user_key_for(sub)

    existing = request.cookies.get(_ANON_COOKIE, "")
    if re.fullmatch(r"[a-f0-9]{32}", existing or ""):
        return "a_" + existing[:16]
    return ""          # caller mints a new one and sets the cookie


def user_key_for(identity: str) -> str:
    """The digest-folder key for an email or a JWT subject.

    One derivation, written out because it had been written three times: twice
    inline here and once more the moment something without a request needed it.
    A scheduled roundup has no headers to read, and getting this even slightly
    different would write its digests somewhere the screen never looks.
    """
    return "u_" + hashlib.sha256((identity or "").strip().lower().encode()).hexdigest()[:16]


def _user_digest_dir(user_key: str) -> str:
    safe = _digest_folder_name(user_key)
    path = os.path.join(DIGEST_ROOT, safe)
    os.makedirs(path, exist_ok=True)
    return path


def _digest_folder_name(user_key: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_]", "", user_key) or "anon"


def _digest_write_key(request: "Request") -> str:
    """The folder a digest is saved into. Hers is her verified address's. His
    is the one the scheduled roundup writes to (the first allowed Access
    email), whichever way he reached the app; "" only when that is unset, and
    then the old per-request key stands (Nov 15 review: a tailnet browser's
    cookie folder never listed the roundup's digests)."""
    if coreaccess.is_partner():
        return access_gate.user_key_for_email(coreaccess.viewer_email())
    owner = backups._digest_owner()
    if owner != "anon":
        return owner
    return _current_user_key(request)


def _digest_read_dirs(write_key: str) -> list:
    """Every folder this request may read. Hers alone for her; for him, every
    folder that is not hers, as saved events are read."""
    if coreaccess.is_partner():
        return [_user_digest_dir(write_key)] if write_key else []
    dirs = [_user_digest_dir(write_key)] if write_key else []
    hers = {_digest_folder_name(k) for k in access_gate.partner_user_keys()}
    try:
        names = sorted(os.listdir(DIGEST_ROOT))
    except OSError:
        names = []
    for name in names:
        path = os.path.join(DIGEST_ROOT, name)
        if name in hers or not os.path.isdir(path) or path in dirs:
            continue
        dirs.append(path)
    return dirs


def _attach_uid(response, minted: str):
    """Set the anonymous digest cookie on a response, if one was just minted.

    Starlette spells `samesite` lowercase and takes `max_age` the same way Flask
    did, so this is the whole difference between the two frameworks here.
    """
    if minted:
        response.set_cookie(
            _ANON_COOKIE, minted,
            max_age=60 * 60 * 24 * 365, httponly=True, samesite="lax",
            secure=_env_flag("COOKIE_SECURE", False),
        )
    return response


# Shape only. Use `_valid_date` unless a *filename* is what you are building.
#
# This regex has now caused the same fault three times in one day: it accepts
# "2026-13-45", which parses cleanly as (2026, 13, 45) and blows up several
# lines later inside `date(...)` — or, worse, does not blow up and quietly
# stores a date that does not exist. `?start_time=25:99` and
# `?start=2026-13-45` were both unhandled 500s of exactly this shape.
#
# Anything that needs a *date* wants the function below, which answers shape and
# range together so there is no second check to forget.
_SAFE_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _valid_date(value: str):
    """A real calendar date, or None. Never raises."""
    text = str(value or "").strip()
    if not _SAFE_DATE.match(text):
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


def _not_found():
    """One body for every digest miss.

    Deliberately identical whether the caller has no identity, asked for a name
    that is not a digest, or named a file that does not exist — three different
    messages would let an unauthenticated caller probe which digests exist.
    """
    return JSONResponse(status_code=404,
                        content={"success": False, "error": "Digest not found"})


def _write_digest(path, neighborhood, date_str, events, summary="", vibe=""):
    """One digest file, from events somebody already has.

    Split out of the route so a scheduled run can produce the same file. The
    route takes its events from the request body — the browser has already
    searched and the user has already filtered — and a job has to run the
    search itself, which is the only difference between them. Sharing the
    writer means the two cannot drift into producing different documents.
    """
    with open(path, "w") as f:
        f.write(f"# NYC Today — {neighborhood}\n")
        f.write(f"**Date:** {date_str}\n\n")
        if vibe:
            f.write(f"*{vibe}*\n\n")
        if summary:
            f.write(f"{summary}\n\n")
        f.write("---\n\n")
        for event in events:
            if not isinstance(event, dict):
                continue
            f.write(f"## {event.get('emoji', '📍')} {event.get('title', 'Event')}\n")
            f.write(f"**{event.get('category', '')}** | {event.get('venue', '')} | {event.get('time', '')}\n\n")
            f.write(f"{event.get('description', '')}\n\n")
            if event.get("url"):
                f.write(f"🔗 [More info]({event['url']})\n\n")
            f.write("---\n\n")
    return path


@api_router.post("/digest")
async def generate_digest(request: Request):
    """Save the current search results as a digest markdown file."""
    try:
        data = await request.json()
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}

    # Never interpolate raw request input into a path — and never name a file
    # after a day that does not exist.
    date_str = str(data.get("date") or "").strip()
    if _valid_date(date_str) is None:
        date_str = _today().isoformat()

    # The active boroughs rather than the word "Brooklyn", which named the wrong
    # place as soon as a second borough was on. Identical output while Brooklyn is
    # the only one, so existing digest filenames do not move.
    neighborhood = str(data.get("neighborhood") or _scope_labels())[:80]
    all_events   = data.get("events") or []
    if not isinstance(all_events, list):
        all_events = []
    all_events = all_events[:500]
    summary = str(data.get("summary") or "")[:2000]
    vibe    = str(data.get("vibe") or "")[:1000]

    user_key = _digest_write_key(request)
    minted = ""
    if not user_key:
        if coreaccess.is_partner():
            return JSONResponse(status_code=403, content={
                "success": False, "error": "Saving needs a signed-in address."})
        minted = secrets.token_hex(16)
        user_key = "a_" + minted[:16]

    digest_dir = _user_digest_dir(user_key)
    safe_nbhd  = (re.sub(r"[^a-z0-9-]", "", neighborhood.replace(" ", "-").lower())
                  or DEFAULT_BOROUGH)
    digest_filename = f"digest_{date_str}_{safe_nbhd}.md"
    digest_path = os.path.join(digest_dir, digest_filename)

    # Belt and braces: the resolved path must still sit inside this user's dir.
    if os.path.commonpath([os.path.realpath(digest_path), os.path.realpath(digest_dir)]) != os.path.realpath(digest_dir):
        return JSONResponse(status_code=400,
                            content={"success": False, "error": "Invalid digest name"})

    _write_digest(digest_path, neighborhood, date_str, all_events, summary, vibe)

    # Deliberately not returning the server-side absolute path.
    return _attach_uid(JSONResponse({
        "success": True,
        "filename": digest_filename,
        "event_count": len(all_events),
    }), minted)


@api_router.get("/digests")
def list_digests(request: Request):
    """List the requesting user's saved digests."""
    user_key = _digest_write_key(request)
    minted = ""
    if not user_key and not coreaccess.is_partner():
        minted = secrets.token_hex(16)
        user_key = "a_" + minted[:16]

    names = set()
    for digest_dir in _digest_read_dirs(user_key):
        try:
            names.update(f for f in os.listdir(digest_dir) if f.endswith(".md"))
        except OSError:
            continue
    files = sorted(names, reverse=True)
    return _attach_uid(JSONResponse({"success": True, "digests": files}), minted)


@api_router.get("/digests/{filename:path}")
def get_digest(filename: str, request: Request):
    """Return one of the requesting user's saved digests."""
    user_key = _digest_write_key(request)
    safe_name  = os.path.basename(filename)
    if not safe_name.endswith(".md"):
        return _not_found()

    filepath = None
    for digest_dir in _digest_read_dirs(user_key):
        candidate = os.path.join(digest_dir, safe_name)
        if os.path.commonpath([os.path.realpath(candidate), os.path.realpath(digest_dir)]) != os.path.realpath(digest_dir):
            return _not_found()
        if os.path.exists(candidate):
            filepath = candidate
            break
    if filepath is None:
        return _not_found()

    with open(filepath) as f:
        content = f.read()
    return {"success": True, "content": content, "filename": safe_name}


# ── Saved events ─────────────────────────────────────────────────────────────
#
# The one thing in this app a person makes, apart from a digest — and a digest
# is the whole day. "I want to go to this one thing on Thursday" had nowhere to
# live: you could save all forty events or none of them.
#
# A separate SQLite file rather than a column somewhere, because there is no
# events table to put it in: search results are never persisted, and deliberately
# so — they are a view of twelve public sources, rebuildable by asking again. A
# saved event is not. So the row carries a *copy* of what mattered rather than a
# reference to something that will not exist in fifteen minutes.

SAVED_DB = os.environ.get("SAVED_DB") or os.path.join(
    os.path.dirname(DIGEST_ROOT.rstrip("/")) or ".", "saved_events.db"
)

_saved_lock = threading.Lock()


def _saved_conn():
    """A connection with the table built. None if the file cannot be opened —
    saving is a convenience, and losing it must not take the app down."""
    try:
        os.makedirs(os.path.dirname(SAVED_DB) or ".", exist_ok=True)
        conn = sqlite3.connect(SAVED_DB, timeout=5)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS saved_events (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                user_key     TEXT NOT NULL,
                event_key    TEXT NOT NULL,
                event_date   TEXT NOT NULL,
                title        TEXT NOT NULL,
                venue        TEXT,
                address      TEXT,
                url          TEXT,
                source       TEXT,
                category     TEXT,
                price        TEXT,
                time         TEXT,
                payload      TEXT,
                saved_at     REAL NOT NULL,
                status       TEXT
            )
            """
        )
        # Added 2026-11-06: sold_out, cancelled or moved (EVENT_STATUSES),
        # NULL for on sale or not said. A file made before it gains the
        # column; its rows read their status from the payload's
        # `tickets_sold_out`, which is all they were saved with.
        columns = {r[1] for r in conn.execute("PRAGMA table_info(saved_events)")}
        if "status" not in columns:
            try:
                conn.execute("ALTER TABLE saved_events ADD COLUMN status TEXT")
            except sqlite3.OperationalError as exc:
                # Two first connections at once (Home's tiles and the saved
                # strip load together): the other one added it a moment ago.
                # Raised here, this connection came back None and that
                # request said saving was unavailable.
                if "duplicate column" not in str(exc).lower():
                    raise
        # Saving the same event twice is a no-op rather than a second row: the
        # star is a toggle, and a double-tap on a phone is one intention.
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS saved_events_unique "
            "ON saved_events (user_key, event_key)"
        )
        conn.commit()
        return conn
    except Exception as exc:
        print(f"[saved] unavailable: {exc}")
        return None


def _event_key(title: str, date_str: str, venue: str) -> str:
    """Stable identity for an event across searches.

    The same show arrives from a different source with a different id every
    time, so there is nothing to key on but what it *is*. Title, date and venue
    is the same triple `_merge_same_bill` treats as one event.
    """
    raw = "|".join((title or "").strip().lower().split()) + "|" + (date_str or "") + "|"
    raw += " ".join((venue or "").strip().lower().split())
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]


@api_router.get("/saved")
def list_saved():
    """Everything kept, soonest first, with past events last rather than gone.

    A night you went to is still worth seeing for a week — it answers "what was
    that place called". They sort behind everything upcoming.
    """
    conn = _saved_conn()
    if not conn:
        return {"success": True, "events": [], "note": "saving is unavailable"}
    # The same scope Home, the reminder and the snapshot read with: hers, or
    # everyone's but hers. An exact `user_key = ?` split his saves by how he
    # reached the app (token, tailnet, cookie) (Nov 15 review).
    scope, scope_args = _person_scope()
    try:
        rows = conn.execute(
            "SELECT id, event_key, event_date, title, venue, address, url, source, "
            "category, price, time, payload, saved_at, status "
            "FROM saved_events WHERE 1" + scope + " ORDER BY event_date, saved_at",
            scope_args,
        ).fetchall()
    finally:
        conn.close()

    today = _today().isoformat()
    events = []
    seen_keys = set()
    for row in rows:
        (rid, event_key, event_date, title, venue, address, url,
         source, category, price, time_str, payload, saved_at, status) = row
        # Rows saved under two of his keys before this fix are one event.
        if event_key in seen_keys:
            continue
        seen_keys.add(event_key)
        extra = {}
        if payload:
            try:
                extra = json.loads(payload) or {}
            except ValueError:
                extra = {}
        events.append({
            **extra,
            "saved_id": rid,
            "event_key": event_key,
            "_event_date": event_date,
            "title": title,
            "venue": venue or "",
            "address": address or "",
            "url": url or "",
            "source": source or "",
            "category": category or "",
            "price": price or "",
            "time": time_str or "",
            "saved_at": saved_at,
            "past": event_date < today,
            # The status it was saved with. Nothing asks the source again
            # (NYC Today waits to be asked, Nov 6), so this is "as of saving".
            "event_status": status if status in EVENT_STATUSES else event_status(extra),
        })
    events.sort(key=lambda e: (e["past"], e["_event_date"], e.get("title", "")))
    return {"success": True, "events": events}


@api_router.post("/saved")
async def save_event(request: Request):
    """Keep one event. Idempotent — the star is a toggle, not a counter."""
    try:
        data = await request.json()
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}

    title = str(data.get("title") or "").strip()[:300]
    date_str = str(data.get("_event_date") or data.get("date") or "").strip()
    if not title:
        return JSONResponse(status_code=400, content={
            "success": False, "error": "An event needs a title to be saved."})
    if _valid_date(date_str) is None:
        return JSONResponse(status_code=400, content={
            "success": False,
            "error": "This event has no date, so there is nothing to save it under.",
        })

    conn = _saved_conn()
    if not conn:
        return JSONResponse(status_code=503, content={
            "success": False, "error": "Saving is unavailable right now."})

    venue = str(data.get("venue") or "").strip()[:200]
    key = _event_key(title, date_str, venue)
    # Only the fields a card renders. The rest of a search result is scoring and
    # bookkeeping that means nothing once the search is gone.
    payload = {k: data.get(k) for k in (
        "description", "image_url", "lineup", "neighborhood", "zip_code",
        "indoor_outdoor", "is_free", "time_of_day", "tickets_sold_out",
    ) if data.get(k) not in (None, "", [])}
    status = event_status(data)

    row_key = _saved_user_key()
    if coreaccess.is_partner() and not row_key:
        conn.close()
        return JSONResponse(status_code=403, content={
            "success": False, "error": "Saving needs a signed-in address."})
    scope, scope_args = _person_scope()
    try:
        with _saved_lock:
            if conn.execute("SELECT 1 FROM saved_events WHERE event_key = ?" + scope,
                            [key] + list(scope_args)).fetchone():
                return {"success": True, "event_key": key}
            conn.execute(
                "INSERT OR IGNORE INTO saved_events (user_key, event_key, event_date, "
                "title, venue, address, url, source, category, price, time, payload, "
                "saved_at, status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    row_key,
                    key, date_str, title, venue,
                    str(data.get("address") or "")[:300],
                    str(data.get("url") or "")[:500],
                    str(data.get("source") or "")[:60],
                    str(data.get("category") or "")[:60],
                    str(data.get("price") or "")[:60],
                    str(data.get("time") or "")[:60],
                    json.dumps(payload)[:4000],
                    _time.time(),
                    status,
                ),
            )
            conn.commit()
    finally:
        conn.close()
    return {"success": True, "event_key": key}


@api_router.delete("/saved/{event_key}")
def unsave_event(event_key: str):
    """Drop one. Keyed on the event rather than the row id so the card can
    un-save without knowing what it was given when it saved."""
    conn = _saved_conn()
    if not conn:
        return JSONResponse(status_code=503, content={
            "success": False, "error": "Saving is unavailable right now."})
    try:
        with _saved_lock:
            scope, scope_args = _person_scope()
            cur = conn.execute(
                "DELETE FROM saved_events WHERE event_key = ?" + scope,
                [event_key[:40]] + list(scope_args),
            )
            conn.commit()
    finally:
        conn.close()
    return {"success": True, "removed": cur.rowcount}


# ── Follows (follows.py) ─────────────────────────────────────────────────────


def _follow_person() -> str:
    return "partner" if coreaccess.is_partner() else "owner"


def _person_scope() -> tuple:
    """Whose rows (saved events, follows) this request reads: hers if she is
    asking, else his (everyone's but hers, as every other reader does)."""
    if coreaccess.is_partner():
        key = access_gate.user_key_for_email(coreaccess.viewer_email())
        return (" AND user_key = ?", [key]) if key else (" AND 0", [])
    return access_gate.saved_scope("owner")


_follow_scope = _person_scope

# The key a new owner row is kept under: one fixed key, whichever way he came
# in, so his rows never depend on the path (all of them read as his anyway).
OWNER_SAVED_KEY = ""


def _saved_user_key() -> str:
    if coreaccess.is_partner():
        return access_gate.user_key_for_email(coreaccess.viewer_email())
    return OWNER_SAVED_KEY


def _follow_user_key(request: "Request") -> str:
    """The key a new follow is kept under. Hers is her verified email's, or
    nothing (refused) when she has none."""
    if coreaccess.is_partner():
        return access_gate.user_key_for_email(coreaccess.viewer_email())
    return _current_user_key(request) or ""


def _follows_payload(conn) -> dict:
    scope, args = _follow_scope()
    body = {
        "success": True,
        "follows": followlib.list_follows(conn, scope, args),
        "shows": followlib.upcoming(conn, _today(), scope, args),
    }
    for show in body["shows"]:
        show["said"] = followlib.phrase(show)
    # Lidarr is the owner's library: her screen is never offered it.
    if not coreaccess.is_partner():
        body["lidarr"] = {"configured": followlib.lidarr_configured()}
    return body


@api_router.get("/follows")
def list_follows_route():
    """Who you follow, and every show of theirs found that is still ahead."""
    conn = _follows_conn()
    if conn is None:
        return {"success": True, "follows": [], "shows": [], "note": "following is unavailable"}
    try:
        return _follows_payload(conn)
    finally:
        conn.close()


@api_router.post("/follows")
async def add_follow(request: Request):
    """Follow an artist or a venue: {kind, name, event?}. Following twice is a
    no-op. `event` is the listing it was followed from, kept as already known."""
    try:
        data = await request.json()
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    kind = str(data.get("kind") or "").strip().lower()
    if kind not in followlib.KINDS:
        return JSONResponse(status_code=400, content={
            "success": False, "error": "Follow an artist or a venue."})
    name = str(data.get("name") or "").strip()
    if not followlib.match_key(name):
        return JSONResponse(status_code=400, content={
            "success": False, "error": "That has no name to follow."})
    user_key = _follow_user_key(request)
    if coreaccess.is_partner() and not user_key:
        return JSONResponse(status_code=403, content={
            "success": False, "error": "Sign in again to follow."})
    conn = _follows_conn()
    if conn is None:
        return JSONResponse(status_code=503, content={
            "success": False, "error": "Following is unavailable right now."})
    try:
        follow, created = followlib.add(conn, user_key, kind, name)
        event = data.get("event")
        if follow and isinstance(event, dict) and followlib.matches(follow, event):
            followlib.record(conn, [(follow, event)], _today(), quiet=True)
        # Until the nightly look has seen a date for it, what searches find
        # on that date is kept as already known too, like the event it was
        # followed from.
        return {"success": True, "follow": follow, "created": created}
    finally:
        conn.close()


# What an unfollow removed, kept for its Undo: put back as it was, its found
# shows and seen dates with it. Undo used to follow again from scratch, a new
# follow quiet for a rotation (Nov 15 review). In memory: an Undo is minutes.
FOLLOW_UNDO_SECONDS = 600
_follow_undo: dict = {}
_follow_undo_lock = threading.Lock()


@api_router.delete("/follows/{follow_id}")
def remove_follow(follow_id: int):
    """Stop following one (and forget the shows it found). Only your own.
    Answers an `undo` token that `POST /follows/restore` takes."""
    conn = _follows_conn()
    if conn is None:
        return JSONResponse(status_code=503, content={
            "success": False, "error": "Following is unavailable right now."})
    try:
        scope, args = _follow_scope()
        snap = followlib.snapshot(conn, [follow_id], scope, args)
        removed = followlib.remove(conn, [follow_id], scope, args)
    finally:
        conn.close()
    body = {"success": True, "removed": removed}
    if removed and snap:
        token = secrets.token_hex(12)
        now = _time.time()
        with _follow_undo_lock:
            for k in [k for k, v in _follow_undo.items() if v["until"] < now]:
                _follow_undo.pop(k, None)
            _follow_undo[token] = {"until": now + FOLLOW_UNDO_SECONDS, "snap": snap,
                                   "partner": coreaccess.is_partner()}
        body["undo"] = token
    return body


@api_router.post("/follows/restore")
async def restore_follow(request: Request):
    """Undo an unfollow: {undo: token} from `DELETE /follows/{id}`."""
    try:
        data = await request.json()
    except Exception:
        data = {}
    token = str((data or {}).get("undo") or "") if isinstance(data, dict) else ""
    with _follow_undo_lock:
        kept = _follow_undo.get(token)
        # Only the person who unfollowed may put it back.
        if kept and (kept["until"] < _time.time() or kept["partner"] != coreaccess.is_partner()):
            kept = None
        if kept:
            _follow_undo.pop(token, None)
    if not kept:
        return JSONResponse(status_code=404, content={
            "success": False, "error": "That can no longer be undone."})
    conn = _follows_conn()
    if conn is None:
        return JSONResponse(status_code=503, content={
            "success": False, "error": "Following is unavailable right now."})
    try:
        return {"success": True, "restored": followlib.restore(conn, kept["snap"])}
    finally:
        conn.close()


@api_router.post("/follows/lidarr")
async def import_lidarr(request: Request):
    """Follow every artist in the owner's Lidarr library (read-only on Lidarr).
    Deterministic, so it writes at once; the answer names the new follows so
    the screen can offer Undo. Refused to the partner (core/access.py)."""
    if not followlib.lidarr_configured():
        return JSONResponse(status_code=400, content={
            "success": False, "error": "Lidarr is not set up: add LIDARR_URL and LIDARR_API_KEY."})
    try:
        names = await followlib.lidarr_artists(_http.get)
    except LookupError as exc:
        return JSONResponse(status_code=502, content={"success": False, "error": str(exc)})
    user_key = _follow_user_key(request)

    def save():
        conn = _follows_conn()
        if conn is None:
            return None
        try:
            return followlib.add_artists(conn, user_key, names, origin="lidarr")
        finally:
            conn.close()

    added = await asyncio.to_thread(save)
    if added is None:
        return JSONResponse(status_code=503, content={
            "success": False, "error": "Following is unavailable right now."})
    return {"success": True, "artists": len(names), "added": added,
            "said": "Following {} new artist{} from Lidarr ({} in its library)".format(
                len(added), "" if len(added) == 1 else "s", len(names))}


@api_router.post("/follows/lidarr/undo")
async def undo_lidarr_import(request: Request):
    """Undo an import: unfollow the ids it added. {ids: [...]}"""
    try:
        data = await request.json()
    except Exception:
        data = {}
    ids = data.get("ids") if isinstance(data, dict) else None
    if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
        return JSONResponse(status_code=400, content={"success": False, "error": "Nothing to undo."})
    conn = _follows_conn()
    if conn is None:
        return JSONResponse(status_code=503, content={
            "success": False, "error": "Following is unavailable right now."})
    try:
        scope, args = _follow_scope()
        return {"success": True, "removed": followlib.remove(conn, ids[:2000], scope, args)}
    finally:
        conn.close()


def run_follows(today=None, days: Optional[list] = None) -> dict:
    """The nightly look, synchronous for the scheduler's thread.

    Ask tonight's slice and match everyone's follows. The first look at a
    date for a follow is its baseline there (what is already on sale is
    known), except for an artist followed since before the date came into the
    window (follows.first_look_is_news); a date seen before reports what is
    new on it. Tonight's dates
    are marked seen after matching (follows.note_asked). Returns {"asked",
    "events", "news", "errors", "follows", "hushed"}. Pushing is the job's
    (backups.run_follows_job).
    """
    today = today or _today()
    days = list(days) if days is not None else follow_days(today)
    conn = _follows_conn()
    if conn is None:
        raise RuntimeError("following is unavailable: the saved-events file did not open")
    try:
        everyone = followlib.list_follows(conn, "", [])
        if not everyone:
            return {"asked": 0, "events": 0, "news": [], "errors": {}, "follows": 0, "hushed": 0}
        followlib.adopt_finished(conn, today, FOLLOWS_WINDOW_DAYS, _follows_rotation())
        ids = [f["id"] for f in everyone]
    finally:
        conn.close()
    got = run_job(lambda: harvest_for_follows(days))
    failed_days = {key.rsplit(" ", 1)[-1] for key in got["errors"]}
    conn = _follows_conn()
    if conn is None:
        raise RuntimeError("following is unavailable: the saved-events file did not open")
    try:
        news = followlib.match_and_record(conn, got["events"], today, window=FOLLOWS_WINDOW_DAYS,
                                          rotation=_follows_rotation())
        news, hushed = _hush_a_flood(conn, news)
        followlib.note_asked(conn, ids, days, failed_days)
        followlib.prune(conn, today)
        count = len(followlib.list_follows(conn, "", []))
    finally:
        conn.close()
    return {"asked": got["asked"], "events": len(got["events"]), "news": news,
            "errors": got["errors"], "follows": count, "hushed": hushed}


def _hush_a_flood(conn, news: list) -> tuple:
    """Keep a person's night of news as known when it is more than
    FOLLOWS_FLOOD_LIMIT shows (see there). Returns (news kept, how many hushed)."""
    owners = {}
    if news:
        ids = sorted({n["follow_id"] for n in news})
        for row in conn.execute("SELECT id, user_key FROM follows WHERE id IN ({})".format(
                ",".join("?" * len(ids))), ids):
            owners[row["id"]] = row["user_key"]
    per_person = {}
    for n in news:
        per_person.setdefault(owners.get(n["follow_id"], ""), []).append(n)
    kept, hushed = [], 0
    for person_news in per_person.values():
        if len(followlib.distinct(person_news)) > FOLLOWS_FLOOD_LIMIT:
            followlib.hush(conn, [n["id"] for n in person_news])
            hushed += len(person_news)
            print(f"[follows] {len(person_news)} new shows for one person in one night: kept as known")
        else:
            kept.extend(person_news)
    return kept, hushed


# ── One event, as a calendar file ────────────────────────────────────────────


ICS_PRODID = "-//NYC Today//EN"


# ── Venue pins for the map (venue_geo.py) ───────────────────────────────────
#
# A listing's own point is kept per venue as each search lands; a venue no
# listing placed is looked up on Photon, once, behind the search (one request
# a second, RUN_LIMIT a run, one run at a time). The map asks `/venues/locate`
# for the pins of what it shows, and asks again while lookups are pending.

# Never on under pytest: a suite that reached Photon would fail on a quiet
# network and lean on a free service. Tests that want a run turn it on.
VENUE_LOOKUPS_ENABLED = "pytest" not in sys.modules
# After a refused or failed lookup, nothing more is asked for this long.
VENUE_BACKOFF_SECONDS = 600

# Between two runs, at least this long: a run is RUN_LIMIT lookups, and the
# queue is drained a run at a time rather than in one burst (Nov 15 review:
# a search with 300 unplaced venues sent 300 requests back to back).
VENUE_RUN_GAP_SECONDS = 120
# At most this many venues wait at once, and only venues a search on this
# server returned are queued: `/venues/locate` reads pins for any name but
# never adds an arbitrary string to the queue or the table.
VENUE_QUEUE_LIMIT = 300
VENUE_SEEN_LIMIT = 5000

_venue_lock = threading.Lock()
_venue_queue: dict = {}
_venue_seen: dict = {}
_venue_state = {"running": False, "backoff_until": 0.0}


def _venues_conn():
    return venuegeo.connect(SAVED_DB)


def _venue_get():
    """A synchronous GET for the lookup thread (its own client, closed by the run)."""
    import httpx

    client = httpx.Client(timeout=venuegeo.TIMEOUT, follow_redirects=True)
    return client, client.get


def _run_venue_lookups() -> None:
    """One run: up to RUN_LIMIT from the queue, then a gap before the next.
    Stops at a failure and backs off."""
    try:
        with _venue_lock:
            batch = list(_venue_queue.values())[:venuegeo.RUN_LIMIT]
            if not batch or _time.time() < _venue_state["backoff_until"]:
                return
        conn = _venues_conn()
        if conn is None:
            return
        client, get = _venue_get()
        try:
            result = venuegeo.run(conn, batch, get)
        finally:
            client.close()
            conn.close()
        with _venue_lock:
            for key, _v, _a in batch[:result["asked"]]:
                _venue_queue.pop(key, None)
            if result["asked"] > result["found"] + result["missed"]:
                _venue_state["backoff_until"] = _time.time() + VENUE_BACKOFF_SECONDS
            else:
                _venue_state["backoff_until"] = max(_venue_state["backoff_until"],
                                                    _time.time() + VENUE_RUN_GAP_SECONDS)
    except Exception as exc:                      # noqa: BLE001 — a missing pin is not an error
        print(f"[venues] lookup failed: {exc}")
    finally:
        with _venue_lock:
            _venue_state["running"] = False


def _spawn_venue_lookups() -> None:
    threading.Thread(target=_run_venue_lookups, name="venue-lookups", daemon=True).start()


def _queue_venue_lookups(todo, asked=None) -> int:
    """Add venues to look up; start the one run if none is going. Returns how
    many are waiting (of `asked`, the keys a caller wants, when given)."""
    with _venue_lock:
        for item in todo:
            if item[0] in _venue_queue or len(_venue_queue) < VENUE_QUEUE_LIMIT:
                _venue_queue.setdefault(item[0], item)
        waiting = len(_venue_queue)
        if asked is not None:
            waiting_asked = sum(1 for k in asked if k in _venue_queue)
        start = (VENUE_LOOKUPS_ENABLED and waiting and not _venue_state["running"]
                 and _time.time() >= _venue_state["backoff_until"])
        if start:
            _venue_state["running"] = True
    if start:
        _spawn_venue_lookups()
    if not VENUE_LOOKUPS_ENABLED:
        return 0
    return waiting_asked if asked is not None else waiting


def _note_venues_seen(events) -> None:
    """Remember which venues a search here returned (a bounded set)."""
    with _venue_lock:
        for ev in events:
            if isinstance(ev, dict):
                key = venuegeo.venue_key(ev.get("venue"), ev.get("address"))
                if key:
                    _venue_seen.pop(key, None)
                    _venue_seen[key] = True
        while len(_venue_seen) > VENUE_SEEN_LIMIT:
            _venue_seen.pop(next(iter(_venue_seen)))


def _place_events(events: list, look_up: bool = False) -> None:
    """Pins onto events from the venue table. With `look_up` (a fresh harvest),
    keep the listings' points first and queue the venues still unplaced.
    Never raises: a search is never worse for a pin."""
    try:
        _note_venues_seen(events)
        conn = _venues_conn()
        if conn is None:
            return
        try:
            if look_up:
                venuegeo.remember_listed(conn, events)
            todo = venuegeo.stamp(conn, events)
        finally:
            conn.close()
        if look_up and todo:
            _queue_venue_lookups(todo)
    except Exception as exc:                      # noqa: BLE001
        print(f"[venues] placing failed: {exc}")


@api_router.post("/venues/locate")
async def locate_venues(request: Request):
    """Pins for the map: {venues: [{venue, address}]} -> {pins: [{lat, lon,
    origin} | null] in the same order, pending: n}. Unknown venues are queued
    for one lookup each; `pending` says how many are still waiting, so the map
    knows whether asking again is worth it."""
    try:
        data = await request.json()
    except Exception:
        data = {}
    items = data.get("venues") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return JSONResponse(status_code=400, content={
            "success": False, "error": "Send the venues to place."})
    items = [i for i in items[:venuegeo.INPUT_LIMIT] if isinstance(i, dict)]
    conn = _venues_conn()
    if conn is None:
        return {"success": True, "pins": [None] * len(items), "pending": 0}
    try:
        pins, todo = venuegeo.locate(conn, items)
    finally:
        conn.close()
    with _venue_lock:
        todo = [t for t in todo if t[0] in _venue_seen]
    asked = {venuegeo.venue_key(i.get("venue"), i.get("address")) for i in items} - {""}
    pending = _queue_venue_lookups(todo, asked)
    return {"success": True, "pins": pins, "pending": pending}


@api_router.post("/event.ics")
async def event_ics(request: Request):
    """Hand the browser one event as a `text/calendar` download.

    **This is a form POST on purpose, and the form target is why.** The button
    used to build the .ics in JavaScript, wrap it in a Blob, mint an object URL
    and click a synthetic `<a download>`. That works on a desktop and is close
    to useless on a phone: iOS Safari does not reliably honor `download` on a
    blob: URL, so the tap produced a toast saying "Added to your downloads" and,
    often, no file and no calendar. The phone browser is a first-class target
    here, so the file has to arrive the way every other download does — as a
    real navigation to a real response with a real `Content-Disposition`, which
    iOS then offers to open in Calendar.

    A form rather than `fetch` for the same reason: `fetch` hands you bytes and
    leaves you back at the blob problem.

    Fields arrive as form data because that is what a form sends. Everything is
    optional except the date — an event with no date has nothing to put in a
    calendar, and saying so is better than inventing one.
    """
    # Parsed here rather than through `request.form()`, which needs the
    # `python-multipart` package even for urlencoded bodies. An HTML form sends
    # `application/x-www-form-urlencoded`, which is three lines of stdlib — not
    # worth a dependency. JSON is accepted too, so the route is usable from
    # anything, not only from the button.
    raw = (await request.body()).decode("utf-8", "replace")
    if "json" in (request.headers.get("content-type") or ""):
        try:
            form = json.loads(raw) or {}
        except ValueError:
            form = {}
        if not isinstance(form, dict):
            form = {}
    else:
        form = {k: v[0] for k, v in parse_qs(raw, keep_blank_values=True).items()}

    def field(name, limit=500):
        return str(form.get(name) or "").strip()[:limit]

    date_str = field("date", 10)
    day = _valid_date(date_str)
    if day is None:
        return JSONResponse(status_code=400, content={
            "success": False,
            "error": "This event has no date, so there is nothing to add to a calendar.",
        })

    title = field("title", 200) or "Event"
    venue = field("venue", 200)
    address = field("address", 300)
    url = field("url", 500)
    description = field("description", 2000)
    source = field("source", 60)
    lineup = field("lineup", 500)

    starts, ends = _clock_span(field("time", TIME_TEXT_MAX))

    props = [
        ("UID", "{}-{}@nyc-today".format(
            date_str, hashlib.sha1((title + venue).encode("utf-8")).hexdigest()[:12])),
        ("DTSTAMP", coreics.utc_stamp(datetime.now(NYC_TZ).replace(tzinfo=None), NYC_TZ)),
    ]

    if starts is None:
        # No usable start time. A date-valued DTSTART is an all-day entry, which
        # is honest; guessing an hour would put the event in the reader's day at
        # a time no source ever published.
        props.append(("DTSTART;VALUE=DATE", coreics.date_value(day)))
    else:
        # The published end, which may be after midnight. With none, two hours:
        # it keeps the entry from swallowing the rest of the day, and the clamp
        # keeps a guess from spilling into a date the listing never mentions.
        if ends is None:
            ends = min(starts + 120, 24 * 60 - 1)
        midnight = datetime(day.year, day.month, day.day)
        props.append(("DTSTART", coreics.utc_stamp(midnight + timedelta(minutes=starts), NYC_TZ)))
        props.append(("DTEND", coreics.utc_stamp(midnight + timedelta(minutes=ends), NYC_TZ)))

    body = "\n\n".join(part for part in (
        description,
        "With: " + lineup if lineup else "",
        url,
        "via " + source if source else "",
    ) if part)

    props.append(("SUMMARY", coreics.escape(title)))
    if venue or address:
        props.append(("LOCATION", coreics.escape(", ".join(p for p in (venue, address) if p))))
    if body:
        props.append(("DESCRIPTION", coreics.escape(body)))
    if url:
        props.append(("URL", coreics.escape(url)))

    return Response(
        content=coreics.document(ICS_PRODID, [props]),
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="{}"'.format(
            coreics.filename(title))},
    )


@api_router.get("/health/sources")
def get_source_health(request: Request):
    """Which scrapers are still producing, judged against their own history."""
    try:
        hours = max(1, min(int(request.query_params.get("hours", 24)), 720))
    except Exception:
        hours = 24
    try:
        days = max(1, min(int(request.query_params.get("days", 14)), 90))
    except Exception:
        days = 14

    # A recent window that swallows the baseline leaves nothing to compare
    # against, and every source then reports "not enough history" — technically
    # true and useless. Widen the baseline to hold both.
    if hours >= days * 24:
        days = min(90, (hours // 24) + 7)

    return source_health(recent_hours=hours, baseline_days=days)


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


app.include_router(api_router, prefix="/api")


# Started at import, because uvicorn loads this module and never calls main().
# There is deliberately one worker (see the Dockerfile), so this is one
# scheduler; start_scheduler() is idempotent regardless.
backups.start_scheduler()


if __name__ == "__main__":
    # `app.run()` was Flask's. FastAPI has no equivalent — it is an ASGI app and
    # needs a server — so running this file directly starts uvicorn, the same one
    # the container's CMD uses. `start.sh` and `launch.command` both come through
    # here, which is why this is not just left to the Dockerfile.
    import uvicorn

    print("\n NYC Neighborhood Events App")
    print("=" * 40)
    print("Open your browser to: http://localhost:5050")
    print("Press Ctrl+C to stop\n")
    uvicorn.run(app, host="0.0.0.0", port=5050)
