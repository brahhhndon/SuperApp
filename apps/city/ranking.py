"""Which events are one event, and which come first.

Pure: a list of events in, a shorter or reordered one out. Nothing here fetches
or stores.
"""

import html as ihtml
import os
import re
from typing import Optional

from boroughs import _BOROUGH_NAME_HINTS
from event_facts import _clock_span, _merge_status
from sources_registry import MODEL_READ_SOURCES


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except Exception:
        return default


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


def _venue_tokens(venue: Optional[str]) -> set:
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


def _venues_agree(a: Optional[str], b: Optional[str]) -> bool:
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


def _venue_key(venue: Optional[str]) -> str:
    v = re.sub(r"[^a-z0-9 ]", " ", (venue or "").lower())
    v = _VENUE_NOISE.sub(" ", v)
    return " ".join(v.split())


# Street-type suffixes, dropped so "96 Wythe Ave" and "96 Wythe Avenue" are one
# place. Only the suffix — the *name* is what identifies the street.
_STREET_TYPE = re.compile(
    r"^(street|st|avenue|ave|av|road|rd|boulevard|blvd|place|pl|drive|dr|lane|ln|"
    r"court|ct|parkway|pkwy|square|sq|terrace|ter|way|highway|hwy|plaza|circle|cir)$"
)


def _street_key(address: Optional[str]) -> str:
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
