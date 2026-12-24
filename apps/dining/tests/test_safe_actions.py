"""Small faults of the 24 December review: an answer read as more than it said.

A date refusal marked a good link dead; an empty night before its release was
"gone"; Tock's list closed every later night of its month; a place with no
release rule opened at midnight; three taps on one evening were three samples.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select

from core import access
from core import availability as av

from app.database import SessionLocal
from app.models import (CalendarBlock, DropAlarm, DropObservation, OwnerReleasePush, PartnerReleasePush, PlannedNight,
                        Restaurant, Scan)
from app.services import board, drop_alarms, drop_verify, notion_sync, prime_speed
from app.services.booking_window import build_night, now_local, today_local, window_for, winnable_count, verdict_for

NOW = datetime(2026, 11, 2, 12, 0)
TOCK_ONE = "https://www.exploretock.com/example/experience/1234/dinner"


@pytest.fixture
def session(client):
    db = SessionLocal()
    kept = set(db.scalars(select(Restaurant.id)))
    try:
        yield db
    finally:
        db.rollback()
        mine = [i for i in db.scalars(select(Restaurant.id)) if i not in kept]
        for model in (Scan, DropAlarm, DropObservation, OwnerReleasePush, PartnerReleasePush, PlannedNight):
            db.query(model).filter(model.restaurant_id.in_(mine)).delete()
        db.query(Restaurant).filter(Restaurant.id.in_(mine)).delete()
        db.commit()
        db.close()


@pytest.fixture
def place(session):
    row = Restaurant(name="Careful Bistro", platform="resy", drop_type="rolling", days_out=14, drop_hour=0,
                     drop_minute=0, booking_url="https://resy.com/cities/new-york-ny/venues/careful-bistro")
    session.add(row)
    session.commit()
    return row


@pytest.fixture
def moved(monkeypatch):
    """How often something that moves alarms said so."""
    calls = []
    monkeypatch.setattr(drop_alarms, "drops_changed", lambda: calls.append(1))
    monkeypatch.setattr(notion_sync, "after_change", lambda *a, **k: None)
    return calls


def check(client, monkeypatch, place, ahead, platform="resy", **result):
    monkeypatch.setattr(av, "check", lambda url, day, party=2, http=None, venue_id=None: av.Result(
        platform=platform, day=day, party=party, **result))
    out = client.post("/api/scans/live", json={
        "restaurant_id": place.id, "date": str(now_local().date() + timedelta(days=ahead))})
    assert out.status_code == 200, out.text
    return out.json()


class TestCheckNow:
    def test_a_date_not_open_yet_leaves_the_link_good(self, client, session, place, monkeypatch, moved):
        out = check(client, monkeypatch, place, 40, listed=False, date_only=True, note="Not taking that date yet.")
        session.refresh(place)
        assert place.link_status.startswith("ok (live check)")
        assert out["message"] == "Careful Bistro: Not taking that date yet." and out["scan"] is None

    def test_a_listing_the_platform_will_not_book_still_says_so(self, client, session, place, monkeypatch, moved):
        out = check(client, monkeypatch, place, 5, listed=False, note="Not on Resy.")
        session.refresh(place)
        assert place.link_status.startswith("unbookable (live check)") and "isn't bookable" in out["message"]

    def test_nothing_before_the_release_is_not_gone(self, client, session, place, monkeypatch, moved):
        out = check(client, monkeypatch, place, 30)
        assert out["scan"] is None and "nothing yet: its tables are released" in out["message"]
        assert session.scalars(select(Scan).where(Scan.restaurant_id == place.id)).all() == []

    def test_nothing_on_a_closed_night_is_not_gone(self, client, session, place, monkeypatch, moved):
        place.open_days = "[]"
        night = now_local().date() + timedelta(days=5)
        place.open_days = str([d for d in range(7) if d != (night.weekday() + 1) % 7])
        session.commit()
        out = check(client, monkeypatch, place, 5)
        assert out["scan"] is None and out["message"].endswith("nothing that night: it is closed that night")

    def test_nothing_after_the_release_is_gone_and_a_table_before_it_counts(
            self, client, session, place, monkeypatch, moved):
        assert check(client, monkeypatch, place, 5)["scan"]["result"] == "gone"
        early = check(client, monkeypatch, place, 30, slots=[av.Slot("18:00", ""), av.Slot("19:00", "")])
        assert early["scan"]["result"] == "open"

    def test_new_tock_dates_on_a_refused_night_move_the_alarms(self, client, session, place, monkeypatch, moved):
        place.booking_url, place.platform = TOCK_ONE, "tock"
        session.commit()
        check(client, monkeypatch, place, 40, listed=False, date_only=True, note="Not on sale.",
              platform="tock", open_dates=["2026-11-05"])
        assert moved == [1]


class TestTocksList:
    def tock(self, url):
        return Restaurant(name="T", platform="tock", drop_type="monthly_1", drop_hour=9, drop_minute=0,
                          booking_url=url, open_dates="2026-11-05, 2026-11-06, 2026-11-10")

    def test_a_night_after_its_last_date_is_not_closed(self):
        r = self.tock(TOCK_ONE)
        assert window_for(r, date(2026, 11, 7), NOW).state == "closed"         # inside the list
        assert window_for(r, date(2026, 11, 20), NOW).state != "closed"        # not published yet

    def test_dates_typed_by_hand_still_close_the_rest_of_the_month(self):
        r = self.tock("https://resy.com/cities/new-york-ny/venues/x")
        assert window_for(r, date(2026, 11, 20), NOW).state == "closed"


class TestNoReleaseRule:
    @pytest.mark.parametrize("missing", [
        {"drop_type": "rolling", "days_out": None, "drop_hour": 9},
        {"drop_type": "rolling", "days_out": 14, "drop_hour": None},
        {"drop_type": "monthly_1", "days_out": None, "drop_hour": None},
    ])
    def test_the_night_says_the_release_is_not_known(self, missing):
        r = Restaurant(name="Unsaid", platform="resy", speed_tier=0, drop_minute=0, **missing)
        night = date(2027, 1, 14)
        window = window_for(r, night, NOW)
        assert window.state == "unknown" and window.opens is None
        assert verdict_for(r, window).head == "Release time not known"
        built = build_night([r], night, NOW)
        assert built.alarm == [] and len(built.out) == 1
        assert winnable_count([r], night, NOW) == 0

    def test_a_booked_night_there_is_still_on_the_board(self, session):
        """Without a release to date it by, a booked table vanished from the Board."""
        restaurant = Restaurant(name="No Rule Cafe")
        session.add(restaurant)
        session.flush()
        day = today_local() + timedelta(days=9)
        session.add(PlannedNight(date=day, restaurant_id=restaurant.id, status="confirmed"))
        session.commit()
        shown = [t for t in board.board(session)["targets"] if t["restaurant_name"] == "No Rule Cafe"]
        assert [(t["status"], [n["date"] for n in t["nights"]]) for t in shown] == [("booked", [day.isoformat()])]

    def test_a_release_day_already_past_is_open_without_the_hour(self):
        r = Restaurant(name="Known day", platform="resy", drop_type="rolling", days_out=30, drop_minute=0)
        assert window_for(r, date(2026, 11, 10), NOW).state == "open"


def test_days_out_0_sets_tonights_alarm(session, moved):
    row = Restaurant(name="Same Day Bar", platform="resy", drop_type="rolling", days_out=0, drop_hour=15,
                     drop_minute=0, starred=True)
    session.add(row)
    session.commit()
    now = datetime.combine(today_local() + timedelta(days=400), datetime.min.time()).replace(hour=9)
    nights = [d for a in drop_alarms.plan_alarms(session, now) if a.restaurant.id == row.id for d in a.target_dates]
    assert nights[0] == now.date()


def test_one_evening_is_one_sample_and_its_latest_answer_counts(session, place):
    night = today_local() + timedelta(days=3)
    start = datetime(2026, 11, 1, 9)
    for minute, result in enumerate(["gone", "gone", "gone", "open"]):
        session.add(Scan(date=night, restaurant_id=place.id, result=result, checked_at=start + timedelta(minutes=minute)))
    session.commit()
    mine = next(p for p in prime_speed.build_proposals(session, window_days=4000) if p.restaurant_id == place.id)
    assert mine.sample_size == 1 and mine.would_change is False
    assert "100%" in mine.reason


def test_an_import_changes_only_the_fields_in_the_file(client, session, place, moved):
    place.tip, place.starred = "Ask for the back room.", True
    session.commit()
    out = client.post("/api/restaurants/import", json={
        "dry_run": False, "restaurants": [{"name": place.name, "cuisine": "French"}]})
    assert out.status_code == 200, out.text
    session.refresh(place)
    assert (place.cuisine, place.tip, place.starred, place.days_out) == ("French", "Ask for the back room.", True, 14)


def test_marking_and_freeing_an_evening_moves_the_alarms(client, session, moved):
    night = str(today_local() + timedelta(days=71))
    made = client.post("/api/calendar/blocks", json={"date": night, "block_type": "busy"})
    assert made.status_code in (200, 201) and len(moved) == 1
    bid = made.json()["id"]
    try:
        client.patch("/api/calendar/blocks/{}".format(bid), json={"block_type": "maybe"})
        assert len(moved) == 2
    finally:
        client.delete("/api/calendar/blocks/{}".format(bid))
    assert len(moved) == 3
    assert session.scalar(select(CalendarBlock).where(CalendarBlock.id == bid)) is None


class TestDidItDrop:
    PAST = datetime(2026, 11, 1, 9, 0)

    def asked(self, db):
        return [p["restaurant_id"] for p in drop_verify.pending_confirmations(db, NOW)]

    def test_a_drop_he_was_only_pushed_about_is_asked_about_once(self, session, place):
        session.add(OwnerReleasePush(restaurant_id=place.id, drop_at=self.PAST))
        session.commit()
        assert self.asked(session) == [place.id]
        session.add(DropAlarm(restaurant_id=place.id, drop_at=self.PAST, target_dates="[]"))
        session.commit()
        assert self.asked(session) == [place.id]
        drop_verify.record(session, place.id, expected_at=self.PAST, outcome="on_time", dropped_at="00:00")
        assert self.asked(session) == []

    def test_what_the_answers_settled_is_still_offered_after_a_reload(self, client, session, place):
        for day in (1, 2):
            drop_verify.record(session, place.id, expected_at=datetime(2026, 10, day, 0, 0), outcome="late",
                               dropped_at="10:00")
        session.commit()
        offered = {v["restaurant_id"]: v for v in client.get("/api/first-screen").json()["drop_proposals"]}
        assert offered[place.id]["proposes_change"] and offered[place.id]["observed"] == "10:00"
        assert client.post("/api/drop-checks/{}/accept".format(place.id)).status_code == 200
        assert client.get("/api/first-screen").json()["drop_proposals"] == []

    def test_the_partner_sees_only_drops_she_was_told_of(self, session, place):
        for day in (1, 2):
            drop_verify.record(session, place.id, expected_at=datetime(2026, 10, day, 0, 0), outcome="late",
                               dropped_at="10:00")
        session.add(OwnerReleasePush(restaurant_id=place.id, drop_at=self.PAST))
        session.commit()
        token = access.set_viewer(access.PARTNER)
        try:
            assert drop_verify.proposals(session) == [] and self.asked(session) == []
            session.add(PartnerReleasePush(restaurant_id=place.id, drop_at=self.PAST))
            session.commit()
            assert len(drop_verify.proposals(session)) == 1 and self.asked(session) == [place.id]
        finally:
            access.reset_viewer(token)
