"""The hyperlocal source repository: which outlet covers which neighborhood.

Why this exists. City had **one** prose source — the skint, citywide — and ten
structured ones that are all citywide feeds narrowed to Brooklyn by zip. That
was adequate while Brooklyn was the only borough switched on, because the
narrowing did the hyperlocal work. It stops being adequate the moment a second
borough is enabled: a Manhattan search would run the same ten citywide fetchers
and find whatever a citywide feed happens to say about Manhattan, which is the
big rooms and none of the neighborhood.

The best neighborhood listings are written as **sentences on a local blog**,
which is why `_fetch_skint` reads prose through a model rather than parsing an
events array. This module is that idea made plural and ordered.

## Every URL here answered a probe

`python3 apps/city/scripts/probe_feeds.py` is the admission test, and no entry
was written from memory. That matters more here than anywhere else in this app:
an invented feed URL fails *exactly* like a quiet news day. The reader catches
its own errors — it has to, one source must not take a search down — so a
404 reports zero events, `source_health` records a zero, and a run of zeros
becomes the baseline it compares against. Nothing ever says "that URL was
never real."

The probe's findings are carried as data rather than summarized, because two of
them change behavior:

* **`body_chars` is measured, not estimated.** It is the median characters of
  prose per item, and it decides **where a source's prose comes from**. Seven
  of the feeds below publish a headline and a teaser: Brooklyn Eagle at 231
  characters, Upper East Site at 259, W42ST at 467, Greenpointers at 526. There
  is no event in a teaser, so those are read from the **article page** instead
  of the feed (`reads_from == "page"`), which costs one more HTTP request per
  post and no extra model call.

  That distinction had to exist for Greenpoint to work at all. Greenpointers is
  *the* Greenpoint outlet and its feed truncates `content:encoded` at about 520
  characters — checked item by item, not inferred, because a WordPress feed
  usually puts the full text there and a short median can equally mean the
  prober looked in the wrong element. Upper East Site does not publish
  `content:encoded` at all. Discarding both for being short would have left the
  most local neighborhood in the app with no local source.
* **A feed can be alive and dead at once.** Bklyner returns 200 with fifteen
  well-formed items whose newest is from June 2025. Staleness is invisible to
  every check that asks whether a feed *works*, so the ones that failed that
  way are in `KNOWN_ABSENT` with the measurement, not quietly omitted.

## Ordering is a budget decision, not an editorial one

Each prose source costs one model call per post per search, drawn from city's
share of the pot in `core/budget.py` — the same pot dining's Discoveries and
kitchen's Make Something draw on. Thirty sources read on every search would
exhaust it before lunch and push the search past Cloudflare's 100-second
abandon, which is the fault `_fetch_skint`'s `to_thread` was added to fix.

So `select()` returns a **small, capped, priority-ordered, borough-scoped**
slice. The registry is comprehensive; a single search is not. Tier 1 is the
outlet you would actually read for that neighborhood, tier 3 is a citywide
paper that mentions it sometimes.

## Adding one

Probe it first. If it answers as a live feed with items and a real body, add it
with the numbers the probe printed. `tests/test_sources_registry.py` checks the
shape, that every neighborhood key is one city actually defines, and that no
two entries claim the same URL.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

# Below this, a feed's own body is a teaser and the prose has to come from the
# article page. The figure is the skint reader's floor (`len(text) < 500`)
# raised, because 500 admits a two-sentence excerpt; a genuine roundup runs
# thousands.
MIN_PROSE_CHARS = 1000

# How many prose sources one search may read, per borough, and how many
# citywide ones on top. Deliberately small — see the budget note above. The two
# are separate because a citywide outlet is read whichever boroughs are on, so
# charging it to a borough's allowance made the cost of enabling a second
# borough 9 calls a search instead of 6.
DEFAULT_PER_BOROUGH = 3
DEFAULT_CITYWIDE = 1


class Source:
    """One outlet. Data only — it does no fetching and knows no HTTP."""

    __slots__ = ("key", "name", "feed", "borough", "neighborhoods", "tier",
                 "body_chars", "items", "probed", "note")

    def __init__(self, key: str, name: str, feed: str, borough: Optional[str],
                 neighborhoods: Sequence[str], tier: int, body_chars: int,
                 items: int, probed: str, note: str = "") -> None:
        self.key = key
        self.name = name
        self.feed = feed
        self.borough = borough                 # None = citywide
        self.neighborhoods = tuple(neighborhoods)
        self.tier = tier
        self.body_chars = body_chars
        self.items = items
        self.probed = probed
        self.note = note

    @property
    def excerpt_only(self) -> bool:
        """True when the feed's own bodies are teasers."""
        return self.body_chars < MIN_PROSE_CHARS

    @property
    def reads_from(self) -> str:
        """Where the reader should take this source's prose from.

        "feed" — the body in the feed is the article.
        "page" — the feed carries a teaser, so follow the item link.
        """
        return "page" if self.excerpt_only else "feed"

    def covers(self, borough: Optional[str], neighborhood: Optional[str]) -> bool:
        """Citywide outlets cover everything; a scoped one covers its own patch.

        A borough-wide entry (`neighborhoods` empty) covers every neighborhood
        in its borough — Brooklyn Paper is the right paper for Gowanus even
        though it names no neighborhood.
        """
        if self.borough is not None and borough is not None and self.borough != borough:
            return False
        if neighborhood and self.neighborhoods and neighborhood not in self.neighborhoods:
            return False
        return True

    def __repr__(self) -> str:
        return "<Source {} tier{} {}>".format(self.key, self.tier, self.reads_from)


_P = "2026-09-27"      # the date every row below was probed

SOURCES: Tuple[Source, ...] = (
    # ── Brooklyn, neighborhood ───────────────────────────────────────────────
    Source("greenpointers", "Greenpointers", "https://greenpointers.com/feed/",
           "brooklyn", ("greenpoint", "williamsburg"), 1, 526, 10, _P,
           "the Greenpoint outlet. content:encoded truncates at ~520 chars on "
           "every item (checked individually), so it reads from the page"),
    Source("bushwick-daily", "Bushwick Daily", "https://bushwickdaily.com/feed/",
           "brooklyn", ("bushwick",), 1, 2236, 36, _P,
           "36 items, full bodies — the strongest single-neighborhood feed here"),
    Source("hey-ridge", "Hey Ridge", "https://www.heyridge.com/feed/",
           "brooklyn", ("bay-ridge",), 2, 7115, 10, _P),
    Source("red-hook-star-revue", "Red Hook Star-Revue",
           "https://www.star-revue.com/feed/",
           "brooklyn", ("carroll-gardens", "gowanus", "sunset-park"), 2, 7205, 10, _P,
           "monthly paper — long pieces, low cadence"),

    # ── Brooklyn, borough-wide ────────────────────────────────────────────────
    Source("brooklyn-paper", "Brooklyn Paper", "https://www.brooklynpaper.com/feed/",
           "brooklyn", (), 1, 4897, 10, _P),
    Source("brooklyn-magazine", "Brooklyn Magazine", "https://www.bkmag.com/feed/",
           "brooklyn", (), 1, 8269, 10, _P, "longest bodies of any Brooklyn feed"),
    Source("brooklyn-vegan", "BrooklynVegan", "https://www.brooklynvegan.com/feed/",
           "brooklyn", (), 2, 3292, 15, _P, "music; overlaps Dice and RA on ticketed shows"),
    Source("brownstoner", "Brownstoner", "https://www.brownstoner.com/feed/",
           "brooklyn", (), 3, 134, 10, _P, "headline-only feed"),

    # ── Manhattan, neighborhood ──────────────────────────────────────────────
    Source("ev-grieve", "EV Grieve", "http://feeds.feedburner.com/EvGrieve",
           "manhattan", ("east-village", "lower-east-side"), 1, 3749, 25, _P,
           "evgrieve.com/feeds/posts/default redirects here; Blogger/Feedburner"),
    Source("i-love-the-uws", "I Love the Upper West Side",
           "https://www.ilovetheupperwestside.com/feed/",
           "manhattan", ("upper-west-side",), 1, 37065, 10, _P,
           "37k characters an item — whole roundups, the richest feed in the registry"),
    Source("west-side-rag", "West Side Rag", "https://www.westsiderag.com/feed",
           "manhattan", ("upper-west-side", "morningside-heights"), 1, 3953, 15, _P),
    Source("chelsea-community-news", "Chelsea Community News",
           "https://chelseacommunitynews.com/feed/",
           "manhattan", ("chelsea",), 1, 8181, 10, _P),
    Source("village-preservation", "Village Preservation",
           "https://villagepreservation.org/feed/",
           "manhattan", ("west-village", "east-village", "soho-noho"), 2, 5588, 10, _P,
           "programs and walking tours rather than nightlife"),
    Source("the-lo-down", "The Lo-Down", "https://www.thelodownny.com/feed",
           "manhattan", ("lower-east-side", "chinatown"), 2, 2985, 10, _P,
           "cadence is slow — newest post was 31 days old when probed"),
    Source("tribeca-citizen", "Tribeca Citizen", "https://tribecacitizen.com/feed/",
           "manhattan", ("tribeca", "battery-park-city", "financial-district"),
           2, 1883, 10, _P),
    Source("w42st", "W42ST", "https://w42st.com/feed/",
           "manhattan", ("midtown-west",), 3, 467, 10, _P, "headline-only feed"),
    Source("upper-east-site", "Upper East Site", "https://www.uppereastsite.com/feed/",
           "manhattan", ("upper-east-side", "east-harlem"), 3, 259, 10, _P,
           "headline-only feed"),
    Source("harlem-world", "Harlem World Magazine",
           "https://www.harlemworldmagazine.com/feed/",
           "manhattan", ("harlem", "east-harlem", "hamilton-heights"), 3, 561, 15, _P,
           "headline-only feed"),

    # ── Citywide ──────────────────────────────────────────────────────────────
    # `borough=None`. The skint is tier 1 everywhere and is the one source here
    # that predates this module — `_fetch_skint` still reads it on its own path.
    Source("the-skint", "the skint", "https://www.theskint.com/feed/",
           None, (), 1, 3418, 10, _P, "read by _fetch_skint, not by the generic reader"),
    Source("amny", "amNewYork", "https://www.amny.com/feed/",
           None, (), 2, 4391, 10, _P),
    Source("eater-ny", "Eater NY", "https://ny.eater.com/rss/index.xml",
           None, (), 2, 3846, 10, _P, "atom; food openings and pop-ups"),
    Source("timeout-ny", "Time Out New York", "https://www.timeout.com/newyork/feed.rss",
           None, (), 2, 2060, 100, _P, "100 items an ask — the widest net here"),
    Source("6sqft", "6sqft", "https://www.6sqft.com/feed/",
           None, (), 3, 4063, 10, _P, "development and real estate; events are incidental"),
    Source("gothamist", "Gothamist", "https://gothamist.com/feed",
           None, (), 3, 577, 40, _P, "headline-only feed"),

    # ── Queens ────────────────────────────────────────────────────────────────
    # Not enabled yet. Registered because the registry is the comprehensive
    # half — `select()` never reaches a borough that is off.
    Source("qns", "QNS", "https://qns.com/feed/",
           "queens", (), 1, 4187, 18, _P,
           "Schneps' Queens title. Six sites redirect here — see QUEENS_ALIASES"),
    Source("queens-ledger", "Queens Ledger", "https://queensledger.com/feed/",
           "queens", (), 2, 3713, 10, _P),

    # ── The Bronx ─────────────────────────────────────────────────────────────
    Source("bronx-times", "Bronx Times", "https://www.bxtimes.com/feed/",
           "bronx", (), 1, 4984, 10, _P),
    Source("bronx-free-press", "The Bronx Free Press",
           "https://thebronxfreepress.com/feed/",
           "bronx", (), 2, 9378, 10, _P, "longest bodies of any Bronx feed"),
    Source("welcome2the-bronx", "Welcome2TheBronx",
           "https://www.welcome2thebronx.com/feed/",
           "bronx", (), 2, 3294, 10, _P),
    Source("norwood-news", "Norwood News", "https://www.norwoodnews.org/feed/",
           "bronx", ("bedford-park", "fordham", "woodlawn"), 2, 3753, 10, _P,
           "north-west Bronx; newest post was 25 days old when probed"),

    # ── Staten Island ─────────────────────────────────────────────────────────
    Source("silive", "SILive (Staten Island Advance)",
           "https://www.silive.com/arc/outboundfeeds/rss/?outputType=xml",
           "staten-island", (), 1, 175, 50, _P,
           "the only Staten Island feed found. 50 items, headline-only, so it "
           "reads from the page"),
)


# Six Queens outlets are one feed. astoriapost, licpost, sunnysidepost,
# jacksonheightspost, ridgewoodpost and foresthillspost all 302 to
# `qns.com/feed/` with a `utm_source` tag and serve byte-identical items —
# checked by comparing titles, not inferred from the redirect. They read as six
# neighborhood papers and are one publisher's aliases, so registering them would
# read one feed six times and spend a model call on each copy.
#
# `probe_feeds.py` reports this for any batch now, because a per-URL probe cannot:
# every one of them answers 200 with a live feed.
QUEENS_ALIASES: Tuple[str, ...] = (
    "astoriapost.com", "licpost.com", "sunnysidepost.com",
    "jacksonheightspost.com", "ridgewoodpost.com", "foresthillspost.com",
)


# Outlets that look like they belong above and do not. Recorded with the reason
# so the next person to think of them spends a read here instead of a probe —
# and, for the stale ones, so "it returns 200" is not mistaken for "it works".
KNOWN_ABSENT: Dict[str, str] = {
    "Bklyner": "200 with 15 items, newest 460 days old — alive and dead at once",
    "Brooklyn Eagle": "was registered and worked; began answering 403 to every "
                      "user agent, the app's browser one included, by 2026-10-12; "
                      "the solver fallback times out on it too (byparr, 60s, "
                      "2026-10-13, while solving example.com in 2s)",
    "The Village Sun": "200 with 10 items, newest 544 days old",
    "Uptown Collective": "200 with 100 items, newest 476 days old",
    "Roosevelt Islander": "atom, newest 540 days old",
    "Jeremiah's Vanishing New York": "atom, last posted 2021",
    "Hell Gate": "no public feed — /feed, /rss, /feed.xml and /rss/ all 404 (members-only)",
    "Bowery Boogie": "/feed/ and ?feed=rss2 both return the HTML homepage",
    "Patch": "no per-neighborhood RSS — /rss and /feed 404 for every neighborhood tried",
    "Untapped Cities": "404 at /feed/ on both untappedcities.com and www",
    "Secret NYC": "404 at secretnyc.co/feed/ — no feed at the usual path",
    "Nonsense NYC": "404 — it is an email newsletter with no web feed",
    "Brooklyn Rail": "404 at brooklynrail.org/feed and /feed/, apex and www",
    "Tribeca Trib": "404 at tribecatrib.com/feed/ — the site is barely updated",
    "Straus News (Our Town, West Side Spirit)": "404 at nypress.com/feed and /feed/",
    "BK Reader": "404 at bkreader.com/feed and www — no feed exposed",
    "Sunset Park Voice": "/feed/ returns the HTML homepage",
    "Brooklyn Public Library": "404 at /rss.xml — events are a JS calendar, not a feed",
    "NYPL": "404 at nypl.org/rss — events are a JS calendar, like BPL",
    "Prospect Park Alliance": "410 Gone at /feed/ — deliberately retired",
    "Brooklyn Museum": "429 to an unauthenticated probe; revisit with backoff",
    "Greenpoint Post": "TLS handshake fails — server predates httpx's minimum TLS",
    "Kings County Politics": "TLS handshake fails, same as above",
    "Queens Eagle": "404 at queenseagle.com/feed/",
    "Queens Chronicle": "unverified: 429 to the qchron.com RSS search endpoint on "
                        "every attempt — not absent, reprobe it alone",
    "Mott Haven Herald": "403 to an unauthenticated probe; revisit with a browser UA",
    "Hunts Point Express": "403, same publisher as Mott Haven Herald",
    "Riverdale Press": "404 at /feed/ on both riverdalepress.com and www",
    "Staten Island USA": "404 at statenislandusa.com/feed/ — no feed exposed",
    "The six Queens post sites": "aliases of qns.com — see QUEENS_ALIASES",
}

# Subreddits are configured in `city.BOROUGHS`, not here — they are polled by
# `_fetch_reddit`, not read as prose — but the probe's findings belong beside the
# feed ones, for the same reason: a wrong subreddit name reads as a quiet
# subreddit forever. `apps/city/scripts/probe_subreddits.py` is the admission
# test. Of fifteen candidates probed on 2026-09-27, twelve answered with a real
# feed and are configured; these did not.
SUBREDDITS_ABSENT: Dict[str, str] = {
    "ChinatownNYC": "404 — the subreddit does not exist",
    "UpperWestSide": "unverified: 429 on both attempts, never reached. Not absent — "
                     "reprobe alone with a longer gap before concluding anything",
    "WestVillage": "unverified: 429 on both attempts",
    "bedstuy": "unverified: 429 on both attempts",
    "LongIslandCity": "unverified: 429 on both attempts",
    "Gowanus": "live, but zero event posts in the sample — configured anyway, since "
               "a quiet subreddit and a missing one are different things",
}


def feed_urls() -> List[str]:
    """Every registered feed, for `probe_feeds.py` with no arguments."""
    return [s.feed for s in SOURCES]


def by_key(key: str) -> Optional[Source]:
    for source in SOURCES:
        if source.key == key:
            return source
    return None


def select(boroughs: Sequence[str], neighborhood: Optional[str] = None,
           per_borough: int = DEFAULT_PER_BOROUGH,
           citywide: int = DEFAULT_CITYWIDE,
           feed_only: bool = False,
           exclude: Sequence[str] = ()) -> List[Source]:
    """The prose sources one search should read, in the order to read them.

    `per_borough` is a cap on *each* enabled borough rather than on the total,
    so switching Manhattan on does not halve Brooklyn's coverage — which is the
    shape of the bug this whole module exists to avoid. Citywide outlets are
    selected once and counted against no borough.

    `citywide` is capped separately and lower, because a citywide outlet is
    read on every search regardless of which boroughs are on — counting it
    against `per_borough` meant enabling a second borough took the per-search
    cost from 6 calls to 9 rather than from 3 to 6.

    `feed_only` drops the sources whose prose lives on the article page. They
    are included by default — excluding them is what left Greenpoint with no
    Greenpoint source — and cost one extra HTTP request per post, not an extra
    model call.
    """
    boroughs = [b for b in boroughs if b]
    skip = set(exclude)
    chosen: List[Source] = []

    def rank(source: Source) -> tuple:
        # **Specificity comes first, ahead of tier.** Two goes at this were
        # wrong before it landed here. Ranking by body length put Brooklyn
        # Magazine (8269 chars, borough-wide) ahead of Bushwick Daily on a
        # Bushwick search; putting tier first then put Brooklyn Magazine ahead
        # of Hey Ridge on a *Bay Ridge* search, because a borough paper that
        # publishes daily earns tier 1 and a one-neighborhood blog does not.
        #
        # Tier is a judgment about an outlet within its own scope — how often
        # it publishes, how much of it is events — and it was never meant to
        # rank a neighborhood outlet against a borough one. On its own patch
        # the local paper is the right first read whatever its cadence, which
        # is the entire premise of the registry.
        #
        # Then tier, then feed-read before page-read (a page read costs an
        # extra request), then the longest bodies, because a richer post yields
        # more per call. `key` last so the order is total — two runs of one
        # search must read the same sources.
        names_it = bool(neighborhood and neighborhood in source.neighborhoods)
        return (not names_it, source.tier, source.reads_from == "page",
                -source.body_chars, source.key)

    def pool(predicate) -> List[Source]:
        return sorted(
            (s for s in SOURCES
             if s.key not in skip
             and (not feed_only or s.reads_from == "feed")
             and predicate(s)),
            key=rank,
        )

    for borough in boroughs:
        taken = 0
        for source in pool(lambda s, b=borough: s.borough == b):
            if not source.covers(borough, neighborhood):
                continue
            chosen.append(source)
            taken += 1
            if taken >= per_borough:
                break

    chosen.extend(pool(lambda s: s.borough is None)[:citywide])
    return chosen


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

# The sources whose events are a model's reading of prose.
MODEL_READ_SOURCES = ("the skint", LOCAL_BLOGS_LABEL)
