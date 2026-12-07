"""Turning NYC Today's listings into discovery candidates, without a model call.

The filters matter more than the happy path here. A `Discovery` costs a human's
attention — every one is reviewed by hand — so a false positive is not free, and
event listings are a weaker signal than the news articles the rest of the
pipeline runs on.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.models import Discovery, Restaurant
from app.services.city_seed import seed_from_events


# The `db` fixture calls create_all() and seed_all() but never drops anything,
# so one database is shared across every test in the session. That is fine for
# tests that only read the seed — and not fine here, where the whole subject is
# "has dining heard of this place", and a row one test creates is exactly what
# the next one must not see.
#
# Restaurants are removed by *identity*, not by name. Deleting by name is what
# the first version did, and it destroyed seeded rows that other suites depend
# on — "Chez Ma Tante" is a real restaurant in app/seed/data.py, and two
# unrelated test files started failing.


@pytest.fixture(autouse=True)
def _clean_slate(db):
    db.query(Discovery).delete()
    db.commit()
    seeded = {r.id for r in db.query(Restaurant).all()}
    yield
    db.query(Discovery).delete()
    db.query(Restaurant).filter(~Restaurant.id.in_(seeded)).delete(synchronize_session=False)
    db.commit()


def event(**over):
    base = {
        "title": "Taco pop-up all weekend",
        "venue": "Fake Fruit Taqueria",
        "address": "123 Franklin St, Brooklyn, NY 11222",
        "zip_code": "11222",
        "category": "Food",
        "source": "Do NYC",
        "url": "https://example.test/e/1",
        "_event_date": "2026-09-12",
        "neighborhood_keys": ["greenpoint"],
        "description": "",
    }
    base.update(over)
    return base


class TestWhatGetsSeeded:
    def test_an_unknown_food_venue_becomes_a_candidate(self, db):
        result = seed_from_events(db, [event()])
        assert result.created == 1
        row = db.scalars(select(Discovery)).one()
        assert row.name == "Fake Fruit Taqueria"
        assert row.priority_tier == "greenpoint"
        assert row.status == "new"

    def test_the_row_says_where_it_came_from(self, db):
        """The provenance is weaker than a news article's and the reviewer
        should see that without digging."""
        seed_from_events(db, [event()])
        row = db.scalars(select(Discovery)).one()
        assert row.source_name == "NYC Today · Do NYC"
        assert row.source_url == "https://example.test/e/1"
        assert "Taco pop-up" in row.summary

    def test_no_opening_date_is_invented(self, db):
        """A listing does not know when the place opened. A fabricated date
        would outrank a real one found later — see PRECISION_RANK."""
        seed_from_events(db, [event()])
        row = db.scalars(select(Discovery)).one()
        assert row.opening_date is None
        assert row.opening_status is None
        assert row.opening_date_precision is None

    def test_an_opening_signal_qualifies_a_non_food_category(self, db):
        """city's categorizer files plenty of openings under Community or
        Other. The event's own words are the second chance."""
        result = seed_from_events(db, [event(category="Community", title="Grand opening night")])
        assert result.created == 1


class TestWhatIsRejected:
    def test_a_venue_dining_already_knows_is_skipped(self, db):
        db.add(Restaurant(name="Fake Fruit Taqueria", neighborhood="Greenpoint"))
        db.commit()
        result = seed_from_events(db, [event()])
        assert result.created == 0
        assert result.skipped_known == 1

    def test_a_seeded_restaurant_counts_as_known(self, db):
        """Against the real seed rather than a row this test planted — the
        point is that city cannot re-suggest somewhere already on the list."""
        existing = db.query(Restaurant).first()
        result = seed_from_events(db, [event(venue=existing.name)])
        assert result.created == 0
        assert result.skipped_known == 1

    def test_an_existing_discovery_is_not_duplicated(self, db):
        seed_from_events(db, [event()])
        result = seed_from_events(db, [event()])
        assert result.created == 0
        assert db.scalars(select(Discovery)).all().__len__() == 1

    def test_the_same_venue_twice_in_one_run_creates_one_row(self, db):
        result = seed_from_events(db, [event(), event(title="Another night")])
        assert result.created == 1

    def test_dedup_is_case_and_punctuation_insensitive(self, db):
        """The same key the news pipeline uses, so a place found both ways is
        recognized as one place."""
        existing = db.query(Restaurant).first()
        noisy = existing.name.lower() + "!!"
        result = seed_from_events(db, [event(venue=noisy)])
        assert result.created == 0

    def test_a_music_venue_is_not_a_restaurant(self, db):
        """A gig at a bar says the bar exists, not that it opened. Without an
        opening signal in the text, a Music listing is not a candidate."""
        result = seed_from_events(db, [event(category="Music", title="Fake Fruit live")])
        assert result.created == 0
        assert result.skipped_not_food == 1

    def test_new_alone_is_not_an_opening_signal(self, db):
        """"new" matches "new album" and "New York". The pattern is narrow on
        purpose."""
        result = seed_from_events(db, [event(category="Music", title="New album release show")])
        assert result.created == 0

    @pytest.mark.parametrize("venue", ["TBA", "various", "Online", "McCarren Park", "  "])
    def test_placeholder_venues_are_not_venues(self, db, venue):
        assert seed_from_events(db, [event(venue=venue)]).created == 0

    def test_an_unplaceable_event_is_skipped(self, db):
        """The tier decides which section of the screen a row appears under. A
        guessed tier puts it somewhere arbitrary, so no tier means no row."""
        result = seed_from_events(db, [event(address="", zip_code="", neighborhood_keys=[])])
        assert result.created == 0
        assert result.skipped_unplaceable == 1

    def test_somewhere_outside_the_covered_boroughs_is_skipped(self, db):
        result = seed_from_events(db, [event(
            address="1 Main St, Jersey City, NJ 07302", zip_code="07302", neighborhood_keys=[],
        )])
        assert result.created == 0


class TestVolume:
    def test_one_busy_saturday_cannot_flood_the_screen(self, db):
        """Every row is reviewed by hand. Two hundred of them make the screen
        worth ignoring, which costs more than the ones it would have found."""
        events = [event(venue="Place %d" % i, url="https://x.test/%d" % i) for i in range(40)]
        result = seed_from_events(db, events, max_per_run=5)
        assert result.created == 5
        assert result.capped == 35
        assert len(db.scalars(select(Discovery)).all()) == 5

    def test_nothing_is_committed_when_nothing_qualifies(self, db):
        result = seed_from_events(db, [event(category="Music", title="a gig")])
        assert result.created == 0
        assert db.scalars(select(Discovery)).all() == []

    def test_an_empty_feed_is_not_an_error(self, db):
        result = seed_from_events(db, [])
        assert result.created == 0 and result.considered == 0

    def test_the_result_accounts_for_every_event(self, db):
        events = [event(), event(category="Music", title="gig"), event(venue="TBA")]
        result = seed_from_events(db, events)
        assert result.considered == 3
