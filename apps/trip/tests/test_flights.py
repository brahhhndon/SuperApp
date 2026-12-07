"""Flight status (flights.py): off without a key, asked about sparingly (24, 6, 3 hours out, then every 30
minutes), with max_pages=1 and the x-apikey header, inside a monthly budget; a gate, a delay or a cancellation is
told once, to the owner alone for a private trip; a delay moves the flight's calendar event. AeroAPI is a
MockTransport: no test reaches FlightAware."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest

from apps.trip import calendar_sync, flights
from apps.trip.tests.test_trip_list import add, conn  # noqa: F401
from core import push

L = "aaaaaaaa-0000-0000-0000-00000000000a"
DEPARTS = datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)      # TP202 JFK 19:00 New York


@pytest.fixture
def lisbon(conn):
    add(conn, L, "Lisbon", "2026-12-01", "2026-12-08", timezone="Europe/Lisbon")
    conn.execute("INSERT INTO bookings (message_id, kind, natural, fields_json, source, trip_id, state, stop_id) "
                 "VALUES ('m1', 'flight', 'n1', ?, 'jsonld', ?, 'added', 'stop-tp')",
                 (json.dumps({"flight_number": "TP202", "from": "JFK", "to": "LIS", "departs": "2026-11-30T19:00",
                              "departs_utc": "2026-12-01T00:00:00Z"}), L))
    conn.commit()
    return conn


@pytest.fixture
def keyed(monkeypatch):
    monkeypatch.setenv("AEROAPI_KEY", "test-key")


@pytest.fixture
def told(monkeypatch):
    sent = []
    monkeypatch.setattr(push, "send", lambda title, body, **kw: sent.append((title, body, kw)) or {"sent": 1})
    return sent


def answer(**over):
    flight = {"ident": "TAP202", "fa_flight_id": "TAP202-1", "status": "Scheduled", "cancelled": False,
              "diverted": False, "gate_origin": None, "terminal_origin": "1",
              "scheduled_out": "2026-12-01T00:00:00Z", "estimated_out": "2026-12-01T00:00:00Z",
              "origin": {"code_iata": "JFK", "timezone": "America/New_York"},
              "destination": {"code_iata": "LIS"}}
    flight.update(over)
    return {"flights": [flight, dict(flight, scheduled_out="2026-11-30T00:00:00Z", gate_origin="Z9")], "num_pages": 1}


def aero(replies, seen):
    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=replies.pop(0) if len(replies) > 1 else replies[0])
    return httpx.Client(transport=httpx.MockTransport(handler))


class TestOffUntilConfigured:
    def test_no_key_asks_nothing_and_says_so(self, lisbon, monkeypatch):
        monkeypatch.delenv("AEROAPI_KEY", raising=False)
        assert flights.run_once(DEPARTS - timedelta(hours=3), client=aero([{}], []), plans={}) == "not configured"
        out = flights.for_trip(L)
        assert out["configured"] is False and "AEROAPI_KEY" in out["reason"]


class TestWhenItAsks:
    def test_the_checkpoints(self):
        times = [round((DEPARTS - t).total_seconds() / 60) for t in flights.checkpoints(DEPARTS)]
        assert times == [24 * 60, 6 * 60, 180, 150, 120, 90, 60, 30, 0]

    def test_due_once_per_checkpoint_and_never_past_departure_or_beyond_48_hours(self):
        at = DEPARTS - timedelta(hours=23)
        assert flights.due(DEPARTS, None, at)
        assert not flights.due(DEPARTS, at, at + timedelta(hours=1))           # T-24 asked; T-6 not yet
        assert flights.due(DEPARTS, at, DEPARTS - timedelta(hours=5, minutes=59))
        assert not flights.due(DEPARTS, None, DEPARTS - timedelta(hours=49))
        assert not flights.due(DEPARTS, None, DEPARTS + timedelta(hours=1))
        assert not flights.due(DEPARTS, None, DEPARTS - timedelta(hours=2), polls=flights.MAX_POLLS)

    def test_a_flight_named_in_a_stop_is_tracked_too(self, lisbon):
        plans = {L: {"days": [{"date": "2026-12-08", "stops": [
            {"id": "back", "name": "Flight TP 201 LIS → JFK", "starts": 11 * 60},
            {"id": "lunch", "name": "Lunch at A Cevicheria", "starts": 13 * 60},
            {"id": "stop-tp", "name": "Flight TP202 JFK → LIS", "starts": 0}]}]}}
        found = flights.tracked(lisbon, DEPARTS, plans)
        assert [(f["key"], f["ident"], f["origin"]) for f in found] == [
            ("b:1", "TP202", "JFK"), ("s:back", "TP201", "LIS")]
        # 11:00 on Lisbon's clock.
        assert found[1]["departs"] == datetime(2026, 12, 8, 11, 0, tzinfo=timezone.utc)


    def test_a_bookings_wall_clock_is_the_departure_airports(self, conn, keyed, told):
        """A Lisbon trip's flight out of JFK, written "19:00" with no offset (the model's reading): 19:00 in
        New York, midnight UTC, not 19:00 in Lisbon. Polled at its real checkpoints, and AeroAPI's flight
        is the one picked."""
        add(conn, L, "Lisbon", "2026-12-01", "2026-12-08", timezone="Europe/Lisbon")
        conn.execute("INSERT INTO bookings (message_id, kind, natural, fields_json, source, trip_id, state) "
                     "VALUES ('m1', 'flight', 'n1', ?, 'model', ?, 'attached')",
                     (json.dumps({"flight_number": "TP202", "from": "JFK", "to": "LIS",
                                  "departs": "2026-11-30T19:00"}), L))
        conn.commit()
        (f,) = flights.tracked(conn, DEPARTS - timedelta(days=1), {})
        assert f["departs"] == DEPARTS
        assert flights.pick(answer()["flights"], f["departs"], "JFK")["scheduled_out"] == "2026-12-01T00:00:00Z"
        seen = []
        assert "asked about TP202" in flights.run_once(now=DEPARTS - timedelta(minutes=30),
                                                        client=aero([answer()], seen), plans={})
        assert len(seen) == 1

    def test_an_airport_not_listed_keeps_the_trips_clock(self, conn):
        add(conn, L, "Lisbon", "2026-12-01", "2026-12-08", timezone="Europe/Lisbon")
        assert flights._instant("2026-12-01T10:00", L, "QQQ") == datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
        assert flights._instant("2026-12-01T10:00", L, "jfk") == datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)


class TestAsking:
    def test_the_request_is_one_page_with_the_key_in_its_header(self, lisbon, keyed, told):
        seen = []
        out = flights.run_once(DEPARTS - timedelta(hours=3), client=aero([answer()], seen), plans={})
        assert out.startswith("asked about TP202")
        (req,) = seen
        assert req.url.path == "/aeroapi/flights/TP202" and req.url.host == "aeroapi.flightaware.com"
        assert req.headers["x-apikey"] == "test-key"
        assert req.url.params["max_pages"] == "1" and req.url.params["ident_type"] == "designator"
        # Around the departure, and never past AeroAPI's two days ahead.
        assert (req.url.params["start"], req.url.params["end"]) == ("2026-11-30T12:00:00Z", "2026-12-01T12:00:00Z")
        # The month the call was made in, not the real one (it read the real clock, and failed from Dec 1).
        assert flights.spend(lisbon, DEPARTS - timedelta(hours=3))["spent_cents"] == 0.5
        # Asked at this checkpoint: the next run inside it asks nothing.
        assert flights.run_once(DEPARTS - timedelta(hours=2, minutes=55), client=aero([answer()], seen),
                                plans={}) == "nothing due"
        assert len(seen) == 1 and told == []

    def test_a_gate_and_a_delay_are_told_once(self, lisbon, keyed, told):
        seen = []
        flights.run_once(DEPARTS - timedelta(hours=3), client=aero([answer()], seen), plans={})
        late = answer(gate_origin="B22", estimated_out="2026-12-01T01:40:00Z", status="Delayed")
        flights.run_once(DEPARTS - timedelta(hours=2, minutes=29), client=aero([late], seen), plans={})
        ((title, body, kw),) = told
        assert title == "TP202 JFK → LIS: Delayed 1h 40m: now departs 8:40pm"
        assert body == "Gate B22 (terminal 1)"
        assert kw["person"] is None and kw["kind"] == "trip" and kw["once"].startswith("flight:b:1:")
        out = flights.for_trip(L)["flights"][0]
        assert (out["gate"], out["delay_min"], out["estimated"]) == ("B22", 100, "2026-12-01T01:40:00Z")

    def test_a_private_trips_flight_is_told_to_the_owner_alone(self, lisbon, keyed, told):
        lisbon.execute("UPDATE trips SET private = 1 WHERE id = ?", (L,))
        lisbon.commit()
        flights.run_once(DEPARTS - timedelta(hours=3), client=aero([answer(cancelled=True, status="Cancelled")], []),
                         plans={})
        ((title, _, kw),) = told
        assert title.endswith("Cancelled") and kw["person"] == push.OWNER

    def test_the_monthly_budget_stops_the_polls(self, lisbon, keyed, told):
        flights.set_budget(0)
        seen = []
        out = flights.run_once(DEPARTS - timedelta(hours=3), client=aero([answer()], seen), plans={})
        assert "over this month's budget: TP202" in out and seen == []
        with pytest.raises(ValueError):
            flights.set_budget(-1)

    def test_a_refused_key_turns_the_run_red_and_is_kept(self, lisbon, keyed, told):
        client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(401, json={})))
        with pytest.raises(flights.FlightError, match="401"):
            flights.run_once(DEPARTS - timedelta(hours=3), client=client, plans={})
        assert "401" in flights.for_trip(L)["flights"][0]["error"]


class TestTheCalendarFollows:
    def test_a_delay_moves_the_flights_event_and_its_three_hour_alert(self, lisbon, keyed, told):
        late = answer(estimated_out="2026-12-01T01:40:00Z")
        flights.run_once(DEPARTS - timedelta(hours=3), client=aero([late], []), plans={})
        stop = {"id": "stop-tp", "name": "Flight TP202 JFK → LIS", "date": "2026-12-01", "starts": 0, "ends": 7 * 60,
                "booking": {"status": "booked"}, "places": []}
        plan = {"days": [{"date": "2026-12-01", "stops": [stop]}], "reminders": []}
        event = calendar_sync.desired(plan, date(2026, 11, 30), L)["stop:stop-tp"]
        assert event["start"] == {"dateTime": "2026-12-01T01:40:00", "timeZone": "Europe/Lisbon"}
        assert event["end"]["dateTime"] == "2026-12-01T08:40:00"
        assert event["summary"] == "Flight TP202 JFK → LIS (now 01:40)"
        assert [o["minutes"] for o in event["reminders"]["overrides"]] == [180, 60]
        # Without an estimate the event is where the plan says.
        lisbon.execute("DELETE FROM flight_status")
        lisbon.commit()
        assert calendar_sync.desired(plan, date(2026, 11, 30), L)["stop:stop-tp"]["start"]["dateTime"] == \
            "2026-12-01T00:00:00"
