"""Observations settling — or failing to settle — a flagged drop time.

The case these exist for is real and is in the seed data: "Tock's own FAQ and
its infobox disagree on release time (9 AM vs 1 PM) — confirm same-day." Both
sources are Tock. No amount of re-reading settles that; being there does.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from app.models import DropAlarm, DropObservation, Restaurant
from app.services import drop_verify


@pytest.fixture
def restaurant(db):
    """Committed, not merely flushed.

    The API tests below reach the app through TestClient, which opens its own
    session. A flush is invisible across sessions, so a flushed-only fixture
    makes every endpoint answer 404 — correctly, which is what made the first
    version of these tests fail in a way that looked like a routing problem.

    Removed by id afterwards rather than by name: deleting by name once took
    out a seeded restaurant that happened to share one, and broke two unrelated
    suites.
    """
    row = Restaurant(
        name="Blue Hill at Stone Barns",
        drop_hour=13, drop_minute=0,
        flag_note="Tock's FAQ and its infobox disagree (9 AM vs 1 PM).",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    yield row
    db.query(DropObservation).filter(
        DropObservation.restaurant_id == row.id).delete()
    db.query(Restaurant).filter(Restaurant.id == row.id).delete()
    db.commit()


def observe(db, restaurant, when, dropped_at, outcome="on_time"):
    return drop_verify.record(
        db, restaurant.id, expected_at=when, outcome=outcome, dropped_at=dropped_at)


class TestOneObservationIsNotACorrection:
    def test_a_single_sighting_does_not_settle_anything(self, db, restaurant):
        observe(db, restaurant, datetime(2026, 9, 15, 13, 0), "09:00")
        v = drop_verify.verdict_for(db, restaurant.id)
        assert v.observations == 1
        assert v.observed == "09:00"
        assert v.agrees is False          # it does contradict the configured 13:00
        assert v.settled is False         # but one morning is not a schedule
        assert v.proposes_change is False

    def test_two_agreeing_sightings_do(self, db, restaurant):
        observe(db, restaurant, datetime(2026, 9, 15, 13, 0), "09:00")
        observe(db, restaurant, datetime(2026, 10, 15, 13, 0), "09:00")
        v = drop_verify.verdict_for(db, restaurant.id)
        assert v.settled is True
        assert v.proposes_change is True
        assert v.observed == "09:00" and v.configured == "13:00"


class TestDisagreementIsAResult:
    def test_conflicting_sightings_do_not_settle_on_the_majority(self, db, restaurant):
        # Two at 09:00 and one at 13:00 is a restaurant that drops
        # inconsistently. Picking 09:00 because it is ahead would report a
        # confidence the evidence does not support.
        observe(db, restaurant, datetime(2026, 9, 15, 13, 0), "09:00")
        observe(db, restaurant, datetime(2026, 10, 15, 13, 0), "09:00")
        observe(db, restaurant, datetime(2026, 11, 15, 13, 0), "13:00")
        v = drop_verify.verdict_for(db, restaurant.id)
        assert v.settled is False
        assert v.conflicting == ["13:00"]
        assert v.proposes_change is False

    def test_watching_and_seeing_nothing_is_evidence_without_a_correction(
            self, db, restaurant):
        # It says the configured time is wrong. It does not say what is right,
        # so it cannot carry a change on its own.
        observe(db, restaurant, datetime(2026, 9, 15, 13, 0), None, outcome="no_drop")
        v = drop_verify.verdict_for(db, restaurant.id)
        assert v.observations == 1
        assert v.observed is None
        assert v.agrees is False
        assert v.proposes_change is False


class TestClearingAFlag:
    def test_agreeing_with_the_configured_time_clears_it(self, db, restaurant):
        restaurant.drop_hour, restaurant.drop_minute = 9, 0
        db.flush()
        observe(db, restaurant, datetime(2026, 9, 15, 9, 0), "09:00")
        observe(db, restaurant, datetime(2026, 10, 15, 9, 0), "09:00")
        v = drop_verify.verdict_for(db, restaurant.id)
        assert v.agrees is True and v.settled is True
        assert v.clears_flag is True
        assert v.proposes_change is False

    def test_a_restaurant_with_no_flag_has_nothing_to_clear(self, db, restaurant):
        restaurant.flag_note = None
        restaurant.drop_hour = 9
        db.flush()
        observe(db, restaurant, datetime(2026, 9, 15, 9, 0), "09:00")
        observe(db, restaurant, datetime(2026, 10, 15, 9, 0), "09:00")
        assert drop_verify.verdict_for(db, restaurant.id).clears_flag is False


class TestRecording:
    def test_answering_twice_for_one_moment_corrects_rather_than_counts(
            self, db, restaurant):
        moment = datetime(2026, 9, 15, 13, 0)
        observe(db, restaurant, moment, "09:00")
        observe(db, restaurant, moment, "13:00")
        rows = db.query(DropObservation).all()
        assert len(rows) == 1, "one alarm produced two data points"
        assert rows[0].dropped_at == "13:00"

    def test_an_unknown_outcome_is_refused(self, db, restaurant):
        with pytest.raises(ValueError):
            drop_verify.record(db, restaurant.id, datetime(2026, 9, 15, 13, 0),
                               outcome="probably")

    def test_a_missing_restaurant_yields_an_empty_verdict(self, db):
        v = drop_verify.verdict_for(db, 9999)
        assert v.observations == 0 and v.observed is None


class TestPendingConfirmations:
    def test_asks_about_an_alarm_whose_moment_has_passed(self, db, restaurant):
        past = datetime.now() - timedelta(days=1)
        db.add(DropAlarm(restaurant_id=restaurant.id, drop_at=past, target_dates="[]"))
        db.flush()
        pending = drop_verify.pending_confirmations(db)
        assert [p["restaurant_id"] for p in pending] == [restaurant.id]
        assert pending[0]["flag_note"]

    def test_does_not_ask_about_one_still_in_the_future(self, db, restaurant):
        future = datetime.now() + timedelta(days=1)
        db.add(DropAlarm(restaurant_id=restaurant.id, drop_at=future, target_dates="[]"))
        db.flush()
        assert drop_verify.pending_confirmations(db) == []

    def test_stops_asking_once_answered(self, db, restaurant):
        past = datetime.now() - timedelta(days=1)
        db.add(DropAlarm(restaurant_id=restaurant.id, drop_at=past, target_dates="[]"))
        db.flush()
        assert len(drop_verify.pending_confirmations(db)) == 1
        observe(db, restaurant, past, "09:00")
        assert drop_verify.pending_confirmations(db) == []


class TestTheApi:
    """The endpoints, including the one that changes data."""

    def test_pending_is_empty_with_no_past_alarms(self, client):
        assert client.get("/api/drop-checks/pending").json() == []

    def test_recording_answers_with_the_verdict(self, client, db, restaurant):
        body = {
            "restaurant_id": restaurant.id,
            "expected_at": "2026-09-15T13:00:00",
            "outcome": "early",
            "dropped_at": "09:00",
        }
        payload = client.post("/api/drop-checks", json=body).json()
        assert payload["observations"] == 1
        assert payload["observed"] == "09:00"
        assert payload["settled"] is False

    def test_accepting_before_anything_is_settled_is_refused(self, client, restaurant):
        client.post("/api/drop-checks", json={
            "restaurant_id": restaurant.id, "expected_at": "2026-09-15T13:00:00",
            "outcome": "early", "dropped_at": "09:00"})
        response = client.post("/api/drop-checks/%d/accept" % restaurant.id)
        assert response.status_code == 409

    def test_accepting_a_settled_change_moves_the_drop_and_clears_the_flag(
            self, client, db, restaurant):
        for month in (9, 10):
            client.post("/api/drop-checks", json={
                "restaurant_id": restaurant.id,
                "expected_at": "2026-%02d-15T13:00:00" % month,
                "outcome": "early", "dropped_at": "09:00"})

        payload = client.post("/api/drop-checks/%d/accept" % restaurant.id).json()
        assert payload["flag_note"] is None

        db.expire_all()
        moved = db.get(type(restaurant), restaurant.id)
        assert (moved.drop_hour, moved.drop_minute) == (9, 0)
        assert moved.flag_note is None

    def test_an_unknown_restaurant_is_a_404(self, client):
        assert client.post("/api/drop-checks", json={
            "restaurant_id": 9999, "expected_at": "2026-09-15T13:00:00",
            "outcome": "on_time"}).status_code == 404

    def test_a_nonsense_outcome_is_a_422(self, client, restaurant):
        assert client.post("/api/drop-checks", json={
            "restaurant_id": restaurant.id, "expected_at": "2026-09-15T13:00:00",
            "outcome": "probably"}).status_code == 422
