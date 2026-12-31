"""Opening dates around New Year (app/services/opening_year.py), with made-up places.

On Dec 30 2026 a model read "opens its dining room on January 8", in an article of
Dec 20, as January 8 of the year just ending, and so as already open.
"""

from datetime import date, datetime
from unittest.mock import patch

import pytest
from sqlalchemy import select

from app.config import settings
from app.models import Discovery, normalize_name
from app.services import discoveries, opening_year
from app.services.news_search import Article

DEC_20, DEC_30 = date(2026, 12, 20), date(2026, 12, 30)


@pytest.fixture(autouse=True)
def clean_discoveries(db):
    yield
    for row in db.scalars(select(Discovery)).all():
        db.delete(row)
    db.commit()


def settle(words, day, precision="stated", status="already_open", written_on=DEC_20, today=DEC_30, name="Tern & Vale"):
    return opening_year.settle(name, day, precision, status, words, written_on, today)


@pytest.mark.parametrize("words", [
    "Tern & Vale opens its dining room on Lenox Avenue on January 8.",
    "Tern & Vale Will Open in Harlem Jan. 8",
    "Tern & Vale to open January 8th",
    "Tern & Vale is set to debut on Friday, January 8.",
    "Harlem gets a new grill. Opening January 8, Tern & Vale serves lamb.",
    "Tern & Vale is slated for a January 8 opening.",
    "The team, which opened Quill Bar in 2019, opens Tern & Vale on 8 January.",
    "Tern & Vale opens 1/8 in Harlem.",
    "Tern & Vale opens January 8, 2027.",
    "Tern & Vale opens next Friday.",
])
def test_a_day_still_to_come_is_next_years(words):
    assert settle(words, date(2026, 1, 8)) == (date(2027, 1, 8), "opening_soon")


@pytest.mark.parametrize("words", [
    "Tern & Vale opened on January 8 and has been full since.",
    "Tern & Vale, which opened January 8, 2026, adds brunch.",
    "Since its January 8 debut, Tern & Vale has been full.",
    "Tern & Vale was set to open on January 8.",
    "The owners announced on January 8 that Tern & Vale was in the works.",
    "Tern & Vale is a grill in Harlem.",
])
def test_a_day_that_has_been_stays(words):
    assert settle(words, date(2026, 1, 8)) == (date(2026, 1, 8), "already_open")


@pytest.mark.parametrize("words, status, year, said", [
    ("Tern & Vale opens in January.", "already_open", 2027, "opening_soon"),
    ("Tern & Vale is coming this January.", "already_open", 2027, "opening_soon"),
    ("Tern & Vale, opening next month, is a grill.", "opening_soon", 2027, "opening_soon"),
    ("Tern & Vale plans a big January.", "future_announcement", 2027, "future_announcement"),
    ("Tern & Vale opened in January.", "already_open", 2026, "already_open"),
    ("Tern & Vale opened last January.", "already_open", 2026, "already_open"),
    ("Since opening in January, Tern & Vale has been full.", "already_open", 2026, "already_open"),
    # The words win over the status: a second place is coming, the date is the first one's.
    ("Tern & Vale opened in January. A second is on its way.", "opening_soon", 2026, "opening_soon"),
    ("Tern & Vale, planned for January 2026, is still not open.", "opening_soon", 2026, "opening_soon"),
])
def test_a_month(words, status, year, said):
    assert settle(words, date(2026, 1, 1), "month", status) == (date(year, 1, 1), said)


def test_may_the_verb_is_not_may_the_month():
    assert settle("Tern & Vale may open a bakery.", date(2026, 5, 1), "month")[0] == date(2026, 5, 1)


def test_a_roundup_goes_by_the_sentence_about_the_place():
    words = "Quill Bar opened in January. Tern & Vale is a grill in Harlem. It opens in January."
    assert settle(words, date(2026, 1, 1), "month")[0] == date(2027, 1, 1)
    assert settle(words, date(2026, 1, 1), "month", name="Quill Bar")[0] == date(2026, 1, 1)


@pytest.mark.parametrize("words, status, year", [
    ("Tern & Vale is opening next year.", "opening_soon", 2027),
    ("Tern & Vale is opening this year.", "opening_soon", 2026),
    ("Tern & Vale opened this year.", "already_open", 2026),
])
def test_a_year_alone(words, status, year):
    assert settle(words, date(2026, 1, 1), "year", status)[0] == date(year, 1, 1)


def test_december_read_in_january_is_last_years():
    january = date(2027, 1, 4)
    read = dict(written_on=january, today=january)
    assert settle("Tern & Vale opened December 28.", date(2027, 12, 28), status="opening_soon", **read) == (
        date(2026, 12, 28), "already_open")
    assert settle("Tern & Vale opened in December.", date(2027, 12, 1), "month", **read)[0] == date(2026, 12, 1)
    assert settle("Tern & Vale opens in December.", date(2027, 12, 1), "month", **read)[0] == date(2027, 12, 1)


def test_an_old_article_is_measured_from_its_own_day():
    """Written Dec 2025: its January is over, so the place stays open."""
    assert settle("Tern & Vale opens January 8.", date(2025, 1, 8), written_on=date(2025, 12, 20)) == (
        date(2026, 1, 8), "already_open")


@pytest.mark.parametrize("day, precision, written_on", [
    (None, None, DEC_20),
    (date(2026, 1, 8), "stated", None),                  # nobody knows when it was written
    (date(2026, 12, 8), "stated", DEC_20),               # near the article
    (date(2019, 1, 8), "stated", DEC_20),                # not off by one year
    (date(2026, 1, 8), "inferred", DEC_20),              # an article's day, not an opening's
])
def test_what_is_left_alone(day, precision, written_on):
    assert settle("Tern & Vale opens January 8.", day, precision, written_on=written_on) == (day, "already_open")


def test_february_29():
    leap = date(2028, 12, 20)
    assert settle("Tern & Vale opens in February.", date(2028, 2, 1), "month", written_on=leap, today=leap)[0] == (
        date(2029, 2, 1))
    assert settle("Tern & Vale opens February 29.", date(2028, 2, 29), written_on=leap, today=leap)[0] == (
        date(2028, 2, 29))


@pytest.mark.parametrize("unit", ["opens ", "January 8 ", "since its ", "was set to ", "x", "Jan. ", "next ", "\n"])
def test_hostile_text_takes_no_time(unit):
    started = datetime.now()
    settle(unit * (40_000 // len(unit)), date(2026, 1, 8))
    assert (datetime.now() - started).total_seconds() < 3


# ── through the pipeline ─────────────────────────────────────────────────────


@pytest.fixture
def new_years(monkeypatch):
    monkeypatch.setattr(discoveries, "now_local", lambda: datetime(2026, 12, 30, 7, 0))


def _article(title, body=None, published="Sun, 20 Dec 2026 10:00:00 GMT"):
    return Article(title=title, link="https://example.com/tern", source="Test Harlem",
                   published_at=published, body_text=body)


def _run(db, article, answer, tier="greenpoint"):
    answers = [answer] if isinstance(answer, dict) else answer
    with patch.object(discoveries, "call_free_provider", lambda *_: ("gemini", answers.pop(0))
                      if isinstance(answers[0], list) else ("gemini", answers)):
        result = discoveries._run_batch(db, tier, "q", [article], set(), {})
    db.commit()
    return result, db.scalar(select(Discovery).where(Discovery.name == "Tern & Vale"))


def _read(opening_date, basis, status="already_open"):
    return {"source_index": 0, "name": "Tern & Vale", "borough": "Manhattan", "opening_status": status,
            "opening_date": opening_date, "opening_date_basis": basis}


def test_a_january_opening_found_in_december_is_still_to_come(db, new_years):
    article = _article("Tern & Vale Gets a Permanent Home", "Tern & Vale opens its dining room on January 8.")
    _, row = _run(db, article, _read("2026-01-08", "stated"))
    assert (row.opening_date, row.opening_status) == (date(2027, 1, 8), "opening_soon")
    assert row.is_active


def test_a_place_that_opened_last_january_is_still_open(db, new_years):
    article = _article("Tern & Vale Adds Brunch", "Tern & Vale opened in January.")
    _, row = _run(db, article, _read("2026-01", "month"))
    assert (row.opening_date, row.opening_status) == (date(2026, 1, 1), "already_open")


def test_a_far_opening_with_the_old_year_waits_like_any_other(db, new_years):
    """March is past the 30-day look-ahead, which the old year slipped under."""
    result, row = _run(db, _article("Tern & Vale Will Open in March"), _read("2026-03", "month"))
    assert row is None and result.skipped_premature == 1


def test_an_opening_of_last_month_is_not_hidden_for_a_year(db, monkeypatch):
    monkeypatch.setattr(discoveries, "now_local", lambda: datetime(2027, 1, 5, 7, 0))
    article = _article("Tern & Vale Opened December 28", published="Mon, 04 Jan 2027 10:00:00 GMT")
    result, row = _run(db, article, _read("2027-12-28", "stated"))
    assert result.skipped_premature == 0
    assert (row.opening_date, row.opening_status) == (date(2026, 12, 28), "already_open")


def test_a_standing_list_is_read_as_todays(db, new_years):
    page = _article("new restaurant openings", "Tern & Vale opens in Harlem on January 8.", published=None)
    _, row = _run(db, page, _read("2026-01-08", "stated"), tier="pages")
    assert row.opening_date == date(2027, 1, 8)


@pytest.mark.parametrize("tier, published", [
    ("greenpoint", "Sun, 20 Dec 2026 10:00:00 GMT"),
    ("pages", None),                                     # a standing list has no date of its own
])
def test_the_second_check_cannot_bring_the_old_year_back(db, new_years, monkeypatch, tier, published):
    monkeypatch.setattr(settings, "discovery_validation_enabled", True)
    article = _article("Tern & Vale Is Coming in January", "Tern & Vale opens on January 8.", published)
    verdict = {"index": 0, "verdict": "ok", "opening_date": "2026-01-08", "opening_date_basis": "stated"}
    _, row = _run(db, article, [[_read("2027-01", "month", "opening_soon")], [verdict]], tier)
    assert (row.opening_date, row.opening_date_precision) == (date(2027, 1, 8), "stated")


def test_the_search_for_a_date_gets_the_new_year(db, new_years):
    row = Discovery(name="Tern & Vale", normalized_name=normalize_name("Tern & Vale"),
                    priority_tier="manhattan", status="new", opening_status="opening_soon")
    db.add(row)
    db.commit()
    answer = {"is_same_restaurant": True, "opening_date": "2026-01-08", "opening_date_basis": "stated",
              "source_index": 0, "opening_status": "already_open"}
    with patch.object(discoveries, "fetch_google_news_rss",
                      lambda *a, **k: [_article("Tern & Vale Opens January 8 in Harlem")]), \
         patch.object(discoveries, "search_web", lambda *a, **k: []), \
         patch.object(discoveries, "search_publisher_feed", lambda *a, **k: []), \
         patch.object(discoveries, "fetch_article_body", lambda *a: None), \
         patch.object(discoveries, "call_free_provider", lambda *_: ("gemini", [answer])):
        assert discoveries._research_one(row)
    assert (row.opening_date, row.opening_status) == (date(2027, 1, 8), "opening_soon")
