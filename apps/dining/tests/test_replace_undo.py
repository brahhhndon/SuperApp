"""Replacing or removing a planned night can be undone (2026-12-28): what the
screen sends back restores the time, and an existing hold follows it."""

from datetime import timedelta

import pytest

from app.services import google_calendar
from app.services.booking_window import today_local


@pytest.fixture
def patched(monkeypatch):
    seen = []
    monkeypatch.setattr(google_calendar, "insert_event", lambda db, body: "evt-1")
    monkeypatch.setattr(google_calendar, "patch_event", lambda db, event_id, body: seen.append(body))
    return seen


@pytest.fixture
def day(client):
    target = (today_local() + timedelta(days=53)).isoformat()
    yield target
    client.delete("/api/planned-nights/by-date/{}".format(target))


def test_undo_of_a_replaced_booking_puts_the_time_and_the_hold_back(client, patched, day):
    night = client.post("/api/planned-nights", json={"date": day, "custom_name": "Don Angie", "notes": "Window"}).json()
    client.post("/api/planned-nights/{}/hold".format(night["id"]))
    booked = client.post("/api/planned-nights/{}/confirm".format(night["id"]), json={"reservation_time": "19:30"}).json()

    over = client.post("/api/planned-nights", json={"date": day, "custom_name": "Rolo's"}).json()
    assert (over["reservation_time"], over["notes"]) == (None, None)
    assert "Rolo's" in patched[-1]["summary"]

    kept = {k: booked[k] for k in ("restaurant_id", "custom_name", "status", "notes", "reservation_time")}
    back = client.patch("/api/planned-nights/{}".format(night["id"]), json=kept).json()
    assert {k: back[k] for k in kept} == kept
    assert patched[-1]["summary"] == "Dinner — Don Angie"
    assert patched[-1]["start"]["dateTime"] == "{}T19:30:00".format(day)


def test_a_removed_booking_comes_back_with_its_time(client, day):
    made = client.post("/api/planned-nights", json={
        "date": day, "custom_name": "Don Angie", "status": "confirmed", "reservation_time": "19:30"})
    assert made.status_code == 201
    assert (made.json()["status"], made.json()["reservation_time"]) == ("confirmed", "19:30")
    bad = client.post("/api/planned-nights", json={"date": day, "custom_name": "X", "reservation_time": "7:30pm"})
    assert bad.status_code == 422


def test_notes_alone_leave_the_calendar_be(client, patched, day):
    night = client.post("/api/planned-nights", json={"date": day, "custom_name": "Don Angie"}).json()
    client.post("/api/planned-nights/{}/hold".format(night["id"]))
    client.patch("/api/planned-nights/{}".format(night["id"]), json={"notes": "Bring the card"})
    assert patched == []


def test_a_table_recorded_over_a_plan_moves_its_hold(client, patched, day):
    night = client.post("/api/planned-nights", json={"date": day, "custom_name": "Don Angie"}).json()
    client.post("/api/planned-nights/{}/hold".format(night["id"]))
    client.post("/api/planned-nights", json={
        "date": day, "custom_name": "Sal's", "status": "confirmed", "reservation_time": "18:15"})
    assert patched[-1]["summary"] == "Dinner — Sal's"
    assert patched[-1]["start"]["dateTime"] == "{}T18:15:00".format(day)


def test_a_time_taken_back_moves_the_hold_to_its_placeholder(client, patched, day):
    """Undo of a time just recorded, and a booked night replaced by one only planned:
    the hold stayed at the old booking's time."""
    night = client.post("/api/planned-nights", json={"date": day, "custom_name": "Don Angie"}).json()
    url = "/api/planned-nights/{}".format(night["id"])
    client.post(url + "/hold")
    client.post(url + "/confirm", json={"reservation_time": "17:45"})
    client.patch(url, json={"status": "planned", "reservation_time": None})
    placeholder = ("{}T19:00:00".format(day), "{}T21:00:00".format(day))
    assert (patched[-1]["start"]["dateTime"], patched[-1]["end"]["dateTime"]) == placeholder

    client.post(url + "/confirm", json={"reservation_time": "17:45"})
    client.post("/api/planned-nights", json={"date": day, "custom_name": "Rolo's"})
    assert patched[-1]["summary"] == "Date night — Rolo's"
    assert (patched[-1]["start"]["dateTime"], patched[-1]["end"]["dateTime"]) == placeholder


def test_a_night_goes_even_when_google_cannot_be_reached(client, patched, day, monkeypatch):
    """What the app sends, without remove_hold: with it, no Google meant no removal."""
    night = client.post("/api/planned-nights", json={"date": day, "custom_name": "Don Angie"}).json()
    client.post("/api/planned-nights/{}/hold".format(night["id"]))

    def unreachable(*args, **kwargs):
        raise google_calendar.GoogleCalendarError("no network")
    monkeypatch.setattr(google_calendar, "delete_hold", unreachable)
    assert client.delete("/api/planned-nights/{}".format(night["id"])).status_code == 204
    assert client.get("/api/planned-nights/{}".format(night["id"])).status_code == 404
