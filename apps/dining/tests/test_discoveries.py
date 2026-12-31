"""The Discoveries pipeline and API — dedup, permanence of a dismissal, and
the three-state (new/dismissed/approved) lifecycle.

Every behavior here was verified by hand first, against the real Google News
RSS and a realistic mocked extraction, before being written down as a
permanent test: dedup holding across a second run, a dismissed restaurant
never resurfacing, and the exact source_index -> article mapping that gives a
discovery its source link.
"""

import re
from datetime import date, datetime, timedelta
from unittest.mock import patch

import pytest
from sqlalchemy import select

from app.config import settings
from app.models import Discovery
from app.services import discoveries
from app.services.booking_window import now_local
from app.services.news_search import Article


@pytest.fixture(autouse=True)
def clean_discoveries(db):
    """`client` is session-scoped, so discoveries from one test would
    otherwise leak into the next."""
    yield
    for row in db.scalars(select(Discovery)).all():
        db.delete(row)
    db.commit()


def _articles(*titles_and_sources):
    return [Article(title=t, link="https://example.com/{}".format(i), source=s) for i, (t, s) in enumerate(titles_and_sources)]


# ── normalize_name ───────────────────────────────────────────────────────────


def test_normalize_name_collapses_punctuation_and_case():
    from app.models import normalize_name

    assert normalize_name("Chez Ma Tante") == normalize_name("chez ma tante!!")
    assert normalize_name("The  Corner-Store") == normalize_name("the corner store")


# ── the extraction prompt ────────────────────────────────────────────────────


def test_prompt_numbers_headlines_and_demands_a_bare_json_array():
    articles = _articles(("Arthur Opens", "Resy"), ("Best of Brooklyn", "Infatuation"))
    prompt = discoveries._build_extraction_prompt(articles)

    assert "0. Arthur Opens (Resy)" in prompt
    assert "1. Best of Brooklyn (Infatuation)" in prompt
    assert "ONLY a JSON array" in prompt
    assert "empty array" in prompt.lower()
    assert "source_index" in prompt


def test_prompt_gives_todays_date_and_asks_for_an_opening_date():
    """Without today's date, the model can't resolve a headline like "opens
    this weekend" into anything the pipeline can filter on."""
    prompt = discoveries._build_extraction_prompt(_articles(("Something", "Src")))

    assert "Today's date is {}".format(now_local().date().isoformat()) in prompt
    assert "opening_date" in prompt
    assert "opening_status" in prompt


def test_prompt_forbids_inventing_placeholder_names():
    """Live incident: "Two New Steakhouses Open in Midtown" (no restaurant
    actually named) got extracted as a candidate literally named "unnamed
    Midtown steakhouses" — a fabricated placeholder, not a real name."""
    prompt = discoveries._build_extraction_prompt(_articles(("Something", "Src")))

    assert "invent a descriptive placeholder name" in prompt
    assert "name the specific restaurant" in prompt


def test_prompt_asks_for_a_buzz_signal_but_forbids_inventing_one():
    prompt = discoveries._build_extraction_prompt(_articles(("Something", "Src")))
    assert "buzz_signal" in prompt
    assert "never invent buzz" in prompt


def test_prompt_includes_body_text_and_says_to_trust_it_over_the_headline():
    articles = _articles(("Roundup Headline", "Eater"))
    articles[0].body_text = "Cafe Wands is opening this fall on the Upper East Side."
    prompt = discoveries._build_extraction_prompt(articles)

    assert "Article text: Cafe Wands is opening this fall" in prompt
    assert "more reliable than the headline" in prompt
    assert "more than one distinct restaurant" in prompt


def test_prompt_omits_the_article_text_line_when_there_is_none():
    prompt = discoveries._build_extraction_prompt(_articles(("Plain Headline", "Eater")))
    assert "Article text:" not in prompt


# ── _parse_published_at ──────────────────────────────────────────────────────


def test_parse_published_at_reads_rfc_822_pubdate():
    assert discoveries._parse_published_at("Thu, 16 Apr 2026 07:00:00 GMT") == date(2026, 4, 16)


def test_parse_published_at_reads_iso_8601():
    """Atom's <published>/<updated> — Eater NY's own feed format. Without
    this, the "already_open with no date falls back to publish date" logic
    silently never fires for the one rich source it matters most for."""
    assert discoveries._parse_published_at("2026-08-05T12:00:00-04:00") == date(2026, 8, 5)
    assert discoveries._parse_published_at("2026-08-05T12:00:00Z") == date(2026, 8, 5)


def test_parse_published_at_treats_junk_as_no_date():
    for junk in (None, "", "not a date"):
        assert discoveries._parse_published_at(junk) is None


# ── _infer_display_tier ──────────────────────────────────────────────────────


def test_infer_display_tier_prefers_a_confirmed_greenpoint_neighborhood():
    assert discoveries._infer_display_tier("manhattan", "Greenpoint", "Brooklyn") == ("greenpoint", True)


def test_infer_display_tier_uses_borough_over_the_search_tier():
    """Live incident: a Manhattan restaurant, surfaced by the Brooklyn-tier
    query (Eater's citywide roundups get matched by any of the three
    queries), showed up filed under "Rest of Brooklyn"."""
    assert discoveries._infer_display_tier("brooklyn", None, "Manhattan") == ("manhattan", True)
    assert discoveries._infer_display_tier("manhattan", None, "Brooklyn") == ("brooklyn", True)


def test_infer_display_tier_falls_back_to_search_tier_when_location_is_unknown():
    """The fallback is a guess, not a fact — confident=False, so a caller
    knows not to let it overwrite an existing, better-informed value."""
    assert discoveries._infer_display_tier("brooklyn", None, None) == ("brooklyn", False)


# ── _parse_opening_date ──────────────────────────────────────────────────────


def test_parse_opening_date_handles_full_month_and_year_precision():
    """The precision half is the point: a month-only source still yields a
    date, but one that must never be presented as though the day was
    named."""
    assert discoveries._parse_opening_date("2026-04-15") == (date(2026, 4, 15), "stated")
    assert discoveries._parse_opening_date("2026-04") == (date(2026, 4, 1), "month")
    assert discoveries._parse_opening_date("2027") == (date(2027, 1, 1), "year")


def test_parse_opening_date_treats_junk_the_same_as_no_date():
    for junk in (None, "", "null", "NULL", "unknown", "not a date", "2026-13-40", 42):
        assert discoveries._parse_opening_date(junk) == (None, None)


# ── date basis and precision ranking ─────────────────────────────────────────


def test_basis_prefers_the_models_own_claim_over_the_string_shape():
    """A full YYYY-MM-DD can be a stated day, a day the model worked out
    from "this weekend", or an invention — the shape can't tell them apart,
    so the model is asked directly."""
    assert discoveries._basis_for({"opening_date_basis": "relative"}, "stated") == "relative"
    assert discoveries._basis_for({"opening_date_basis": "stated"}, "stated") == "stated"


def test_basis_falls_back_to_the_shape_when_the_model_says_nothing_usable():
    for claimed in (None, "", "null", "confident", "very sure"):
        assert discoveries._basis_for({"opening_date_basis": claimed}, "month") == "month"


def test_a_model_claim_never_inflates_a_vaguer_parse():
    """It handed back only "2026-04"; calling that a stated day doesn't
    make the missing day-of-month real."""
    assert discoveries._basis_for({"opening_date_basis": "stated"}, "month") == "month"
    assert discoveries._basis_for({"opening_date_basis": "stated"}, "year") == "year"


def test_basis_is_none_when_there_is_no_date_at_all():
    assert discoveries._basis_for({"opening_date_basis": "stated"}, None) is None


def test_a_legacy_date_of_unknown_provenance_outranks_a_publish_date_guess():
    """Rows predating the precision column carry a real date with a null
    basis. Ranking null at the bottom would let the next already_open
    sighting overwrite it with the article's publish date — strictly worse
    than the behavior it replaced."""
    legacy = discoveries._precision_rank(date(2026, 3, 1), None)
    inferred = discoveries._precision_rank(date(2026, 8, 1), "inferred")
    assert legacy > inferred
    assert discoveries._precision_rank(None, None) < inferred


def test_interval_end_covers_the_span_a_vague_date_actually_means():
    assert discoveries._interval_end(date(2026, 6, 1), "month") == date(2026, 6, 30)
    assert discoveries._interval_end(date(2026, 12, 1), "month") == date(2026, 12, 31)
    assert discoveries._interval_end(date(2026, 1, 1), "year") == date(2026, 12, 31)
    # A real day is its own interval.
    assert discoveries._interval_end(date(2026, 6, 14), "stated") == date(2026, 6, 14)
    assert discoveries._interval_end(None, "month") is None


# ── _looks_like_a_placeholder_name ───────────────────────────────────────────


def test_looks_like_a_placeholder_name_catches_live_incidents():
    """The exact fabricated names seen in production despite the prompt's
    own instruction not to invent them — a deterministic backstop since the
    instruction alone isn't reliably followed by every provider."""
    for bad in ("unnamed", "unnamed Midtown steakhouses", "unnamed Upper West Side salumeria", "Unspecified", "not named yet"):
        assert discoveries._looks_like_a_placeholder_name(bad) is True


def test_looks_like_a_placeholder_name_does_not_flag_real_names():
    for real in ("Arthur", "Socceria", "Pizza 4P's", "Un Deux Trois"):
        assert discoveries._looks_like_a_placeholder_name(real) is False


# ── run_discovery_pipeline: fetch → extract → dedup → store ─────────────────


def test_a_clean_run_creates_discoveries_with_the_right_source_mapped_back(db):
    articles = _articles(("Arthur Opens in Greenpoint", "Resy"), ("Carina Signs Chef", "Lendlease"))

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "groq", [
            {"source_index": 0, "name": "Arthur", "neighborhood": "Greenpoint", "borough": "Brooklyn", "cuisine": "Bistro", "summary": "A new bistro."},
            {"source_index": 1, "name": "Carina", "neighborhood": "Greenpoint", "borough": "Brooklyn", "cuisine": "Italian", "summary": "New Italian spot."},
        ]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        result = discoveries.run_discovery_pipeline(db)

    assert result.ok is True
    greenpoint = next(t for t in result.tiers if t.tier == "greenpoint")
    assert greenpoint.created == 2
    assert greenpoint.provider_used == "groq"

    arthur = db.scalar(select(Discovery).where(Discovery.name == "Arthur"))
    assert arthur.source_url == "https://example.com/0"
    assert arthur.source_name == "Resy"
    assert arthur.status == "new"
    assert arthur.priority_tier == "greenpoint"

    carina = db.scalar(select(Discovery).where(Discovery.name == "Carina"))
    assert carina.source_url == "https://example.com/1"


def test_a_far_future_press_release_is_excluded_as_premature(db):
    """Live example: Carina and Cucina were press releases for a 2027
    opening, surfaced identically to something opening this week."""
    articles = _articles(("Cucina Coming Someday", "Eater"))

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    far_future = (now_local().date() + timedelta(days=400)).isoformat()

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "gemini", [{"source_index": 0, "name": "Cucina", "neighborhood": None, "borough": None, "cuisine": None, "summary": None, "opening_date": far_future}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        result = discoveries.run_discovery_pipeline(db)

    assert db.scalar(select(Discovery).where(Discovery.name == "Cucina")) is None
    greenpoint = next(t for t in result.tiers if t.tier == "greenpoint")
    assert greenpoint.created == 0
    assert greenpoint.skipped_premature == 1


def test_a_placeholder_named_candidate_is_never_created(db):
    """Live incident: a headline that never named the restaurant ("Two New
    Steakhouses Open in Midtown") got extracted as a candidate literally
    named "unnamed" despite the prompt's own instruction not to do that."""
    articles = _articles(("Two New Steakhouses Open in Midtown", "Eater"))

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "gemini", [{"source_index": 0, "name": "unnamed Midtown steakhouses", "neighborhood": None, "borough": None, "cuisine": None, "summary": None}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        result = discoveries.run_discovery_pipeline(db)

    assert db.scalars(select(Discovery)).all() == []
    greenpoint = next(t for t in result.tiers if t.tier == "greenpoint")
    assert greenpoint.created == 0


def test_an_existing_discovery_reclassified_as_premature_gets_snoozed_not_left_visible(db):
    """Live incident: Carina was created before opening_status/premature
    filtering existed. A later run correctly reads its source as a 2027
    press release, but the old skip-and-continue never touched the
    already-created row — it just sat visible forever. This is the exact
    scenario: run 1 creates it with no date info at all (as if from before
    the filter existed), run 2 recognizes it as premature."""
    articles = _articles(("Carina Signs Lease", "Lendlease"))

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    calls = {"n": 0}
    far_future = (now_local().date() + timedelta(days=500)).isoformat()

    def fake_extract(prompt, max_tokens, within_rate_limit):
        calls["n"] += 1
        if calls["n"] == 1:
            return "gemini", [{"source_index": 0, "name": "Carina", "neighborhood": None, "borough": None, "cuisine": None, "summary": None}]
        return "gemini", [{"source_index": 0, "name": "Carina", "neighborhood": None, "borough": None, "cuisine": None, "summary": None, "opening_status": "future_announcement", "opening_date": far_future}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)
        row = db.scalar(select(Discovery).where(Discovery.name == "Carina"))
        assert row.is_active  # confirms run 1 behaved like the pre-fix world

        result = discoveries.run_discovery_pipeline(db)

    db.refresh(row)
    assert row.is_active is False  # snoozed, not left visible
    assert row.status == "new"  # snoozed, not dismissed — still human-reviewable later
    assert row.opening_date == date.fromisoformat(far_future)
    greenpoint = next(t for t in result.tiers if t.tier == "greenpoint")
    assert greenpoint.skipped_premature == 1


def test_snoozing_a_premature_existing_discovery_never_shortens_a_longer_snooze(db):
    far_out = now_local() + timedelta(days=900)
    row = Discovery(
        name="Cucina", normalized_name="cucina", priority_tier="greenpoint",
        status="new", snoozed_until=far_out,
    )
    db.add(row)
    db.commit()

    articles = _articles(("Cucina Coming Someday", "Eater"))

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "gemini", [{"source_index": 0, "name": "Cucina", "neighborhood": None, "borough": None, "cuisine": None, "summary": None, "opening_status": "future_announcement", "opening_date": None}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)

    db.refresh(row)
    assert row.snoozed_until == far_out


def test_a_dismissed_discovery_is_never_resnoozed_or_touched_by_premature_reclassification(db):
    row = Discovery(name="Cucina", normalized_name="cucina", priority_tier="greenpoint", status="dismissed")
    db.add(row)
    db.commit()

    articles = _articles(("Cucina Coming Someday", "Eater"))

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "gemini", [{"source_index": 0, "name": "Cucina", "neighborhood": None, "borough": None, "cuisine": None, "summary": None, "opening_status": "future_announcement", "opening_date": None}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)

    db.refresh(row)
    assert row.status == "dismissed"
    assert row.snoozed_until is None


def test_an_opening_within_the_lookahead_window_is_created_with_its_date(db):
    articles = _articles(("Oberon Opens Next Week", "Eater"))
    soon = (now_local().date() + timedelta(days=10)).isoformat()

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "gemini", [{"source_index": 0, "name": "Oberon", "neighborhood": None, "borough": None, "cuisine": None, "summary": None, "opening_date": soon}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)

    row = db.scalar(select(Discovery).where(Discovery.name == "Oberon"))
    assert row.opening_date.isoformat() == soon


def test_an_opening_that_already_happened_is_never_excluded_by_age(db):
    """Only the look-ahead cutoff filters anything out — an old opening still
    gets surfaced, just labeled with its age (the frontend's job)."""
    articles = _articles(("Border Town Recap", "Eater"))
    long_ago = (now_local().date() - timedelta(days=900)).isoformat()

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "gemini", [{"source_index": 0, "name": "Border Town", "neighborhood": None, "borough": None, "cuisine": None, "summary": None, "opening_date": long_ago}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        result = discoveries.run_discovery_pipeline(db)

    row = db.scalar(select(Discovery).where(Discovery.name == "Border Town"))
    assert row is not None
    assert row.opening_date.isoformat() == long_ago
    greenpoint = next(t for t in result.tiers if t.tier == "greenpoint")
    assert greenpoint.created == 1


def test_no_opening_date_at_all_is_never_excluded(db):
    articles = _articles(("Mystery Spot Opens", "Eater"))

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "gemini", [{"source_index": 0, "name": "Mystery Spot", "neighborhood": None, "borough": None, "cuisine": None, "summary": None, "opening_date": None}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)

    row = db.scalar(select(Discovery).where(Discovery.name == "Mystery Spot"))
    assert row is not None
    assert row.opening_date is None


def test_a_later_run_backfills_opening_date_on_an_existing_discovery(db):
    """The first article to mention it didn't say when; a later one does."""
    articles = _articles(("Fern Opens Soon", "Eater"))
    when = (now_local().date() + timedelta(days=5)).isoformat()

    calls = {"n": 0}

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        calls["n"] += 1
        opening_date = None if calls["n"] == 1 else when
        return "gemini", [{"source_index": 0, "name": "Fern", "neighborhood": None, "borough": None, "cuisine": None, "summary": None, "opening_date": opening_date}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)
        discoveries.run_discovery_pipeline(db)

    row = db.scalar(select(Discovery).where(Discovery.name == "Fern"))
    assert row.opening_date.isoformat() == when


def test_a_stale_articles_coming_soon_verdict_never_snoozes_an_existing_row(db):
    """Live incident: Pizza 4P's, announced in a March piece and open by
    August, was snoozed clean out of the queue for 60 days — on the strength
    of that same March article being re-read as "still a distant plan". An
    old article saying "coming soon" is evidence the article is stale, not
    that the opening is far off."""
    from app.models import normalize_name

    row = Discovery(
        name="Pizza 4P's", normalized_name=normalize_name("Pizza 4P's"),
        priority_tier="greenpoint", status="new", opening_status="opening_soon",
    )
    db.add(row)
    db.commit()

    stale_article = Article(
        title="Pizza 4P's will open its first US location", link="https://example.com/0",
        source="Greenpointers", published_at="Fri, 20 Mar 2026 07:00:00 GMT",
    )

    def fake_fetch(query, limit=15):
        return [stale_article] if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "gemini", [{"source_index": 0, "name": "Pizza 4P's", "neighborhood": None, "borough": None, "cuisine": None, "summary": None, "opening_status": "future_announcement", "opening_date": None}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)

    db.refresh(row)
    assert row.snoozed_until is None
    assert row.is_active is True


def test_a_fresh_coming_soon_verdict_still_snoozes(db):
    """The guard is about stale evidence, not about trusting the verdict
    less — a genuine press release published this week still counts."""
    from app.models import normalize_name

    row = Discovery(
        name="Someday Spot", normalized_name=normalize_name("Someday Spot"),
        priority_tier="greenpoint", status="new", opening_status="opening_soon",
    )
    db.add(row)
    db.commit()

    fresh = Article(
        title="Someday Spot announced", link="https://example.com/0", source="Eater",
        published_at=now_local().strftime("%a, %d %b %Y 07:00:00 GMT"),
    )

    def fake_fetch(query, limit=15):
        return [fresh] if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "gemini", [{"source_index": 0, "name": "Someday Spot", "neighborhood": None, "borough": None, "cuisine": None, "summary": None, "opening_status": "future_announcement", "opening_date": None}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)

    db.refresh(row)
    assert row.snoozed_until is not None
    assert row.is_active is False


def test_a_far_future_date_is_premature_however_old_the_article(db):
    """The date-based half of the check is a fact, not a reading of the
    present, so article age doesn't weaken it."""
    articles = [Article(
        title="Cucina lease signed", link="https://example.com/0", source="Lendlease",
        published_at="Fri, 20 Mar 2026 07:00:00 GMT",
    )]
    far_future = (now_local().date() + timedelta(days=500)).isoformat()

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "gemini", [{"source_index": 0, "name": "Cucina", "neighborhood": None, "borough": None, "cuisine": None, "summary": None, "opening_status": "opening_soon", "opening_date": far_future}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        result = discoveries.run_discovery_pipeline(db)

    assert db.scalar(select(Discovery).where(Discovery.name == "Cucina")) is None
    assert next(t for t in result.tiers if t.tier == "greenpoint").skipped_premature == 1


def test_opening_status_future_announcement_excludes_even_without_a_date(db):
    """Some far-future press releases never state an actual date at all
    ("eventually", "down the line") — the date-based cutoff alone can't catch
    those, which is why opening_status exists as a second, independent
    signal."""
    articles = _articles(("Cucina Coming Eventually", "Time Out"))

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "gemini", [{"source_index": 0, "name": "Cucina", "neighborhood": None, "borough": None, "cuisine": None, "summary": None, "opening_status": "future_announcement", "opening_date": None}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        result = discoveries.run_discovery_pipeline(db)

    assert db.scalar(select(Discovery).where(Discovery.name == "Cucina")) is None
    greenpoint = next(t for t in result.tiers if t.tier == "greenpoint")
    assert greenpoint.skipped_premature == 1


def test_prompt_gives_each_items_publish_date_and_warns_about_stale_claims():
    """Live incident: Pizza 4P's, announced in a March "will open" piece,
    still read as "Opens soon" in August — the model had no idea the article
    was five months old, because the prompt never showed it a publish date."""
    article = Article(title="Pizza 4P's will open in Greenpoint", published_at="Fri, 20 Mar 2026 07:00:00 GMT")
    prompt = discoveries._build_extraction_prompt([article])

    assert "Published: 2026-03-20" in prompt
    assert "snapshot of when it was written" in prompt


def test_source_published_at_is_stored_for_an_opening_soon_row(db):
    """The temporal anchor an "opening soon" claim needs to ever expire.
    Stored regardless of status — unlike the opening_date fallback, which
    only makes sense for something already open."""
    article = Article(title="Fern will open", link="https://example.com/0", source="Eater", published_at="Fri, 20 Mar 2026 07:00:00 GMT")

    def fake_fetch(query, limit=15):
        return [article] if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "gemini", [{"source_index": 0, "name": "Fern", "neighborhood": None, "borough": None, "cuisine": None, "summary": None, "opening_status": "opening_soon", "opening_date": None}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)

    row = db.scalar(select(Discovery).where(Discovery.name == "Fern"))
    assert row.source_published_at == date(2026, 3, 20)
    assert row.opening_date is None  # still not backfilled for opening_soon


def test_source_published_at_advances_to_the_freshest_article_only(db):
    """A newer article re-asserting a claim resets its staleness clock; an
    older one resurfacing in search results must not wind it backwards."""
    dates = ["Fri, 20 Mar 2026 07:00:00 GMT", "Wed, 05 Aug 2026 07:00:00 GMT", "Mon, 02 Feb 2026 07:00:00 GMT"]
    calls = {"n": 0}

    def fake_fetch(query, limit=15):
        if "greenpoint" not in query.lower():
            return []
        return [Article(title="Fern news", link="https://example.com/0", source="Eater", published_at=dates[calls["n"]])]

    def fake_extract(prompt, max_tokens, within_rate_limit):
        calls["n"] += 1
        return "gemini", [{"source_index": 0, "name": "Fern", "neighborhood": None, "borough": None, "cuisine": None, "summary": None, "opening_status": "opening_soon"}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)
        discoveries.run_discovery_pipeline(db)
        discoveries.run_discovery_pipeline(db)

    row = db.scalar(select(Discovery).where(Discovery.name == "Fern"))
    assert row.source_published_at == date(2026, 8, 5)


def test_already_open_with_no_date_falls_back_to_the_articles_publish_date(db):
    """Live gap: almost no headline states a literal date, so relying on the
    LLM to extract one left every "already open" discovery with a blank age
    label. The RSS pubDate is a much better guess than nothing."""
    article = Article(title="Border Town Officially Opens", link="https://example.com/0", source="Greenpointers", published_at="Fri, 16 Jan 2026 08:00:00 GMT")

    def fake_fetch(query, limit=15):
        return [article] if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "gemini", [{"source_index": 0, "name": "Border Town", "neighborhood": "Greenpoint", "borough": "Brooklyn", "cuisine": None, "summary": None, "opening_status": "already_open", "opening_date": None}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)

    row = db.scalar(select(Discovery).where(Discovery.name == "Border Town"))
    assert row.opening_date == date(2026, 1, 16)


def test_opening_soon_with_no_date_is_not_backfilled_from_publish_date(db):
    """The publish-date fallback only makes sense for something that's
    already happened — a future opening's article was written today, not on
    the (unknown) day it actually opens."""
    article = Article(title="Fern Announces Opening", link="https://example.com/0", source="Eater", published_at="Fri, 16 Jan 2026 08:00:00 GMT")

    def fake_fetch(query, limit=15):
        return [article] if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "gemini", [{"source_index": 0, "name": "Fern", "neighborhood": None, "borough": None, "cuisine": None, "summary": None, "opening_status": "opening_soon", "opening_date": None}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)

    row = db.scalar(select(Discovery).where(Discovery.name == "Fern"))
    assert row.opening_date is None


def test_a_manhattan_restaurant_surfaced_by_the_brooklyn_query_files_under_manhattan(db):
    """Live incident: a real, named Manhattan restaurant, found via the
    Brooklyn-tier query, was filed under "Rest of Brooklyn" in the queue."""
    from app.config import settings

    articles = _articles(("Some Salumeria Opens", "Eater"))

    def fake_fetch(query, limit=15):
        return articles if query == settings.discovery_query_brooklyn else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "gemini", [{"source_index": 0, "name": "Some Salumeria", "neighborhood": "Upper West Side", "borough": "Manhattan", "cuisine": None, "summary": None}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        result = discoveries.run_discovery_pipeline(db)

    row = db.scalar(select(Discovery).where(Discovery.name == "Some Salumeria"))
    assert row.priority_tier == "manhattan"
    brooklyn = next(t for t in result.tiers if t.tier == "brooklyn")
    assert brooklyn.created == 1


def test_an_out_of_area_candidate_is_skipped_with_its_own_counter(db):
    """Live risk: Resy's blog is national — its feed served LA and Atlanta
    articles in real runs. An extraction that placed one somewhere other
    than NYC must not land in the queue."""
    articles = _articles(("Vandell Opens in Los Feliz", "Resy"))

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "gemini", [{"source_index": 0, "name": "Vandell", "city": "Los Angeles", "neighborhood": "Los Feliz", "borough": None, "cuisine": None, "summary": None}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        result = discoveries.run_discovery_pipeline(db)

    assert db.scalar(select(Discovery).where(Discovery.name == "Vandell")) is None
    greenpoint = next(t for t in result.tiers if t.tier == "greenpoint")
    assert greenpoint.skipped_out_of_area == 1
    assert greenpoint.created == 0


def test_is_out_of_area_only_excludes_affirmatively_elsewhere():
    assert discoveries._is_out_of_area("Los Angeles", None) is True
    assert discoveries._is_out_of_area(None, "Atlanta") is True
    assert discoveries._is_out_of_area("New York", None) is False
    assert discoveries._is_out_of_area("NYC", "Brooklyn") is False
    assert discoveries._is_out_of_area("New York, NY", None) is False
    # Null values never exclude — most legit NYC articles don't restate the city.
    assert discoveries._is_out_of_area(None, None) is False


def test_prompt_demands_nyc_only_and_asks_for_the_city():
    prompt = discoveries._build_extraction_prompt(_articles(("Something", "Src")))
    assert "IN NEW YORK CITY" in prompt
    assert '"city"' in prompt


# ── the validation pass ──────────────────────────────────────────────────────


def _extraction_then_verdicts(extraction, verdicts, log=None):
    """call_free_provider stub that serves the extraction array to the batch
    call and the verdict array to the validation call, telling them apart by
    the validation prompt's own wording."""
    def fake(prompt, max_tokens, within_rate_limit):
        if "verdict" in prompt:
            if log is not None:
                log.append(prompt)
            return "gemini", verdicts
        return "gemini", extraction
    return fake


def test_validation_fills_blanks_and_moves_the_row_to_the_right_section(db, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "discovery_validation_enabled", True)
    articles = _articles(("Zoli's Opens", "BKMAG"))

    def fake_fetch(query, limit=15):
        return articles if "manhattan" in query.lower() else []

    extraction = [{"source_index": 0, "name": "Zoli's", "neighborhood": None, "borough": None, "cuisine": None, "summary": None}]
    verdicts = [{"index": 0, "verdict": "ok", "neighborhood": "East Williamsburg", "borough": "Brooklyn", "cuisine": "Seafood", "opening_date": "2026-08-01"}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", _extraction_then_verdicts(extraction, verdicts)):
        result = discoveries.run_discovery_pipeline(db)

    row = db.scalar(select(Discovery).where(Discovery.name == "Zoli's"))
    assert row.neighborhood == "East Williamsburg"
    assert row.borough == "Brooklyn"
    assert row.cuisine == "Seafood"
    assert row.opening_date == date(2026, 8, 1)
    # Surfaced by the manhattan query, but validation pinned it to Brooklyn.
    assert row.priority_tier == "brooklyn"
    manhattan = next(t for t in result.tiers if t.tier == "manhattan")
    assert manhattan.created == 1
    assert manhattan.removed_by_validation == 0


def test_validation_withdraws_an_entry_that_is_not_a_real_opening(db, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "discovery_validation_enabled", True)
    articles = _articles(("Chef Manu x The Standard Grill", "Time Out"))

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    extraction = [{"source_index": 0, "name": "Chef Manu", "neighborhood": None, "borough": None, "cuisine": None, "summary": None}]
    verdicts = [{"index": 0, "verdict": "remove"}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", _extraction_then_verdicts(extraction, verdicts)):
        result = discoveries.run_discovery_pipeline(db)

    assert db.scalar(select(Discovery).where(Discovery.name == "Chef Manu")) is None
    greenpoint = next(t for t in result.tiers if t.tier == "greenpoint")
    assert greenpoint.created == 0
    assert greenpoint.removed_by_validation == 1


def test_validation_withdraws_a_far_future_date_extraction_missed(db, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "discovery_validation_enabled", True)
    articles = _articles(("Carina Lease Signed", "Lendlease"))
    far_future = (now_local().date() + timedelta(days=500)).isoformat()

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    extraction = [{"source_index": 0, "name": "Carina Two", "neighborhood": None, "borough": None, "cuisine": None, "summary": None}]
    verdicts = [{"index": 0, "verdict": "ok", "opening_date": far_future}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", _extraction_then_verdicts(extraction, verdicts)):
        result = discoveries.run_discovery_pipeline(db)

    assert db.scalar(select(Discovery).where(Discovery.name == "Carina Two")) is None
    greenpoint = next(t for t in result.tiers if t.tier == "greenpoint")
    assert greenpoint.removed_by_validation == 1


def test_a_failed_validation_pass_leaves_the_batch_exactly_as_extracted(db, monkeypatch):
    from app.config import settings
    from app.services.llm_providers import ProviderError

    monkeypatch.setattr(settings, "discovery_validation_enabled", True)
    articles = _articles(("Fern Opens", "Eater"))

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    def fake_provider(prompt, max_tokens, within_rate_limit):
        if "verdict" in prompt:
            raise ProviderError("all free providers failed")
        return "gemini", [{"source_index": 0, "name": "Fern", "neighborhood": "Greenpoint", "borough": "Brooklyn", "cuisine": None, "summary": None}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_provider):
        result = discoveries.run_discovery_pipeline(db)

    row = db.scalar(select(Discovery).where(Discovery.name == "Fern"))
    assert row is not None
    assert row.neighborhood == "Greenpoint"
    greenpoint = next(t for t in result.tiers if t.tier == "greenpoint")
    assert greenpoint.error is None  # validation is best-effort, never a tier failure
    assert greenpoint.created == 1


def test_validation_never_runs_when_disabled_or_when_nothing_was_created(db, monkeypatch):
    from app.config import settings

    articles = _articles(("Fern Opens", "Eater"))
    validation_prompts = []

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    # Disabled (the test-suite default): a created row must not trigger a
    # second call.
    stub = _extraction_then_verdicts(
        [{"source_index": 0, "name": "Fern", "neighborhood": None, "borough": None, "cuisine": None, "summary": None}],
        [], log=validation_prompts,
    )
    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", stub):
        discoveries.run_discovery_pipeline(db)
    assert validation_prompts == []

    # Enabled but nothing created (pure update run): still no second call.
    monkeypatch.setattr(settings, "discovery_validation_enabled", True)
    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", stub):
        discoveries.run_discovery_pipeline(db)  # Fern already exists → update, not create
    assert validation_prompts == []


def test_validation_ignores_junk_verdicts_without_touching_the_batch(db, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "discovery_validation_enabled", True)
    articles = _articles(("Fern Opens", "Eater"))

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    extraction = [{"source_index": 0, "name": "Fern", "neighborhood": None, "borough": None, "cuisine": None, "summary": None}]
    verdicts = ["not a dict", {"index": 99, "verdict": "remove"}, {"no_index": True}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", _extraction_then_verdicts(extraction, verdicts)):
        result = discoveries.run_discovery_pipeline(db)

    assert db.scalar(select(Discovery).where(Discovery.name == "Fern")) is not None
    greenpoint = next(t for t in result.tiers if t.tier == "greenpoint")
    assert greenpoint.created == 1
    assert greenpoint.removed_by_validation == 0


def test_buzz_note_and_stated_status_are_stored_on_create(db):
    articles = _articles(("Fern Opens", "Eater"))

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "gemini", [{"source_index": 0, "name": "Fern", "neighborhood": None, "borough": None, "cuisine": None, "summary": None, "opening_status": "opening_soon", "opening_date": None, "buzz_signal": "from the team behind Taqueria Ramirez"}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)

    row = db.scalar(select(Discovery).where(Discovery.name == "Fern"))
    assert row.opening_status == "opening_soon"
    assert row.buzz_note == "from the team behind Taqueria Ramirez"
    assert row.times_seen == 1


def test_a_defaulted_status_is_stored_as_null_not_a_guess(db):
    """When the extraction gave no opening_status at all, the pipeline
    defaults to already_open for its own filtering — but that default is a
    guess, and persisting it would let the UI claim "Open now" with nothing
    backing it."""
    articles = _articles(("Fern Opens", "Eater"))

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "gemini", [{"source_index": 0, "name": "Fern", "neighborhood": None, "borough": None, "cuisine": None, "summary": None}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)

    row = db.scalar(select(Discovery).where(Discovery.name == "Fern"))
    assert row.opening_status is None


def test_times_seen_counts_runs_and_status_flips_forward_when_a_place_opens(db):
    """Run 1: announced, opening soon. Run 2: a fresh article says it's now
    open — status flips forward and the mention count reflects both runs."""
    articles = _articles(("Fern News", "Eater"))
    calls = {"n": 0}

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        calls["n"] += 1
        status = "opening_soon" if calls["n"] == 1 else "already_open"
        return "gemini", [{"source_index": 0, "name": "Fern", "neighborhood": None, "borough": None, "cuisine": None, "summary": None, "opening_status": status}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)
        discoveries.run_discovery_pipeline(db)

    row = db.scalar(select(Discovery).where(Discovery.name == "Fern"))
    assert row.times_seen == 2
    assert row.opening_status == "already_open"


def test_status_never_flips_backwards_from_open_to_opening_soon(db):
    """Stale coverage (an old announcement resurfacing in search results)
    must not un-open a place a fresher article already said was open."""
    articles = _articles(("Fern News", "Eater"))
    calls = {"n": 0}

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        calls["n"] += 1
        status = "already_open" if calls["n"] == 1 else "opening_soon"
        return "gemini", [{"source_index": 0, "name": "Fern", "neighborhood": None, "borough": None, "cuisine": None, "summary": None, "opening_status": status}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)
        discoveries.run_discovery_pipeline(db)

    row = db.scalar(select(Discovery).where(Discovery.name == "Fern"))
    assert row.opening_status == "already_open"


def test_buzz_note_is_backfilled_on_a_later_run_but_never_overwritten(db):
    articles = _articles(("Fern News", "Eater"))
    calls = {"n": 0}

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        calls["n"] += 1
        buzz = [None, "highly anticipated", "a different quote"][min(calls["n"], 3) - 1]
        return "gemini", [{"source_index": 0, "name": "Fern", "neighborhood": None, "borough": None, "cuisine": None, "summary": None, "buzz_signal": buzz}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)  # no buzz yet
        discoveries.run_discovery_pipeline(db)  # first real buzz lands
        discoveries.run_discovery_pipeline(db)  # a later quote doesn't churn it

    row = db.scalar(select(Discovery).where(Discovery.name == "Fern"))
    assert row.buzz_note == "highly anticipated"
    assert row.times_seen == 3


def test_an_unconfident_later_pass_does_not_clobber_a_confident_earlier_one(db):
    """Run 1: a real borough is extracted (confident). Run 2: the same
    restaurant turns up again with no borough at all — that low-confidence
    read must not overwrite the good section from run 1."""
    articles = _articles(("Some Salumeria Opens", "Eater"))
    calls = {"n": 0}

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        calls["n"] += 1
        borough = "Manhattan" if calls["n"] == 1 else None
        return "gemini", [{"source_index": 0, "name": "Some Salumeria", "neighborhood": None, "borough": borough, "cuisine": None, "summary": None}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)
        discoveries.run_discovery_pipeline(db)

    row = db.scalar(select(Discovery).where(Discovery.name == "Some Salumeria"))
    assert row.priority_tier == "manhattan"


def test_a_brand_new_discoverys_first_write_uses_whatever_tier_it_gets(db):
    """No prior value exists to protect on create — unlike the update path,
    confidence doesn't gate the very first write."""
    articles = _articles(("Some Salumeria Opens", "Eater"))

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "gemini", [{"source_index": 0, "name": "Some Salumeria", "neighborhood": None, "borough": None, "cuisine": None, "summary": None}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)

    row = db.scalar(select(Discovery).where(Discovery.name == "Some Salumeria"))
    assert row.priority_tier == "greenpoint"  # the (unconfident) search-tier fallback


def test_two_candidates_sharing_one_source_index_both_get_created(db):
    """A roundup item's body text can name several restaurants — each is its
    own candidate, all pointing back at the same article for source info."""
    articles = _articles(("Weekly Roundup", "Eater"))
    articles[0].body_text = "New this week: Cafe Wands, and Ritual Bar next door."

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "gemini", [
            {"source_index": 0, "name": "Cafe Wands", "neighborhood": None, "borough": None, "cuisine": None, "summary": None},
            {"source_index": 0, "name": "Ritual Bar", "neighborhood": None, "borough": None, "cuisine": None, "summary": None},
        ]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)

    wands = db.scalar(select(Discovery).where(Discovery.name == "Cafe Wands"))
    bar = db.scalar(select(Discovery).where(Discovery.name == "Ritual Bar"))
    assert wands is not None and bar is not None
    assert wands.source_url == bar.source_url == "https://example.com/0"
    assert wands.source_name == bar.source_name == "Eater"


def test_articles_per_tier_setting_controls_the_fetch_limit(db):
    from app.config import settings

    seen_limits = []

    def fake_fetch(query, limit=15):
        seen_limits.append(limit)
        return []

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch):
        discoveries.run_discovery_pipeline(db)

    assert seen_limits == [settings.discovery_articles_per_tier] * 3


def test_rerunning_with_the_same_candidates_does_not_duplicate(db):
    articles = _articles(("Arthur Opens", "Resy"))

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "groq", [{"source_index": 0, "name": "Arthur", "neighborhood": None, "borough": None, "cuisine": None, "summary": None}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)
        second = discoveries.run_discovery_pipeline(db)

    rows = db.scalars(select(Discovery).where(Discovery.name == "Arthur")).all()
    assert len(rows) == 1  # not 2

    greenpoint = next(t for t in second.tiers if t.tier == "greenpoint")
    assert greenpoint.created == 0
    assert greenpoint.updated == 1


def test_punctuation_and_casing_differences_still_dedup(db):
    articles = _articles(("Carina", "A"))

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    calls = {"n": 0}

    def fake_extract(prompt, max_tokens, within_rate_limit):
        calls["n"] += 1
        name = "Carina" if calls["n"] == 1 else "carina!!"
        return "groq", [{"source_index": 0, "name": name, "neighborhood": None, "borough": None, "cuisine": None, "summary": None}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)
        discoveries.run_discovery_pipeline(db)

    assert db.scalars(select(Discovery)).all().__len__() == 1


def test_a_dismissed_discovery_never_resurfaces(db):
    articles = _articles(("Arthur Opens", "Resy"))

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "groq", [{"source_index": 0, "name": "Arthur", "neighborhood": None, "borough": None, "cuisine": None, "summary": None}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)

        arthur = db.scalar(select(Discovery).where(Discovery.name == "Arthur"))
        arthur.status = "dismissed"
        db.commit()

        result = discoveries.run_discovery_pipeline(db)

    db.refresh(arthur)
    assert arthur.status == "dismissed"
    greenpoint = next(t for t in result.tiers if t.tier == "greenpoint")
    assert greenpoint.created == 0
    assert greenpoint.skipped_dedup == 1


def test_a_candidate_matching_an_already_tracked_restaurant_is_skipped(db):
    """The pipeline must not propose a restaurant that's already in the
    tracker — Fausto is one of the 24 seeded restaurants."""
    articles = _articles(("Fausto: Still Great", "Eater"))

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "groq", [{"source_index": 0, "name": "Fausto", "neighborhood": None, "borough": None, "cuisine": None, "summary": None}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        result = discoveries.run_discovery_pipeline(db)

    greenpoint = next(t for t in result.tiers if t.tier == "greenpoint")
    assert greenpoint.created == 0
    assert greenpoint.skipped_dedup == 1
    assert db.scalar(select(Discovery).where(Discovery.name == "Fausto")) is None


def test_one_tier_failing_does_not_abort_the_others(db):
    def fake_fetch(query, limit=15):
        if "greenpoint" in query.lower():
            raise RuntimeError("network is down")
        return []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "groq", []

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        result = discoveries.run_discovery_pipeline(db)

    greenpoint = next(t for t in result.tiers if t.tier == "greenpoint")
    brooklyn = next(t for t in result.tiers if t.tier == "brooklyn")
    assert greenpoint.error is not None and "network is down" in greenpoint.error
    assert brooklyn.error is None
    assert result.ok is True  # at least one tier ran cleanly
    assert any("greenpoint" in e for e in result.errors)


def test_every_tier_failing_is_reported_as_not_ok(db):
    def fake_fetch(query, limit=15):
        raise RuntimeError("DNS resolution failed")

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch):
        result = discoveries.run_discovery_pipeline(db)

    assert result.ok is False
    assert len(result.errors) == 3
    assert "Every tier failed" in result.message


def test_extraction_failure_is_recorded_but_does_not_crash_the_run(db):
    from app.services.llm_providers import ProviderError

    def fake_fetch(query, limit=15):
        return _articles(("Something", "Src")) if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        raise ProviderError("all free providers failed — groq: down; gemini: down; cerebras: down; mistral: down")

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        result = discoveries.run_discovery_pipeline(db)

    greenpoint = next(t for t in result.tiers if t.tier == "greenpoint")
    assert greenpoint.error is not None
    assert "extraction failed" in greenpoint.error


def test_a_tier_with_no_articles_never_calls_the_llm(db):
    calls = {"n": 0}

    def fake_fetch(query, limit=15):
        return []

    def fake_extract(*a, **k):
        calls["n"] += 1
        return "groq", []

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)

    assert calls["n"] == 0


def test_a_non_list_extraction_response_is_a_clean_tier_error_not_a_crash(db):
    def fake_fetch(query, limit=15):
        return _articles(("Something", "Src")) if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "groq", {"not": "a list"}

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        result = discoveries.run_discovery_pipeline(db)

    greenpoint = next(t for t in result.tiers if t.tier == "greenpoint")
    assert greenpoint.error is not None
    assert "malformed" in greenpoint.error


def test_junk_fields_in_a_candidate_are_cleaned_not_stored_literally(db):
    """Some models return the literal string "null" instead of JSON null
    despite instructions — _clean() has to catch that."""
    def fake_fetch(query, limit=15):
        return _articles(("Test Spot Opens", "Src")) if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "groq", [{"source_index": 0, "name": "Test Spot", "neighborhood": "null", "borough": "", "cuisine": "  ", "summary": "N/A"}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)

    row = db.scalar(select(Discovery).where(Discovery.name == "Test Spot"))
    assert row.neighborhood is None
    assert row.borough is None
    assert row.cuisine is None
    assert row.summary is None


def test_the_same_restaurant_extracted_twice_in_one_tier_does_not_crash_the_commit(db):
    """Live incident: two different Greenpoint articles both about "Arthur"
    got extracted as two separate candidates. existing_restaurant_names only
    covers already-tracked restaurants, and the DB session runs
    autoflush=False (see database.py) with one commit at the very end of the
    whole pipeline — so a per-candidate SELECT never sees a Discovery added
    earlier in the same run, and both inserts reached the final commit with
    the same normalized_name, raising a sqlite IntegrityError that took the
    entire run's results down with it, including the other two tiers'."""
    articles = _articles(("Arthur Opens in Greenpoint", "Resy"), ("Arthur: A First Look", "Eater"))

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "gemini", [
            {"source_index": 0, "name": "Arthur", "neighborhood": "Greenpoint", "borough": "Brooklyn", "cuisine": None, "summary": "First mention."},
            {"source_index": 1, "name": "Arthur", "neighborhood": "Greenpoint", "borough": "Brooklyn", "cuisine": None, "summary": "Second mention."},
        ]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        result = discoveries.run_discovery_pipeline(db)  # must not raise

    rows = db.scalars(select(Discovery).where(Discovery.name == "Arthur")).all()
    assert len(rows) == 1

    greenpoint = next(t for t in result.tiers if t.tier == "greenpoint")
    assert greenpoint.created == 1
    # The second mention folds into the first rather than being discarded —
    # it's another sighting of the same restaurant, and it may carry detail
    # the first article lacked.
    assert greenpoint.updated == 1
    assert rows[0].times_seen == 2


def test_the_same_restaurant_extracted_in_two_different_tiers_does_not_crash_the_commit(db):
    """Same failure mode, cross-tier: nothing commits until every tier has
    run, so a name repeated across tiers hits the same unflushed-duplicate
    gap as a repeat within one tier."""
    def fake_fetch(query, limit=15):
        return _articles(("Carina Opens", "Resy"))  # every tier "finds" it

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "gemini", [{"source_index": 0, "name": "Carina", "neighborhood": None, "borough": None, "cuisine": None, "summary": None}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        result = discoveries.run_discovery_pipeline(db)  # must not raise

    rows = db.scalars(select(Discovery).where(Discovery.name == "Carina")).all()
    assert len(rows) == 1
    assert sum(t.created for t in result.tiers) == 1
    # Created by the first tier, then enriched by the other two.
    assert sum(t.updated for t in result.tiers) == 2
    assert rows[0].times_seen == 3


def test_current_progress_is_none_outside_a_run(db):
    assert discoveries.current_progress() is None


def test_current_progress_tracks_each_tier_in_turn_and_clears_after(db):
    seen = []

    def fake_fetch(query, limit=15):
        seen.append(dict(discoveries.current_progress()))
        return []

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch):
        discoveries.run_discovery_pipeline(db)

    assert discoveries.current_progress() is None
    assert [p["tier"] for p in seen] == ["greenpoint", "brooklyn", "manhattan"]
    assert [p["tier_index"] for p in seen] == [1, 2, 3]
    assert all(p["tier_total"] == 3 for p in seen)


def test_current_progress_clears_even_if_a_tier_blows_up(db):
    def fake_fetch(query, limit=15):
        raise RuntimeError("boom")

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch):
        discoveries.run_discovery_pipeline(db)

    assert discoveries.current_progress() is None


def test_last_run_info_persists_across_calls(db):
    def fake_fetch(query, limit=15):
        return []

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch):
        discoveries.run_discovery_pipeline(db)

    at, message, filtered = discoveries.last_run_info(db)
    assert at is not None
    assert message == "Checked — no new discoveries today."
    assert filtered is None


# ── _filter_summary / last_run_info's filtered field ─────────────────────────


def test_filter_summary_reports_each_nonzero_category(db):
    articles = _articles(("Cucina Coming Someday", "Eater"), ("Vandell Opens", "Resy"))

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "gemini", [
            {"source_index": 0, "name": "Cucina", "neighborhood": None, "borough": None, "cuisine": None, "summary": None, "opening_status": "future_announcement", "opening_date": None},
            {"source_index": 1, "name": "Vandell", "city": "Los Angeles", "neighborhood": None, "borough": None, "cuisine": None, "summary": None},
        ]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)

    _, _, filtered = discoveries.last_run_info(db)
    assert filtered == "1 premature, 1 out-of-area"


def test_filter_summary_is_none_when_nothing_was_filtered(db):
    def fake_fetch(query, limit=15):
        return []

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch):
        discoveries.run_discovery_pipeline(db)

    _, _, filtered = discoveries.last_run_info(db)
    assert filtered is None


def test_filter_summary_persists_from_an_earlier_run_it_does_not_leak_into_a_clean_one(db):
    """A scheduled run overnight might filter nothing after a noisy manual
    run earlier — the stored summary must reflect only the latest run, not
    accumulate."""
    articles = _articles(("Cucina Coming Someday", "Eater"))

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    def fake_extract_premature(prompt, max_tokens, within_rate_limit):
        return "gemini", [{"source_index": 0, "name": "Cucina", "neighborhood": None, "borough": None, "cuisine": None, "summary": None, "opening_status": "future_announcement", "opening_date": None}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract_premature):
        discoveries.run_discovery_pipeline(db)

    def fake_fetch_clean(query, limit=15):
        return []

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch_clean):
        discoveries.run_discovery_pipeline(db)

    _, _, filtered = discoveries.last_run_info(db)
    assert filtered is None


# ── opening-date research loop ───────────────────────────────────────────────


def _research_row(db, **overrides):
    from app.models import normalize_name

    defaults = dict(
        name="Pizza 4P's", priority_tier="greenpoint", neighborhood="Greenpoint",
        status="new", opening_status="opening_soon", opening_date=None,
        opening_date_precision=None, research_attempts=0, research_next_at=None,
        source_published_at=now_local().date() - timedelta(days=150),
    )
    defaults.update(overrides)
    # Derived, never hardcoded — the pipeline matches on this exact value,
    # so a hand-written guess that drifts from normalize_name silently turns
    # every "does it find the existing row" assertion into a no-op.
    defaults.setdefault("normalized_name", normalize_name(defaults["name"]))
    row = Discovery(**defaults)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _research_answer(payload, log=None):
    """call_free_provider stub for the research pass, which asks for a
    single object rather than the discovery prompt's array."""
    def fake(prompt, max_tokens, within_rate_limit):
        if log is not None:
            log.append(prompt)
        return "gemini", payload
    return fake


@pytest.fixture()
def research_on(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "discovery_research_enabled", True)
    return settings


# ── which rows are owed a date ───────────────────────────────────────────────


def test_needs_research_covers_every_kind_of_unreliable_date(db):
    assert discoveries._needs_research(_research_row(db)) is True
    assert discoveries._needs_research(
        _research_row(db, name="Monthly", opening_date=date(2026, 3, 1), opening_date_precision="month")
    ) is True
    assert discoveries._needs_research(
        _research_row(db, name="Guessed", opening_date=date(2026, 3, 1), opening_date_precision="inferred")
    ) is True
    # Legacy row: a real date, but nothing recorded about where it came from.
    assert discoveries._needs_research(
        _research_row(db, name="Legacy", opening_date=date(2026, 3, 1), opening_date_precision=None)
    ) is True


def test_a_solidly_dated_row_is_left_alone(db):
    for basis in ("stated", "relative"):
        row = _research_row(
            db, name="Solid " + basis, opening_date=date(2026, 3, 14),
            opening_date_precision=basis, opening_status="already_open",
        )
        assert discoveries._needs_research(row) is False


def test_a_slipped_announced_date_is_still_chased(db):
    """A precise date that came and went with the status still saying
    "opening soon" is the highest-value target there is — announced dates
    slip, and the frontend deliberately trusts a date once it has one, so
    nothing else would ever catch it."""
    row = _research_row(
        db, name="Slipped", opening_date=now_local().date() - timedelta(days=40),
        opening_date_precision="stated", opening_status="opening_soon",
    )
    assert discoveries._needs_research(row) is True


def test_inactive_rows_are_never_researched(db):
    dismissed = _research_row(db, name="Gone", status="dismissed")
    snoozed = _research_row(
        db, name="Later", snoozed_until=now_local() + timedelta(days=30)
    )
    assert discoveries._needs_research(dismissed) is False
    assert discoveries._needs_research(snoozed) is False


def test_selection_respects_the_due_date(db):
    due = _research_row(db, name="Due", research_next_at=now_local() - timedelta(days=1))
    not_due = _research_row(db, name="Not Due", research_next_at=now_local() + timedelta(days=5))

    picked = {r.name for r in discoveries._select_for_research(db, set())}

    assert due.name in picked
    assert not_due.name not in picked


def test_selection_reserves_slots_for_rows_never_researched(db, monkeypatch):
    """The whole point of the reservation: a backlog of veterans, all long
    overdue, must not crowd out a restaurant found yesterday."""
    from app.config import settings

    monkeypatch.setattr(settings, "discovery_research_max_rows", 4)
    monkeypatch.setattr(settings, "discovery_research_reserved_new", 2)

    for i in range(10):
        _research_row(
            db, name="Veteran {}".format(i), research_attempts=5,
            research_next_at=now_local() - timedelta(days=100 + i),
        )
    newcomer = _research_row(db, name="Newcomer", research_attempts=0, research_next_at=None)

    picked = discoveries._select_for_research(db, set())

    assert len(picked) == 4
    assert newcomer.name in {r.name for r in picked}


def test_selection_skips_rows_an_earlier_pass_already_touched(db):
    row = _research_row(db)
    assert discoveries._select_for_research(db, {row.normalized_name}) == []


# ── the research call itself ─────────────────────────────────────────────────


def test_research_upgrades_a_dateless_row_to_a_stated_day(db, research_on):
    """The live incident, resolved: a place announced months ago, never
    mentioned again by the broad searches, pinned down by a targeted look."""
    row = _research_row(db)

    def fake_fetch(query, limit=15):
        return [] if "Pizza 4P's" not in query else [
            Article(title="Pizza 4P's review", link="https://example.com/r", source="Eater")
        ]

    answer = {"is_same_restaurant": True, "opening_date": "2026-06-14",
              "opening_date_basis": "stated", "opening_status": "already_open"}

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", _research_answer(answer)):
        result = discoveries.run_discovery_pipeline(db)

    db.refresh(row)
    assert row.opening_date == date(2026, 6, 14)
    assert row.opening_date_precision == "stated"
    assert row.opening_status == "already_open"
    assert next(t for t in result.tiers if t.tier == "research").updated == 1


def test_research_ignores_a_same_named_restaurant_somewhere_else(db, research_on):
    """A wrong date is worse than no date — chains share names across
    cities, and the search has no way to filter that itself."""
    row = _research_row(db)

    def fake_fetch(query, limit=15):
        return [] if "Pizza 4P's" not in query else [
            Article(title="Pizza 4P's opens in Tokyo", link="https://example.com/t", source="Nikkei")
        ]

    answer = {"is_same_restaurant": False, "opening_date": "2026-06-14",
              "opening_date_basis": "stated", "opening_status": "already_open"}

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", _research_answer(answer)):
        discoveries.run_discovery_pipeline(db)

    db.refresh(row)
    assert row.opening_date is None
    assert row.research_attempts == 1  # asked and answered, so it still counts


def test_research_never_downgrades_a_better_date(db, research_on):
    row = _research_row(
        db, opening_date=date(2026, 5, 20), opening_date_precision="stated",
        opening_status="opening_soon",  # slipped, so it's still eligible
    )

    def fake_fetch(query, limit=15):
        return [] if "Pizza 4P's" not in query else [
            Article(title="Pizza 4P's roundup", link="https://example.com/r", source="Eater")
        ]

    answer = {"is_same_restaurant": True, "opening_date": "2026", "opening_date_basis": "year"}

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", _research_answer(answer)):
        discoveries.run_discovery_pipeline(db)

    db.refresh(row)
    assert row.opening_date == date(2026, 5, 20)
    assert row.opening_date_precision == "stated"


def test_research_prompt_names_the_restaurant_and_invites_reviews(db, research_on):
    """Reusing the discovery prompt here would be quietly useless — it
    discards reviews and roundups, which is most of what a targeted search
    for a known restaurant returns."""
    _research_row(db)
    prompts = []

    def fake_fetch(query, limit=15):
        return [] if "Pizza 4P's" not in query else [
            Article(title="A review", link="https://example.com/r", source="Eater")
        ]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", _research_answer({}, log=prompts)):
        discoveries.run_discovery_pipeline(db)

    assert len(prompts) == 1
    assert "Pizza 4P's" in prompts[0]
    assert "Greenpoint" in prompts[0]
    assert "review, a roundup, or a passing mention" in prompts[0]
    assert "is_same_restaurant" in prompts[0]


def test_headline_key_strips_google_news_source_suffix():
    """Google News renders "Real Headline - Publisher" where the publisher's
    own feed carries just "Real Headline", so without this the same story
    from both routes never compares equal and reaches the model twice."""
    from_news = Article(
        title="Pizza 4P's Opens in Greenpoint - greenpointers.com", source="greenpointers.com"
    )
    from_publisher = Article(title="Pizza 4P's Opens in Greenpoint", source="greenpointers.com")

    assert discoveries._headline_key(from_news) == discoveries._headline_key(from_publisher)


def test_headline_key_leaves_a_title_alone_when_the_suffix_is_not_the_source():
    article = Article(title="Where to Eat - August Edition", source="Grub Street")
    assert discoveries._headline_key(article) == "Where to Eat - August Edition"


def test_research_reads_publisher_search_results_not_just_headlines(db, research_on, monkeypatch):
    """The gap that kept Pizza 4P's undated: Google News finds the right
    coverage but its links are unresolvable redirects, so those articles
    arrive headline-only. The publisher's own search returns the real
    article with body text — which is where a date actually comes from."""
    from app.config import settings

    monkeypatch.setattr(settings, "discovery_research_search_domains", "https://greenpointers.com")
    row = _research_row(db)
    prompts = []

    def fake_news(query, limit=15):
        # Headline-only, exactly as Google News delivers it. Only the
        # research pass asks by name; the tier queries get nothing, so the
        # only prompt logged below is the research one.
        if "Pizza 4P's" not in query:
            return []
        return [Article(title="Pizza 4P's Opens in Greenpoint", link="https://news.google.com/x", source="Greenpointers")]

    def fake_publisher(domain, query, limit=5):
        assert query == "Pizza 4P's"  # searched by name, not the news query
        return [Article(
            title="Pizza 4P's Opens in Greenpoint's 50 Norman Complex",
            link="https://greenpointers.com/2026/07/13/pizza-4ps-opens/",
            source="Greenpointers", published_at="Mon, 13 Jul 2026 07:00:00 GMT",
            body_text="Pizza 4P's, a Japanese-inspired pizza restaurant, opened last weekend.",
        )]

    answer = {"is_same_restaurant": True, "opening_date": "2026-07-11",
              "opening_date_basis": "relative", "opening_status": "already_open"}

    with patch.object(discoveries, "fetch_google_news_rss", fake_news), \
         patch.object(discoveries, "search_publisher_feed", fake_publisher), \
         patch.object(discoveries, "fetch_article_body", lambda url: None), \
         patch.object(discoveries, "call_free_provider", _research_answer(answer, log=prompts)):
        discoveries.run_discovery_pipeline(db)

    assert "opened last weekend" in prompts[0]  # the body actually reached the model
    db.refresh(row)
    assert row.opening_date == date(2026, 7, 11)
    assert row.opening_date_precision == "relative"


def test_one_publisher_being_unsearchable_does_not_stop_the_others(db, research_on, monkeypatch):
    """Eater, Time Out and Gothamist aren't WordPress and simply fail this
    lookup — that has to stay a non-event."""
    from app.config import settings

    monkeypatch.setattr(
        settings, "discovery_research_search_domains",
        "https://not-wordpress.example,https://greenpointers.com",
    )
    row = _research_row(db)

    def fake_publisher(domain, query, limit=5):
        if "not-wordpress" in domain:
            raise ValueError("Response was not valid XML")
        return [Article(title="Pizza 4P's Opens", link="https://greenpointers.com/x",
                        body_text="It opened last weekend.")]

    answer = {"is_same_restaurant": True, "opening_date": "2026-07-11",
              "opening_date_basis": "relative", "opening_status": "already_open"}

    with patch.object(discoveries, "fetch_google_news_rss", lambda q, limit=15: []), \
         patch.object(discoveries, "search_publisher_feed", fake_publisher), \
         patch.object(discoveries, "fetch_article_body", lambda url: None), \
         patch.object(discoveries, "call_free_provider", _research_answer(answer)):
        discoveries.run_discovery_pipeline(db)

    db.refresh(row)
    assert row.opening_date == date(2026, 7, 11)


def test_the_same_story_from_both_routes_is_not_sent_twice(db, research_on, monkeypatch):
    """Google News and the publisher both carry it; only the copy with real
    text is worth spending prompt space on."""
    from app.config import settings

    monkeypatch.setattr(settings, "discovery_research_search_domains", "https://greenpointers.com")
    _research_row(db)
    prompts = []

    title = "Pizza 4P's Opens in Greenpoint"

    with patch.object(discoveries, "fetch_google_news_rss",
                      lambda q, limit=15: [Article(title=title, link="https://news.google.com/x")]
                      if "Pizza 4P's" in q else []), \
         patch.object(discoveries, "search_publisher_feed",
                      lambda d, q, limit=5: [Article(title=title, link="https://greenpointers.com/x",
                                                     body_text="It opened last weekend.")]), \
         patch.object(discoveries, "fetch_article_body", lambda url: None), \
         patch.object(discoveries, "call_free_provider", _research_answer({}, log=prompts)):
        discoveries.run_discovery_pipeline(db)

    assert prompts[0].count(title) == 1
    assert "opened last weekend" in prompts[0]  # kept the copy that has text


def test_every_source_failing_does_not_burn_an_attempt(db, research_on, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "discovery_research_search_domains", "https://greenpointers.com")
    row = _research_row(db)

    def boom(*args, **kwargs):
        raise RuntimeError("network down")

    with patch.object(discoveries, "fetch_google_news_rss", boom), \
         patch.object(discoveries, "search_publisher_feed", boom):
        discoveries.run_discovery_pipeline(db)

    db.refresh(row)
    assert row.research_attempts == 0


def test_research_searches_by_name_and_neighborhood(db, research_on):
    _research_row(db)
    queries = []

    def fake_fetch(query, limit=15):
        queries.append(query)
        return []

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch):
        discoveries.run_discovery_pipeline(db)

    assert any("Pizza 4P's" in q and "Greenpoint" in q for q in queries)


# ── backoff bookkeeping ──────────────────────────────────────────────────────


def test_each_attempt_pushes_the_next_one_further_out(db, research_on):
    row = _research_row(db)

    def fake_fetch(query, limit=15):
        return []

    expected = [1, 3, 7, 14, 30, 30]
    for attempt, gap in enumerate(expected, start=1):
        row.research_next_at = None  # force it due again
        db.commit()
        with patch.object(discoveries, "fetch_google_news_rss", fake_fetch):
            discoveries.run_discovery_pipeline(db)
        db.refresh(row)
        assert row.research_attempts == attempt
        # Anchored to a date boundary, not now + n, so a fast run can't
        # miss its own next due time by seconds.
        assert row.research_next_at == datetime.combine(
            now_local().date() + timedelta(days=gap), datetime.min.time()
        )


def test_a_failed_search_does_not_burn_an_attempt(db, research_on):
    """An outage must not push a row toward the slow tier having never
    actually been looked up."""
    row = _research_row(db)

    def boom(query, limit=15):
        raise RuntimeError("network down")

    with patch.object(discoveries, "fetch_google_news_rss", boom):
        discoveries.run_discovery_pipeline(db)

    db.refresh(row)
    assert row.research_attempts == 0
    assert row.research_next_at is None


def test_a_failed_extraction_does_not_burn_an_attempt(db, research_on):
    from app.services.llm_providers import ProviderError

    row = _research_row(db)

    def fake_fetch(query, limit=15):
        return [] if "Pizza 4P's" not in query else [
            Article(title="Something", link="https://example.com/r", source="Eater")
        ]

    def dead_provider(prompt, max_tokens, within_rate_limit):
        raise ProviderError("all free providers failed")

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", dead_provider):
        discoveries.run_discovery_pipeline(db)

    db.refresh(row)
    assert row.research_attempts == 0


def test_bumping_attempts_does_not_rewrite_last_seen_at(db, research_on):
    """last_seen_at means "when news last mentioned this". It's
    onupdate=now_stamp, so any UPDATE to the row would silently redefine it
    as "when we last went looking" — which would be invisible corruption."""
    row = _research_row(db)
    original = now_local() - timedelta(days=90)
    row.last_seen_at = original
    db.commit()

    def fake_fetch(query, limit=15):
        return []

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch):
        discoveries.run_discovery_pipeline(db)

    db.expire_all()
    refreshed = db.get(Discovery, row.id)
    assert refreshed.research_attempts == 1
    assert refreshed.last_seen_at == original


def test_no_research_pass_appears_when_nothing_is_due(db, research_on):
    def fake_fetch(query, limit=15):
        return []

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch):
        result = discoveries.run_discovery_pipeline(db)

    assert [t.tier for t in result.tiers] == ["greenpoint", "brooklyn", "manhattan"]


def test_research_can_be_turned_off(db):
    """Off by default in tests (conftest) — this pins that the switch is
    what's doing it, not an accident of the fixtures."""
    _research_row(db)

    def fake_fetch(query, limit=15):
        return []

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch):
        result = discoveries.run_discovery_pipeline(db)

    assert not any(t.tier == "research" for t in result.tiers)


def test_a_newly_created_row_is_not_researched_immediately(db, research_on):
    """It was just built from current news; a targeted search tomorrow
    would only re-read the same articles."""
    articles = _articles(("Fern Opens", "Eater"))

    def fake_fetch(query, limit=15):
        return articles if "greenpoint" in query.lower() else []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "gemini", [{"source_index": 0, "name": "Fern", "neighborhood": None, "borough": None, "cuisine": None, "summary": None}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)

    row = db.scalar(select(Discovery).where(Discovery.name == "Fern"))
    assert row.research_next_at is not None
    assert row.research_next_at > now_local()



# ── cross-source enrichment within one run ───────────────────────────────────


def test_a_later_source_fills_in_what_the_first_one_lacked(db):
    """The case this exists for: The Infatuation names a restaurant with no
    date, and Eater's heatmap — later in the same run — says when it opened.
    Before, the first source won and the second was discarded wholesale, so
    a date we already held was thrown away and then searched for later."""
    calls = {"n": 0}

    def fake_fetch(query, limit=15):
        return _articles(("A roundup, with Arthur", "Src"))

    def fake_extract(prompt, max_tokens, within_rate_limit):
        calls["n"] += 1
        if calls["n"] == 1:
            # Names it, but has no date.
            return "gemini", [{"source_index": 0, "name": "Arthur", "neighborhood": None, "borough": None, "cuisine": None, "summary": "A bistro."}]
        # A later source in the same run knows exactly when it opened.
        return "gemini", [{"source_index": 0, "name": "Arthur", "neighborhood": "Greenpoint", "borough": "Brooklyn", "cuisine": "Bistro", "summary": None, "opening_date": "2026-04-15", "opening_date_basis": "stated", "opening_status": "already_open"}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)

    rows = db.scalars(select(Discovery).where(Discovery.name == "Arthur")).all()
    assert len(rows) == 1
    row = rows[0]
    assert row.opening_date == date(2026, 4, 15)
    assert row.opening_date_precision == "stated"
    assert row.opening_status == "already_open"
    assert row.priority_tier == "greenpoint"  # the confident read won
    assert row.times_seen == 3


def test_a_later_source_never_downgrades_the_first(db):
    """Enrichment has to be an improvement or nothing — the same rank rules
    that govern a row loaded from the database."""
    calls = {"n": 0}

    def fake_fetch(query, limit=15):
        return _articles(("A roundup, with Arthur", "Src"))

    def fake_extract(prompt, max_tokens, within_rate_limit):
        calls["n"] += 1
        if calls["n"] == 1:
            return "gemini", [{"source_index": 0, "name": "Arthur", "neighborhood": "Greenpoint", "borough": "Brooklyn", "cuisine": None, "summary": None, "opening_date": "2026-04-15", "opening_date_basis": "stated"}]
        return "gemini", [{"source_index": 0, "name": "Arthur", "neighborhood": None, "borough": None, "cuisine": None, "summary": None, "opening_date": "2026", "opening_date_basis": "year"}]

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)

    row = db.scalar(select(Discovery).where(Discovery.name == "Arthur"))
    assert row.opening_date == date(2026, 4, 15)
    assert row.opening_date_precision == "stated"


# ── recurring page discovery ─────────────────────────────────────────────────


def test_this_months_roundup_is_discovered_from_the_publishers_feed(db, monkeypatch):
    """Eater's openings list moves to a new URL every month, carrying an
    article id nothing can derive — so it's found in their feed rather than
    guessed. Templating the month blindly just 404s until they publish."""
    from app.config import settings

    monkeypatch.setattr(
        settings, "discovery_page_url_patterns",
        "https://ny.eater.com/rss/index.xml|nyc-new-restaurant-openings-",
    )

    def fake_feed(url, limit=15):
        return [
            Article(title="Something else", link="https://ny.eater.com/news/1/a-closing"),
            Article(title="August openings",
                    link="https://ny.eater.com/news/413101/nyc-new-restaurant-openings-august-2026"),
            Article(title="July openings",
                    link="https://ny.eater.com/news/412443/nyc-new-restaurant-openings-july-2026"),
        ]

    with patch.object(discoveries, "fetch_direct_feed", fake_feed):
        found = discoveries._discover_recurring_pages()

    # Feeds are newest-first, so the current edition wins over last month's.
    assert found == ["https://ny.eater.com/news/413101/nyc-new-restaurant-openings-august-2026"]


def test_a_missing_current_edition_is_simply_absent(db, monkeypatch):
    """Early in a month the publisher may not have posted yet — that's a
    quiet no-op, not an error."""
    from app.config import settings

    monkeypatch.setattr(
        settings, "discovery_page_url_patterns", "https://ny.eater.com/rss/index.xml|nyc-new-restaurant-openings-"
    )

    with patch.object(discoveries, "fetch_direct_feed", lambda url, limit=15: [
        Article(title="Unrelated", link="https://ny.eater.com/news/1/something")
    ]):
        assert discoveries._discover_recurring_pages() == []


def test_an_unreachable_pattern_feed_does_not_break_the_pass(db, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "discovery_page_url_patterns", "https://dead.example/feed|marker-")

    def boom(url, limit=15):
        raise RuntimeError("gone")

    with patch.object(discoveries, "fetch_direct_feed", boom):
        assert discoveries._discover_recurring_pages() == []


def test_discovered_pages_are_read_alongside_the_fixed_ones(db, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "discovery_page_urls", "https://ny.eater.com/maps/heatmap")
    monkeypatch.setattr(settings, "discovery_page_url_patterns", "https://feed.example/rss|openings-")
    read = []

    def fake_body(url):
        read.append(url)
        return "A list. " * 100

    with patch.object(discoveries, "fetch_direct_feed",
                      lambda url, limit=15: [Article(title="x", link="https://x.example/openings-august")]), \
         patch.object(discoveries, "fetch_article_body", fake_body), \
         patch.object(discoveries, "fetch_google_news_rss", lambda q, limit=15: []), \
         patch.object(discoveries, "call_free_provider", lambda p, m, w: ("gemini", [])):
        discoveries.run_discovery_pipeline(db)

    assert "https://ny.eater.com/maps/heatmap" in read
    assert "https://x.example/openings-august" in read


# ── research on demand ───────────────────────────────────────────────────────


def test_a_deep_research_request_asks_several_ways(db):
    """One phrasing is enough for the patient loop, but a hand-made request
    is about a restaurant that matters now — and which wording surfaces a
    date is unpredictable."""
    row = _research_row(db)

    shallow = discoveries._research_queries(row, deep=False)
    deep = discoveries._research_queries(row, deep=True)

    assert len(shallow) == 1
    assert len(deep) > len(shallow)
    assert any("opened" in q for q in deep)
    assert any(q == row.name for q in deep)  # the bare name reaches outlets
    assert len(deep) == len(set(deep))  # no wasted duplicate searches


def test_research_now_records_the_attempt_it_just_spent(db):
    """Otherwise the scheduler would come along an hour later and ask the
    very same question again."""
    row = _research_row(db)

    with patch.object(discoveries, "fetch_google_news_rss", lambda q, limit=15: []):
        assert discoveries.research_one_now(db, row) is True

    db.refresh(row)
    assert row.research_attempts == 1
    assert row.research_next_at is not None


def test_research_now_ignores_the_backoff_queue(db):
    """It's an explicit request about one restaurant, not a turn in line."""
    row = _research_row(db, research_attempts=4, research_next_at=now_local() + timedelta(days=30))

    with patch.object(discoveries, "fetch_google_news_rss", lambda q, limit=15: []):
        discoveries.research_one_now(db, row)

    db.refresh(row)
    assert row.research_attempts == 5


def test_research_now_reports_when_it_could_not_reach_anything(db):
    row = _research_row(db)

    def boom(*args, **kwargs):
        raise RuntimeError("network down")

    with patch.object(discoveries, "fetch_google_news_rss", boom), \
         patch.object(discoveries, "search_publisher_feed", boom):
        assert discoveries.research_one_now(db, row) is False

    db.refresh(row)
    assert row.research_attempts == 0  # an outage isn't an attempt


def test_the_research_endpoint_returns_the_updated_row(client, db):
    from app.models import normalize_name

    row = Discovery(
        name="Endpoint Spot", normalized_name=normalize_name("Endpoint Spot"),
        priority_tier="greenpoint", status="new", times_seen=1,
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    answer = {"is_same_restaurant": True, "opening_date": "2026-06-14",
              "opening_date_basis": "stated", "opening_status": "already_open"}

    with patch.object(discoveries, "fetch_google_news_rss",
                      lambda q, limit=15: [Article(title="Endpoint Spot opens", link="https://x/y")]), \
         patch.object(discoveries, "fetch_article_body", lambda url: None), \
         patch.object(discoveries, "call_free_provider", _research_answer(answer)):
        body = client.post("/api/discoveries/{}/research".format(row.id)).json()

    assert body["opening_date"] == "2026-06-14"
    assert body["opening_date_precision"] == "stated"
    assert body["research_attempts"] == 1


def test_the_research_endpoint_503s_when_no_source_is_reachable(client, db):
    from app.models import normalize_name

    row = Discovery(
        name="Offline Spot", normalized_name=normalize_name("Offline Spot"),
        priority_tier="greenpoint", status="new", times_seen=1,
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    def boom(*args, **kwargs):
        raise RuntimeError("network down")

    with patch.object(discoveries, "fetch_google_news_rss", boom), \
         patch.object(discoveries, "search_publisher_feed", boom):
        response = client.post("/api/discoveries/{}/research".format(row.id))

    assert response.status_code == 503


def test_the_research_endpoint_404s_on_an_unknown_row(client):
    assert client.post("/api/discoveries/999999/research").status_code == 404


# ── general web search, where it's plugged in ────────────────────────────────


def test_research_reads_a_page_only_general_search_could_find(db, research_on):
    """The point of adding search at all: a date living somewhere no feed we
    follow will ever carry — a restaurant's own site, a neighborhood blog —
    reachable because these results come with real URLs."""
    from app.services.web_search import SearchResult

    row = _research_row(db)
    prompts = []

    def fake_search(query, limit=6):
        return [SearchResult(
            title="Pizza 4P's — Visit Us",
            url="https://pizza4ps.example/nyc",
            snippet="Our Greenpoint location.",
        )]

    answer = {"is_same_restaurant": True, "opening_date": "2026-07-11",
              "opening_date_basis": "stated", "opening_status": "already_open"}

    with patch.object(discoveries, "search_web", fake_search), \
         patch.object(discoveries, "fetch_google_news_rss", lambda q, limit=15: []), \
         patch.object(discoveries, "fetch_article_body",
                      lambda url: "We opened our Greenpoint doors on July 11, 2026."), \
         patch.object(discoveries, "call_free_provider", _research_answer(answer, log=prompts)):
        discoveries.run_discovery_pipeline(db)

    # The body was fetched from a real URL and reached the model.
    assert "opened our Greenpoint doors on July 11" in prompts[0]
    db.refresh(row)
    assert row.opening_date == date(2026, 7, 11)


def test_research_never_fetches_a_booking_platform_hit(db, research_on):
    """The research pass runs every 6 hours, and a restaurant's name ranks
    its Resy and OpenTable pages near the top of any search. Those hits are
    dropped before they count toward what is kept, and never fetched."""
    from app.services.web_search import SearchResult

    _research_row(db)
    prompts, fetched = [], []

    def fake_search(query, limit=6):
        return [
            SearchResult(title="Pizza 4P's - Resy", url="https://resy.com/cities/new-york-ny/venues/pizza-4ps"),
            SearchResult(title="Pizza 4P's - OpenTable", url="https://www.opentable.com/r/pizza-4ps-brooklyn"),
            SearchResult(title="Pizza 4P's on Tock", url="https://www.exploretock.com/pizza4ps"),
            SearchResult(title="Pizza 4P's SevenRooms", url="https://www.sevenrooms.com/reservations/pizza4ps"),
            SearchResult(title="Pizza 4P's — Visit Us", url="https://pizza4ps.example/nyc", snippet="Greenpoint."),
        ]

    answer = {"is_same_restaurant": True, "opening_date": "2026-07-11",
              "opening_date_basis": "stated", "opening_status": "already_open"}

    with patch.object(discoveries, "search_web", fake_search), \
         patch.object(discoveries, "fetch_google_news_rss", lambda q, limit=15: []), \
         patch.object(discoveries, "fetch_article_body",
                      lambda url: fetched.append(url) or "We opened on July 11, 2026."), \
         patch.object(discoveries, "call_free_provider", _research_answer(answer, log=prompts)):
        discoveries.run_discovery_pipeline(db)

    assert fetched == ["https://pizza4ps.example/nyc"]
    for platform in ("Resy", "OpenTable", "Tock", "SevenRooms"):
        assert "Pizza 4P's - {}".format(platform) not in prompts[0]
        assert "Pizza 4P's on {}".format(platform) not in prompts[0]
        assert "Pizza 4P's {}".format(platform) not in prompts[0]


def test_the_routine_pass_searches_once_but_the_button_searches_every_way(db):
    """A scheduled turn through every unresolved row can't afford five
    queries each; an explicit request about one restaurant can."""
    row = _research_row(db)
    scheduled, manual = [], []

    with patch.object(discoveries, "search_web", lambda q, limit=6: scheduled.append(q) or []), \
         patch.object(discoveries, "fetch_google_news_rss", lambda q, limit=15: []):
        discoveries._research_one(row, deep=False)

    with patch.object(discoveries, "search_web", lambda q, limit=6: manual.append(q) or []), \
         patch.object(discoveries, "fetch_google_news_rss", lambda q, limit=15: []):
        discoveries._research_one(row, deep=True)

    assert len(scheduled) == 1
    assert len(manual) == len(discoveries._research_queries(row, deep=True))
    assert len(manual) > len(scheduled)


def test_research_is_unchanged_when_no_search_backend_is_configured(db):
    """Configured with nothing, this whole feature has to be invisible."""
    from app.services import web_search

    assert web_search.configured_backends() == []
    row = _research_row(db)

    with patch.object(discoveries, "fetch_google_news_rss", lambda q, limit=15: []):
        assert discoveries._research_one(row, deep=True) is True

    db.refresh(row)
    assert row.opening_date is None


def test_a_moving_roundup_can_be_found_by_search_when_the_feed_is_silent(db, monkeypatch):
    """Early in a month, or once the announcement scrolls past the feed
    window, the pattern match finds nothing — search is the second try."""
    from app.config import settings
    from app.services.web_search import SearchResult

    monkeypatch.setattr(
        settings, "discovery_page_url_patterns",
        "https://ny.eater.com/rss/index.xml|nyc-new-restaurant-openings-",
    )

    def fake_search(query, limit=6):
        return [
            SearchResult(title="Unrelated", url="https://elsewhere.example/x"),
            SearchResult(
                title="August openings",
                url="https://ny.eater.com/news/413101/nyc-new-restaurant-openings-august-2026",
            ),
        ]

    with patch.object(discoveries, "fetch_direct_feed", lambda url, limit=15: []), \
         patch.object(discoveries, "search_web", fake_search):
        found = discoveries._discover_recurring_pages()

    # Matched on both the marker and the publisher's own domain, so a
    # same-titled piece elsewhere can't impersonate it.
    assert found == ["https://ny.eater.com/news/413101/nyc-new-restaurant-openings-august-2026"]


def test_the_feed_still_wins_when_it_does_answer(db, monkeypatch):
    """Search is the fallback, not the first resort — no query is spent
    when the publisher's own feed already announced the edition."""
    from app.config import settings

    monkeypatch.setattr(
        settings, "discovery_page_url_patterns",
        "https://ny.eater.com/rss/index.xml|nyc-new-restaurant-openings-",
    )
    searches = []

    with patch.object(discoveries, "fetch_direct_feed", lambda url, limit=15: [
        Article(title="August", link="https://ny.eater.com/news/1/nyc-new-restaurant-openings-august-2026")
    ]), patch.object(discoveries, "search_web", lambda q, limit=6: searches.append(q) or []):
        found = discoveries._discover_recurring_pages()

    assert found == ["https://ny.eater.com/news/1/nyc-new-restaurant-openings-august-2026"]
    assert searches == []


# ── research scheduling ──────────────────────────────────────────────────────


def test_two_research_triggers_cannot_overlap(db, research_on):
    """The pass is reachable from the end of a run and from its own timer,
    which APScheduler can't serialize across different jobs — a second
    concurrent pass would re-select the same rows and double-spend their
    attempts."""
    row = _research_row(db)
    discoveries._research_lock.acquire()
    try:
        assert discoveries._process_research(db) is None
    finally:
        discoveries._research_lock.release()

    db.refresh(row)
    assert row.research_attempts == 0  # nothing was spent while locked


def test_run_research_only_commits_its_own_work(db, research_on):
    """The standalone job has no later pipeline commit to ride along with."""
    row = _research_row(db)

    with patch.object(discoveries, "fetch_google_news_rss", lambda q, limit=15: []):
        result = discoveries.run_research_only(db)

    assert result is not None
    db.expire_all()
    assert db.get(Discovery, row.id).research_attempts == 1


def test_research_only_is_quiet_when_nothing_is_due(db, research_on):
    assert discoveries.run_research_only(db) is None


# ── curated opening-list pages ───────────────────────────────────────────────


@pytest.fixture()
def one_page(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "discovery_page_urls", "https://ny.eater.com/news/openings-july")
    return settings


def _page_candidates(*names):
    return [
        {"source_index": 0, "name": n, "city": "New York", "neighborhood": "Greenpoint",
         "borough": "Brooklyn", "cuisine": None, "summary": None,
         "opening_status": "already_open", "opening_date": "2026-07-11",
         "opening_date_basis": "stated"}
        for n in names
    ]


def test_a_curated_page_yields_every_restaurant_on_it(db, one_page):
    """These pages exist to list many openings at once — the pass is
    worthless if it only takes the first."""
    def fake_body(url):
        return "July openings: Maison Madison, Zoli’s, Peck Inn. " * 60

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "gemini", _page_candidates("Maison Madison", "Zoli's", "Peck Inn")

    with patch.object(discoveries, "fetch_article_body", fake_body), \
         patch.object(discoveries, "fetch_google_news_rss", lambda q, limit=15: []), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        result = discoveries.run_discovery_pipeline(db)

    names = {r.name for r in db.scalars(select(Discovery)).all()}
    assert {"Maison Madison", "Zoli's", "Peck Inn"} <= names
    pages = next(t for t in result.tiers if t.tier == "pages")
    assert pages.created == 3


def test_the_page_prompt_asks_for_the_whole_list_not_news(db, one_page):
    """The ordinary prompt is told to discard "best of" roundups, which
    would make it throw these pages away wholesale."""
    prompts = []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        prompts.append(prompt)
        return "gemini", []

    with patch.object(discoveries, "fetch_article_body", lambda url: "Body. " * 100), \
         patch.object(discoveries, "fetch_google_news_rss", lambda q, limit=15: []), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)

    assert len(prompts) == 1
    assert "Extract all of them" in prompts[0]
    assert "Do not skip an entry for being part of a roundup" in prompts[0]


def test_an_unchanged_page_is_not_sent_to_the_model_twice(db, one_page):
    """They're rewritten weekly at most; re-reading an identical list every
    night spends quota to learn nothing."""
    calls = []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        calls.append(prompt)
        return "gemini", []

    with patch.object(discoveries, "fetch_article_body", lambda url: "Same text. " * 100), \
         patch.object(discoveries, "fetch_google_news_rss", lambda q, limit=15: []), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)
        discoveries.run_discovery_pipeline(db)

    assert len(calls) == 1


def test_a_changed_page_is_read_again(db, one_page):
    bodies = iter(["First version. " * 100, "Second version, now longer. " * 100])
    calls = []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        calls.append(prompt)
        return "gemini", []

    with patch.object(discoveries, "fetch_article_body", lambda url: next(bodies)), \
         patch.object(discoveries, "fetch_google_news_rss", lambda q, limit=15: []), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)
        discoveries.run_discovery_pipeline(db)

    assert len(calls) == 2


def test_a_provider_failure_does_not_mark_a_page_as_read(db, one_page):
    """Otherwise an outage would silently skip that page tomorrow, when it
    would have worked."""
    from app.services.llm_providers import ProviderError

    attempts = []

    def flaky(prompt, max_tokens, within_rate_limit):
        attempts.append(prompt)
        if len(attempts) == 1:
            raise ProviderError("all free providers failed")
        return "gemini", _page_candidates("Recovered Spot")

    with patch.object(discoveries, "fetch_article_body", lambda url: "Recovered Spot. " * 100), \
         patch.object(discoveries, "fetch_google_news_rss", lambda q, limit=15: []), \
         patch.object(discoveries, "call_free_provider", flaky):
        discoveries.run_discovery_pipeline(db)
        discoveries.run_discovery_pipeline(db)

    assert len(attempts) == 2  # retried rather than treated as done
    assert db.scalar(select(Discovery).where(Discovery.name == "Recovered Spot")) is not None


def test_an_unreadable_page_does_not_stop_the_others(db, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(
        settings, "discovery_page_urls",
        "https://dead.example/list,https://ny.eater.com/news/openings-july",
    )

    def fake_body(url):
        return None if "dead" in url else "Survivor opens. " * 100

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "gemini", _page_candidates("Survivor")

    with patch.object(discoveries, "fetch_article_body", fake_body), \
         patch.object(discoveries, "fetch_google_news_rss", lambda q, limit=15: []), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        result = discoveries.run_discovery_pipeline(db)

    assert db.scalar(select(Discovery).where(Discovery.name == "Survivor")) is not None
    assert next(t for t in result.tiers if t.tier == "pages").error is None


def test_page_body_is_capped_but_far_above_the_article_cap(db, one_page, monkeypatch):
    """A 37k-character monthly roundup truncated to the news-article cap
    would lose most of the month's openings."""
    from app.config import settings

    monkeypatch.setattr(settings, "discovery_page_body_max_chars", 5000)
    prompts = []

    def fake_extract(prompt, max_tokens, within_rate_limit):
        prompts.append(prompt)
        return "gemini", []

    with patch.object(discoveries, "fetch_article_body", lambda url: "x" * 40000), \
         patch.object(discoveries, "fetch_google_news_rss", lambda q, limit=15: []), \
         patch.object(discoveries, "call_free_provider", fake_extract):
        discoveries.run_discovery_pipeline(db)

    # Counting "x" would catch the prompt's own wording too ("exactly",
    # "next"), so assert on the run length itself.
    assert "x" * 5000 in prompts[0]
    assert "x" * 5001 not in prompts[0]
    assert settings.discovery_page_body_max_chars > settings.discovery_body_text_max_chars


def test_no_pages_pass_when_none_are_configured(db):
    def fake_fetch(query, limit=15):
        return []

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch):
        result = discoveries.run_discovery_pipeline(db)

    assert not any(t.tier == "pages" for t in result.tiers)


# ── _process_direct_sources ──────────────────────────────────────────────────


def test_direct_sources_are_skipped_entirely_when_unconfigured(db):
    """The default test env (conftest.py) sets this blank — pinned here
    against the setting itself, separate from the progress-order test above."""
    from app.config import settings
    assert settings.discovery_direct_feed_url_list == []


def test_direct_sources_combine_multiple_feeds_into_one_extraction_call(db, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(
        settings, "discovery_direct_feed_urls",
        "https://a.example/feed/,https://b.example/feed/",
    )

    def fake_fetch_direct_feed(url, limit=15):
        return [Article(title="From " + url, link=url, source="Test")]

    calls = {"n": 0}

    def fake_extract(prompt, max_tokens, within_rate_limit):
        calls["n"] += 1
        assert prompt.count("From https://") == 2  # both feeds reached one combined call
        return "gemini", []

    with patch.object(discoveries, "fetch_direct_feed", fake_fetch_direct_feed), \
         patch.object(discoveries, "call_free_provider", fake_extract), \
         patch.object(discoveries, "fetch_google_news_rss", lambda q, limit=15: []):
        discoveries.run_discovery_pipeline(db)

    assert calls["n"] == 1  # one call for every direct-source item, not one per feed


def test_one_feed_failing_does_not_abort_the_others(db, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(
        settings, "discovery_direct_feed_urls",
        "https://bad.example/feed/,https://good.example/feed/",
    )

    def fake_fetch_direct_feed(url, limit=15):
        if "bad" in url:
            raise RuntimeError("dead feed")
        return [Article(title="Found It Opens", link=url, source="Good")]

    def fake_extract(prompt, max_tokens, within_rate_limit):
        return "gemini", [{"source_index": 0, "name": "Found It", "neighborhood": None, "borough": None, "cuisine": None, "summary": None}]

    with patch.object(discoveries, "fetch_direct_feed", fake_fetch_direct_feed), \
         patch.object(discoveries, "call_free_provider", fake_extract), \
         patch.object(discoveries, "fetch_google_news_rss", lambda q, limit=15: []):
        result = discoveries.run_discovery_pipeline(db)

    direct = next(t for t in result.tiers if t.tier == "direct")
    assert direct.error is None
    assert direct.created == 1


def test_a_partial_feed_failure_is_logged_not_silently_swallowed(db, monkeypatch, caplog):
    """A broken feed that isn't the *only* configured one previously left no
    trace anywhere — result.error stays None (by design, the run still
    succeeds), so without a log line a moved/403ing feed URL could sit
    silently broken indefinitely."""
    from app.config import settings

    monkeypatch.setattr(
        settings, "discovery_direct_feed_urls",
        "https://bad.example/feed/,https://good.example/feed/",
    )

    def fake_fetch_direct_feed(url, limit=15):
        if "bad" in url:
            raise RuntimeError("dead feed")
        return []

    with caplog.at_level("WARNING", logger="app.services.discoveries"), \
         patch.object(discoveries, "fetch_direct_feed", fake_fetch_direct_feed), \
         patch.object(discoveries, "fetch_google_news_rss", lambda q, limit=15: []):
        discoveries.run_discovery_pipeline(db)

    assert any("bad.example" in message for message in caplog.messages)


def test_all_feeds_failing_reports_a_single_tier_error(db, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(
        settings, "discovery_direct_feed_urls",
        "https://bad1.example/feed/,https://bad2.example/feed/",
    )

    def fake_fetch_direct_feed(url, limit=15):
        raise RuntimeError("dead")

    with patch.object(discoveries, "fetch_direct_feed", fake_fetch_direct_feed), \
         patch.object(discoveries, "fetch_google_news_rss", lambda q, limit=15: []):
        result = discoveries.run_discovery_pipeline(db)

    direct = next(t for t in result.tiers if t.tier == "direct")
    assert direct.error is not None
    assert "all curated feeds failed" in direct.error


def test_direct_pass_runs_first_and_tier_total_is_four_when_configured(db, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "discovery_direct_feed_urls", "https://a.example/feed/")
    seen = []

    def fake_fetch_direct_feed(url, limit=15):
        seen.append(dict(discoveries.current_progress()))
        return []

    def fake_fetch_google(query, limit=15):
        seen.append(dict(discoveries.current_progress()))
        return []

    with patch.object(discoveries, "fetch_direct_feed", fake_fetch_direct_feed), \
         patch.object(discoveries, "fetch_google_news_rss", fake_fetch_google):
        result = discoveries.run_discovery_pipeline(db)

    assert [p["tier"] for p in seen] == ["direct", "greenpoint", "brooklyn", "manhattan"]
    assert all(p["tier_total"] == 4 for p in seen)
    assert result.tiers[0].tier == "direct"


# ── _enrich_body_text ────────────────────────────────────────────────────────


def test_enrich_body_text_truncates_already_rich_content_without_fetching(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "discovery_rich_content_threshold", 10)
    monkeypatch.setattr(settings, "discovery_body_text_max_chars", 12)

    article = Article(title="X", body_text="This is definitely long enough content")

    with patch.object(discoveries, "fetch_article_body") as fake:
        enriched = discoveries._enrich_body_text(article)

    fake.assert_not_called()
    assert enriched.body_text == "This is defi"


def test_enrich_body_text_fetches_the_article_when_the_feed_is_thin(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "discovery_rich_content_threshold", 500)
    monkeypatch.setattr(settings, "discovery_body_text_max_chars", 1000)

    article = Article(title="X", link="https://example.com/a", body_text="short teaser")

    with patch.object(discoveries, "fetch_article_body", return_value="A much longer real article body.") as fake:
        enriched = discoveries._enrich_body_text(article)

    fake.assert_called_once_with("https://example.com/a")
    assert enriched.body_text == "A much longer real article body."


def test_enrich_body_text_leaves_the_article_alone_when_the_fetch_finds_nothing(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "discovery_rich_content_threshold", 500)

    article = Article(title="X", link="https://example.com/a", body_text="short teaser")

    with patch.object(discoveries, "fetch_article_body", return_value=None):
        enriched = discoveries._enrich_body_text(article)

    assert enriched.body_text == "short teaser"


def test_enrich_body_text_skips_the_fetch_when_there_is_no_link(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "discovery_rich_content_threshold", 500)

    article = Article(title="X", link=None, body_text="short teaser")

    with patch.object(discoveries, "fetch_article_body") as fake:
        enriched = discoveries._enrich_body_text(article)

    fake.assert_not_called()
    assert enriched.body_text == "short teaser"


# ── Router ───────────────────────────────────────────────────────────────────


def test_list_only_shows_active_by_default(client, db):
    db.add(Discovery(name="Active One", normalized_name="active one", priority_tier="greenpoint", status="new"))
    db.add(Discovery(name="Dismissed One", normalized_name="dismissed one", priority_tier="greenpoint", status="dismissed"))
    db.commit()

    active = client.get("/api/discoveries").json()
    assert [d["name"] for d in active] == ["Active One"]

    everything = client.get("/api/discoveries", params={"include_all": "true"}).json()
    assert len(everything) == 2


def test_dismiss_is_permanent_through_the_api(client, db):
    row = Discovery(name="To Dismiss", normalized_name="to dismiss", priority_tier="brooklyn", status="new")
    db.add(row)
    db.commit()
    db.refresh(row)

    dismissed = client.post("/api/discoveries/{}/dismiss".format(row.id)).json()
    assert dismissed["status"] == "dismissed"
    assert row.id not in [d["id"] for d in client.get("/api/discoveries").json()]


def test_restore_undoes_a_dismiss_and_clears_any_snooze(client, db):
    row = Discovery(
        name="To Restore", normalized_name="to restore", priority_tier="brooklyn",
        status="dismissed", snoozed_until=now_local() + timedelta(days=10),
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    restored = client.post("/api/discoveries/{}/restore".format(row.id)).json()
    assert restored["status"] == "new"
    assert restored["snoozed_until"] is None
    assert row.id in [d["id"] for d in client.get("/api/discoveries").json()]


def test_restore_unknown_id_404s(client):
    assert client.post("/api/discoveries/999999/restore").status_code == 404


def test_snooze_sets_a_future_date_and_hides_it(client, db):
    row = Discovery(name="To Snooze", normalized_name="to snooze", priority_tier="manhattan", status="new")
    db.add(row)
    db.commit()
    db.refresh(row)

    snoozed = client.post("/api/discoveries/{}/snooze".format(row.id)).json()
    assert snoozed["snoozed_until"] is not None
    assert row.id not in [d["id"] for d in client.get("/api/discoveries").json()]


def test_approve_requires_a_real_restaurant_id(client, db):
    row = Discovery(name="Approve Me", normalized_name="approve me", priority_tier="greenpoint", status="new")
    db.add(row)
    db.commit()
    db.refresh(row)

    bad = client.post("/api/discoveries/{}/approve".format(row.id), json={"restaurant_id": 999999})
    assert bad.status_code == 422

    fausto_id = client.get("/api/restaurants", params={"q": "Fausto"}).json()[0]["id"]
    good = client.post("/api/discoveries/{}/approve".format(row.id), json={"restaurant_id": fausto_id})
    assert good.status_code == 200
    assert good.json()["status"] == "approved"
    assert good.json()["matched_restaurant_id"] == fausto_id


def test_status_endpoint_reports_counts_by_tier(client, db):
    db.add(Discovery(name="G1", normalized_name="g1", priority_tier="greenpoint", status="new"))
    db.add(Discovery(name="G2", normalized_name="g2", priority_tier="greenpoint", status="new"))
    db.add(Discovery(name="B1", normalized_name="b1", priority_tier="brooklyn", status="new"))
    db.commit()

    body = client.get("/api/discoveries/status").json()
    assert body["by_tier"]["greenpoint"] == 2
    assert body["by_tier"]["brooklyn"] == 1
    assert body["active_count"] == 3


def test_run_endpoint_without_any_provider_keys_reports_tier_errors(client, monkeypatch):
    """With no keys configured at all, every tier's extraction call fails —
    the endpoint must still return 200 with the failures visible, not 500."""
    from app.config import settings

    for key in ("groq_api_key", "gemini_api_key", "cerebras_api_key", "mistral_api_key"):
        monkeypatch.setattr(settings, key, "")

    def fake_fetch(query, limit=15):
        return _articles(("Something happened", "A Source"))

    with patch("app.services.discoveries.fetch_google_news_rss", fake_fetch):
        response = client.post("/api/discoveries/run")
        assert response.status_code == 202, "the run should start, not be waited on"
        assert response.json()["running"] is True
        finished = _wait_for_run(client)

    # The failures are visible on the finished run rather than on the POST,
    # because the POST no longer waits for the pipeline. Still failures, still
    # reported, still not a 500.
    assert finished["error"] is None, "the pipeline itself should not have raised"
    body = finished["result"]
    assert len(body["errors"]) == 3
    assert all("no free provider is configured" in e for e in body["errors"])


def test_progress_endpoint_reports_not_running_when_idle(client):
    body = client.get("/api/discoveries/run/progress").json()
    assert body["running"] is False
    assert body["tier"] is None


def _wait_for_run(client, timeout=15.0):
    """Poll until the run is over. Bounded — never a bare `while`."""
    import time

    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get("/api/discoveries/run/progress").json()
        if not body["running"]:
            return body
        time.sleep(0.01)
    raise AssertionError("the discovery run never finished")


def test_progress_endpoint_reflects_the_tier_in_flight(client):
    """Observations are collected and asserted on the main thread.

    The pipeline runs on its own thread now, and an assertion that fails there
    is recorded as the task's error rather than failing the test — so a broken
    expectation would read as a passing test with a mysterious error field.
    """
    seen = []

    def fake_fetch(query, limit=15):
        seen.append(client.get("/api/discoveries/run/progress").json())
        return []

    with patch("app.services.discoveries.fetch_google_news_rss", fake_fetch):
        started = client.post("/api/discoveries/run")
        assert started.status_code == 202
        assert started.json()["running"] is True
        finished = _wait_for_run(client)

    assert seen, "the pipeline never ran"
    assert all(s["running"] is True for s in seen)
    assert {s["tier"] for s in seen} <= {"greenpoint", "brooklyn", "manhattan"}
    assert all(s["tier_total"] == 3 and s["elapsed_seconds"] >= 0 for s in seen)
    assert finished["running"] is False


def test_a_press_during_the_scheduled_run_is_refused_too(client):
    """The gap between the two guards, which neither of them could see.

    `core/tasks` refuses a second press of the button and APScheduler's
    `max_instances=1` stops the nightly job overlapping itself — and nothing
    sat between them. A click at 07:30 started a second pipeline beside the
    scheduled one, each deduplicating against the other's half-written rows.
    """
    import threading

    from app.services import discoveries as service

    entered, release = threading.Event(), threading.Event()

    def scheduled():
        # Stands in for the nightly job: holds the pipeline lock without going
        # through the router at all.
        with patch("app.services.discoveries._run_discovery_pipeline",
                   side_effect=lambda db: (entered.set(), release.wait(10))[0]):
            try:
                service.run_discovery_pipeline(object())
            except Exception:
                pass

    worker = threading.Thread(target=scheduled, daemon=True)
    worker.start()
    try:
        assert entered.wait(10), "the stand-in never took the lock"
        response = client.post("/api/discoveries/run")
        assert response.status_code == 409
        assert "already in progress" in response.json()["detail"]
    finally:
        release.set()
        worker.join(10)

    # And once it lets go, the button works again.
    assert service.pipeline_running() is False


def test_a_second_run_is_refused_while_one_is_in_flight(client):
    """Two concurrent pipelines would each deduplicate against the other's
    half-written rows. The synchronous version could not have this problem and
    the backgrounded one can, so it is refused rather than queued."""
    import threading

    entered, release = threading.Event(), threading.Event()

    def fake_fetch(query, limit=15):
        entered.set()
        release.wait(10)
        return []

    with patch("app.services.discoveries.fetch_google_news_rss", fake_fetch):
        assert client.post("/api/discoveries/run").status_code == 202
        assert entered.wait(10), "the first run never started"
        try:
            second = client.post("/api/discoveries/run")
            assert second.status_code == 409
            # Either guard may answer. The pipeline lock is checked first and
            # usually wins; `core/tasks` still catches the race between that
            # check and the thread actually taking the lock, so the message is
            # whichever noticed — both say the same thing.
            assert "already" in second.json()["detail"]
        finally:
            release.set()
        _wait_for_run(client)


def test_unknown_discovery_id_404s(client):
    assert client.get("/api/discoveries/999999").status_code == 404
    assert client.post("/api/discoveries/999999/dismiss").status_code == 404
    assert client.post("/api/discoveries/999999/snooze").status_code == 404
    assert client.post("/api/discoveries/999999/approve", json={"restaurant_id": 1}).status_code == 404


# ── Geography, via core/geo_nyc.py ───────────────────────────────────────────
# `_infer_display_tier` and `_is_out_of_area` used to match substrings against a
# local marker tuple and a single hardcoded neighborhood name. They resolve
# through the shared geocoder now — these cover what that changed.


def test_infer_display_tier_is_not_fooled_by_a_lookalike_name():
    """`"greenpoint" in neighborhood.lower()` matched this. A resolved,
    word-boundary lookup does not."""
    assert discoveries._infer_display_tier(
        "brooklyn", "Greenpointe Bar & Grill, Michigan", None
    ) == ("brooklyn", False)


def test_infer_display_tier_reads_greenpoint_however_it_is_written():
    for written in ("Greenpoint", "GREENPOINT", "greenpoint, brooklyn"):
        assert discoveries._infer_display_tier("manhattan", written, None) == (
            "greenpoint",
            True,
        )


def test_infer_display_tier_infers_the_borough_from_a_neighborhood_alone():
    """New capability: the old substring check knew one of Brooklyn's nineteen
    neighborhoods, so "Bushwick" with no borough fell through to a guess."""
    assert discoveries._infer_display_tier("manhattan", "Bushwick", None) == (
        "brooklyn",
        True,
    )
    assert discoveries._infer_display_tier("brooklyn", "Bed-Stuy", None) == (
        "brooklyn",
        True,
    )


def test_infer_display_tier_still_falls_back_when_nothing_resolves():
    assert discoveries._infer_display_tier("brooklyn", "Shoreditch", None) == (
        "brooklyn",
        False,
    )


def test_is_out_of_area_still_keeps_plain_new_york_values():
    """The marker tuple accepted "new york" and "nyc"; the shared resolver has
    to keep doing so or every legitimate discovery gets thrown out."""
    assert discoveries._is_out_of_area("New York", None) is False
    assert discoveries._is_out_of_area("NYC", None) is False
    assert discoveries._is_out_of_area(None, "Brooklyn") is False
    assert discoveries._is_out_of_area(None, "Staten Island") is False


def test_is_out_of_area_still_excludes_elsewhere():
    assert discoveries._is_out_of_area("Chicago", None) is True
    assert discoveries._is_out_of_area(None, "Cook County") is True


def test_is_out_of_area_never_excludes_on_blanks():
    assert discoveries._is_out_of_area(None, None) is False
    assert discoveries._is_out_of_area("", "") is False


# ── when the answer is wrong, repeated, or about someone else ────────────────


def _run_with(monkeypatch, db, by_query, provider):
    from app.config import settings

    monkeypatch.setattr(settings, "discovery_validation_enabled", True)

    def fake_fetch(query, limit=15):
        return next((found for word, found in by_query.items() if word in query.lower()), [])

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", provider):
        return discoveries.run_discovery_pipeline(db)


def test_a_repeated_remove_verdict_withdraws_once(db, monkeypatch):
    """The second one used to withdraw a row already withdrawn, which raised
    and ended the whole run."""
    extraction = [{"source_index": 0, "name": "Chef Manu"}]
    verdicts = [{"index": 0, "verdict": "remove"}, {"index": 0, "verdict": "remove"}]

    result = _run_with(
        monkeypatch, db, {"greenpoint": _articles(("Chef Manu", "Time Out"))},
        _extraction_then_verdicts(extraction, verdicts),
    )

    greenpoint = next(t for t in result.tiers if t.tier == "greenpoint")
    assert (greenpoint.created, greenpoint.removed_by_validation) == (0, 1)
    assert db.scalar(select(Discovery).where(Discovery.name == "Chef Manu")) is None


def test_a_withdrawn_place_named_by_a_later_source_is_saved(db, monkeypatch):
    """Withdrawn on one source's word, then named properly by the next. It used
    to be folded into the row that was never saved."""
    def provider(prompt, max_tokens, within_rate_limit):
        if "verdict" in prompt:
            return "gemini", [{"index": 0, "verdict": "remove" if "Rumor" in prompt else "ok"}]
        return "gemini", [{"source_index": 0, "name": "Fern"}]

    _run_with(
        monkeypatch, db,
        {"greenpoint": _articles(("Rumor about Fern", "Blog")),
         "manhattan": _articles(("Fern Opens", "Eater"))},
        provider,
    )

    row = db.scalar(select(Discovery).where(Discovery.name == "Fern"))
    assert row is not None
    assert row.source_name == "Eater"


def test_the_check_sees_every_source_that_named_a_place(db, monkeypatch):
    """Two publishers in one batch: the check used to see only the first, so
    one weak article could withdraw what the other had right."""
    prompts = []
    extraction = [{"source_index": 0, "name": "Fern"}, {"source_index": 1, "name": "Fern"}]

    _run_with(
        monkeypatch, db,
        {"greenpoint": _articles(("Fern, a chef to watch", "Blog"), ("Fern Opens", "Eater"))},
        _extraction_then_verdicts(extraction, [{"index": 0, "verdict": "ok"}], prompts),
    )

    assert "Source headline: Fern, a chef to watch" in prompts[0]
    assert "Source headline: Fern Opens" in prompts[0]


def test_one_wrong_far_date_hides_a_place_for_a_year_at_most(db):
    row = _research_row(db)
    discoveries._snooze_premature(row, date(2099, 1, 1), "year")
    assert row.snoozed_until <= now_local() + timedelta(days=discoveries.MAX_SNOOZE_DAYS)


@pytest.mark.parametrize("days_newer,expected", [(10, date(2026, 8, 2)), (-10, date(2026, 5, 20))])
def test_research_corrects_a_slipped_day_only_from_a_newer_article(db, research_on, days_newer, expected):
    row = _research_row(
        db, opening_date=date(2026, 5, 20), opening_date_precision="stated",
        opening_status="opening_soon",
    )
    published = row.source_published_at + timedelta(days=days_newer)

    def fake_fetch(query, limit=15):
        return [] if "Pizza 4P's" not in query else [
            Article(title="Pizza 4P's pushed back", link="https://example.com/r",
                    source="Eater", published_at=published.isoformat())
        ]

    answer = {"is_same_restaurant": True, "opening_date": "2026-08-02",
              "opening_date_basis": "stated", "source_index": 0}

    with patch.object(discoveries, "fetch_google_news_rss", fake_fetch), \
         patch.object(discoveries, "call_free_provider", _research_answer(answer)):
        discoveries.run_discovery_pipeline(db)

    db.refresh(row)
    assert row.opening_date == expected


# ── When no free provider answers (Dec 30) ──────────────────────────────────


def _nobody_answers(prompt, max_tokens, within):
    raise discoveries.ProviderError("All free providers failed")


def test_claude_reads_a_batch_no_free_provider_would(db, monkeypatch):
    asked = []

    def claude(prompt, max_tokens, shape, within, thinking):
        asked.append((shape, thinking))
        return "claude-haiku-5-5", [{"source_index": 0, "name": "Larkspur Lantern", "city": "New York",
                                     "neighborhood": "Greenpoint", "summary": "A noodle bar.",
                                     "opening_status": "already_open"}]

    monkeypatch.setattr(settings, "anthropic_api_key", "a")
    monkeypatch.setattr(discoveries, "call_free_provider", _nobody_answers)
    monkeypatch.setattr(discoveries, "call_news_fallback", claude)
    result = discoveries._run_batch(
        db, "brooklyn", "q", [Article(title="Larkspur Lantern opens in Greenpoint", link="https://example.com/a")],
        set(), {})
    db.rollback()
    assert (result.error, result.provider_used, result.created) == (None, "claude-haiku-5-5", 1)
    assert asked == [(discoveries._CANDIDATE, False)]


def test_claude_is_not_asked_when_a_free_provider_found_nothing(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "a")
    monkeypatch.setattr(discoveries, "call_free_provider", lambda p, m, w: ("gemini", []))
    monkeypatch.setattr(discoveries, "call_news_fallback", lambda *a: pytest.fail("a paid call for an empty answer"))
    assert discoveries._ask("p", 10, discoveries._CANDIDATE) == ("gemini", [])


def test_without_a_claude_key_the_free_failure_stands(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    monkeypatch.setattr(discoveries, "call_free_provider", _nobody_answers)
    monkeypatch.setattr(discoveries, "call_news_fallback", lambda *a: pytest.fail("no key to ask with"))
    with pytest.raises(discoveries.ProviderError, match="^All free providers failed$"):
        discoveries._ask("p", 10, discoveries._CANDIDATE)


def test_both_failures_are_reported(monkeypatch):
    def capped(*args):
        raise discoveries.ProviderError("the daily cap is reached")

    monkeypatch.setattr(settings, "anthropic_api_key", "a")
    monkeypatch.setattr(discoveries, "call_free_provider", _nobody_answers)
    monkeypatch.setattr(discoveries, "call_news_fallback", capped)
    with pytest.raises(discoveries.ProviderError, match="All free providers failed; Claude: the daily cap"):
        discoveries._ask("p", 10, discoveries._CANDIDATE)


def test_the_fixed_formats_name_what_the_prompts_ask_for():
    """A field in a prompt and not in its format would be refused, not returned."""
    article = Article(title="t", link="https://example.com/a", body_text="b")
    row = Discovery(name="Larkspur Lantern")
    for shape, prompts in (
        (discoveries._CANDIDATE, [discoveries._build_extraction_prompt([article]),
                                  discoveries._build_page_prompt([article])]),
        (discoveries._VERDICT, [discoveries._build_validation_prompt([(row, [article])])]),
        (discoveries._OPENING, [discoveries._build_research_prompt(row, [article])]),
    ):
        for prompt in prompts:
            template = prompt[prompt.index('{"'):]
            asked = set(re.findall(r'"([a-z_]+)":', template))
            assert asked == set(shape["properties"])
