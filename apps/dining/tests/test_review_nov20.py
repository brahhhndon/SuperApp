"""The Date Night backend review of 2026-11-20 (review-nov-20/dining-city.md):
one regression test per finding not covered in the suite it belongs to
(test_news_search, test_discoveries, test_link_check, test_google_calendar and
test_notion_sync carry the rest)."""

from datetime import timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.models import CalendarBlock, DropAlarm, PlannedNight, Restaurant, Scan
from app.routers import alarms as alarms_router
from app.routers import calendar as calendar_router
from app.routers import planned_nights, scans
from app.schemas import CalendarBlockCreate, PlannedNightCreate
from app.services import drop_alarms, google_calendar
from app.services.booking_window import now_local, today_local
from core import access


class her:
    def __enter__(self):
        self.token = access.set_viewer(access.PARTNER)

    def __exit__(self, *exc):
        access.reset_viewer(self.token)


@pytest.fixture
def places(db):
    made = []
    for name in ("ZZ Nov20 Carbone", "ZZ Nov20 Torrisi"):
        row = Restaurant(name=name, platform="resy", drop_type="rolling", days_out=60, drop_hour=9,
                         drop_minute=0, speed_tier=1)
        db.add(row)
        made.append(row)
    db.commit()
    yield made
    db.rollback()
    ids = [r.id for r in made]
    for model in (Scan, DropAlarm):
        for r in db.scalars(select(model).where(model.restaurant_id.in_(ids))).all():
            db.delete(r)
    for r in db.scalars(select(PlannedNight).where(
            (PlannedNight.restaurant_id.in_(ids)) | (PlannedNight.custom_name.like("ZZ Nov20%")))).all():
        db.delete(r)
    for r in db.scalars(select(CalendarBlock).where(CalendarBlock.label.like("ZZ Nov20%"))).all():
        db.delete(r)
    for r in made:
        db.delete(db.get(Restaurant, r.id))
    db.commit()


def _cancelled_surprise(db, day):
    row = PlannedNight(date=day, custom_name="ZZ Nov20 Le Bernardin", surprise=True, status="cancelled",
                       notes="corner table")
    db.add(row)
    db.commit()
    return row


# ── M1: a plain plan over a cancelled surprise is not a surprise ─────────────


def test_planning_over_a_cancelled_surprise_does_not_make_it_a_surprise_again(db, places):
    carbone, torrisi = places
    day = today_local() + timedelta(days=23)
    _cancelled_surprise(db, day)

    # The card's Plan button sends only the date and the restaurant.
    made = planned_nights.create_night(PlannedNightCreate(date=day, restaurant_id=torrisi.id), db)
    assert (made.surprise, made.status, made.restaurant_id) == (False, "planned", torrisi.id)
    with her():
        # The night he meant to share is hers to see and to book over, not "Busy".
        assert planned_nights.get_night(made.id, db).restaurant_id == torrisi.id
        assert day not in scans.viewer.surprise_dates(db)


def test_a_live_surprise_still_stays_one_when_planned_over(db, places):
    """The 2026-11-15 H3 rule is unchanged for a surprise still on."""
    carbone, torrisi = places
    day = today_local() + timedelta(days=24)
    db.add(PlannedNight(date=day, restaurant_id=carbone.id, surprise=True))
    db.commit()
    made = planned_nights.create_night(PlannedNightCreate(date=day, restaurant_id=torrisi.id), db)
    assert made.surprise is True


# ── M2: a re-planned night is chased again ──────────────────────────────────


def test_replanning_a_date_drops_the_old_reservation_time_so_the_new_place_is_chased(db, places):
    carbone, torrisi = places
    # Torrisi's 60-day drop for this night is tomorrow at 9:00, inside the horizon.
    day = today_local() + timedelta(days=61)
    db.add(PlannedNight(date=day, restaurant_id=carbone.id, status="confirmed", reservation_time="19:30"))
    db.commit()

    made = planned_nights.create_night(PlannedNightCreate(date=day, restaurant_id=torrisi.id), db)
    assert (made.restaurant_id, made.status, made.reservation_time) == (torrisi.id, "planned", None)
    assert drop_alarms.booked(made) is False
    chased = [a for a in drop_alarms.plan_alarms(db, now_local()) if a.restaurant.id == torrisi.id]
    assert any(day in a.target_dates for a in chased)


def test_planning_the_same_place_again_keeps_its_time(db, places):
    carbone, _ = places
    day = today_local() + timedelta(days=62)
    db.add(PlannedNight(date=day, restaurant_id=carbone.id, status="planned", reservation_time="19:30"))
    db.commit()
    made = planned_nights.create_night(PlannedNightCreate(date=day, restaurant_id=carbone.id), db)
    assert made.reservation_time == "19:30"


# ── L3: an alarm is deleted from the calendar it was written to ─────────────


def test_deleting_an_alarm_reaches_the_calendar_it_was_written_on(db, places, monkeypatch):
    carbone, _ = places
    asked = []
    monkeypatch.setattr(google_calendar, "calendar_id", lambda db=None: "new-calendar")
    monkeypatch.setattr(google_calendar, "delete_event",
                        lambda db, event_id, calendar=None: asked.append((event_id, calendar)))
    row = DropAlarm(restaurant_id=carbone.id, drop_at=now_local() + timedelta(days=1), target_dates="[]",
                    calendar_event_id="evt-old", calendar_id="old-calendar")
    db.add(row)
    db.commit()

    alarms_router.delete_alarm(row.id, db)
    assert asked == [("evt-old", "old-calendar")]


# ── L4: a cancelled surprise's date takes her block ──────────────────────────
# (second review, M1: and still keeps his scans of it from her)


def test_a_cancelled_surprise_date_takes_her_block_and_hides_his_scans(db, places):
    """Her block on a called-off surprise's date goes ahead (L4), but a Scan
    names no person, so his live check of the surprise restaurant for that
    evening is still not hers to list, count or delete (second review of
    2026-11-20, M1: the L4 fix had let it through)."""
    carbone, _ = places
    day = today_local() + timedelta(days=25)
    night = PlannedNight(date=day, restaurant_id=carbone.id, surprise=True)
    db.add(night)
    db.commit()
    his = Scan(date=day, restaurant_id=carbone.id, result="open", checked_by="live", checked_at=now_local())
    db.add(his)
    db.commit()
    night.status = "cancelled"
    db.commit()
    with her():
        block = calendar_router.upsert_block(
            CalendarBlockCreate(date=day, block_type="busy", label="ZZ Nov20 hers"), db)
        assert block.date == day
        assert his.id not in [s.id for s in scans.list_scans(db, target=day, restaurant_id=None, limit=200)]
        assert carbone.id not in [s.restaurant_id for s in scans.scan_summary(db)]
        with pytest.raises(HTTPException) as err:
            scans.delete_scan(his.id, db)
        assert err.value.status_code == 404 and "taken" not in str(err.value.detail)
        calendar_router.delete_block(block.id, db)       # hers to clear again, no tell
    assert db.get(Scan, his.id) is not None
    # The owner still sees his own scan.
    assert his.id in [s.id for s in scans.list_scans(db, target=day, restaurant_id=None, limit=200)]


def test_a_live_surprise_date_still_refuses_her_block(db, places):
    day = today_local() + timedelta(days=26)
    db.add(PlannedNight(date=day, custom_name="ZZ Nov20 Live", surprise=True))
    db.commit()
    with her():
        with pytest.raises(HTTPException) as err:
            calendar_router.upsert_block(CalendarBlockCreate(date=day, block_type="busy", label="ZZ Nov20 x"), db)
    assert err.value.status_code == 409
