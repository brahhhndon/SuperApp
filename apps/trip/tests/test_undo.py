"""Undo for a stop removed or marked booked, against the Notion that lives in memory (fake_notion.py).

What is under test: the page goes back as it was, the app's copy with it, and an Undo never writes over what
someone changed in between.
"""

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.trip import calendar_sync, edits
from apps.trip import db as trip_db
from apps.trip.routes import api_router
from apps.trip.tests.fake_notion import FakeNotion

ITIN = "6e2f0b22-0123-4567-89ab-cdef01234567"
PLACES = "7e3f0c33-0123-4567-89ab-cdef01234567"
COLUMNS = {"Stop": "title", "Day": "select", "Order": "number", "Booking": "select", "Kind": "select",
           "Time": "rich_text", "Date": "date", "Notes": "rich_text", "Reservation status": "select",
           "Confirmation": "rich_text"}


@pytest.fixture
def fake(tmp_path, monkeypatch):
    monkeypatch.setattr(trip_db, "DB_PATH", str(tmp_path / "trip.db"))
    monkeypatch.setattr(trip_db, "_booted", False)
    monkeypatch.setenv("NOTION_TOKEN", "secret_test")
    monkeypatch.setenv("TRIP_NOTION_ITINERARY", ITIN)
    monkeypatch.setenv("TRIP_NOTION_PLACES", PLACES)
    trip_db.boot()
    notion = FakeNotion()
    notion.add_source(ITIN, "Itinerary", {name: {"type": kind, kind: {}} for name, kind in COLUMNS.items()})
    notion.followed = []
    monkeypatch.setattr(calendar_sync, "after_sync", lambda trip_id=None: notion.followed.append(trip_id))
    monkeypatch.setattr(edits, "Client", lambda: notion)
    return notion


@pytest.fixture
def api(fake):
    app = FastAPI()
    app.include_router(api_router, prefix="/api/trip")
    return TestClient(app)


def held(stop_id):
    conn = trip_db.connect()
    try:
        row = conn.execute("SELECT props FROM pages WHERE source = 'itinerary' AND id = ?", (stop_id,)).fetchone()
        return json.loads(row["props"]) if row else None
    finally:
        conn.close()


def a_stop(name="Museum", **more):
    return edits.create_stop("2026-10-27", name=name, clock="10:00", notes="Ask for the garden", **more)["id"]


def patches(fake):
    return [body for method, _, body in fake.calls if method == "PATCH"]


class TestRestoreARemovedStop:
    def test_comes_out_of_the_trash_and_back_into_the_copy(self, fake, api):
        stop = a_stop()
        before = held(stop)
        assert api.delete("/api/trip/stops/" + stop).status_code == 200
        assert fake.pages[stop]["in_trash"] and held(stop) is None
        fake.followed.clear()
        answer = api.post("/api/trip/stops/{}/restore".format(stop))
        assert answer.status_code == 200 and answer.json()["id"] == stop
        assert fake.pages[stop]["in_trash"] is False
        assert held(stop) == before
        assert len(fake.followed) == 1                       # the calendar follows
        assert patches(fake)[-1] == {"in_trash": False}      # and not one column was written
        # It is still one the app added, so it can be removed again.
        assert api.delete("/api/trip/stops/" + stop).status_code == 200

    def test_only_a_stop_the_app_added(self, fake, api):
        page = fake.create_page(ITIN, {"Stop": {"title": edits.text("His own")}})["id"]
        fake.pages[page]["in_trash"] = True
        answer = api.post("/api/trip/stops/{}/restore".format(page))
        assert answer.status_code == 400 and "Notion" in answer.json()["detail"]
        assert fake.pages[page]["in_trash"] is True and patches(fake) == []

    def test_one_already_put_back_in_notion_is_read_and_not_written(self, fake, api):
        """Restored and edited in Notion before the Undo: his words there stay, and the copy takes them."""
        stop = a_stop()
        api.delete("/api/trip/stops/" + stop)
        fake.pages[stop]["in_trash"] = False
        fake.pages[stop]["properties"]["Notes"] = fake._prop("rich_text", "Newer words")
        written = len(patches(fake))
        assert api.post("/api/trip/stops/{}/restore".format(stop)).status_code == 200
        assert len(patches(fake)) == written
        assert held(stop)["Notes"] == "Newer words"

    def test_one_deleted_for_good_says_so(self, fake, api):
        stop = a_stop()
        api.delete("/api/trip/stops/" + stop)
        del fake.pages[stop]
        answer = api.post("/api/trip/stops/{}/restore".format(stop))
        assert answer.status_code == 400 and "no longer in Notion's trash" in answer.json()["detail"]
        assert held(stop) is None

    def test_notion_failing_is_a_502_and_the_copy_stays_without_it(self, fake, api):
        stop = a_stop()
        api.delete("/api/trip/stops/" + stop)
        fake.fail("PATCH /pages/", status=403)
        assert api.post("/api/trip/stops/{}/restore".format(stop)).status_code == 502
        assert held(stop) is None
