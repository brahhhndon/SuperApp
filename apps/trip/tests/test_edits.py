"""Edits from the app, against a fake Notion that records what it is sent.

What is under test is the request Notion would receive — the property shapes
from developers.notion.com — and that the snapshot then holds Notion's reply,
never a version of its own.
"""

import copy
import json

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.trip import calendar_sync, edits, notion
from apps.trip import db as trip_db
from apps.trip.routes import api_router

ITIN = "6e2f0b22-0123-4567-89ab-cdef01234567"
PLACES = "7e3f0c33-0123-4567-89ab-cdef01234567"


class FakeNotion:
    """Answers PATCH /pages and POST /pages the way Notion does: with the page."""

    def __init__(self, refuse=None):
        self.sent = []
        self.refuse = refuse

    def __call__(self, request):
        body = json.loads(request.content or b"{}")
        # Recorded as sent: the reply below is built from its own copy, so
        # building it cannot change what the test reads back.
        self.sent.append((request.method, request.url.path, copy.deepcopy(body)))
        if self.refuse:
            return httpx.Response(self.refuse, json={"code": "restricted_resource",
                                                     "message": "Insufficient permissions for this endpoint."})
        page_id = request.url.path.rsplit("/", 1)[-1] if request.method == "PATCH" else "new-stop"
        properties = {}
        for name, value in (body.get("properties") or {}).items():
            kind = next(iter(value))
            properties[name] = {"id": name, "type": kind, kind: value[kind]}
            if kind in ("rich_text", "title"):
                for part in properties[name][kind]:
                    part["plain_text"] = part["text"]["content"]
        return httpx.Response(200, json={"object": "page", "id": page_id, "url": "https://notion.so/" + page_id,
                                         "last_edited_time": "2026-10-18T12:00:00.000Z", "properties": properties})


@pytest.fixture
def trip(tmp_path, monkeypatch):
    monkeypatch.setattr(trip_db, "DB_PATH", str(tmp_path / "trip.db"))
    monkeypatch.setattr(trip_db, "_booted", False)
    monkeypatch.setenv("NOTION_TOKEN", "secret_test")
    monkeypatch.setenv("TRIP_NOTION_ITINERARY", ITIN)
    monkeypatch.setenv("TRIP_NOTION_PLACES", PLACES)
    trip_db.boot()
    conn = trip_db.connect()
    rows = [
        ("itinerary", "stop-mauro", {"Stop": "Aperitivo at Bar Mauro", "Booking": "To book", "Order": 5,
                                     "Date": {"start": "2026-10-25T00:30:00.000Z"}}),
        ("itinerary", "stop-tacos", {"Stop": "Tacos", "Order": 2, "Date": {"start": "2026-10-27"}}),
        ("itinerary", "stop-rosetta", {"Stop": "Rosetta lunch", "Order": 7,
                                       "Date": {"start": "2026-10-27T20:45:00.000Z"}}),
        ("places", "place-contramar", {"Name": "Contramar", "Type": "Restaurants", "Reserve": True}),
        ("places", "place-bijou", {"Name": "Bijou Drinkery Room", "Type": "Bars & cantinas", "Reserve": False}),
    ]
    for source, pid, props in rows:
        conn.execute("INSERT INTO pages (source, id, url, edited, props) VALUES (?, ?, NULL, NULL, ?)", (source, pid, json.dumps(props)))
    conn.execute("INSERT INTO syncs (finished_at, ok, trip_name, missing_properties) "
                 "VALUES ('2026-10-18T10:00:00Z', 1, 'Mexico City', '[]')")
    conn.commit()
    conn.close()
    followed = []
    monkeypatch.setattr(calendar_sync, "after_sync", lambda trip_id=None: followed.append(True))
    return followed


def client(fake):
    return notion.Client("secret_test", http=httpx.Client(transport=httpx.MockTransport(fake)))


def snapshot(source, pid):
    conn = trip_db.connect()
    row = conn.execute("SELECT props FROM pages WHERE source = ? AND id = ?", (source, pid)).fetchone()
    conn.close()
    return json.loads(row["props"]) if row else None


class TestMarkBooked:
    def test_sends_booked_and_the_confirmation(self, trip):
        fake = FakeNotion()
        edits.mark_booked("stop-mauro", "WhatsApp confirmed, 2 at 6:30pm", client=client(fake))
        assert [method for method, _, _ in fake.sent] == ["GET", "PATCH"]       # read first, for its Undo
        method, path, body = fake.sent[-1]
        assert (method, path) == ("PATCH", "/v1/pages/stop-mauro")
        assert body == {"properties": {
            "Booking": {"select": {"name": "Booked"}},
            "Reservation status": {"select": {"name": "Booked"}},
            "Confirmation": {"rich_text": [{"type": "text", "text": {"content": "WhatsApp confirmed, 2 at 6:30pm"}}]}}}

    def test_the_snapshot_is_notions_reply_and_the_calendar_follows(self, trip):
        edits.mark_booked("stop-mauro", "OK", client=client(FakeNotion()))
        assert snapshot("itinerary", "stop-mauro")["Booking"] == "Booked"
        assert trip == [True]

    def test_a_long_note_goes_in_pieces_notion_accepts(self):
        pieces = edits.text("x" * 4500)
        assert [len(p["text"]["content"]) for p in pieces] == [2000, 2000, 500]


class TestReservationStatus:
    def test_reconfirmed_keeps_booking_booked(self, trip):
        fake = FakeNotion()
        edits.set_reservation("stop-mauro", "Reconfirmed", client=client(fake))
        assert fake.sent[0][2] == {"properties": {"Reservation status": {"select": {"name": "Reconfirmed"}},
                                                  "Booking": {"select": {"name": "Booked"}}}}
        assert snapshot("itinerary", "stop-mauro")["Reservation status"] == "Reconfirmed"

    def test_waitlist_leaves_booking_alone(self, trip):
        fake = FakeNotion()
        edits.set_reservation("stop-mauro", "Waitlist", client=client(fake))
        assert list(fake.sent[0][2]["properties"]) == ["Reservation status"]

    def test_only_notions_options(self, trip):
        with pytest.raises(edits.EditRefused):
            edits.set_reservation("stop-mauro", "Maybe", client=client(FakeNotion()))


class TestEditStop:
    def test_a_clock_time_goes_into_the_date_in_mexico_city(self, trip):
        """Bar Mauro is Saturday the 24th in Mexico City — Sunday in UTC.
        The new time lands on the 24th, written local with the zone named."""
        fake = FakeNotion()
        edits.edit_stop("stop-mauro", clock="19:00", time="~7pm", client=client(fake))
        body = fake.sent[0][2]["properties"]
        assert body["Date"] == {"date": {"start": "2026-10-24T19:00:00", "end": None,
                                         "time_zone": "America/Mexico_City"}}
        assert body["Time"]["rich_text"][0]["text"]["content"] == "~7pm"

    def test_an_empty_clock_leaves_just_the_day(self, trip):
        fake = FakeNotion()
        edits.edit_stop("stop-mauro", clock="", client=client(fake))
        assert fake.sent[0][2]["properties"]["Date"] == {"date": {"start": "2026-10-24", "end": None}}

    def test_notes_alone_touch_nothing_else(self, trip):
        fake = FakeNotion()
        edits.edit_stop("stop-tacos", notes="Al pastor at the counter.", client=client(fake))
        assert list(fake.sent[0][2]["properties"]) == ["Notes"]

    @pytest.mark.parametrize("clock", ["7pm", "25:00", "19:75", "nope"])
    def test_a_time_that_is_not_hh_mm_is_refused_before_notion(self, trip, clock):
        fake = FakeNotion()
        with pytest.raises(edits.EditRefused):
            edits.edit_stop("stop-mauro", clock=clock, client=client(fake))
        assert fake.sent == []


class TestAddStop:
    def test_a_new_row_in_the_itinerary_linked_to_its_place(self, trip):
        fake = FakeNotion()
        edits.add_stop("place-contramar", "2026-10-27", clock="12:30", client=client(fake))
        method, path, body = fake.sent[0]
        assert (method, path) == ("POST", "/v1/pages")
        assert body["parent"] == {"type": "data_source_id", "data_source_id": ITIN}
        p = body["properties"]
        assert p["Stop"]["title"][0]["text"]["content"] == "Contramar"
        assert p["Day"] == {"select": {"name": "Tue Oct 27"}}
        assert p["Place"] == {"relation": [{"id": "place-contramar"}]}
        assert p["Order"] == {"number": 8.0}               # after Rosetta's 7, on its own day
        assert p["Booking"] == {"select": {"name": "To book"}}   # Contramar takes reservations
        assert p["Kind"] == {"select": {"name": "Eat"}}
        assert p["Date"]["date"]["start"] == "2026-10-27T12:30:00"

    def test_a_walk_in_place_is_no_booking_needed(self, trip):
        fake = FakeNotion()
        edits.add_stop("place-bijou", "2026-10-23", client=client(fake))
        p = fake.sent[0][2]["properties"]
        assert p["Booking"] == {"select": {"name": "No booking needed"}}
        assert p["Kind"] == {"select": {"name": "Drink"}}
        assert p["Date"] == {"date": {"start": "2026-10-23", "end": None}}

    def test_only_a_stop_added_here_can_be_taken_back_here(self, trip):
        fake = FakeNotion()
        edits.add_stop("place-bijou", "2026-10-23", client=client(fake))
        edits.remove_added_stop("new-stop", client=client(fake))
        assert fake.sent[-1][2] == {"in_trash": True}
        assert snapshot("itinerary", "new-stop") is None
        with pytest.raises(edits.EditRefused, match="Notion"):
            edits.remove_added_stop("stop-mauro", client=client(fake))


class TestPlaceStatus:
    def test_skip_and_clearing_it(self, trip):
        fake = FakeNotion()
        edits.set_place_status("place-bijou", "Skip", client=client(fake))
        edits.set_place_status("place-bijou", None, client=client(fake))
        assert [b["properties"]["Status"] for _, _, b in fake.sent] == [{"select": {"name": "Skip"}}, {"select": None}]

    def test_only_the_columns_options(self, trip):
        with pytest.raises(edits.EditRefused):
            edits.set_place_status("place-bijou", "Maybe", client=client(FakeNotion()))


class TestRoutes:
    @pytest.fixture
    def http(self, trip, monkeypatch):
        fake = FakeNotion()
        monkeypatch.setattr(edits, "Client", lambda: client(fake))
        app = FastAPI()
        app.include_router(api_router, prefix="/api/trip")
        return TestClient(app), fake

    def test_mark_booked(self, http):
        api, fake = http
        assert api.post("/api/trip/stops/stop-mauro/booked", json={"confirmation": "OK"}).status_code == 200
        assert fake.sent[0][1] == "/v1/pages/stop-mauro"

    @pytest.mark.parametrize("method,path,body", [
        ("post", "/api/trip/stops", {"day": "2026-10-27"}),
        ("post", "/api/trip/stops", {"place_id": "place-bijou", "day": "someday"}),
        ("post", "/api/trip/stops", {"place_id": "nope", "day": "2026-10-27"}),
        ("patch", "/api/trip/stops/stop-mauro", {}),
        ("patch", "/api/trip/stops/stop-mauro", {"clock": 1930}),
        ("post", "/api/trip/places/place-bijou/status", {"status": "Maybe"}),
        ("post", "/api/trip/places/place-bijou/status", {}),
        ("delete", "/api/trip/stops/stop-mauro", None),
        ("post", "/api/trip/stops/stop-mauro/reservation", {"status": "Maybe"}),
        ("post", "/api/trip/stops/stop-mauro/reservation", {}),
        ("post", "/api/trip/stops/nope/reservation", {"status": "Reconfirmed"}),
    ])
    def test_wrong_requests_are_400_and_reach_nothing(self, http, method, path, body):
        api, fake = http
        response = getattr(api, method)(path, json=body) if body is not None else getattr(api, method)(path)
        assert response.status_code == 400
        assert fake.sent == []

    def test_notion_refusing_is_a_502_saying_which_capability(self, trip, monkeypatch):
        monkeypatch.setattr(edits, "Client", lambda: client(FakeNotion(refuse=403)))
        app = FastAPI()
        app.include_router(api_router, prefix="/api/trip")
        response = TestClient(app).post("/api/trip/places/place-bijou/status", json={"status": "Been"})
        assert response.status_code == 502
        assert "Update content" in response.json()["detail"]
