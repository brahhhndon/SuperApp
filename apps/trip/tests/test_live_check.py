"""Check now on a trip place: one question to the booking platform, the
answer written to the place's "Last check" in Notion.

The platform is replaced by a fake `availability.check` (the reader itself is
tested in tests/test_availability.py), and Notion by the recording fake from
test_edits — what is under test is the route's rules and what Notion is sent.
"""

from datetime import date, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.trip import edits, plan, when
from apps.trip.routes import api_router
from apps.trip.tests.test_edits import FakeNotion, client, snapshot, trip  # noqa: F401  (fixture)
from core import availability as av

LINK = "https://www.opentable.com/r/contramar-ciudad-de-mexico"
NOW = datetime(2026, 10, 24, 15, 5, tzinfo=when.zone())


@pytest.fixture
def http(trip, monkeypatch):  # noqa: F811
    from apps.trip import db as trip_db
    import json

    conn = trip_db.connect()
    conn.execute("UPDATE pages SET props = ? WHERE id = 'place-contramar'",
                 (json.dumps({"Name": "Contramar", "Type": "Restaurants", "Booking link": LINK}),))
    conn.commit()
    conn.close()
    fake = FakeNotion()
    monkeypatch.setattr(edits, "Client", lambda: client(fake))
    monkeypatch.setattr(when, "now", lambda trip_id=None: NOW)
    asked = []

    def answer(url, day, party=2, http=None, venue_id=None):
        asked.append((url, day, party))
        return av.Result(platform="opentable", day=day, party=party,
                         slots=[av.Slot("13:30"), av.Slot("14:00", "Terrace")], venue="Contramar")

    monkeypatch.setattr(av, "check", answer)
    app = FastAPI()
    app.include_router(api_router, prefix="/api/trip")
    return TestClient(app), fake, asked


class TestCheckNow:
    def test_the_answer_and_what_notion_is_sent(self, http):
        api, fake, asked = http
        response = api.post("/api/trip/places/place-contramar/live", json={"date": "2026-10-27", "party": 2})
        assert response.status_code == 200
        body = response.json()
        assert asked == [(LINK, date(2026, 10, 27), 2)]
        assert body["message"] == "Contramar: 1:30pm, 2:00pm"
        assert body["last_check"] == "Tue Oct 27 for 2: 1:30pm, 2:00pm on OpenTable · checked Oct 24, 3:05pm"
        assert body["saved_to_notion"] is True
        assert fake.sent == [("PATCH", "/v1/pages/place-contramar", {"properties": {
            "Last check": {"rich_text": [{"type": "text", "text": {"content": body["last_check"]}}]}}})]
        assert snapshot("places", "place-contramar")["Last check"] == body["last_check"]

    def test_nothing_open_is_an_answer(self, http, monkeypatch):
        api, fake, _ = http
        monkeypatch.setattr(av, "check", lambda url, day, party=2, **_: av.Result(
            platform="opentable", day=day, party=party, slots=[]))
        body = api.post("/api/trip/places/place-contramar/live", json={"date": "2026-10-27", "party": 4}).json()
        assert body["message"] == "Contramar: nothing for 4 that night"
        assert "for 4: nothing on OpenTable" in body["last_check"]

    def test_a_listing_the_platform_wont_book_is_written_as_that(self, http, monkeypatch):
        api, fake, _ = http
        monkeypatch.setattr(av, "check", lambda url, day, party=2, **_: av.Result(
            platform="opentable", day=day, party=party, listed=False,
            note="Not on OpenTable: Not available on OpenTable"))
        body = api.post("/api/trip/places/place-contramar/live", json={"date": "2026-10-28"}).json()
        assert body["listed"] is False
        assert body["last_check"].startswith("Wed Oct 28 for 2: Not on OpenTable: Not available on OpenTable · checked ")
        assert "nothing" not in body["last_check"]
        assert body["message"] == "Contramar isn't bookable on OpenTable: Not on OpenTable: Not available on OpenTable"
        assert fake.sent[0][2]["properties"]["Last check"]["rich_text"][0]["text"]["content"] == body["last_check"]

    def test_notion_down_still_gives_the_answer(self, trip, monkeypatch):  # noqa: F811
        monkeypatch.setattr(edits, "Client", lambda: client(FakeNotion(refuse=403)))
        monkeypatch.setattr(when, "now", lambda trip_id=None: NOW)
        monkeypatch.setattr(av, "check", lambda url, day, party=2, **_: av.Result(
            platform="resy", day=day, party=party, slots=[av.Slot("19:00")]))
        app = FastAPI()
        app.include_router(api_router, prefix="/api/trip")
        body = TestClient(app).post("/api/trip/places/place-contramar/live", json={"date": "2026-10-27"}).json()
        assert body["saved_to_notion"] is False and body["message"] == "Contramar: 7:00pm"

    @pytest.mark.parametrize("body,status", [
        ({"date": "someday"}, 400),
        ({}, 400),
        ({"date": "2026-10-23"}, 400),          # already happened
        ({"date": "2026-10-27", "party": 0}, 400),
        ({"date": "2026-10-27", "party": "2"}, 400),
    ])
    def test_wrong_requests_ask_nobody(self, http, body, status):
        api, fake, asked = http
        assert api.post("/api/trip/places/place-contramar/live", json=body).status_code == status
        assert asked == [] and fake.sent == []

    def test_an_unknown_place_is_404(self, http):
        api, fake, asked = http
        assert api.post("/api/trip/places/nope/live", json={"date": "2026-10-27"}).status_code == 404
        assert asked == []

    def test_the_real_checker_refuses_a_missing_link_as_422(self, trip, monkeypatch):  # noqa: F811
        monkeypatch.setattr(when, "now", lambda trip_id=None: NOW)
        app = FastAPI()
        app.include_router(api_router, prefix="/api/trip")
        response = TestClient(app).post("/api/trip/places/place-bijou/live", json={"date": "2026-10-27"})
        assert response.status_code == 422
        assert response.json()["detail"] == "There is no booking link to check."

    def test_a_platform_failure_is_502(self, http, monkeypatch):
        api, fake, _ = http

        def down(*a, **k):
            raise av.CheckFailed("OpenTable didn't answer in time.")

        monkeypatch.setattr(av, "check", down)
        response = api.post("/api/trip/places/place-contramar/live", json={"date": "2026-10-27"})
        assert response.status_code == 502 and fake.sent == []


class TestPlaceView:
    def test_says_whether_a_place_can_be_checked(self, monkeypatch):
        monkeypatch.delenv("APIFY_TOKEN", raising=False)
        resy = plan.place_view("p", {"Booking link": "https://resy.com/cities/new-york-ny/venues/le-bernardin",
                                     "Last check": "Wed Nov 4 for 2: 22:15"}, None)
        assert resy["live_check"] is True and resy["last_check"] == "Wed Nov 4 for 2: 22:15"
        assert plan.place_view("p", {"Booking link": LINK}, None)["live_check"] is False
        monkeypatch.setenv("APIFY_TOKEN", "x" * 46)
        assert plan.place_view("p", {"Booking link": LINK}, None)["live_check"] is True
        assert plan.place_view("p", {}, None)["live_check"] is False

    def test_carries_what_the_research_pass_checked(self):
        view = plan.place_view("p", {
            "Payment": "Cash only", "Walk-in": "Unknown", "Order this": "Tuna tostadas",
            "Holiday hours": "Closed Nov 2", "Verified": {"start": "2026-10-21", "end": None},
            "Verify notes": "Hours match Google (pujol.com.mx)."}, None)
        assert view["payment"] == "Cash only" and view["walk_in"] is None
        assert view["order_this"] == "Tuna tostadas" and view["holiday_hours"] == "Closed Nov 2"
        assert view["verified"] == "2026-10-21" and view["verify_notes"].startswith("Hours match")
        empty = plan.place_view("p", {}, None)
        assert (empty["payment"], empty["walk_in"], empty["verified"], empty["holiday_hours"]) == (None, None, None, "")
