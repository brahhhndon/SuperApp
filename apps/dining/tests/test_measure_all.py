"""Measure all (2026-11-05): one press reads the Resy calendar of
every place still marked Measure, one after another and paced, and saves
nothing. The list comes back to review; a number saved from it is marked
measured exactly as one from the single Measure button is.
"""

from __future__ import annotations

import threading
import time
from datetime import date, datetime

import pytest

from core import availability, tasks

from app.models import Restaurant
from app.routers import restaurants as router

NOW = datetime(2026, 11, 5, 14, 0)
BASE = "https://resy.com/cities/new-york-ny/venues/measure-all-"


@pytest.fixture()
def places(client, monkeypatch):
    """Three places waiting on Measure, and a Resy whose calendars end on the
    dates in `ends` (an exception there is what that place's check raises)."""
    tasks.reset()
    monkeypatch.setattr(router, "now_local", lambda: NOW)
    monkeypatch.setattr(router, "_measured", {})
    monkeypatch.setattr(router, "MEASURE_ALL_PAUSE", 0)
    ends = {"atoboy": date(2026, 12, 3), "carne-mare": date(2026, 12, 3), "i-sodi": date(2026, 11, 18)}
    asked = []

    def fake(url, today, **_):
        slug = url.rsplit("measure-all-", 1)[-1]
        asked.append(slug)
        found = ends.get(slug, date(2026, 12, 1))
        if isinstance(found, Exception):
            raise found
        return availability.Window(platform="resy", last_day=found, venue_id="1")

    monkeypatch.setattr(availability, "measure_window", fake)
    made = []
    for slug, hour in (("atoboy", 0), ("carne-mare", 0), ("i-sodi", 22)):
        body = {"name": "MA " + slug, "platform": "resy", "booking_url": BASE + slug,
                "drop_type": "rolling", "days_out": 30, "drop_hour": hour}
        made.append(client.post("/api/restaurants", json=body).json())
    yield {"ends": ends, "asked": asked, "made": {m["name"]: m for m in made}}
    deadline = time.monotonic() + 5
    while tasks.running(router.MEASURE_ALL_TASK) and time.monotonic() < deadline:
        time.sleep(0.01)
    for m in made:
        client.delete("/api/restaurants/{}".format(m["id"]))
    tasks.reset()


def finished(client):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        body = client.get("/api/restaurants/measure-all").json()
        if not body["running"]:
            return body
        time.sleep(0.01)
    raise AssertionError("Measure all never finished")


def mine(body):
    return {r["name"]: r for r in body["results"] if r["name"].startswith("MA ")}


def test_one_press_reads_every_place_marked_measure_and_saves_nothing(client, places, db):
    started = client.post("/api/restaurants/measure-all")
    assert started.status_code == 202
    body = finished(client)
    found = mine(body)
    assert set(found) == {"MA atoboy", "MA carne-mare", "MA i-sodi"}
    assert body["done"] == body["total"] and body["stopped"] is None
    assert (found["MA atoboy"]["days_out"], found["MA atoboy"]["measured"]) == (30, 28)
    assert found["MA atoboy"]["message"] == "Resy has tables through Thu Dec 3: 28 days ahead."
    # A 10:00pm release still to come today counts that day, as the single button does.
    assert found["MA i-sodi"]["measured"] == 14 and "hasn't happened yet" in found["MA i-sodi"]["message"]
    row = db.get(Restaurant, places["made"]["MA atoboy"]["id"])
    db.refresh(row)
    assert (row.days_out, row.measured_at) == (30, None)


def test_places_are_read_one_after_another_with_a_pause(client, places, monkeypatch):
    monkeypatch.setattr(router, "MEASURE_ALL_PAUSE", 0.05)
    slept = []
    real = time.sleep
    monkeypatch.setattr(time, "sleep", lambda s: (slept.append(s), real(0)))
    client.post("/api/restaurants/measure-all")
    body = finished(client)
    assert slept.count(0.05) == body["total"] - 1


def test_saving_a_number_from_the_list_marks_it_measured(client, places, db):
    client.post("/api/restaurants/measure-all")
    finished(client)
    atoboy = places["made"]["MA atoboy"]
    saved = client.patch("/api/restaurants/{}".format(atoboy["id"]), json={"days_out": 28}).json()
    assert saved["needs_measure"] is False
    row = db.get(Restaurant, atoboy["id"])
    db.refresh(row)
    assert (row.measured_days_out, row.measured_at) == (28, NOW)


def test_a_second_press_while_it_runs_is_refused(client, places, monkeypatch):
    gate = threading.Event()
    held = availability.measure_window

    def slow(url, today, **kw):
        gate.wait(5)
        return held(url, today, **kw)

    monkeypatch.setattr(availability, "measure_window", slow)
    assert client.post("/api/restaurants/measure-all").status_code == 202
    again = client.post("/api/restaurants/measure-all")
    gate.set()
    assert again.status_code == 409 and "already running" in again.json()["detail"]
    finished(client)


def test_a_place_that_cant_be_read_says_why_and_the_rest_go_on(client, places):
    places["ends"]["carne-mare"] = availability.CannotCheck("That isn't a Resy venue page.")
    client.post("/api/restaurants/measure-all")
    found = mine(finished(client))
    assert found["MA carne-mare"]["ok"] is False and found["MA carne-mare"]["measured"] is None
    assert "Resy venue page" in found["MA carne-mare"]["message"]
    assert found["MA i-sodi"]["ok"] is True


def test_resy_refusing_three_in_a_row_stops_the_run(client, places, monkeypatch):
    def refuse(url, today, **_):
        raise availability.CheckFailed("Resy answered 429.")

    monkeypatch.setattr(availability, "measure_window", refuse)
    client.post("/api/restaurants/measure-all")
    body = finished(client)
    assert body["done"] == 3 and body["total"] >= 3
    assert body["stopped"].startswith("Stopped after 3 places: Resy refused 3 in a row")


def _measure_earlier(db, place_id, days, at):
    row = db.get(Restaurant, place_id)
    row.days_out, row.measured_days_out, row.measured_at = days, days, at
    db.commit()


def test_every_resy_place_reads_the_measured_ones_too_with_their_last_measure(client, places, db):
    """2026-11-05: "what if one is off by a day because of when I
    measured?" Read them all again and set each beside its last measure."""
    earlier = datetime(2026, 11, 5, 9, 30)
    _measure_earlier(db, places["made"]["MA atoboy"]["id"], 28, earlier)       # agrees
    _measure_earlier(db, places["made"]["MA carne-mare"]["id"], 27, earlier)   # a day off
    # The to-measure list no longer has them...
    client.post("/api/restaurants/measure-all")
    assert set(mine(finished(client))) == {"MA i-sodi"}
    # ...and every Resy place does, each with what it measured last time.
    started = client.post("/api/restaurants/measure-all", json={"scope": "resy"})
    assert started.status_code == 202
    body = finished(client)
    found = mine(body)
    assert body["scope"] == "resy" and set(found) == {"MA atoboy", "MA carne-mare", "MA i-sodi"}
    assert (found["MA atoboy"]["before"], found["MA atoboy"]["measured"]) == (28, 28)
    assert found["MA atoboy"]["before_at"] == "2026-11-05T09:30:00"
    assert (found["MA carne-mare"]["before"], found["MA carne-mare"]["measured"]) == (27, 28)
    assert found["MA i-sodi"]["before"] is None


def test_a_measure_that_days_out_no_longer_holds_isnt_carried(client, places, db):
    row = db.get(Restaurant, places["made"]["MA atoboy"]["id"])
    row.measured_days_out, row.measured_at = 28, datetime(2026, 11, 5, 9, 30)   # Days out is still 30
    db.commit()
    client.post("/api/restaurants/measure-all", json={"scope": "resy"})
    assert mine(finished(client))["MA atoboy"]["before"] is None


def test_a_closed_or_monthly_place_is_never_read(client, places, db):
    row = db.get(Restaurant, places["made"]["MA i-sodi"]["id"])
    row.drop_type = "monthly_1"
    db.commit()
    client.post("/api/restaurants/measure-all", json={"scope": "resy"})
    assert "MA i-sodi" not in mine(finished(client))
    assert "i-sodi" not in places["asked"]
