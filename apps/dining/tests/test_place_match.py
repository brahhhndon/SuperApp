"""One restaurant is one row, two restaurants are two, and only places meant to
last are kept (app/services/place_match.py)."""

import json
from datetime import date, timedelta
from unittest.mock import patch

import pytest
from sqlalchemy import select

from app.models import Discovery, normalize_name
from app.services import discoveries
from app.services import place_match as match
from app.services.booking_window import now_local
from app.services.news_search import Article

CANTINA = "A Big Sports Cantina Lands in Greenpoint from The Taqueria Marquez Team"
MARTINIS = "New Greenpoint Restaurant Is Pouring Pickle Martinis"


@pytest.fixture(autouse=True)
def clean_discoveries(db):
    yield
    for row in db.scalars(select(Discovery)).all():
        db.delete(row)
    db.commit()


# ── is it a name ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("name", [
    "Korean-inspired French pizza restaurant", "a new Greenpoint restaurant", "Growing Queens Café",
    "Three New Queens Bakery Openings", "Multiple April 2026 neighborhood openings",
])
def test_a_phrase_is_not_a_name(name):
    assert match.is_a_description(name)


@pytest.mark.parametrize("name", [
    "The Grill", "Gin Bar", "Pizza 4P’s", "Harbor Point Inn", "Merry Day", "31 Club Coffee", "Sand Bar New York",
])
def test_a_plain_name_is_still_a_name(name):
    assert not match.is_a_description(name)


def test_a_name_the_headline_never_gives_was_made_up():
    assert not match.is_grounded("Chez Odile", MARTINIS)
    assert match.is_grounded("Bar des Blés", "Bar des Bles Opens in SoHo")
    assert match.is_grounded("Zoli's", "Dinner at Zoli")


# ── is it the same place ─────────────────────────────────────────────────────


def _same(a, b, headline=None, **both):
    return match.same_place(match.place(*a, **both), match.place(*b, **both), headline)


@pytest.mark.parametrize("a,b", [
    ("Harbor Point Inn", "The Harbor Point Inn"), ("Paló", "Palo"), ("Pikapika", "Pika Pika"),
    ("Monty’s Deli + Bazaar", "Monty’s Deli and Bazaar"), ("Trattina", "Trattina (from Casa Nona)"),
])
def test_one_name_spelled_two_ways(a, b):
    assert _same((a, "Greenpoint"), (b, None))


def test_two_branches_of_a_chain_stay_apart():
    assert not _same(("Golden Ladle", "Midtown", "Manhattan"), ("Golden Ladle (Brooklyn)",))
    assert not _same(("Pomelo", "Tribeca"), ("Pomelo", "Fort Greene"))
    # Nothing says which branch the first one is.
    assert not _same(("Golden Ladle",), ("Golden Ladle (Brooklyn)",))


@pytest.mark.parametrize("a,b", [
    ("Merry Day", "Merry Creamery"), ("Bar Sora", "Bar Sora Niban"), ("K. Meadow", "K. Meadow de Nuit"),
    ("Mai’s Snack Bar", "Mai’s Vietnamese Bistro"), ("Marquez", "Marquez's Wine Bar"),
])
def test_two_places_with_similar_names_stay_apart(a, b):
    day = date(2026, 6, 1)
    assert not _same((a, "Greenpoint"), (b, "Greenpoint"), opening_date=day, precision="stated")


def test_a_longer_name_needs_the_same_neighborhood_and_month():
    val, diner = ("Hal’s", "Red Hook"), ("Hal’s Diner", "Red Hook")
    assert _same(val, diner, opening_date=date(2026, 10, 1), precision="stated")
    assert not _same(val, diner)
    assert not match.same_place(
        match.place(*val, opening_date=date(2026, 10, 1), precision="stated"),
        match.place(*diner, opening_date=date(2026, 3, 1), precision="stated"),
    )


def test_one_headline_worded_two_ways_is_one_place():
    assert _same(("Taqueria Marquez Team",), ("Taqueria Marquez's sports cantina",), CANTINA, link="x")
    # A headline that uses the word twice may well mean two places.
    assert not _same(("Bar Sora",), ("Sora Niban",), "Bar Sora and Sora Niban Open", link="x")


def test_two_places_in_one_roundup_stay_apart():
    assert not _same(("Bar Sora",), ("Sora Niban",), link="x")


# ── is it meant to last ──────────────────────────────────────────────────────


@pytest.mark.parametrize("text", [
    "Plato Restaurant (1971-2004) is back in Greenpoint for one day only.",
    "A dinner event takes place at a restaurant on September 27.",
    "Transforms its shop into a martini bar for two nights.",
    "A dumpling pop‑up sharing a counter with a noodle shop.",
    "A weekend-only residency selling savory pies.",
])
def test_something_with_an_end_is_temporary(text):
    assert match.says_it_is_temporary(text)


@pytest.mark.parametrize("text", [
    None, "A new Irish pub.",
    "After a busy pop-up run, the two are opening a permanent location.",
    "The dumpling pop-up now has its first physical storefront.",
    "An onigiri shop that began as a pop-up.",
    "A bakery that drew lines for two weeks after opening.",
])
def test_anything_else_is_kept(text):
    assert not match.says_it_is_temporary(text)


# ── the whole run ────────────────────────────────────────────────────────────


def _run(db, articles, *candidates):
    """One run, reading `articles` as the Greenpoint search."""
    with patch.object(discoveries, "fetch_google_news_rss",
                      lambda q, limit=15: articles if "greenpoint" in q.lower() else []), \
         patch.object(discoveries, "call_free_provider", lambda *a: ("gemini", [
             {"source_index": 0, **c} for c in candidates])):
        return discoveries.run_discovery_pipeline(db)


def _names(db):
    return sorted(r.name for r in db.scalars(select(Discovery)).all())


def _headline(title):
    return [Article(title=title, link="https://news.google.com/" + str(len(title)), source="BKMAG")]


def test_the_same_headline_read_every_day_stays_one_row(db):
    for name in ("Taqueria Marquez Team's Sports Cantina", "Taqueria Marquez team sports cantina",
                 "sports cantina from The Taqueria Marquez Team", "The Taqueria Marquez Team's Sports Cantina"):
        _run(db, _headline(CANTINA), {"name": name, "neighborhood": "Greenpoint"})

    row = db.scalar(select(Discovery))
    assert _names(db) == ["Taqueria Marquez Team's Sports Cantina"]
    assert row.times_seen == 4


def test_a_headline_that_names_nobody_adds_nobody(db):
    result = _run(db, _headline(MARTINIS), {"name": "Chez Odile"}, {"name": "Greenpoint Restaurant"})

    assert _names(db) == []
    assert result.message == "Checked — no new discoveries today."
    assert discoveries.last_run_info(db)[2] == "2 without a real name"


def test_a_dismissed_place_stays_dismissed_under_another_wording(db):
    _run(db, _headline("The Harbor Point Inn Opens"), {"name": "Harbor Point Inn"})
    db.scalar(select(Discovery)).status = "dismissed"
    db.commit()

    _run(db, _headline("The Harbor Point Inn Opens"), {"name": "The Harbor Point Inn"})

    assert [(r.name, r.status) for r in db.scalars(select(Discovery)).all()] == [("Harbor Point Inn", "dismissed")]


def test_a_name_filed_under_the_wrong_number_finds_its_article(db):
    articles = [Article(title="Five Bars to Know", link="https://example.com/a", source="A"),
                Article(title="Fern Opens in Greenpoint", link="https://example.com/b", source="B")]
    _run(db, articles, {"name": "Fern"})
    assert db.scalar(select(Discovery)).source_name == "B"


def test_events_and_pop_ups_are_left_out(db):
    result = _run(
        db, _headline("Plato Restaurant, Triple's and Fern"),
        {"name": "Plato Restaurant", "summary": "Back for one day only."},
        {"name": "Triple's", "stay": "temporary"},
        {"name": "Fern", "stay": None},
    )
    assert _names(db) == ["Fern"]
    assert sum(t.skipped_temporary for t in result.tiers) == 2


def test_both_prompts_ask_whether_a_place_is_meant_to_last():
    article = Article(title="T", body_text="B")
    for prompt in (discoveries._build_extraction_prompt([article]), discoveries._build_page_prompt([article])):
        assert '"stay"' in prompt


# ── the one-time cleanup ─────────────────────────────────────────────────────


@pytest.fixture
def script():
    import importlib.util
    import os

    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "join_discoveries.py")
    spec = importlib.util.spec_from_file_location("join_discoveries", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _row(db, name, **fields):
    row = Discovery(**{"name": name, "normalized_name": normalize_name(name), "priority_tier": "greenpoint",
                       "status": "new", "neighborhood": "Greenpoint", "times_seen": 1, **fields})
    db.add(row)
    db.commit()
    return row


def _all(db):
    return list(db.scalars(select(Discovery).order_by(Discovery.id)).all())


def test_a_plan_changes_nothing_and_an_undo_puts_everything_back(db, script):
    later = now_local() + timedelta(days=20)
    _row(db, "Harbor Point Inn", times_seen=7)
    _row(db, "The Harbor Point Inn", snoozed_until=later, cuisine="Irish pub")
    _row(db, "Plato Restaurant", summary="Returns for one day only.")
    _row(db, "a new restaurant", source_name="NYC Today · Luma")
    _row(db, "Fern", opening_date=date(2026, 5, 1), opening_date_precision="stated")
    before = [script._saved(r) for r in _all(db)]

    plan = json.loads(json.dumps(script.make_plan(_all(db), {})))
    assert [script._saved(r) for r in _all(db)] == before
    assert [(j["name"], [c["name"] for c in j["copies"]]) for j in plan["join"]] == [
        ("Harbor Point Inn", ["The Harbor Point Inn"])]
    assert [r["name"] for r in plan["remove"]] == ["Plato Restaurant"]

    undo = []
    assert script.apply_plan(db, plan, undo.extend) == {"joined": 1, "removed": 1, "skipped": 0}
    assert _names(db) == ["Fern", "Harbor Point Inn", "a new restaurant"]
    kept = db.scalar(select(Discovery).where(Discovery.name == "Harbor Point Inn"))
    assert (kept.cuisine, kept.snoozed_until) == ("Irish pub", later)

    script.undo(db, json.loads(json.dumps(undo)))
    assert [script._saved(r) for r in _all(db)] == before


@pytest.mark.parametrize("link,expected", [
    ("https://news.google.com/rss/articles/x", True), ("https://news.google.com.example.com/x", False),
    ("https://example.com/news.google.com", False), (None, False),
])
def test_only_a_google_news_link_counts_as_headline_only(script, link, expected):
    assert script._is_headline_only(Discovery(name="Fern", source_url=link)) is expected


def test_a_dismissal_holds_for_the_copies(db, script):
    _row(db, "The Harbor Point Inn", status="dismissed")
    _row(db, "Harbor Point Inn", times_seen=9)

    script.apply_plan(db, script.make_plan(_all(db), {}), lambda saved: None)

    assert [(r.name, r.status) for r in _all(db)] == [("The Harbor Point Inn", "dismissed")]


def test_a_row_decided_on_since_the_plan_is_left_alone(db, script):
    row = _row(db, "Plato Restaurant", summary="Returns for one day only.")
    plan = script.make_plan(_all(db), {})
    row.status = "approved"
    db.commit()

    assert script.apply_plan(db, plan, lambda saved: None)["skipped"] == 1
    assert _names(db) == ["Plato Restaurant"]


def test_copies_in_two_neighborhoods_are_not_tied_by_one_that_says_neither(db, script):
    _row(db, "Baxbys", neighborhood=None)
    _row(db, "The Baxbys", neighborhood="Bushwick")
    _row(db, "Baxby's", neighborhood="Greenpoint")

    plan = script.make_plan(_all(db), {})

    assert plan["join"] == []
    assert plan["unsure"][0]["names"] == ["Baxbys"]
