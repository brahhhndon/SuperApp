"""Deleting a restaurant: what goes with it, also when Google or Notion is down
(app/services/removals.py, 2026-12-24).

Its alarm events stayed on the calendar for good, and its Notion page brought it
back an hour later. Both are written down with the delete and done afterwards;
a database with nothing written down is never read as deletions.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta

import pytest
from sqlalchemy import select

from core import notion_hub

from app.database import SessionLocal, create_all
from app.models import (CalendarBlock, DeletedRestaurant, DropAlarm, PartnerDropAlarm, PendingEventDelete,
                        PlannedNight, Restaurant, Scan)
from app.services import drop_alarms, google_calendar, notion_sync, partner_calendar, planned_nights_sync, removals
from app.services.booking_window import today_local
from app.services.google_calendar import GoogleCalendarError

from tests.test_notion_sync import FakeClient, notion_row

DAY = today_local() + timedelta(days=9)


class Google:
    """Both calendars' deletes: what is on them, and whether they answer."""

    def __init__(self):
        self.his = {"his-1", "his-2", "hold-1"}
        self.hers = {"her-1"}
        self.down = False
        self.refuses = set()

    def _delete(self, calendar, event_id):
        if self.down or event_id in self.refuses:
            raise GoogleCalendarError("Google Calendar is unavailable")
        calendar.discard(event_id)

    def his_delete(self, db, event_id, calendar=None):
        self._delete(self.his, event_id)

    def her_delete(self, db, event_id):
        self._delete(self.hers, event_id)


@pytest.fixture
def google(monkeypatch):
    fake = Google()
    monkeypatch.setattr(google_calendar, "token_available", lambda: True)
    monkeypatch.setattr(google_calendar, "delete_event", fake.his_delete)
    monkeypatch.setattr(google_calendar, "delete_hold", fake.his_delete)
    monkeypatch.setattr(partner_calendar, "delete_event", fake.her_delete)
    monkeypatch.setattr(partner_calendar, "connected", lambda db: True)
    return fake


@pytest.fixture
def db(client, monkeypatch):
    create_all()
    monkeypatch.setattr(notion_hub.Hub, "source", lambda self, section, title: "ds-" + title)
    monkeypatch.setattr(notion_sync, "after_change", lambda *a, **k: None)
    monkeypatch.setattr(planned_nights_sync, "after_change", lambda *a, **k: None)
    monkeypatch.setattr(planned_nights_sync, "deleted", lambda *a, **k: None)
    session = SessionLocal()
    kept = set(session.scalars(select(Restaurant.id)))
    try:
        yield session
    finally:
        session.rollback()
        for model in (DropAlarm, PartnerDropAlarm, PendingEventDelete, DeletedRestaurant):
            session.query(model).delete()
        session.query(PlannedNight).filter(PlannedNight.date == DAY).delete()
        session.query(CalendarBlock).filter(CalendarBlock.date == DAY).delete()
        session.query(Restaurant).filter(Restaurant.id.not_in(kept)).delete()
        session.commit()
        session.close()


def a_place(db, name="Removed Bistro", **over):
    row = Restaurant(name=name, drop_type="rolling", days_out=14, drop_hour=9, drop_minute=0, **over)
    db.add(row)
    db.commit()
    return row


def with_alarms(db):
    row = a_place(db)
    at = datetime.combine(DAY, time(9))
    db.add_all([DropAlarm(restaurant_id=row.id, drop_at=at, target_dates="[]", calendar_event_id="his-1"),
                DropAlarm(restaurant_id=row.id, drop_at=at + timedelta(days=1), target_dates="[]",
                          calendar_event_id="his-2"),
                PartnerDropAlarm(restaurant_id=row.id, drop_at=at, target_dates="[]", calendar_event_id="her-1")])
    db.commit()
    return row.id


class TestTheAlarmsComeOff:
    def test_with_google_down_the_delete_goes_through_and_the_events_go_at_the_next_sync(self, client, db, google):
        rid = with_alarms(db)
        google.down = True
        assert client.delete("/api/restaurants/{}".format(rid)).status_code == 204
        assert client.get("/api/restaurants/{}".format(rid)).status_code == 404
        drop_alarms.sync_alarms(db)                        # still down: nothing is lost
        assert {"his-1", "his-2"} <= google.his and google.hers == {"her-1"}
        google.down = False
        drop_alarms.sync_alarms(db)
        assert google.his == {"hold-1"} and google.hers == {"her-1"}     # his sync never touches hers
        drop_alarms.sync_partner_alarms(db)
        assert google.hers == set()
        assert db.scalars(select(PendingEventDelete)).all() == []

    def test_one_event_that_will_not_go_does_not_hold_the_others(self, client, db, google):
        rid = with_alarms(db)
        client.delete("/api/restaurants/{}".format(rid))
        google.refuses = {"his-1"}
        removals.drain(db, removals.OWNER)
        assert google.his == {"his-1", "hold-1"}
        assert removals.pending(db, removals.OWNER) == ["his-1"]

    def test_a_night_planned_there_stays_and_keeps_its_name(self, client, db, google):
        row = a_place(db)
        db.add(PlannedNight(date=DAY, restaurant_id=row.id))
        db.commit()
        client.delete("/api/restaurants/{}".format(row.id))
        db.expire_all()
        night = db.scalar(select(PlannedNight).where(PlannedNight.date == DAY))
        assert night is not None and night.display_name == "Removed Bistro"


class TestAHoldLeftAfterAnOutage:
    def test_it_is_removed_later_and_never_read_back_as_a_booked_evening(self, client, db, google, monkeypatch):
        night = PlannedNight(date=DAY, custom_name="Dinner out", calendar_event_id="hold-1")
        db.add(night)
        db.flush()
        title = google_calendar.surprise_fields(night)["summary"]
        db.add(CalendarBlock(date=DAY, block_type="booked", label=title, source="google_sync"))
        db.commit()
        google.down = True
        assert client.delete("/api/planned-nights/by-date/{}".format(DAY)).status_code == 204
        db.expire_all()

        def evening():
            return db.scalar(select(CalendarBlock).where(CalendarBlock.date == DAY))

        assert evening() is None                           # free now, not at the next sync
        event = {"id": "hold-1", "summary": title, "start": {"dateTime": "{}T19:00:00-05:00".format(DAY)},
                 "end": {"dateTime": "{}T21:00:00-05:00".format(DAY)},
                 "extendedProperties": {"private": {google_calendar.APP_TAG_KEY: google_calendar.APP_TAG_VALUE}}}
        monkeypatch.setattr(google_calendar, "read_calendars", lambda db: [{"id": "primary", "label": "His"}])
        monkeypatch.setattr(google_calendar, "fetch_events",
                            lambda *a, **k: [event] if "hold-1" in google.his else [])
        assert google_calendar.sync_calendar(db).ok
        assert evening() is None and "hold-1" in google.his
        google.down = False
        google_calendar.sync_calendar(db)
        assert "hold-1" not in google.his and removals.pending(db, removals.OWNER) == []

    @pytest.mark.parametrize("title", ["Date night — Dinner out", "Dinner — Dinner out"])
    def test_the_evening_is_free_whichever_title_the_event_has(self, client, db, google, title):
        db.add(PlannedNight(date=DAY, custom_name="Dinner out", calendar_event_id="hold-1", status="confirmed",
                            reservation_time="20:15"))
        db.add(CalendarBlock(date=DAY, block_type="booked", label=title, source="google_sync"))
        db.commit()
        assert client.delete("/api/planned-nights/by-date/{}".format(DAY)).status_code == 204
        db.expire_all()
        assert db.scalar(select(CalendarBlock).where(CalendarBlock.date == DAY)) is None
        assert removals.pending(db, removals.OWNER) == [] and "hold-1" not in google.his

    def test_another_events_evening_is_left(self, client, db, google):
        db.add(PlannedNight(date=DAY, custom_name="Dinner out", calendar_event_id="hold-1"))
        db.add(CalendarBlock(date=DAY, block_type="booked", label="Theater", source="google_sync"))
        db.commit()
        client.delete("/api/planned-nights/by-date/{}".format(DAY))
        db.expire_all()
        assert db.scalar(select(CalendarBlock).where(CalendarBlock.date == DAY)).label == "Theater"


class TestTheNotionPage:
    @pytest.fixture(autouse=True)
    def only_these(self, db):
        """The pass compares every restaurant, so this has the table to itself."""
        held = [(model, [{c.name: getattr(row, c.name) for c in model.__table__.columns}
                         for row in db.scalars(select(model))]) for model in (Restaurant, Scan)]
        nights = {n.id: n.restaurant_id for n in db.scalars(select(PlannedNight)) if n.restaurant_id}
        db.query(Restaurant).delete()
        db.commit()
        yield
        db.rollback()
        db.query(DeletedRestaurant).delete()
        db.query(Restaurant).delete()
        db.commit()
        db.expunge_all()
        for model, rows in held:
            db.add_all([model(**row) for row in rows])
            db.flush()
        for nid, rid in nights.items():
            db.get(PlannedNight, nid).restaurant_id = rid
        db.commit()

    def run(self, db, fake):
        return notion_sync.sync(db, notion_hub.Hub(fake))

    def names(self, db):
        return sorted(db.scalars(select(Restaurant.name)))

    def deleted(self, client, db):
        a_place(db, "Still Here")
        rid = a_place(db).id
        fake = FakeClient()
        self.run(db, fake)
        page = next(pid for pid, p in fake.pages.items() if p["App id"]["number"] == rid)
        held = dict(fake.pages[page])
        client.delete("/api/restaurants/{}".format(rid))
        db.expire_all()
        return fake, page, held, rid

    def test_a_deleted_place_does_not_come_back_and_its_page_is_trashed_once(self, client, db, google):
        fake, page, _, _ = self.deleted(client, db)
        self.run(db, fake)
        assert self.names(db) == ["Still Here"] and fake.trashed == [page]
        self.run(db, fake)
        assert fake.trashed == [page]

    def test_a_page_restored_in_notion_comes_back(self, client, db, google):
        fake, page, held, old_id = self.deleted(client, db)
        self.run(db, fake)
        fake.pages[page] = held                             # Restore, in Notion's trash
        self.run(db, fake)
        assert self.names(db) == ["Removed Bistro", "Still Here"] and fake.trashed == [page]
        self.run(db, fake)
        assert self.names(db) == ["Removed Bistro", "Still Here"] and fake.trashed == [page]

    def test_an_emptied_database_trashes_nothing_and_gets_its_rows_back(self, client, db, google):
        a_place(db, "Still Here")
        a_place(db)
        fake = FakeClient()
        self.run(db, fake)
        db.query(Restaurant).delete()                       # lost, not deleted in the app
        db.commit()
        db.expunge_all()
        self.run(db, fake)
        assert fake.trashed == [] and self.names(db) == ["Removed Bistro", "Still Here"]

    def test_a_page_now_about_another_place_is_not_trashed(self, client, db, google):
        fake, page, _, old_id = self.deleted(client, db)
        fake.pages[page] = notion_row(page, **{"Name": "Somewhere New", "App id": old_id})[1]
        self.run(db, fake)
        assert fake.trashed == [] and "Somewhere New" in self.names(db)

    def test_the_next_place_added_does_not_take_the_deleted_ones_id(self, client, db, google):
        _, _, _, old_id = self.deleted(client, db)
        assert a_place(db, "Added After").id > old_id
