"""What Date Night shows the person asking (app/viewer.py): the owner everything; the owner's partner a surprise
night as "Busy", no title on a calendar block, and nothing of the scans of a surprise's evening.

The routes that use these are exercised through the real gate in server/tests/test_partner_access.py; these
are the module's own rules, with the viewer set as the gate sets it."""

from datetime import date

import pytest

from app import viewer
from app.models import CalendarBlock, PlannedNight, Restaurant
from core import access


@pytest.fixture
def partner():
    token = access.set_viewer(access.PARTNER)
    try:
        yield
    finally:
        access.reset_viewer(token)


def surprise(day=date(2031, 11, 7)):
    return PlannedNight(id=7, date=day, custom_name="Le Bernardin", notes="the ring", status="planned",
                        surprise=True, reservation_time="19:30", calendar_event_id="evt1")


def ordinary(day=date(2031, 11, 8)):
    return PlannedNight(id=8, date=day, custom_name="Tacos", notes="Roma", status="planned", surprise=False)


class TestTheOwnerSeesAll:
    def test_a_surprise_is_itself(self):
        row = surprise()
        assert viewer.night(row) is row and viewer.locked(row) is False

    def test_a_block_and_its_label_are_whole(self):
        block = CalendarBlock(id=1, date=date(2031, 11, 9), block_type="busy", label="Dentist", source="google_sync")
        assert viewer.block(block) is block and viewer.block_label("Dentist") == "Dentist"

    def test_no_dates_are_hidden(self, db):
        assert viewer.surprise_dates(db) == set()


class TestThePartnerSeesBusy:
    def test_a_surprise_is_a_bare_locked_date(self, partner):
        seen = viewer.night(surprise())
        assert (seen.display_name, seen.locked, seen.surprise, seen.date) == ("Busy", True, False, date(2031, 11, 7))
        for field in ("restaurant_id", "custom_name", "notes", "reservation_time", "calendar_event_id"):
            assert getattr(seen, field) is None, field
        assert seen.id == 7 and seen.date_label

    def test_an_ordinary_night_is_itself(self, partner):
        row = ordinary()
        assert viewer.night(row) is row and viewer.locked(row) is False

    def test_a_list_is_each_as_it_may_be_seen(self, partner):
        a, b = viewer.nights([surprise(), ordinary()])
        assert a.display_name == "Busy" and b.custom_name == "Tacos"

    def test_nothing_is_nothing(self, partner):
        assert viewer.night(None) is None and viewer.block(None) is None

    def test_a_block_has_no_title_and_no_calendar_names(self, partner):
        block = CalendarBlock(id=1, date=date(2031, 11, 9), block_type="busy", label="Dentist", source="google_sync")
        seen = viewer.block(block)
        assert (seen.block_type, seen.label, seen.origins_list, seen.source) == ("busy", None, [], "google_sync")
        assert viewer.block_label("Dentist") is None

    def test_the_dates_that_hold_a_surprise_are_hers_to_have_hidden(self, partner, db):
        place = Restaurant(name="Viewer Test Place", drop_type="rolling", days_out=30, drop_hour=9, drop_minute=0)
        db.add(place)
        db.flush()
        taken = PlannedNight(date=date(2032, 3, 1), restaurant_id=place.id, surprise=True)
        plain = PlannedNight(date=date(2032, 3, 2), restaurant_id=place.id, surprise=False)
        db.add_all([taken, plain])
        db.flush()
        try:
            dates = viewer.surprise_dates(db)
            assert date(2032, 3, 1) in dates and date(2032, 3, 2) not in dates
        finally:
            db.rollback()

    def test_a_job_with_no_request_is_the_owners(self):
        assert viewer.partner() is False and viewer.locked(surprise()) is False
