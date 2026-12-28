"""Mark booked never writes over a Confirmation the person pressing it has not seen (fake_notion.py).

The form fills its field from the app's copy, which can be some minutes behind Notion. It sends what the field
said when it opened (`opened`) with what was typed; the page is read, and a third value there is refused.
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
COLUMNS = {"Stop": "title", "Day": "select", "Order": "number", "Booking": "select", "Kind": "select",
           "Time": "rich_text", "Date": "date", "Notes": "rich_text", "Reservation status": "select",
           "Confirmation": "rich_text"}


@pytest.fixture
def fake(tmp_path, monkeypatch):
    monkeypatch.setattr(trip_db, "DB_PATH", str(tmp_path / "trip.db"))
    monkeypatch.setattr(trip_db, "_booted", False)
    monkeypatch.setenv("NOTION_TOKEN", "secret_test")
    monkeypatch.setenv("TRIP_NOTION_ITINERARY", ITIN)
    monkeypatch.setenv("TRIP_NOTION_PLACES", "7e3f0c33-0123-4567-89ab-cdef01234567")
    trip_db.boot()
    notion = FakeNotion()
    notion.add_source(ITIN, "Itinerary", {name: {"type": kind, kind: {}} for name, kind in COLUMNS.items()})
    monkeypatch.setattr(calendar_sync, "after_sync", lambda trip_id=None: None)
    monkeypatch.setattr(edits, "Client", lambda: notion)
    return notion


@pytest.fixture
def stop(fake):
    return edits.create_stop("2026-10-27", name="Dinner")["id"]


@pytest.fixture
def press(fake, stop):
    app = FastAPI()
    app.include_router(api_router, prefix="/api/trip")
    api = TestClient(app)
    return lambda **body: api.post("/api/trip/stops/{}/booked".format(stop), json=body)


def in_notion(fake, stop, words=None):
    if words is not None:
        fake.pages[stop]["properties"]["Confirmation"] = fake._prop("rich_text", words)
    return edits.flatten(fake.pages[stop])["props"].get("Confirmation") or ""


def held(stop):
    conn = trip_db.connect()
    try:
        return json.loads(conn.execute("SELECT props FROM pages WHERE id = ?", (stop,)).fetchone()["props"])
    finally:
        conn.close()


@pytest.mark.parametrize("typed", ["ABC-1", ""])
def test_one_written_in_notion_since_is_refused_and_named(fake, stop, press, typed):
    in_notion(fake, stop, "XYZ-9")
    written = fake.made("PATCH")
    answer = press(confirmation=typed, opened="OLD-1")
    assert answer.status_code == 409
    assert answer.json()["detail"]["confirmation"] == "XYZ-9" and "XYZ-9" in answer.json()["detail"]["error"]
    assert fake.made("PATCH") == written and in_notion(fake, stop) == "XYZ-9"
    assert held(stop)["Confirmation"] == "XYZ-9"             # the plan read next shows it


def test_a_second_press_that_has_seen_it_goes_through(fake, stop, press):
    in_notion(fake, stop, "XYZ-9")
    now = press(confirmation="ABC-1", opened="").json()["detail"]["confirmation"]
    assert press(confirmation="ABC-1", opened=now).status_code == 200
    assert in_notion(fake, stop) == "ABC-1"


def test_one_cleared_in_notion_since_is_said(fake, stop, press):
    answer = press(confirmation="ABC-1", opened="OLD-1")
    assert answer.status_code == 409 and answer.json()["detail"]["confirmation"] == ""
    assert "empty" in answer.json()["detail"]["error"]


@pytest.mark.parametrize("before,typed", [("OLD-1", "ABC-1"), ("OLD-1", ""), ("", " ABC-1 ")])
def test_what_the_form_opened_with_is_replaced(fake, stop, press, before, typed):
    in_notion(fake, stop, before)
    assert press(confirmation=typed, opened=before).status_code == 200
    assert in_notion(fake, stop) == typed.strip()


def test_a_press_after_a_lost_answer_goes_through(fake, stop, press):
    fake.fail("PATCH /pages/", status=502, after_write=True)
    assert press(confirmation="ABC-1", opened="").status_code == 502
    assert press(confirmation="ABC-1", opened="").status_code == 200


def test_a_confirmation_left_out_is_left_alone(fake, stop, press):
    in_notion(fake, stop, "XYZ-9")
    assert press().status_code == 200
    assert in_notion(fake, stop) == "XYZ-9" and held(stop)["Booking"] == "Booked"


def test_a_page_open_since_before_this_still_saves(fake, stop, press):
    in_notion(fake, stop, "XYZ-9")
    assert press(confirmation="ABC-1").status_code == 200


def test_opened_is_text(press):
    assert press(confirmation="ABC-1", opened=5).status_code == 400
