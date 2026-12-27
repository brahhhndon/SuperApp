"""The trip in Google Calendar, against a fake Google.

The dates are the itinerary's own, as Notion returned them on 2026-10-16 —
in UTC, so the evening stops are the next day until converted. A calendar
event at 01:00 on Sunday for a Saturday-night ballet is the bug this file
exists to keep out.
"""

import json
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.trip import calendar_sync, sync
from apps.trip import db as trip_db
from apps.trip.routes import api_router

TODAY = date(2026, 10, 16)


class FakeGoogle:
    def __init__(self, authorized=True, fail_on=None):
        self.events = {}
        self.calls = []
        self.authorized = authorized
        self.fail_on = fail_on
        self.next_id = 0

    def insert(self, body):
        if self.fail_on and self.fail_on in body["summary"]:
            raise RuntimeError("403 rateLimitExceeded")
        self.next_id += 1
        event_id = "ev{}".format(self.next_id)
        self.events[event_id] = body
        self.calls.append(("insert", body["summary"]))
        return event_id

    def patch(self, event_id, body):
        self.events[event_id] = body
        self.calls.append(("patch", body["summary"]))

    def delete(self, event_id):
        self.events.pop(event_id, None)
        self.calls.append(("delete", event_id))


@pytest.fixture
def google(monkeypatch):
    g = FakeGoogle()
    monkeypatch.setattr(calendar_sync, "INSERT", g.insert)
    monkeypatch.setattr(calendar_sync, "PATCH", g.patch)
    monkeypatch.setattr(calendar_sync, "DELETE", g.delete)
    monkeypatch.setattr(calendar_sync, "AUTHORIZED", lambda: g.authorized)
    monkeypatch.setattr(calendar_sync.when, "now",
                        lambda trip_id=None: __import__("datetime").datetime(2026, 10, 16, 9, 0))
    return g


STOPS = {
    "ballet": {"Stop": "Ballet Folklórico: Día de Muertos show", "Booking": "Booked", "Order": 4,
               "Time": "19:00", "Address": "Isleta, Lago de Chapultepec, Bosque de Chapultepec I Secc.",
               "Confirmation": "Ticketmaster order #5-10000/MX2", "Cost": "MX$3,466 total",
               "Date": {"start": "2026-11-01T01:00:00.000Z", "end": "2026-11-01T03:00:00.000Z"}},
    "flight": {"Stop": "Flight home: DL 7976", "Booking": "Booked", "Order": 0, "Time": "8:45am",
               "Date": {"start": "2026-11-02T14:45:00.000Z", "end": "2026-11-02T19:56:00.000Z"}},
    "castle": {"Stop": "Chapultepec Castle at opening", "Booking": "No booking needed", "Order": 1,
               "Time": "9:00", "Date": {"start": "2026-10-27T15:00:00.000Z"}},
    "contramar": {"Stop": "Contramar", "Booking": "No booking needed", "Order": 2.5, "Optional": True,
                  "Time": "~12:30 walk-in", "Date": {"start": "2026-10-26T18:30:00.000Z"}},
    "tacos": {"Stop": "Tacos at Taquería Orinoco", "Booking": "No booking needed", "Order": 6,
              "Time": "After", "Date": {"start": "2026-10-30"}},
    "sartoria": {"Stop": "Sartoria", "Booking": "Booked", "Order": 5, "Time": "20:30",
                 "Notes": "Cancel by Sat Oct 31 to avoid the fee.",
                 "Date": {"start": "2026-11-02T02:30:00.000Z", "end": "2026-11-02T04:30:00.000Z"}},
    "gone": {"Stop": "Last week's lunch", "Booking": "Booked", "Order": 1, "Time": "13:00",
             "Date": {"start": "2026-10-10T19:00:00.000Z"}},
}


def seed(stops=STOPS):
    conn = trip_db.connect()
    conn.execute("DELETE FROM pages")
    for pid, props in stops.items():
        conn.execute("INSERT INTO pages (source, id, url, edited, props) VALUES ('itinerary', ?, ?, NULL, ?)",
                     (pid, "https://www.notion.so/" + pid, json.dumps(props, ensure_ascii=False)))
    if not conn.execute("SELECT 1 FROM syncs WHERE ok = 1").fetchone():
        conn.execute("INSERT INTO syncs (finished_at, ok, trip_name, missing_properties) "
                     "VALUES ('2026-10-16T09:00:00Z', 1, 'Mexico City', '[]')")
    conn.commit()
    conn.close()


@pytest.fixture
def trip(tmp_path, monkeypatch):
    monkeypatch.setattr(trip_db, "DB_PATH", str(tmp_path / "trip.db"))
    monkeypatch.setattr(trip_db, "_booted", False)
    trip_db.boot()
    seed()


def by_summary(g):
    return {body["summary"]: body for body in g.events.values()}


class TestWhatGoesIn:
    def test_booked_and_exactly_timed_stops_and_deadlines(self, trip, google):
        calendar_sync.switch(True)
        assert set(by_summary(google)) == {
            "Ballet Folklórico: Día de Muertos show", "Flight home: DL 7976",
            "Chapultepec Castle at opening", "Sartoria", "Deadline: Sartoria"}

    def test_a_canceled_booking_holds_no_slot_though_booking_still_says_booked(self, trip, google):
        """Oct 25: Handshake canceled in Notion's Reservation status, its
        Booking column left at Booked. "Either column says booked" kept it."""
        seed({**STOPS, "handshake": {"Stop": "Handshake speakeasy", "Booking": "Booked",
                                     "Reservation status": "Cancelled", "Order": 9, "Time": "22:30",
                                     "Date": {"start": "2026-10-27T04:30:00.000Z"}}})
        calendar_sync.switch(True)
        assert "Handshake speakeasy" not in by_summary(google)

    def test_the_ballet_is_saturday_at_seven_in_mexico_city(self, trip, google):
        calendar_sync.switch(True)
        ballet = by_summary(google)["Ballet Folklórico: Día de Muertos show"]
        assert ballet["start"] == {"dateTime": "2026-10-31T19:00:00", "timeZone": "America/Mexico_City"}
        assert ballet["end"]["dateTime"] == "2026-10-31T21:00:00"
        assert ballet["location"].startswith("Isleta, Lago de Chapultepec")
        assert "Ticketmaster order #5-10000/MX2" in ballet["description"]
        assert "https://www.notion.so/ballet" in ballet["description"]

    def test_alerts_suit_what_each_one_asks(self, trip, google):
        calendar_sync.switch(True)
        minutes = {s: [o["minutes"] for o in b["reminders"]["overrides"]] for s, b in by_summary(google).items()}
        assert minutes["Flight home: DL 7976"] == [180, 60]
        assert minutes["Sartoria"] == [60, 15]
        assert minutes["Chapultepec Castle at opening"] == [15]
        assert minutes["Deadline: Sartoria"] == [0, 840]

    def test_a_deadline_never_blocks_an_evening(self, trip, google):
        calendar_sync.switch(True)
        deadline = by_summary(google)["Deadline: Sartoria"]
        assert deadline["transparency"] == "transparent"
        assert deadline["start"]["dateTime"] == "2026-10-31T10:00:00"

    def test_every_event_carries_this_apps_tag_and_not_dinings(self, trip, google):
        calendar_sync.switch(True)
        for body in google.events.values():
            private = body["extendedProperties"]["private"]
            assert set(private) == {"superAppTrip"}


class TestKeepingItInStep:
    def test_a_second_run_changes_nothing_and_asks_google_nothing(self, trip, google):
        calendar_sync.switch(True)
        google.calls.clear()
        result = calendar_sync.reconcile(TODAY)
        assert result["message"] == "already up to date"
        assert google.calls == []

    def test_a_time_moved_in_notion_moves_the_event(self, trip, google):
        calendar_sync.switch(True)
        moved = dict(STOPS)
        moved["sartoria"] = {**STOPS["sartoria"],
                             "Date": {"start": "2026-11-02T03:00:00.000Z", "end": "2026-11-02T05:00:00.000Z"}}
        seed(moved)
        google.calls.clear()
        calendar_sync.reconcile(TODAY)
        assert google.calls == [("patch", "Sartoria")]
        assert by_summary(google)["Sartoria"]["start"]["dateTime"] == "2026-11-01T21:00:00"

    def test_a_stop_taken_out_of_notion_comes_out_of_the_calendar(self, trip, google):
        calendar_sync.switch(True)
        seed({k: v for k, v in STOPS.items() if k != "castle"})
        calendar_sync.reconcile(TODAY)
        assert "Chapultepec Castle at opening" not in by_summary(google)

    def test_switching_off_removes_only_what_it_made(self, trip, google):
        google.events["mine"] = {"summary": "Dentist"}
        calendar_sync.switch(True)
        calendar_sync.switch(False)
        assert google.events == {"mine": {"summary": "Dentist"}}
        assert calendar_sync.status()["enabled"] is False

    def test_a_refusal_partway_is_reported_and_retried(self, trip, google):
        google.fail_on = "Sartoria"
        result = calendar_sync.switch(True)
        assert result["ok"] is False
        assert "refused" in calendar_sync.status()["last"]["message"]
        google.fail_on = None
        assert calendar_sync.reconcile(TODAY)["ok"] is True
        assert "Sartoria" in by_summary(google)

    def test_an_event_removed_by_hand_is_written_again_and_stops_nothing(self, trip, google, monkeypatch):
        """One 404 ended the run, so nothing later on that trip was ever updated (review 2026-12-24)."""
        calendar_sync.switch(True)
        gone = next(i for i, b in google.events.items() if b["summary"] == "Sartoria")
        del google.events[gone]

        class Gone(RuntimeError):
            event_gone = True

        def patch(event_id, body):
            if event_id not in google.events:
                raise Gone("not there")
            google.patch(event_id, body)

        monkeypatch.setattr(calendar_sync, "PATCH", patch)
        seed({k: {**v, "Notes": "Changed."} for k, v in STOPS.items()})
        result = calendar_sync.reconcile(TODAY)
        assert result["ok"] is True and (result["created"], result["removed"]) == (0, 1)      # the old deadline
        assert "Changed." in by_summary(google)["Sartoria"]["description"]
        assert "Changed." in by_summary(google)["Flight home: DL 7976"]["description"]

    def test_a_new_write_calendar_takes_the_events_with_it(self, trip, google, monkeypatch):
        calendar_sync.switch(True)
        before = set(google.events)
        off = []
        monkeypatch.setattr(calendar_sync, "DELETE",
                            lambda event_id, calendar=None: off.append((event_id, calendar)) or google.delete(event_id))
        monkeypatch.setattr(calendar_sync, "CALENDAR", lambda: "other")
        assert calendar_sync.reconcile(TODAY)["ok"] is True
        assert {e for e, _ in off} == before and {c for _, c in off} == {"primary"}
        assert len(google.events) == len(before) and not before & set(google.events)
        off.clear()
        assert calendar_sync.reconcile(TODAY)["message"] == "already up to date" and off == []

    def test_after_a_new_sign_in_every_event_is_checked_once(self, trip, google, monkeypatch):
        monkeypatch.setattr(calendar_sync, "CONNECTION", lambda: "first")
        calendar_sync.switch(True)
        google.calls.clear()
        calendar_sync.reconcile(TODAY)
        assert google.calls == []
        monkeypatch.setattr(calendar_sync, "CONNECTION", lambda: "second")
        calendar_sync.reconcile(TODAY)
        assert {c for c, _ in google.calls} == {"patch"} and len(google.calls) == len(google.events)
        google.calls.clear()
        calendar_sync.reconcile(TODAY)
        assert google.calls == []

    def test_two_runs_at_once_write_each_event_once(self, trip, google, monkeypatch):
        import threading
        import time as clock

        conn = trip_db.connect()
        conn.execute("INSERT INTO settings (key, value) VALUES ('calendar_enabled', '1')")
        conn.commit()
        conn.close()

        def slow(body):
            clock.sleep(0.02)
            return google.insert(body)

        monkeypatch.setattr(calendar_sync, "INSERT", slow)
        runs = [threading.Thread(target=calendar_sync.reconcile, args=(TODAY,)) for _ in range(2)]
        for t in runs:
            t.start()
        for t in runs:
            t.join(30)
        assert len(google.events) == len(by_summary(google)) == 5

    def test_a_switch_off_google_refuses_keeps_the_record_and_goes_next_time(self, trip, google, monkeypatch):
        calendar_sync.switch(True)

        def refuse(event_id, calendar=None):
            raise RuntimeError("503")

        monkeypatch.setattr(calendar_sync, "DELETE", refuse)
        assert calendar_sync.switch(False)["ok"] is False
        assert calendar_sync.status()["events"] == 5
        monkeypatch.setattr(calendar_sync, "DELETE", google.delete)
        assert calendar_sync.switch(False)["ok"] is True and google.events == {}

    def test_not_connected_says_where_to_connect(self, trip, google):
        google.authorized = False
        result = calendar_sync.switch(True)
        assert result["ok"] is False
        assert "Date Night" in result["message"]
        assert google.events == {}


def make_private(on=True):
    conn = trip_db.connect()
    conn.execute("UPDATE trips SET private = ?", (1 if on else 0,))
    conn.commit()
    conn.close()


class TestAPrivateTripIsPrivateInTheCalendar:
    """A private trip may be a surprise for the partner; if his calendar is shared with her, its events must show
    her a busy block, not the stop, the address and the confirmation (Google: visibility "private")."""

    def test_every_event_of_a_private_trip_is_private(self, trip, google):
        make_private()
        calendar_sync.switch(True)
        assert google.events and all(b["visibility"] == "private" for b in google.events.values())

    def test_an_ordinary_trip_keeps_the_calendars_default(self, trip, google):
        calendar_sync.switch(True)
        assert all(b["visibility"] == "default" for b in google.events.values())

    def test_events_already_there_are_made_private_on_the_next_sync(self, trip, google):
        calendar_sync.switch(True)
        google.calls.clear()
        make_private()
        calendar_sync.reconcile(TODAY)
        assert {c[0] for c in google.calls} == {"patch"}
        assert len(google.calls) == len(google.events)
        assert all(b["visibility"] == "private" for b in google.events.values())


class TestRefreshSaysWhatChanged:
    def test_changes_are_counted_against_the_previous_snapshot(self, trip):
        conn = trip_db.connect()
        conn.execute("UPDATE pages SET edited = '2026-10-15T10:00:00.000Z'")
        conn.commit()
        rows = {"itinerary": [
            {"id": "ballet", "edited": "2026-10-16T08:00:00.000Z", "props": STOPS["ballet"]},
            {"id": "flight", "edited": "2026-10-15T10:00:00.000Z", "props": STOPS["flight"]},
            {"id": "new", "edited": "2026-10-16T08:00:00.000Z", "props": {"Stop": "Hugo wine bar"}},
        ], "places": []}
        changes = sync._changes(conn, rows)
        conn.close()
        assert changes["itinerary"] == {"added": 1, "changed": 1, "removed": 5}
        assert changes["stops"] == ["Hugo wine bar", "Ballet Folklórico: Día de Muertos show"]


class TestRoutes:
    @pytest.fixture
    def client(self, trip, google):
        app = FastAPI()
        app.include_router(api_router, prefix="/api/trip")
        return TestClient(app)

    @pytest.mark.parametrize("body", [{}, {"enabled": "yes"}, [], {"enabled": None}])
    def test_anything_but_true_or_false_is_refused_not_a_500(self, client, body):
        # A list never reaches the route — FastAPI's own validation answers 422.
        assert client.post("/api/trip/calendar", json=body).status_code in (400, 422)

    def test_on_and_off(self, client, google):
        on = client.post("/api/trip/calendar", json={"enabled": True}).json()
        assert on["enabled"] is True and on["events"] == 5
        off = client.post("/api/trip/calendar", json={"enabled": False}).json()
        assert off["enabled"] is False and off["events"] == 0
