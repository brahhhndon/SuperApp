"""A surprise night: the calendar and the .ics name nothing ("Busy"), and an
existing hold follows the flag when it changes."""

from datetime import timedelta

import pytest

from app.services import google_calendar
from app.services.booking_window import today_local


@pytest.fixture
def calendar(monkeypatch):
    """Google Calendar, faked: what was inserted and patched."""
    seen = {"inserted": [], "patched": []}

    def insert(db, body):
        seen["inserted"].append(body)
        return "evt-1"

    def patch(db, event_id, body):
        seen["patched"].append((event_id, body))

    monkeypatch.setattr(google_calendar, "insert_event", insert)
    monkeypatch.setattr(google_calendar, "patch_event", patch)
    return seen


@pytest.fixture
def night(client):
    target = (today_local() + timedelta(days=47)).isoformat()
    made = client.post("/api/planned-nights", json={
        "date": target, "custom_name": "Le Bernardin", "notes": "Ask for the corner table", "surprise": True,
    }).json()
    yield made
    client.delete("/api/planned-nights/{}".format(made["id"]))


def test_a_night_keeps_whether_it_is_a_surprise(client, night):
    assert night["surprise"] is True
    assert client.get("/api/planned-nights/{}".format(night["id"])).json()["surprise"] is True
    # Planning over it without saying keeps it a surprise (the card's Plan
    # button never sends the flag: review of 2026-11-15, H3); ending one is
    # an explicit `surprise: false`.
    again = client.post("/api/planned-nights", json={"date": night["date"], "custom_name": "Carbone"}).json()
    assert (again["surprise"], again["custom_name"]) == (True, "Carbone")
    ended = client.post("/api/planned-nights", json={"date": night["date"], "custom_name": "Carbone",
                                                     "surprise": False}).json()
    assert ended["surprise"] is False


def test_planning_another_place_over_it_moves_its_hold_to_busy_only(client, night, calendar):
    """The hold follows the replace: still "Busy" for a surprise kept, its
    own title once the post ends the surprise."""
    client.post("/api/planned-nights/{}/hold".format(night["id"]))
    client.post("/api/planned-nights", json={"date": night["date"], "custom_name": "Carbone"})
    assert calendar["patched"] == []                       # still "Busy": nothing to change
    client.post("/api/planned-nights", json={"date": night["date"], "custom_name": "Carbone", "surprise": False})
    event_id, body = calendar["patched"][-1]
    assert event_id == "evt-1" and body["summary"] == "Date night — Carbone"


def test_its_hold_says_only_busy_and_is_private(client, night, calendar):
    assert client.post("/api/planned-nights/{}/hold".format(night["id"])).status_code == 200
    body = calendar["inserted"][0]
    assert (body["summary"], body["description"], body["visibility"]) == ("Busy", "", "private")
    assert "Bernardin" not in str(body) and "corner" not in str(body)


def test_confirming_it_keeps_the_hold_saying_busy(client, night, calendar):
    client.post("/api/planned-nights/{}/hold".format(night["id"]))
    client.post("/api/planned-nights/{}/confirm".format(night["id"]), json={"reservation_time": "19:30"})
    assert calendar["patched"][-1][1]["summary"] == "Busy"


def test_a_hold_follows_the_flag_both_ways(client, night, calendar):
    client.post("/api/planned-nights/{}/hold".format(night["id"]))
    client.patch("/api/planned-nights/{}".format(night["id"]), json={"surprise": False})
    event_id, body = calendar["patched"][-1]
    assert event_id == "evt-1"
    assert (body["summary"], body["visibility"]) == ("Date night — Le Bernardin", "default")
    client.patch("/api/planned-nights/{}".format(night["id"]), json={"surprise": True})
    assert calendar["patched"][-1][1]["summary"] == "Busy"
    # Unchanged, nothing is sent.
    count = len(calendar["patched"])
    client.patch("/api/planned-nights/{}".format(night["id"]), json={"notes": "x"})
    assert len(calendar["patched"]) == count


def test_the_ics_names_nothing(client, night):
    text = client.get("/api/planned-nights/export.ics").text
    event = text[text.index("BEGIN:VEVENT"):]
    assert "SUMMARY:Busy" in event and "CLASS:PRIVATE" in event
    assert "Bernardin" not in event and "corner" not in event
