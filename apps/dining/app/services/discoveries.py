"""The Discoveries pipeline: fetch news, extract candidates, dedup, store.

Fetch → extract → dedup → store, and nowhere in that chain does anything talk
to Resy, OpenTable or Tock. Sources here are news and press — the same
boundary the rest of this app holds (SPEC §6, app/routers/scans.py). A
restaurant surfaced here is never written to the `restaurants` table by this
pipeline; it lands in `discoveries`, and only a human clicking Approve (which
opens the ordinary add-restaurant form, pre-filled) ever creates a tracked
restaurant.

Two source paths feed the same extraction/dedup/store logic (_run_batch):
Google News search (3 geographic tiers, headline-only — its <link> is a
client-side-JS redirect no server-side client can resolve, so this source
never carries more than a headline) and a curated list of publisher feeds,
fetched directly, which often carry the full article body — see
app/services/news_search.py's module docstring for how that was verified.

The manual "Check now" button and the (future, phase 2) scheduled job both
call `run_discovery_pipeline` directly — this is the one code path for
running the pipeline, regardless of what triggered it.
"""

import hashlib
import logging
import threading
from datetime import date as date_type
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any, List, Optional, Tuple
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import on_a_booking_platform, settings
from app.models import Discovery, Restaurant, normalize_name
from app.schemas import DiscoveryRunResult, DiscoveryTierResult
from app.services import opening_year, settings_store
from app.services.booking_window import now_local
from core import geo_nyc as geo

from app.services.llm_providers import ProviderError, call_free_provider, call_news_fallback
from app.services.news_search import (
    Article,
    fetch_article_body,
    fetch_direct_feed,
    fetch_google_news_rss,
    search_publisher_feed,
)
from app.services.place_match import (
    PlaceIndex,
    core_words,
    is_a_description,
    is_grounded,
    name_key,
    place,
    says_it_is_temporary,
)
from app.services.rate_limit import within_rate_limit
from app.services.web_search import search_web

log = logging.getLogger(__name__)

# Headroom for a bigger batch (discovery_articles_per_tier raised the input
# size well past what this was tuned for, and the curated direct-source pass
# can carry full article bodies) plus, per the false-negative found in
# check_llm_keys.py, room for a reasoning model's preamble before its answer.
MAX_TOKENS = 4000


def _shape(**fields: Any) -> dict:
    """A structured-output schema for one object: every field required, and
    nothing else allowed."""
    return {"type": "object", "properties": fields, "required": list(fields),
            "additionalProperties": False}


_TEXT = {"type": "string"}
_TEXT_OR_NULL = {"type": ["string", "null"]}
_INDEX_OR_NULL = {"type": ["integer", "null"]}

# What each prompt below asks for, as a fixed answer format for Claude. The free
# providers are only told in words.
_CANDIDATE = _shape(
    source_index={"type": "integer"}, name=_TEXT, city=_TEXT_OR_NULL, neighborhood=_TEXT_OR_NULL,
    borough=_TEXT_OR_NULL, cuisine=_TEXT_OR_NULL, summary=_TEXT, stay=_TEXT_OR_NULL,
    opening_status=_TEXT_OR_NULL, opening_date=_TEXT_OR_NULL, opening_date_basis=_TEXT_OR_NULL,
    buzz_signal=_TEXT_OR_NULL,
)
_VERDICT = _shape(
    index={"type": "integer"}, verdict={"type": "string", "enum": ["ok", "remove"]},
    neighborhood=_TEXT_OR_NULL, borough=_TEXT_OR_NULL, cuisine=_TEXT_OR_NULL,
    opening_date=_TEXT_OR_NULL, opening_date_basis=_TEXT_OR_NULL,
)
_OPENING = _shape(
    is_same_restaurant={"type": "boolean"}, opening_date=_TEXT_OR_NULL,
    opening_date_basis=_TEXT_OR_NULL, source_index=_INDEX_OR_NULL, opening_status=_TEXT_OR_NULL,
)


def _ask(prompt: str, max_tokens: int, shape: dict, thinking: bool = False) -> Tuple[str, list]:
    """A free provider's answer, or Claude Haiku's when none of them gave one.

    Everything asked here is public news, which is why a free tier may read it
    at all. Haiku is paid (a fraction of a cent a batch), so it comes second
    and only on a failure; an empty list is an answer. When Haiku cannot answer
    either, the error says why both failed."""
    try:
        return call_free_provider(prompt, max_tokens, within_rate_limit)
    except ProviderError as free:
        if not settings.anthropic_api_key:
            raise
        log.warning("no free provider answered, asking Claude: %s", free)
        try:
            return call_news_fallback(prompt, max_tokens, shape, within_rate_limit, thinking)
        except ProviderError as paid:
            raise ProviderError("{}; Claude: {}".format(free, paid)) from paid


# Escalating retry spacing for the opening-date research loop, in days,
# indexed by attempt number. The last value repeats forever — some openings
# simply never get a published date, and the design is to keep looking
# cheaply rather than to declare defeat.
_RESEARCH_BACKOFF_DAYS = (1, 3, 7, 14, 30)

# Research is reachable from two triggers — the tail of a discovery run and
# its own timer — which APScheduler's per-job max_instances can't serialize
# because they're different jobs. Overlapping passes would select the same
# rows and spend two attempts each on them.
_research_lock = threading.Lock()

# The whole pipeline, for the same reason the research pass has one — and it
# has more ways in. "Check now" and the nightly job are separate paths: the
# button is refused a second press by `core/tasks`, and APScheduler's
# `max_instances=1` stops the job overlapping itself, but nothing sat between
# the two. A click at 07:30 ran a second pipeline beside the scheduled one,
# each deduplicating against the other's half-written rows.
_pipeline_lock = threading.Lock()


class AlreadyRunning(RuntimeError):
    """A discovery pipeline is already in flight.

    Raised rather than returning a quiet result: the caller is either a person
    who pressed a button and should be told, or a scheduled run that should say
    so in its own record instead of reporting a pass it never made.
    """

_LAST_RUN_AT_KEY = "discovery_last_run_at"
_LAST_RUN_MESSAGE_KEY = "discovery_last_run_message"
_LAST_RUN_FILTERED_KEY = "discovery_last_run_filtered"

# In-process only, deliberately not DB-backed — same reasoning as
# rate_limit.py's window (see its module docstring): this app is one user,
# one process, and the only consumer is a browser tab polling while its own
# "Check now" call is in flight. Nothing needs it to survive a restart.
_current_progress: Optional[dict] = None


def current_progress() -> Optional[dict]:
    """None when no run is in flight, else {"tier", "tier_index", "tier_total",
    "started_at"} for whichever pass is currently being fetched/extracted."""
    return _current_progress


def _tiers() -> List[tuple]:
    return [
        ("greenpoint", settings.discovery_query_greenpoint),
        ("brooklyn", settings.discovery_query_brooklyn),
        ("manhattan", settings.discovery_query_manhattan),
    ]


def _clean(value: Any) -> Optional[str]:
    """Candidate fields from an LLM: might be a real string, might be the
    literal text "null"/"none" despite instructions, might be missing."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value or value.lower() in ("null", "none", "n/a", "unknown"):
        return None
    return value


# The prompt already forbids inventing a descriptive stand-in name (like
# "unnamed Midtown steakhouse") for a headline that never actually names the
# restaurant — live incidents showed that instruction alone isn't reliably
# followed by every provider. This is the deterministic backstop.
_PLACEHOLDER_NAME_MARKERS = ("unnamed", "unspecified", "not named", "no name")


def _looks_like_a_placeholder_name(name: str) -> bool:
    lowered = name.lower().strip()
    return any(lowered == marker or lowered.startswith(marker + " ") for marker in _PLACEHOLDER_NAME_MARKERS)


# How much an opening_date is worth, highest first. `None` is *not* the
# bottom: a legacy row carrying a real date whose provenance we never
# recorded still beats a publish-date guess, so an `already_open` sighting
# can't overwrite it. Only "no date at all" ranks below everything.
PRECISION_RANK = {
    "stated": 5,
    "relative": 4,
    "month": 3,
    "year": 2,
    # A legacy row carrying a date from before this column existed. Its
    # provenance is unknown, but it was extracted *as an opening date* —
    # which beats a publish date that was only ever standing in for one.
    None: 1,
    "inferred": 0,
}
_NO_DATE_RANK = -1

# What the model is allowed to claim about where a date came from. Anything
# else it invents falls back to the string-shape guess.
_MODEL_BASES = ("stated", "relative", "month", "year")


def _precision_rank(row_or_date: Any, precision: Optional[str]) -> int:
    """Rank for a (date, precision) pair. No date always loses."""
    if row_or_date is None:
        return _NO_DATE_RANK
    return PRECISION_RANK.get(precision, 0)


def _parse_opening_date(raw: Any) -> Tuple[Optional[date_type], Optional[str]]:
    """Best-effort parse of the LLM's opening_date guess into
    (date, precision): YYYY-MM-DD, YYYY-MM, or YYYY. Day/month default to
    the 1st when the source was less precise — an approximation, not a real
    date, but enough to compute a relative age or a look-ahead cutoff from.
    The precision half is what stops the UI presenting that fabricated 1st
    as though the article named it. Anything else — missing, a literal
    "null", or a format that doesn't parse — comes back as (None, None).

    The shape only tells us how *specific* the string was, never whether
    the source actually said it: the extraction prompt asks the model to
    resolve "this weekend" into a full date, so a 3-part value can be
    stated, computed, or invented. `_basis_for` prefers the model's own
    declared basis and uses this as the fallback."""
    if not isinstance(raw, str):
        return None, None
    raw = raw.strip()
    if not raw or raw.lower() in ("null", "none", "n/a", "unknown"):
        return None, None
    parts = raw.split("-")
    try:
        if len(parts) == 3:
            return date_type(int(parts[0]), int(parts[1]), int(parts[2])), "stated"
        if len(parts) == 2:
            return date_type(int(parts[0]), int(parts[1]), 1), "month"
        if len(parts) == 1:
            return date_type(int(parts[0]), 1, 1), "year"
    except (ValueError, TypeError):
        return None, None
    return None, None


def _basis_for(candidate: dict, parsed_precision: Optional[str]) -> Optional[str]:
    """What the model said about where its date came from, when it said
    something usable — otherwise what the string's shape implies.

    A model-declared `month`/`year` never overrides a more specific parse:
    if it handed back a full YYYY-MM-DD it committed to a day, whatever it
    then labels that as."""
    if parsed_precision is None:
        return None
    claimed = (_clean(candidate.get("opening_date_basis")) or "").lower()
    if claimed not in _MODEL_BASES:
        return parsed_precision
    if parsed_precision == "stated" and claimed in ("stated", "relative"):
        return claimed
    if PRECISION_RANK[claimed] < PRECISION_RANK[parsed_precision]:
        return claimed
    return parsed_precision


def _interval_end(day: Optional[date_type], precision: Optional[str]) -> Optional[date_type]:
    """The last day a month/year-precision date could actually mean.

    A "June 2026" opening is stored as June 1, so comparing that stored
    value against today makes the place look open from the 1st onward, and
    a bare "2026" extracted in August looks seven months past. Anything
    that asks "has this happened yet" has to test the end of the interval,
    not its fabricated start."""
    if day is None:
        return None
    if precision == "month":
        if day.month == 12:
            return date_type(day.year, 12, 31)
        return date_type(day.year, day.month + 1, 1) - timedelta(days=1)
    if precision == "year":
        return date_type(day.year, 12, 31)
    return day


def _parse_published_at(raw: Optional[str]) -> Optional[date_type]:
    """The article's own publish date, as a fallback opening_date. A
    headline rarely states an exact date, but coverage of an opening is
    almost always timely — the day the article ran is a far better guess
    than leaving the date blank for every "already open" candidate.

    Tries RFC 822 first (RSS <pubDate>, Google News and most WordPress
    feeds), then ISO 8601 (Atom <published>/<updated> — Eater NY's own feed
    uses this). Without the second attempt, this fallback silently never
    fires for the one source it matters most for."""
    if not raw:
        return None
    try:
        return parsedate_to_datetime(raw).date()
    except (TypeError, ValueError):
        pass
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).date()
    except (TypeError, ValueError):
        return None


def _in_its_year(
    name: str, opening_date: Optional[date_type], precision: Optional[str], status: Optional[str],
    articles: List[Article], written_on: Optional[date_type] = None,
) -> Tuple[Optional[date_type], Optional[str]]:
    """(date, status) with the date in the year its articles mean: "opens
    January 8", written in December, is next year's (opening_year.py).

    `written_on` stands in for an article that doesn't say when it ran. The
    first article that moves the date settles it."""
    for article in articles:
        settled = opening_year.settle(
            name, opening_date, precision, status,
            ". ".join(part for part in (_headline_key(article), article.body_text) if part),
            _parse_published_at(article.published_at) or written_on, now_local().date(),
        )
        if settled != (opening_date, status):
            log.info("the year of %r: %s -> %s", name, opening_date, settled[0])
            return settled
    return opening_date, status


def _infer_display_tier(
    search_tier: str, neighborhood: Optional[str], borough: Optional[str]
) -> Tuple[str, bool]:
    """Which section of the queue a candidate lands in, and whether that
    read is trustworthy enough to overwrite an existing row's section.

    search_tier is which query surfaced the article (or "direct" for the
    curated-feed pass) — not necessarily where the restaurant actually is.
    Google News matches on keyword overlap, not geography: a citywide
    roundup that happens to mention a Brooklyn spot can turn up under the
    Manhattan query just as easily as a Manhattan one turns up under
    Brooklyn's. The extracted neighborhood/borough is the better signal
    whenever we actually have one — that's the `confident=True` case;
    falling back to search_tier is a guess, not a fact, and callers should
    treat it that way.

    Both fields are free text out of a language model, so they are resolved
    through core/geo_nyc.py rather than matched as substrings. That check used
    to be `"greenpoint" in neighborhood.lower()`, which knew about exactly one
    of Brooklyn's nineteen neighborhoods and was happy to match "Greenpointe
    Bar & Grill" in Michigan.

    Resolving also means a neighborhood alone now implies its borough: an
    extraction that says "Bushwick" and nothing else lands in the Brooklyn tier,
    where before it fell through to the search tier as a guess.
    """
    resolved_neighborhood = geo.resolve_neighborhood(neighborhood or "")
    if resolved_neighborhood == "greenpoint":
        return "greenpoint", True

    resolved_borough = geo.resolve_borough(borough or "")
    if resolved_borough is None and resolved_neighborhood:
        resolved_borough = geo.NEIGHBORHOOD_TO_BOROUGH.get(resolved_neighborhood)

    if resolved_borough in ("manhattan", "brooklyn"):
        return resolved_borough, True
    return search_tier, False


def _build_extraction_prompt(articles: List[Article]) -> str:
    lines = []
    for i, a in enumerate(articles):
        lines.append("{}. {}{}".format(i, a.title, " ({})".format(a.source) if a.source else ""))
        published = _parse_published_at(a.published_at)
        if published is not None:
            lines.append("   Published: {}".format(published.isoformat()))
        if a.body_text:
            lines.append("   Article text: {}".format(a.body_text))
    listing = "\n".join(lines)

    return """Today's date is {today}. Here are {count} news items from a search for NYC restaurant openings, numbered. Some include the article's own text beneath the headline — when present, treat it as far more reliable than the headline alone for the name, opening date, and neighborhood, since the headline is only a summary. A single numbered item's article text may describe more than one distinct restaurant (a weekly roundup, for example) — extract each one as its own object, all sharing that item's number.

Pay attention to each item's publication date against today's date. An article is a snapshot of when it was written, not of today: a piece from several months ago saying a restaurant "will open next month" describes something that has almost certainly opened by now. Resolve every relative date ("next month", "this spring", "in the fall") against that item's own publication date, not against today.

{listing}

Identify ONLY the items that are genuinely about a NEW restaurant, bar, or cafe IN NEW YORK CITY that has recently opened or is about to open, AND that name the specific restaurant. Some of these sources also cover other cities — skip anything located anywhere else (Los Angeles, Atlanta, Miami, wherever), no matter how appealing. Exclude "best of" listicles, anniversary retrospectives, pieces about a restaurant permanently closing, and anything unrelated to a specific new opening. Also exclude any item that describes an opening (or several) without actually naming the restaurant — e.g. "Two New Steakhouses Open in Midtown" or "A West Village Restaurant Returns" — even if it's clearly about a real opening, UNLESS its article text below actually names it. Never invent a descriptive placeholder name (like "unnamed Midtown steakhouse") to stand in for a name nothing here gives you; skip that item entirely instead. Exclude anything that isn't meant to last: a one-day return, a dinner or tasting event, a takeover, a guest-chef series, and any pop-up or residency, however long it runs. A lasting restaurant that began as a pop-up counts as lasting. If none of the items describe a genuine, named new opening, return an empty array — do not invent one just because items were provided.

For each genuine, named new opening, respond with an object: {{"source_index": <the number of the item it came from>, "name": "restaurant name, exactly as given", "city": "the city this restaurant is in — New York if it's an NYC opening, or the actual city if the item slipped through from somewhere else", "neighborhood": "neighborhood if mentioned, else null", "borough": "Brooklyn, Manhattan, Queens, etc if determinable, else null", "cuisine": "cuisine type if mentioned, else null", "summary": "one sentence describing what's opening, based only on what's given here — do not invent details", "stay": "'temporary' if this is an event, a pop-up, a residency or anything else with an end, 'lasting' if it is meant to stay, or null if nothing here says", "opening_status": "one of: already_open (described in the past tense or as a current fact — opened, debuted, is now open — even without a specific date), opening_soon (announced but not yet open, with nothing suggesting it's a distant plan), or future_announcement (a press release or plan for something well out — no firm near-term opening implied)", "opening_date": "your best estimate of when it opened or opens, as YYYY-MM-DD if a specific date is given (including relative ones like 'this weekend' or 'last month', resolved against that item's publication date), YYYY-MM if only a month is given, YYYY if only a year is given, or null if nothing here gives timing information — never guess a date nothing supports", "opening_date_basis": "where that date came from — 'stated' if the text named that exact day, 'relative' if you worked the day out from wording like 'this weekend' or 'opens Friday', 'month' if only a month was given, 'year' if only a year, or null alongside a null date. Be honest here rather than flattering: 'stated' is reserved for a day the text actually names", "buzz_signal": "a short quote or close paraphrase, in the article's own words, of anything signaling real anticipation or popularity — 'highly anticipated', from the team behind a specific known hit, 'sold out its first week', a chef with a notable track record — or null if nothing here actually supports one; never invent buzz just because a restaurant sounds appealing"}}.

Respond with ONLY a JSON array, no markdown fences, no preamble.""".format(
        today=now_local().date().isoformat(), count=len(articles), listing=listing
    )


# Loose on purpose: "New York", "NYC", "New York, NY", a bare borough name —
# all count as in-area. Only a value that names somewhere else entirely
# ("Los Angeles", "Atlanta") reads as out-of-area.
def _is_out_of_area(city: Optional[str], borough: Optional[str]) -> bool:
    """True when the extraction affirmatively placed this somewhere other
    than NYC. Null/blank values never exclude — most legit NYC articles
    don't restate the city, and this check exists for the national sources
    (Resy's blog) whose non-NYC coverage is explicit about where it is.

    Delegates to core/geo_nyc.py so "is this New York" has one definition
    shared with city, instead of a local tuple of substrings that drifts."""
    for value in (city, borough):
        if value and not geo.is_in_nyc(borough=value, city=value):
            return True
    return False


# The longest one reading of an article may keep a place out of the queue.
MAX_SNOOZE_DAYS = 365


def _snooze_premature(
    existing: Discovery, opening_date: Optional[date_type], precision: Optional[str] = None
) -> None:
    """A candidate later recognized as premature might match a Discovery
    created before that check existed (or before this candidate's own
    opening_date/opening_status was known) — nothing else ever revisits an
    already-created row, so without this it stays in the active queue
    forever. Snoozes it until roughly when it'll actually be within the
    look-ahead window, or the standard snooze length when there's no date to
    compute from. Only ever extends a snooze, never shortens one — the goal
    is "stop cluttering the active queue," not overriding a human's own
    snooze choice. Never past MAX_SNOOZE_DAYS either: the date is a model's
    reading, and one wrong year would otherwise hide a place for decades."""
    if opening_date is not None:
        if existing.opening_date is None:
            existing.opening_date = opening_date
            existing.opening_date_precision = precision
        resurface_at = datetime.combine(
            opening_date - timedelta(days=settings.discovery_max_days_ahead), datetime.min.time()
        )
        resurface_at = min(
            max(resurface_at, now_local()), now_local() + timedelta(days=MAX_SNOOZE_DAYS)
        )
    else:
        resurface_at = now_local() + timedelta(days=settings.discovery_snooze_days)

    if existing.snoozed_until is None or resurface_at > existing.snoozed_until:
        existing.snoozed_until = resurface_at


# Articles shown per entry when the batch is checked. The text of each is
# long, and a fourth source rarely changes the answer.
MAX_SOURCES_SHOWN = 3


def _build_validation_prompt(created_pairs: List[tuple]) -> str:
    lines = []
    for i, (row, articles) in enumerate(created_pairs):
        lines.append(
            "{}. name: {} | neighborhood: {} | borough: {} | cuisine: {} | "
            "opening_date: {} (basis: {})".format(
                i, row.name, row.neighborhood, row.borough, row.cuisine,
                row.opening_date, row.opening_date_precision or "unknown",
            )
        )
        for article in articles[:MAX_SOURCES_SHOWN]:
            lines.append("   Source headline: {}".format(article.title))
            if article.body_text:
                lines.append("   Article text: {}".format(article.body_text))
    listing = "\n".join(lines)

    return """Today's date is {today}. Below are restaurant-opening entries just extracted from news coverage, each followed by the source or sources that named it. Review each entry against its own sources.

{listing}

For each entry, respond with an object: {{"index": <the entry's number>, "verdict": "ok" or "remove", "neighborhood": ..., "borough": ..., "cuisine": ..., "opening_date": ..., "opening_date_basis": ...}}.

Rules:
- "remove" ONLY when the entry is clearly wrong as a whole: not actually a specific restaurant/bar/cafe (a venue, a chef's name, an event), not meant to last (a one-day return, a dinner event, a takeover, a pop-up or residency of any length; a lasting restaurant that began as a pop-up is fine), not in New York City, not genuinely a new or upcoming opening, or a name that is a description rather than a name. An entry with several sources is wrong only if none of them supports it. When in doubt, "ok" — a human reviews everything downstream.
- For the field values: provide a value ONLY where the source text supports filling a blank (currently None) or correcting a clear error — otherwise null. Do not restate values that are already correct; null means "no change". opening_date must be YYYY-MM-DD, YYYY-MM, or YYYY, and only what the source text actually supports.
- Each entry's current basis is shown above. If the article text names an exact day where the entry only has a month, give the full date and set opening_date_basis to "stated" — that correction is one of the most useful things this pass can do. Use "stated" only for a day the text actually names; "relative" for one you worked out from wording like "opens Friday"; "month" or "year" when that's all the text supports.

Respond with ONLY a JSON array, one object per entry, no markdown fences, no preamble.""".format(
        today=now_local().date().isoformat(), listing=listing
    )


def _validate_created(
    db: Session, result: DiscoveryTierResult, created_pairs: List[tuple], seen_this_run: dict,
    written_on: Optional[date_type] = None,
) -> None:
    """A second, focused pass over rows this batch just created: fill what
    the batch extraction left blank, correct clear errors, and withdraw
    entries that aren't real NYC openings after all. Focused-per-row review
    catches what a 40-item batch prompt misses. Best-effort — any provider
    failure or malformed reply leaves the batch exactly as extraction built
    it, never worse. Only ever touches rows created in this run (still
    uncommitted, never seen by a human), which is what makes withdrawal via
    expunge safe."""
    try:
        # With thinking: this is a judgment, and Haiku let 13 wrong entries
        # through without it against 4 with it (Dec 30).
        _, verdicts = _ask(_build_validation_prompt(created_pairs), MAX_TOKENS, _VERDICT, thinking=True)
    except ProviderError as exc:
        log.warning("validation pass failed, keeping batch as extracted: %s", exc)
        return

    if not isinstance(verdicts, list):
        log.warning("validation pass returned a malformed response, keeping batch as extracted")
        return

    withdrawn = set()

    def withdraw(index: int, row: Discovery) -> None:
        withdrawn.add(index)
        db.expunge(row)
        # Forgotten by name too, or a later source in this run would be folded
        # into a row that is never saved. More than one wording can point at it.
        for norm in [n for n, held in seen_this_run.items() if held is row]:
            del seen_this_run[norm]
        result.created -= 1
        result.removed_by_validation += 1

    for verdict in verdicts:
        if not isinstance(verdict, dict):
            continue
        index = verdict.get("index")
        if not (isinstance(index, int) and 0 <= index < len(created_pairs)):
            continue
        if index in withdrawn:
            continue  # models repeat themselves; the first withdrawal stands
        row, articles = created_pairs[index]

        if (_clean(verdict.get("verdict")) or "").lower() == "remove":
            withdraw(index, row)
            log.info("validation withdrew %r", row.name)
            continue

        neighborhood = _clean(verdict.get("neighborhood"))
        borough = _clean(verdict.get("borough"))
        if neighborhood:
            row.neighborhood = neighborhood
        if borough:
            row.borough = borough
        if (neighborhood or borough) and not _is_out_of_area(None, row.borough):
            display_tier, confident = _infer_display_tier(
                row.priority_tier, row.neighborhood, row.borough
            )
            if confident:
                row.priority_tier = display_tier

        if row.cuisine is None:
            row.cuisine = _clean(verdict.get("cuisine"))

        # This pass reads full article text aimed at one row, so it's the
        # best chance of a genuinely stated day — it has to be able to
        # *improve* a date, not just fill a blank. Extraction's fabricated
        # "2026-08-01" for "opening in August" should lose to a validator
        # that read "opens August 14" in the body.
        filled, parsed_precision = _parse_opening_date(verdict.get("opening_date"))
        basis = _basis_for(verdict, parsed_precision)
        filled, status = _in_its_year(row.name, filled, basis, row.opening_status, articles, written_on)
        if filled is not None and _precision_rank(filled, basis) > _precision_rank(
            row.opening_date, row.opening_date_precision
        ):
            # The premature cutoff runs on any accepted upgrade, not just a
            # fill — otherwise an in-window "2026-09" upgraded here to
            # "2027-03-15" would survive as non-premature. Measured from
            # the earliest the interval could mean (the stored value), so a
            # vague "sometime in 2026" read mid-2026 isn't snoozed for
            # something that may already have happened.
            days_ahead = (filled - now_local().date()).days
            if days_ahead > settings.discovery_max_days_ahead:
                withdraw(index, row)
                log.info("validation withdrew %r (opens %s)", row.name, filled)
                continue
            row.opening_date = filled
            row.opening_date_precision = basis
            row.opening_status = status


def _apply_sighting(
    row: Discovery, opening_date, date_basis, published_at, buzz_note,
    stored_status, display_tier, confident,
) -> None:
    """Fold one fresh mention into a Discovery we already hold.

    Used both for a row loaded from the database and for one created
    earlier in this same run — a restaurant named by several of the
    fourteen sources a run now reads should end up with the best of what
    they collectively knew, not merely whatever the first one happened to
    say."""
    row.last_seen_at = now_local()
    row.times_seen += 1

    if opening_date is not None:
        incoming = _precision_rank(opening_date, date_basis)
        current = _precision_rank(row.opening_date, row.opening_date_precision)
        # A better-sourced date replaces a worse one, which is the whole
        # point of researching. At equal precision the freshest article
        # wins — announced dates slip, and without this an original "opens
        # April 15" could never be corrected by a later, equally specific
        # "opened August 2".
        newer_source = (
            published_at is not None
            and row.source_published_at is not None
            and published_at > row.source_published_at
        )
        if incoming > current or (incoming == current and newer_source):
            row.opening_date = opening_date
            row.opening_date_precision = date_basis

    if row.buzz_note is None and buzz_note is not None:
        row.buzz_note = buzz_note

    if published_at is not None and (
        row.source_published_at is None or published_at > row.source_published_at
    ):
        # Always track the freshest article backing this row, so "how old is
        # what we know" stays accurate — a new article re-asserting "opening
        # soon" resets the staleness clock, which is exactly right.
        row.source_published_at = published_at

    if stored_status is not None and (
        row.opening_status is None
        or (row.opening_status == "opening_soon" and stored_status == "already_open")
    ):
        # Status only ever moves forward: an announced place opens. A later
        # article claiming a place that already opened is merely "opening
        # soon" is stale coverage, not news.
        row.opening_status = stored_status

    if confident:
        # Only a real extracted location overwrites an existing section — a
        # later low-confidence (search-tier-fallback) pass must never
        # clobber an earlier accurate one.
        row.priority_tier = display_tier


def _what_was_read(article: Optional[Article], articles: List[Article]) -> str:
    """The text a candidate's name has to come from: its own article, or the
    whole batch when the model didn't say which one it meant."""
    return " ".join(
        "{} {}".format(_headline_key(a), a.body_text or "")
        for a in ([article] if article is not None else articles)
    )


def _known_places(db: Session, seen_this_run: dict) -> PlaceIndex:
    """Every place already held, plus the ones this run has added, which a
    SELECT can't see yet."""
    unsaved = {id(row): row for row in seen_this_run.values() if row in db.new}
    return PlaceIndex.of([*db.scalars(select(Discovery)).all(), *unsaved.values()])


def _run_batch(
    db: Session, tier: str, query: str, articles: List[Article],
    existing_restaurant_names: set, seen_this_run: dict, updates_only: bool = False,
    prompt_builder=None, max_tokens: Optional[int] = None,
) -> DiscoveryTierResult:
    """Extraction + dedup + create/update for one already-fetched batch of
    items — shared by the Google News tiers, the curated direct-source pass,
    and the stale re-check. `tier` is the fallback label _infer_display_tier
    uses when it can't resolve a real location from the candidate itself,
    not necessarily the search tier that found these articles.

    updates_only skips creating anything new — used by the re-check pass,
    whose searches are aimed at restaurants already in the queue. A name
    that search happens to turn up alongside them isn't a discovery this
    pass went looking for, and would carry a fallback tier that means
    nothing to the UI."""
    result = DiscoveryTierResult(
        tier=tier, query=query, articles_found=len(articles), candidates_extracted=0,
        created=0, updated=0, skipped_dedup=0, skipped_premature=0,
    )

    if not articles:
        return result

    try:
        provider, candidates = _ask(
            (prompt_builder or _build_extraction_prompt)(articles), max_tokens or MAX_TOKENS, _CANDIDATE
        )
    except ProviderError as exc:
        result.error = "extraction failed: {}".format(exc)
        return result

    result.provider_used = provider

    if not isinstance(candidates, list):
        result.error = "extraction returned a malformed response (expected a list)"
        return result

    result.candidates_extracted = len(candidates)
    created_pairs: List[tuple] = []
    known = _known_places(db, seen_this_run)
    # A standing list has no date of its own, and is read as today's.
    written_on = now_local().date() if tier == "pages" else None

    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        name = _clean(candidate.get("name"))
        if not name or _looks_like_a_placeholder_name(name):
            continue

        source_index = candidate.get("source_index")
        article = (
            articles[source_index]
            if isinstance(source_index, int) and 0 <= source_index < len(articles)
            else None
        )
        if article is not None and core_words(name) and not is_grounded(name, _what_was_read(article, articles)):
            # A slip of the number, when another item does name it.
            article = next((a for a in articles if is_grounded(name, _what_was_read(a, articles))), article)
        if is_a_description(name, article is not None and not article.body_text) or not is_grounded(
            name, _what_was_read(article, articles)
        ):
            # Told not to, a model still names the nameless: with a phrase
            # about the place, or with a restaurant the source never mentions.
            # Both change from day to day, so each day added another row.
            log.info("no such name in the source: %r", name)
            result.skipped_unnamed += 1
            continue

        norm = normalize_name(name)
        if norm in existing_restaurant_names or name_key(name) in existing_restaurant_names:
            result.skipped_dedup += 1
            continue

        if _is_out_of_area(_clean(candidate.get("city")), _clean(candidate.get("borough"))):
            # Extracted fine, just not in NYC — the national sources (Resy's
            # blog) legitimately cover other cities' openings too.
            result.skipped_out_of_area += 1
            continue

        if (_clean(candidate.get("stay")) or "").lower() == "temporary" or says_it_is_temporary(
            _clean(candidate.get("summary"))
        ):
            # The owner's choice (2026-12-29): only places meant to last.
            result.skipped_temporary += 1
            continue

        raw_status = (_clean(candidate.get("opening_status")) or "").lower()
        opening_date, parsed_precision = _parse_opening_date(candidate.get("opening_date"))
        date_basis = _basis_for(candidate, parsed_precision)
        if raw_status not in ("already_open", "opening_soon", "future_announcement"):
            raw_status = ""
        # Before anything below reads either: they decide what is hidden.
        opening_date, settled_status = _in_its_year(
            name, opening_date, date_basis, raw_status or None,
            [article] if article is not None else [], written_on,
        )
        raw_status = settled_status or ""
        status = raw_status or "already_open"
        # Only what the article actually said is worth persisting — when the
        # extraction gave nothing and `status` above is just the default,
        # store null rather than a guess dressed up as knowledge.
        stored_status = raw_status if raw_status in ("already_open", "opening_soon") else None

        published_at = _parse_published_at(article.published_at) if article is not None else None
        if opening_date is None and status == "already_open" and not updates_only:
            # "The article ran today, so it opened around today" is a fair
            # guess for a tier pass reading current news. It is not one for
            # a targeted re-search months later: a March opening looked up
            # in August would get stamped with August and wear a "Just
            # opened" badge. In that mode, no date beats a wrong one.
            opening_date = published_at
            date_basis = "inferred" if published_at is not None else None
        buzz_note = _clean(candidate.get("buzz_signal"))

        # "This is still a distant plan" is a claim about the present, so it
        # is only worth anything from an article written recently. Read off a
        # months-old piece it means the opposite of what it says: the place
        # has probably opened since. Live incident — Pizza 4P's, announced
        # in March, was snoozed out of the queue for 60 days in August on the
        # strength of that same March article.
        verdict_is_current = (
            published_at is None
            or (now_local().date() - published_at).days <= settings.discovery_recheck_after_days
        )
        is_premature = (status == "future_announcement" and verdict_is_current) or (
            # A far-out date is a fact rather than a reading of the present,
            # so it stands however old the article is. Belt and suspenders
            # for a specific date given despite an "opening_soon" tag.
            # Measured from the earliest the date could mean (a month/year
            # value is stored as its first day), so something that may
            # already have opened is never snoozed as premature.
            opening_date is not None
            and (opening_date - now_local().date()).days > settings.discovery_max_days_ahead
        )

        # A row created earlier in this same run isn't visible to a SELECT
        # yet — the session commits once at the very end with autoflush off
        # (see database.py) — so it's held by name here. Reaching it
        # directly is what lets a later, better source enrich it instead of
        # being thrown away: a run now reads fourteen sources, and the one
        # that happens to go first is rarely the one with the exact date.
        existing = seen_this_run.get(norm) or db.scalar(
            select(Discovery).where(Discovery.normalized_name == norm)
        )
        if existing is None:
            # Not under these exact words. It may still be a place already
            # held under others.
            same = known.find(
                place(
                    name, _clean(candidate.get("neighborhood")), _clean(candidate.get("borough")),
                    article.link if article else None, opening_date, date_basis,
                ),
                headline=_headline_key(article) if article is not None and not article.body_text else None,
            )
            existing = same[0] if same else None

        if is_premature and updates_only:
            # A targeted re-search turning up an old "coming eventually"
            # piece must not snooze the very row it was sent to resolve,
            # nor leak into the run's "N premature" line as though today's
            # news produced it.
            continue

        if is_premature:
            # A "set to open in 2027" press release, not something
            # actionable yet — excluded on the model's own read, not a
            # brittle date-string parse (plenty of these never state an
            # actual date at all). A row already sitting in the queue from
            # before this was known gets snoozed, not just silently ignored
            # — see _snooze_premature.
            result.skipped_premature += 1
            if existing is not None and existing.status != "dismissed":
                seen_this_run[norm] = existing
                existing.times_seen += 1
                if existing.buzz_note is None and buzz_note is not None:
                    existing.buzz_note = buzz_note
                _snooze_premature(existing, opening_date, date_basis)
            continue

        display_tier, confident = _infer_display_tier(
            tier, _clean(candidate.get("neighborhood")), _clean(candidate.get("borough"))
        )

        if existing is not None:
            seen_this_run[norm] = existing
            if existing.status == "dismissed":
                result.skipped_dedup += 1
                continue
            # Still active (new, or already approved) — just note it turned up
            # again. Snooze clock is left alone: reappearing on its original
            # schedule, not pushed back because a new article mentioned it.
            _apply_sighting(
                existing, opening_date=opening_date, date_basis=date_basis,
                published_at=published_at, buzz_note=buzz_note, stored_status=stored_status,
                display_tier=display_tier, confident=confident,
            )
            result.updated += 1
            for row, sources in created_pairs:
                if row is existing and article is not None and article not in sources:
                    sources.append(article)
            continue

        if updates_only:
            continue

        row = Discovery(
            name=name,
            normalized_name=norm,
            neighborhood=_clean(candidate.get("neighborhood")),
            borough=_clean(candidate.get("borough")),
            cuisine=_clean(candidate.get("cuisine")),
            summary=_clean(candidate.get("summary")),
            source_url=article.link if article else None,
            source_name=article.source if article else None,
            opening_date=opening_date,
            opening_date_precision=date_basis,
            opening_status=stored_status,
            source_published_at=published_at,
            # Set here rather than left to the column default, which only
            # applies at flush — and this row stays unflushed until the end
            # of the run, where a later source may well fold into it first.
            times_seen=1,
            buzz_note=buzz_note,
            priority_tier=display_tier,
            status="new",
            extraction_provider=provider,
            # Seeded rather than left null-means-due-now: this row was just
            # built from current news, so a targeted search tomorrow would
            # only re-read the same articles.
            research_next_at=_research_due_at(settings.discovery_recheck_after_days),
        )
        db.add(row)
        # Registered by name immediately: it won't be visible to a SELECT
        # until the run's single commit, so this is the only way a later
        # source in the same run can find it — to enrich it, and to avoid
        # inserting a second row with the same normalized_name.
        seen_this_run[norm] = row
        known.add(row)
        created_pairs.append((row, [article] if article is not None else []))
        result.created += 1

    if created_pairs and settings.discovery_validation_enabled:
        _validate_created(db, result, created_pairs, seen_this_run, written_on)

    return result


def _process_tier(
    db: Session, tier: str, query: str, existing_restaurant_names: set, seen_this_run: dict
) -> DiscoveryTierResult:
    """The Google News path for one geographic tier: fetch, then hand off to
    the shared batch processor."""
    try:
        articles = fetch_google_news_rss(query, limit=settings.discovery_articles_per_tier)
    except Exception as exc:
        return DiscoveryTierResult(
            tier=tier, query=query, articles_found=0, candidates_extracted=0,
            created=0, updated=0, skipped_dedup=0, skipped_premature=0,
            error="fetch failed: {}".format(exc),
        )
    return _run_batch(db, tier, query, articles, existing_restaurant_names, seen_this_run)


def _enrich_body_text(article: Article) -> Article:
    """If the feed's own content wasn't rich enough, fetch the article's own
    link (a real, direct URL for a curated source — never a Google
    redirect) and read it with trafilatura. Best-effort: fetch_article_body
    never raises, so a dead page just leaves that article headline-only."""
    body = article.body_text or ""
    if len(body) >= settings.discovery_rich_content_threshold:
        return article.model_copy(update={"body_text": body[: settings.discovery_body_text_max_chars]})
    if not article.link:
        return article
    fetched = fetch_article_body(article.link)
    if not fetched:
        return article
    return article.model_copy(update={"body_text": fetched[: settings.discovery_body_text_max_chars]})


def _process_direct_sources(
    db: Session, existing_restaurant_names: set, seen_this_run: dict
) -> DiscoveryTierResult:
    """The curated-feed path: every configured publisher feed, enriched and
    combined into one batch. One feed's failure doesn't take down the
    others; only every configured feed failing surfaces as a tier error. A
    partial failure (some feeds broke, not all) still lets the run succeed —
    but is logged, not swallowed, so a feed URL that's moved or started
    403ing doesn't sit silently broken indefinitely."""
    feed_urls = settings.discovery_direct_feed_url_list
    articles: List[Article] = []
    failures: List[str] = []
    for url in feed_urls:
        try:
            fetched = fetch_direct_feed(url, limit=settings.discovery_direct_feed_entry_cap)
            # Enrichment lives inside this try too: fetch_article_body is
            # documented to never raise, but a feed's own failure shouldn't
            # depend on that holding forever — one bad feed still can't take
            # the others down either way.
            articles.extend(_enrich_body_text(a) for a in fetched)
        except Exception as exc:
            log.warning("curated feed failed: %s (%s)", url, exc)
            failures.append("{}: {}".format(url, exc))

    if failures and len(failures) == len(feed_urls):
        return DiscoveryTierResult(
            tier="direct", query="curated direct feeds", articles_found=0, candidates_extracted=0,
            created=0, updated=0, skipped_dedup=0, skipped_premature=0,
            error="all curated feeds failed: {}".format("; ".join(failures)),
        )

    return _run_batch(db, "direct", "curated direct feeds", articles, existing_restaurant_names, seen_this_run)


def _needs_research(row: Discovery) -> bool:
    """Whether we still owe this row a real opening date.

    Two populations. The obvious one is anything without a day we can
    actually stand behind — no date, a fabricated first-of-month, or an
    article's publish date standing in. The second is easy to miss:
    a row with a perfectly precise date that has come and gone while the
    status still says "opening soon". Announced dates slip constantly, and
    nothing else catches that — the frontend deliberately trusts a date
    when it has one, so the card would assert a wrong day forever."""
    if not row.is_active:
        return False

    # A row whose name is a placeholder cannot be researched by name, and name
    # is all the research pass has: the query is "<name> <where> restaurant".
    # "unnamed bar restaurant" searches for the literal word "unnamed" and
    # finds nothing, which leaves the precision unresolved, which makes it due
    # again — a loop that costs a search and an extraction every run and can
    # never end.
    #
    # `_run_batch` has rejected these at creation since the backstop went in, so
    # this is about rows that predate it. They are kept rather than deleted:
    # "a bar is opening in Carroll Gardens" is real information even without a
    # name, and the card says so. It just is not a question search can answer.
    if _looks_like_a_placeholder_name(row.name or ""):
        return False

    if row.opening_date_precision not in ("stated", "relative"):
        return True
    return (
        row.opening_status == "opening_soon"
        and row.opening_date is not None
        and row.opening_date < now_local().date()
    )


def _research_due_at(days: int) -> datetime:
    """Due at the start of the day `days` out, not `now + days`.

    Research is the last pass of a run, so an exact-24h due time lands
    minutes after the next run *starts* — any run that finishes faster than
    the one that scheduled it would skip the row for a whole extra day."""
    return datetime.combine(now_local().date() + timedelta(days=days), datetime.min.time())


def _select_for_research(db: Session, seen_this_run: dict) -> List[Discovery]:
    """Which rows get a targeted search this run, in priority order.

    Filtering happens in Python because `is_active` is a property over
    status and the snooze clock, not a column — a SQL LIMIT would silently
    under-fill the cap by counting rows it then discards.

    Ordered by how overdue a row is, oldest first, with a couple of slots
    held back for rows that have never been researched. Ordering purely by
    attempt count would invert the intent: a row overdue by six months
    would always lose to one overdue by an hour, and "never give up" would
    quietly become "never get to". Ordering purely by due date lets a large
    backlog crowd out today's finds. Reserving a slice for newcomers is the
    only arrangement where neither side can starve the other."""
    now = now_local()
    due = [
        row for row in db.scalars(select(Discovery)).all()
        if _needs_research(row)
        and row.normalized_name not in seen_this_run
        and (row.research_next_at is None or row.research_next_at <= now)
    ]

    # None sorts first deliberately: a row that has never been scheduled is
    # the most overdue thing there is.
    def by_due(row: Discovery):
        return (row.research_next_at is not None, row.research_next_at or now)

    cap = settings.discovery_research_max_rows
    reserved = min(settings.discovery_research_reserved_new, cap)
    newcomers = sorted([r for r in due if r.research_attempts == 0], key=by_due)
    picked = newcomers[:reserved]
    remaining = [r for r in due if r not in picked]
    picked.extend(sorted(remaining, key=by_due)[: cap - len(picked)])
    return picked


def _build_research_prompt(row: Discovery, articles: List[Article]) -> str:
    lines = []
    for i, a in enumerate(articles):
        lines.append("{}. {}{}".format(i, a.title, " ({})".format(a.source) if a.source else ""))
        published = _parse_published_at(a.published_at)
        if published is not None:
            lines.append("   Published: {}".format(published.isoformat()))
        if a.body_text:
            lines.append("   Article text: {}".format(a.body_text))
    listing = "\n".join(lines)

    where = ", ".join(part for part in (row.neighborhood, row.borough) if part)
    return """Today's date is {today}. We already track a restaurant called "{name}"{where}, and we're trying to pin down exactly when it opened. Here is recent coverage that mentions it, or something like it:

{listing}

These articles are not necessarily announcements — a review, a roundup, or a passing mention is just as useful, and often more reliable, because it usually refers to when the place opened as a matter of record ("which opened in June", "since debuting last month"). Use any of it.

Respond with ONLY a JSON object, no markdown fences, no preamble: {{"is_same_restaurant": true or false, "opening_date": "YYYY-MM-DD, YYYY-MM, YYYY, or null", "opening_date_basis": "stated, relative, month, year, or null", "source_index": <the number of the article the date came from, or null>, "opening_status": "already_open, opening_soon, or null"}}.

Rules:
- Set is_same_restaurant false if this coverage is about a different place that happens to share a name — a location in another city, or an unrelated business. Everything else is then ignored, which is the right outcome: a wrong date is worse than no date.
- opening_date: resolve any relative wording against the publication date of the article it came from, not today. Null if nothing here supports a date.
- opening_date_basis: "stated" only for a day the text actually names. "relative" for a day you worked out from wording. "month"/"year" when that's all there is.
- opening_status: "already_open" if the coverage treats it as open, "opening_soon" if it's still described as upcoming, null if you genuinely can't tell.""".format(
        today=now_local().date().isoformat(),
        name=row.name,
        where=" in {}".format(where) if where else "",
        listing=listing,
    )


def _headline_key(article: Article) -> str:
    """A headline stripped of its Google News source suffix, for comparing
    the same story arriving from two routes.

    Google News renders titles as "Real Headline - Publisher", while the
    publisher's own feed carries just "Real Headline" — so a naive
    comparison never matches, and the model gets the same article twice."""
    title = article.title or ""
    if article.source:
        suffix = " - {}".format(article.source)
        if title.endswith(suffix):
            return title[: -len(suffix)]
    return title


def _research_queries(row: Discovery, deep: bool) -> List[str]:
    """What to ask the news index about one restaurant.

    The routine pass asks once, since it runs against every unresolved row
    on a schedule. A deep pass — requested by hand for one restaurant that
    matters — asks several ways, because the phrasing that surfaces a date
    is unpredictable: "opens" finds announcements, "opened" finds the
    retrospective coverage that usually states the day, and the bare name
    reaches outlets that never mention the neighborhood."""
    where = row.neighborhood or row.borough or ""
    base = " ".join(part for part in (row.name, where, "restaurant") if part)
    if not deep:
        return [base]
    return list(dict.fromkeys(
        q for q in (
            base,
            " ".join(part for part in (row.name, where, "opened") if part),
            " ".join(part for part in (row.name, where, "opening date") if part),
            "{} review".format(row.name),
            row.name,
        ) if q.strip()
    ))


def _research_one(row: Discovery, deep: bool = False) -> bool:
    """One targeted search for one row. True when the search and extraction
    both actually ran, whatever they concluded — that's what earns an
    attempt against the backoff. A failure to even ask must not push a row
    toward the slow tier.

    Deliberately one row per call rather than many batched: the answers are
    per-restaurant, and a shared prompt invites the model to attribute one
    article's date to another's restaurant."""
    articles: List[Article] = []
    reached_a_source = False

    # No `db`: this reads sources and writes its findings onto `row`, which is
    # already attached to the caller's session. The parameter was here and
    # unread — which reads as "this function persists something", and it does
    # not. Both callers commit.
    per_query = settings.discovery_research_per_row * (2 if deep else 1)
    for query in _research_queries(row, deep):
        try:
            articles.extend(fetch_google_news_rss(query, limit=per_query))
            reached_a_source = True
        except Exception as exc:
            log.warning("research news search failed for %r: %s", row.name, exc)

    # General web search, when it's configured. This is the only source that
    # can reach a date living somewhere we don't follow — a restaurant's own
    # site, a neighborhood blog, a forum thread — and its results carry
    # real URLs, so the body actually gets read. A no-op when nobody has set
    # a backend up.
    for query in _research_queries(row, deep):
        hits = search_web(query, limit=settings.web_search_results_per_query)
        if hits:
            reached_a_source = True
        # A restaurant's name ranks its Resy or OpenTable page near the top,
        # and this pass runs on a schedule: such a hit is dropped here, before
        # it takes one of the `keep` places, and fetch_article_body would
        # refuse it anyway.
        articles.extend(
            Article(title=hit.title, link=hit.url, body_text=hit.snippet or None)
            for hit in hits
            if not on_a_booking_platform(hit.url)
        )
        if not deep:
            break  # the routine pass asks once; the button asks every way

    # Google News finds the right coverage but its links are unresolvable
    # redirects, so those articles arrive headline-only — enough to tell that
    # a place is open, never enough to say when. Each publisher's own search
    # returns real links and article text, which is where an actual date
    # comes from. Non-WordPress publishers just fail here and are skipped.
    for domain in settings.discovery_research_search_domain_list:
        try:
            articles.extend(search_publisher_feed(domain, row.name, limit=3))
            reached_a_source = True
        except Exception as exc:
            log.debug("publisher search unavailable at %s for %r: %s", domain, row.name, exc)

    if not reached_a_source:
        return False
    if not articles:
        return True  # asked and answered: nothing published about it

    # The same story reaches us from both routes; the publisher copy is the
    # useful one, and it sorts first because it actually carries body text.
    articles.sort(key=lambda a: len(a.body_text or ""), reverse=True)
    deduped, seen_titles = [], set()
    for article in articles:
        key = normalize_name(_headline_key(article))
        if key in seen_titles:
            continue
        seen_titles.add(key)
        deduped.append(article)
    keep = settings.discovery_research_per_row * (6 if deep else 2)
    articles = [_enrich_body_text(a) for a in deduped[:keep]]
    try:
        # With thinking too: without it Haiku read "opens Friday" as the day the
        # article ran (Dec 30), and the date is the whole question here.
        _, answer = _ask(_build_research_prompt(row, articles), MAX_TOKENS, _OPENING, thinking=True)
    except ProviderError as exc:
        log.warning("research extraction failed for %r: %s", row.name, exc)
        return False

    # parse_json_array hands back a list, a lone object wrapped as one item;
    # the prompt asks for one object.
    if isinstance(answer, list):
        answer = answer[0] if answer and isinstance(answer[0], dict) else None
    if not isinstance(answer, dict):
        log.warning("research returned an unusable shape for %r", row.name)
        return True

    if answer.get("is_same_restaurant") is False:
        log.info("research: coverage for %r was a different restaurant", row.name)
        return True

    found, parsed_precision = _parse_opening_date(answer.get("opening_date"))
    basis = _basis_for(answer, parsed_precision)
    source_index = answer.get("source_index")
    source = (
        articles[source_index]
        if isinstance(source_index, int) and 0 <= source_index < len(articles)
        else None
    )
    status = (_clean(answer.get("opening_status")) or "").lower()
    found, status = _in_its_year(
        row.name, found, basis, status if status in ("already_open", "opening_soon") else None,
        [source] if source is not None else [],
    )
    incoming = _precision_rank(found, basis)
    current = _precision_rank(row.opening_date, row.opening_date_precision)
    # At equal precision the newer article wins, as in _apply_sighting: an
    # announced date slips, and the later article is the one that knows.
    published = _parse_published_at(source.published_at) if source is not None else None
    newer_source = (
        published is not None
        and row.source_published_at is not None
        and published > row.source_published_at
    )
    if found is not None and (
        incoming > current
        or (incoming == current and newer_source and found != row.opening_date)
    ):
        log.info(
            "research: %r %s -> %s (%s)", row.name, row.opening_date, found, basis
        )
        row.opening_date = found
        row.opening_date_precision = basis
        if newer_source:
            row.source_published_at = published

    if status is not None:
        if row.opening_status is None or (
            row.opening_status == "opening_soon" and status == "already_open"
        ):
            row.opening_status = status
    return True


def research_one_now(db: Session, row: Discovery) -> bool:
    """Chase one restaurant's date on demand, harder than the scheduled
    pass does — several search phrasings and a wider net of articles.

    Ignores the backoff schedule on purpose: it's an explicit request about
    a restaurant that matters now, not the patient loop. It still records
    the attempt, so a row asked about by hand doesn't then get asked about
    again by the scheduler an hour later.

    True when it actually reached a source, whatever it concluded."""
    asked = _research_one(row, deep=True)
    if asked:
        row.research_attempts += 1
        row.research_next_at = _research_due_at(
            _RESEARCH_BACKOFF_DAYS[min(row.research_attempts - 1, len(_RESEARCH_BACKOFF_DAYS) - 1)]
        )
    db.commit()
    return asked


def run_research_only(db: Session) -> Optional[DiscoveryTierResult]:
    """The research pass on its own, for the scheduled job that runs it
    between discovery runs. Commits its own work — unlike the in-pipeline
    call, there's no later commit to ride along with."""
    result = _process_research(db)
    if result is not None:
        db.commit()
    return result


def _process_research(db: Session) -> Optional[DiscoveryTierResult]:
    """Chase a real opening date for the rows that still lack one.

    The broad tier searches only surface what's newsworthy *now*, so a
    restaurant that opened quietly, or slipped past its announced date, is
    never corrected by them. This pass goes looking for each such row by
    name. Returns None when nothing is due, so a quiet run doesn't report a
    pass that had no work to do.

    Two things can start it — the end of a discovery run, and its own
    timer — so it holds a lock: two concurrent passes would select the same
    rows, search for them twice and double-count their attempts."""
    if not _research_lock.acquire(blocking=False):
        log.info("research already in progress, skipping this trigger")
        return None
    try:
        return _research_pass(db)
    finally:
        _research_lock.release()


def _research_pass(db: Session) -> Optional[DiscoveryTierResult]:
    rows = _select_for_research(db, seen_this_run={})
    if not rows:
        return None

    result = DiscoveryTierResult(
        tier="research", query="opening-date research", articles_found=0,
        candidates_extracted=0, created=0, updated=0, skipped_dedup=0, skipped_premature=0,
    )

    for row in rows:
        before = (row.opening_date, row.opening_date_precision, row.opening_status)
        asked = _research_one(row)
        if (row.opening_date, row.opening_date_precision, row.opening_status) != before:
            result.updated += 1
        if not asked:
            # Never actually got to ask — leave the schedule alone rather
            # than spending one of this row's escalating retries on an
            # outage.
            continue

        # Recording an attempt is bookkeeping, not a sighting — last_seen_at
        # is deliberately left alone here, and no longer has an onupdate
        # that would move it behind our back (see models.py).
        row.research_attempts += 1
        row.research_next_at = _research_due_at(
            _RESEARCH_BACKOFF_DAYS[min(row.research_attempts - 1, len(_RESEARCH_BACKOFF_DAYS) - 1)]
        )

    result.articles_found = len(rows)
    return result


_PAGE_HASH_KEY = "discovery_page_hash:{}"


def _build_page_prompt(articles: List[Article]) -> str:
    """For a standing "what opened lately" list, where being a list is the
    whole point.

    The ordinary extraction prompt is told to throw out "best of" listicles
    and roundups, which would make it discard these pages wholesale. Here
    that instruction is inverted: every named restaurant on the page is a
    wanted candidate."""
    article = articles[0]
    return """Today's date is {today}. Below is the text of "{title}" from {source} — a curated list of new and recently-opened New York City restaurants, kept by that publication.

Unlike a news story, this page is *meant* to be a list: it names many restaurants at once, and every one of them is of interest. Extract all of them. Do not skip an entry for being part of a roundup or a "best of" list — that is what this page is, and it is why we are reading it.

---
{body}
---

For each restaurant named on the page, respond with an object: {{"source_index": 0, "name": "restaurant name exactly as given", "city": "the city it's in — New York unless the page says otherwise", "neighborhood": "neighborhood if given, else null", "borough": "Brooklyn, Manhattan, Queens, etc if determinable, else null", "cuisine": "cuisine type if given, else null", "summary": "one sentence describing it, based only on this page", "stay": "'temporary' if this is an event, a pop-up, a residency or anything else with an end, 'lasting' if it is meant to stay, or null if nothing here says", "opening_status": "already_open, opening_soon, or future_announcement — as the page describes it", "opening_date": "when it opened or opens, as YYYY-MM-DD / YYYY-MM / YYYY, resolving relative wording against this page's own date; null if the page doesn't say", "opening_date_basis": "stated if the page names the day, relative if you worked it out from wording, month or year if that's all it gives, else null", "buzz_signal": "a short quote from the page signalling real anticipation or acclaim, or null — never invented"}}.

Skip anything that isn't a specific, named restaurant, bar or cafe: section headings, neighborhoods, the publication's own staff, and any place the page describes as closed. If the page names none, return an empty array.

Respond with ONLY a JSON array, no markdown fences, no preamble.""".format(
        today=now_local().date().isoformat(),
        title=article.title,
        source=article.source or "a publication",
        body=article.body_text or "",
    )


def _discover_recurring_pages() -> List[str]:
    """Find this month's edition of the roundups that move.

    Eater republishes its openings list at a new URL every month, carrying
    an article id nothing can derive, and templating the month blindly just
    404s until the publisher happens to post. Their own feed announces it,
    so that's what we read: the newest entry whose link carries the
    recurring marker. Publishing it is what makes us find it."""
    found = []
    for feed_url, marker in settings.discovery_page_pattern_list:
        try:
            articles = fetch_direct_feed(feed_url, limit=40)
        except Exception as exc:
            log.warning("recurring-page feed unavailable: %s (%s)", feed_url, exc)
            continue
        matches = [a.link for a in articles if a.link and marker in a.link]
        if matches:
            # Feeds are newest-first, so the first match is the current one.
            log.info("recurring page for %r: %s", marker, matches[0])
            found.append(matches[0])
            continue

        # The feed didn't announce it — either it hasn't been published yet,
        # or it scrolled past the window. Web search can still find it by
        # the shape of its URL, when a backend is configured.
        domain = urlparse(feed_url).netloc
        hits = search_web(
            "{} {} {}".format(domain, marker.replace("-", " ").strip(), now_local().strftime("%B %Y")),
            limit=settings.web_search_results_per_query,
        )
        fallback = next((h.url for h in hits if marker in h.url and domain in h.url), None)
        if fallback:
            log.info("recurring page for %r via web search: %s", marker, fallback)
            found.append(fallback)
        else:
            log.info("no current edition found for %r in %s", marker, feed_url)
    return found


def _process_curated_pages(
    db: Session, existing_restaurant_names: set, seen_this_run: dict
) -> Optional[DiscoveryTierResult]:
    """Read the standing opening lists.

    One provider call per page rather than one for all of them: these are
    long, and a shared call would both blow the output budget and invite the
    model to attribute one page's restaurants to another's. A page whose
    text hasn't changed since last time is skipped entirely — they're
    rewritten weekly at most."""
    # Fixed URLs first, then whatever this month's editions turn out to be.
    urls = settings.discovery_page_url_list
    if urls or settings.discovery_page_pattern_list:
        urls = list(dict.fromkeys(urls + _discover_recurring_pages()))
    if not urls:
        return None

    total = DiscoveryTierResult(
        tier="pages", query="curated opening lists", articles_found=0, candidates_extracted=0,
        created=0, updated=0, skipped_dedup=0, skipped_premature=0,
    )
    failures = []

    for url in urls:
        body = fetch_article_body(url)
        if not body:
            log.warning("curated page unreadable: %s", url)
            failures.append(url)
            continue

        digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
        key = _PAGE_HASH_KEY.format(url)
        if settings.discovery_page_skip_unchanged and settings_store.get_raw(db, key, default=None) == digest:
            log.info("curated page unchanged, skipping: %s", url)
            continue

        parsed = urlparse(url)
        article = Article(
            title=parsed.path.rstrip("/").split("/")[-1].replace("-", " ") or parsed.netloc,
            link=url,
            source=parsed.netloc,
            body_text=body[: settings.discovery_page_body_max_chars],
        )
        total.articles_found += 1

        result = _run_batch(
            db, "pages", url, [article], existing_restaurant_names, seen_this_run,
            prompt_builder=_build_page_prompt, max_tokens=settings.discovery_page_max_tokens,
        )
        if result.error:
            failures.append("{}: {}".format(url, result.error))
            continue

        # Only once the page has actually been read successfully, so a
        # provider outage doesn't mark it done and skip it tomorrow.
        settings_store.set_raw(db, key, digest)
        for field in ("candidates_extracted", "created", "updated", "skipped_dedup",
                      "skipped_premature", "skipped_out_of_area", "skipped_unnamed",
                      "skipped_temporary", "removed_by_validation"):
            setattr(total, field, getattr(total, field) + getattr(result, field))
        total.provider_used = result.provider_used

    if failures and len(failures) == len(urls):
        total.error = "every curated page failed: {}".format("; ".join(failures)[:400])
    return total


def _filter_summary(tier_results: List[DiscoveryTierResult]) -> Optional[str]:
    """A short, human-readable line for what a run screened out — not just
    what it kept. Persisted alongside the run's own message so it survives
    past the request that triggered it (the scheduled job has no browser
    tab watching when it runs). None when nothing was filtered."""
    premature = sum(t.skipped_premature for t in tier_results)
    out_of_area = sum(t.skipped_out_of_area for t in tier_results)
    unnamed = sum(t.skipped_unnamed for t in tier_results)
    temporary = sum(t.skipped_temporary for t in tier_results)
    removed = sum(t.removed_by_validation for t in tier_results)

    parts = []
    if premature:
        parts.append("{} premature".format(premature))
    if out_of_area:
        parts.append("{} out-of-area".format(out_of_area))
    if temporary:
        parts.append("{} temporary".format(temporary))
    if unnamed:
        parts.append("{} without a real name".format(unnamed))
    if removed:
        parts.append("{} withdrawn by validation".format(removed))
    return ", ".join(parts) if parts else None


def pipeline_running() -> bool:
    """Whether a run is in flight, by any route.

    Read by the router so a press during the nightly job is refused with a 409
    rather than starting a thread that immediately dies — the outcome is the
    same, the answer is better.
    """
    if _pipeline_lock.acquire(blocking=False):
        _pipeline_lock.release()
        return False
    return True


def run_discovery_pipeline(db: Session) -> DiscoveryRunResult:
    """One at a time, whichever door it came through.

    `core/tasks` refuses a second press of "Check now" and APScheduler refuses
    a second scheduled run, and neither knows about the other — so the guard
    that actually holds has to be here.
    """
    if not _pipeline_lock.acquire(blocking=False):
        raise AlreadyRunning("a discovery run is already in progress")
    try:
        return _run_discovery_pipeline(db)
    finally:
        _pipeline_lock.release()


def _run_discovery_pipeline(db: Session) -> DiscoveryRunResult:
    global _current_progress
    started_at = now_local()

    existing_restaurant_names = {
        key
        for name in db.scalars(select(Restaurant.name)).all()
        for key in (normalize_name(name), name_key(name))
    }

    geo_tiers = _tiers()
    # The curated feeds are the richer signal, so they run first — not
    # because pass order matters across runs (the confidence flag on
    # _infer_display_tier handles that), but because _run_batch's dedup
    # checks seen_this_run before ever loading the existing DB row, so
    # within a single run whichever pass sees a restaurant first is the one
    # whose data sticks until the next run. Skipped entirely (no stub
    # result added) when unconfigured, which keeps "every tier failed"
    # meaningful — a permanent no-op pass would make that impossible to
    # ever report again.
    direct_configured = bool(settings.discovery_direct_feed_url_list)
    pages_configured = bool(
        settings.discovery_page_url_list or settings.discovery_page_pattern_list
    )
    passes = (
        ([("pages", None)] if pages_configured else [])
        + ([("direct", None)] if direct_configured else [])
        + geo_tiers
    )
    tier_total = len(passes)

    tier_results: List[DiscoveryTierResult] = []
    # normalized_name -> the Discovery this run has already touched, so a
    # later source can enrich it rather than be discarded as a duplicate.
    seen_this_run: dict = {}
    try:
        for index, (tier, query) in enumerate(passes, start=1):
            _current_progress = {
                "tier": tier,
                "tier_index": index,
                "tier_total": tier_total,
                "started_at": started_at,
            }
            if tier == "pages":
                pages = _process_curated_pages(db, existing_restaurant_names, seen_this_run)
                if pages is not None:
                    tier_results.append(pages)
            elif tier == "direct":
                tier_results.append(
                    _process_direct_sources(db, existing_restaurant_names, seen_this_run)
                )
            else:
                tier_results.append(
                    _process_tier(db, tier, query, existing_restaurant_names, seen_this_run)
                )

        # Last, and only if anything's actually due: chase a real opening
        # date for the rows the broad searches above didn't resolve.
        # Deliberately outside the progress-tracked passes — it's
        # opportunistic follow-up, not one of the fixed sources, and its own
        # progress label would make tier_total jump around between runs for
        # no useful reason.
        if settings.discovery_research_enabled:
            research = _process_research(db)
            if research is not None:
                tier_results.append(research)
                # Committed here rather than left to the commit below so an
                # IntegrityError from the tier passes can't roll back the
                # research schedule and re-burn the same searches tomorrow.
                # Safe only because research runs last: _validate_created's
                # expunge of withdrawn rows has already happened, so this
                # can't persist something that was meant to be dropped.
                db.commit()
    finally:
        _current_progress = None

    db.commit()

    errors = ["{}: {}".format(t.tier, t.error) for t in tier_results if t.error]
    ok = any(t.error is None for t in tier_results)

    total_created = sum(t.created for t in tier_results)
    total_updated = sum(t.updated for t in tier_results)

    if not ok:
        message = "Every tier failed — {}".format("; ".join(errors))
    elif total_created == 0:
        message = "Checked — no new discoveries today."
    else:
        noun = "discovery" if total_created == 1 else "discoveries"
        message = "{} new {} found.".format(total_created, noun)

    filtered = _filter_summary(tier_results)

    settings_store.set_raw(db, _LAST_RUN_AT_KEY, started_at.isoformat())
    settings_store.set_raw(db, _LAST_RUN_MESSAGE_KEY, message)
    settings_store.set_raw(db, _LAST_RUN_FILTERED_KEY, filtered or "")
    db.commit()

    log.info(
        "discovery run: %s (%s created, %s updated across %s passes)",
        message, total_created, total_updated, len(tier_results),
    )

    return DiscoveryRunResult(
        ok=ok, message=message, started_at=started_at, tiers=tier_results, errors=errors,
    )


def last_run_info(db: Session) -> tuple:
    """(last_run_at: Optional[datetime], last_run_message: Optional[str],
    last_run_filtered: Optional[str])"""
    raw_at = settings_store.get_raw(db, _LAST_RUN_AT_KEY, default=None)
    message = settings_store.get_raw(db, _LAST_RUN_MESSAGE_KEY, default=None)
    filtered = settings_store.get_raw(db, _LAST_RUN_FILTERED_KEY, default=None) or None
    if not raw_at:
        return None, message, filtered
    try:
        return datetime.fromisoformat(raw_at), message, filtered
    except ValueError:
        return None, message, filtered
