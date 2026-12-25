"""A surprise that is removed, moved or planned over keeps what it hid (review of 2026-12-24): the owner's
availability checks of that evening name the restaurant, and hiding them was worked out from the night's own
row, so un-planning it handed them to the partner."""

from contextlib import contextmanager
from datetime import timedelta

import pytest
from sqlalchemy import delete

from app.models import EndedSurprise, PlannedNight, Restaurant, Scan
from app.routers import board, calendar, planned_nights, scans
from app.schemas import PlannedNightCreate, PlannedNightUpdate
from app.services import prime_speed
from app.services import board as board_service
from app.services.booking_window import now_local, today_local
from core import access


@contextmanager
def her():
    token = access.set_viewer(access.PARTNER)
    try:
        yield
    finally:
        access.reset_viewer(token)


@pytest.fixture
def places(db):
    made = [Restaurant(name="ZZ Ended {}".format(n), drop_type="rolling", days_out=60, drop_hour=9, drop_minute=0)
            for n in ("One", "Two")]
    db.add_all(made)
    db.commit()
    yield made
    ids = [p.id for p in made]
    db.rollback()
    db.execute(delete(Scan).where(Scan.restaurant_id.in_(ids)))
    db.execute(delete(PlannedNight).where(PlannedNight.date >= today_local() + timedelta(days=200)))
    db.execute(delete(EndedSurprise))
    db.execute(delete(Restaurant).where(Restaurant.id.in_(ids)))
    db.commit()


DAY = 200


def _day(n=0):
    return today_local() + timedelta(days=DAY + n)


def _surprise(db, place, day):
    return planned_nights.create_night(PlannedNightCreate(date=day, restaurant_id=place.id, surprise=True), db)


def _check(db, place, day):
    row = Scan(date=day, restaurant_id=place.id, result="open", checked_by="live", checked_at=now_local())
    db.add(row)
    db.commit()
    return row


def _she_reads(db, place, day):
    """Every place a scan reaches her, as whether this restaurant is in it."""
    with her():
        night = calendar.night_detail(day, db)
        gaps = {g.restaurant_id: g.scans for g in prime_speed.scan_gaps(db, limit=5000, skip=scans.viewer.hidden_scans(db))}
        return {
            "list": place.id in [s.restaurant_id for s in scans.list_scans(db, target=day, restaurant_id=None, limit=1)],
            "summary": place.id in [s.restaurant_id for s in scans.scan_summary(db)],
            "night": place.id in [s.restaurant_id for s in night.scans],
            "card": "Live" in str([r.verdict for r in night.open_now + night.alarm + night.out
                                   if r.restaurant.id == place.id]),
            "taught": gaps.get(place.id, 0) > 0,
            "board": (place.id, day) in board_service._live_slots(db, now_local(), [place.id]),
        }


def _delete(db, night, places):
    planned_nights.delete_night(night.id, db, remove_hold=False)


def _delete_by_date(db, night, places):
    planned_nights.delete_by_date(night.date, db)


def _moved(db, night, places):
    # The app moves a surprise by removing it and planning it again.
    planned_nights.delete_by_date(night.date, db)
    _surprise(db, places[0], _day(5))


def _moved_in_notion(db, night, places):
    night.date = _day(6)
    db.commit()


def _hers_over_a_called_off_one(db, night, places):
    planned_nights.update_night(night.id, PlannedNightUpdate(status="cancelled"), db)
    with her():
        made = planned_nights.create_night(PlannedNightCreate(date=night.date, restaurant_id=places[1].id), db)
    assert made.surprise is False


def _booked_over_a_called_off_one(db, night, places):
    planned_nights.update_night(night.id, PlannedNightUpdate(status="cancelled"), db)
    target = board_service.Target(restaurant=places[1], drop_at=now_local(), nights=[night.date], planned=False)

    class Row:
        booked_change = None

    with her():
        board._mark_night_booked(db, target, Row(), night.date, None)
    assert db.get(PlannedNight, night.id).surprise is False


@pytest.mark.parametrize("ends", [_delete, _delete_by_date, _moved, _moved_in_notion, _hers_over_a_called_off_one,
                                  _booked_over_a_called_off_one])
def test_his_checks_stay_hidden_however_the_surprise_ends(db, places, ends):
    day = _day()
    night = _surprise(db, places[0], day)
    scan = _check(db, places[0], day)
    assert not any(_she_reads(db, places[0], day).values())
    ends(db, night, places)
    seen = _she_reads(db, places[0], day)
    assert not any(seen.values()), seen
    with her(), pytest.raises(Exception) as err:
        scans.delete_scan(scan.id, db)
    assert err.value.status_code == 404                       # as for a scan that never was
    # His own list still has it.
    assert scan.id in [s.id for s in scans.list_scans(db, target=day, restaurant_id=None, limit=5)]


def test_a_check_after_it_ended_is_an_ordinary_one(db, places):
    """To her the evening is free: her own Check now there is kept and shown like any other."""
    day = _day(1)
    _delete(db, _surprise(db, places[0], day), places)
    with her():
        mine = _check(db, places[1], day)
        assert mine.id in [s.id for s in scans.list_scans(db, target=day, restaurant_id=None, limit=5)]
    assert _she_reads(db, places[1], day)["night"]


def test_a_night_he_stops_keeping_a_surprise_is_shared(db, places):
    """Switching Surprise off on a night that is still on shares it, checks and all."""
    day = _day(2)
    night = _surprise(db, places[0], day)
    _check(db, places[0], day)
    planned_nights.update_night(night.id, PlannedNightUpdate(surprise=False), db)
    seen = _she_reads(db, places[0], day)
    assert all(seen.values()), seen                           # every reader above can show one


def test_an_ordinary_night_removed_hides_nothing(db, places):
    day = _day(3)
    night = planned_nights.create_night(PlannedNightCreate(date=day, restaurant_id=places[0].id), db)
    _check(db, places[0], day)
    _delete(db, night, places)
    assert _she_reads(db, places[0], day)["list"]


def test_a_change_that_leaves_it_where_it_was_ends_nothing(db, places):
    night = _surprise(db, places[0], _day(4))
    planned_nights.update_night(night.id, PlannedNightUpdate(notes="Corner table"), db)
    planned_nights.update_night(night.id, PlannedNightUpdate(status="cancelled"), db)
    assert db.query(EndedSurprise).count() == 0
