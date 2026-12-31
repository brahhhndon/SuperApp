"""The boroughs, and every name a source or an address knows one by.

No web framework, no network and no settings: which boroughs are switched on is
city.py's to say.
"""

from typing import Any, Dict

from core import geo_nyc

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
BOROUGHS: Dict[str, Dict[str, Any]] = {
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
