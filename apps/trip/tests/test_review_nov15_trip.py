"""The whole-repo review of 2026-11-15 (review-nov-15/trip.md): one regression test per finding fixed."""

from __future__ import annotations

import dataclasses
import json

import pytest

from apps.trip.tests.test_trip_list import TODAY, add, conn  # noqa: F401
from apps.trip.tests.test_trip_private import O, P, as_partner, both  # noqa: F401


# ── #1: /plan's calendar status lists private trips ──────────────────────────

class TestPlanCalendarForHer:
    def _plan(self, monkeypatch, both):
        from apps.trip import calendar_sync, plan, research, routes, sync

        monkeypatch.setattr(plan, "build", lambda on, trip_id=None: {"trip": trip_id})
        monkeypatch.setattr(sync, "ids_for", lambda conn, trip_id: {"ok": True, "missing": []})
        monkeypatch.setattr(research, "available", lambda: {"ok": True})
        monkeypatch.setattr(research, "status", lambda: {})
        monkeypatch.setattr(calendar_sync, "available", lambda: {"ok": True, "reason": ""})
        both.execute("INSERT INTO settings (key, value) VALUES ('calendar_enabled', '1')")
        both.execute("INSERT INTO settings (key, value) VALUES (?, ?)",
                     (calendar_sync.LAST_PREFIX + P, json.dumps({"ok": False, "count": 12, "message": "refused"})))
        both.commit()
        return routes

    def test_she_is_told_only_whether_it_is_on(self, monkeypatch, both):
        routes = self._plan(monkeypatch, both)
        out = as_partner(lambda: routes._plan_for(None, O))
        assert out["calendar"] == {"enabled": True}
        assert P not in json.dumps(out)

    def test_the_owner_still_gets_every_trip(self, monkeypatch, both):
        routes = self._plan(monkeypatch, both)
        out = routes._plan_for(None, O)
        assert P in out["calendar"]["trips"]


# ── #8: a booking attached to a visible trip on dates alone ─────────────────

PARIS = "cccccccc-0000-0000-0000-00000000000a"


@pytest.fixture
def paris(conn):
    add(conn, PARIS, "Paris", "2026-12-20", "2026-12-30", city="Paris", timezone="Europe/Paris")
    return conn


def _store(conn, kind, fields, received_at=""):
    from apps.trip import bookings

    return bookings.store(conn, message_id="m-" + json.dumps(fields, sort_keys=True), kind=kind, fields=fields,
                          source="jsonld", received_at=received_at)


class TestPlaceAndDatesMustAgree:
    def test_a_stay_elsewhere_inside_the_trips_dates_waits_in_the_tray(self, paris):
        row, outcome = _store(paris, "lodging", {"name": "Hotel Sacher", "address": "Philharmoniker Str. 4, Wien",
                                                  "check_in": "2026-12-24", "check_out": "2026-12-26",
                                                  "confirmation": "V1"})
        assert outcome == "unfiled" and row["trip_id"] is None and row["suggested_trip"] == PARIS

    def test_a_flight_to_somewhere_else_waits_in_the_tray(self, paris):
        row, outcome = _store(paris, "flight", {"flight_number": "OS88", "from": "JFK", "to": "VIE",
                                                 "departs": "2026-12-24T18:00", "confirmation": "V2"})
        assert outcome == "unfiled" and row["trip_id"] is None

    def test_a_flight_to_the_trips_city_and_a_stay_there_attach(self, paris):
        _, flew = _store(paris, "flight", {"flight_number": "AF23", "from": "JFK", "to": "CDG",
                                           "departs": "2026-12-19T22:00", "confirmation": "P1"})
        _, slept = _store(paris, "lodging", {"name": "Le Pavillon", "address": "Rue X, 75007 Paris",
                                             "check_in": "2026-12-20", "check_out": "2026-12-30",
                                             "confirmation": "P2"})
        assert (flew, slept) == ("attached", "attached")


# ── #14: suggested_trip reaches her ──────────────────────────────────────────

class TestHerBookingsCarryNoGuess:
    def test_a_private_trips_id_is_not_in_what_she_is_given(self, both):
        from apps.trip import routes, scope

        both.execute("INSERT INTO bookings (message_id, idx, kind, natural, fields_json, source, state, trip_id, "
                     "suggested_trip, how) VALUES ('m', 0, 'lodging', 'n', '{}', 'jsonld', 'attached', ?, ?, 'owner')",
                     (O, P))
        both.commit()
        with scope.use(O):
            hers = as_partner(routes.trip_bookings)
            his = routes.trip_bookings()
        assert P not in json.dumps(hers)
        assert his["bookings"][0]["suggested_trip"] == P


# ── #2: saving a stop rewrote its Date without the end, and Time and Notes from the phone's copy ──────────

from apps.trip.tests.test_edits import FakeNotion, client, trip  # noqa: E402,F401


def _put(pid, props):
    from apps.trip import db as trip_db

    c = trip_db.connect()
    c.execute("INSERT INTO pages (source, id, url, edited, props) VALUES ('itinerary', ?, NULL, NULL, ?)",
              (pid, json.dumps(props)))
    c.commit()
    c.close()


class TestASaveWritesOnlyWhatChanged:
    def test_notes_on_a_stay_keep_its_range_of_days(self, trip):
        from apps.trip import edits

        _put("stay", {"Stop": "Stay", "Date": {"start": "2026-12-01", "end": "2026-12-05"}, "Notes": "old"})
        fake = FakeNotion()
        edits.edit_stop("stay", clock="", time="", notes="new", client=client(fake))
        assert list(fake.sent[0][2]["properties"]) == ["Notes"]

    def test_an_unchanged_clock_keeps_a_shows_end(self, trip):
        from apps.trip import edits

        _put("show", {"Stop": "Show", "Notes": "a", "Date": {"start": "2026-10-24T19:00:00", "end": "2026-10-24T21:30:00",
                                                           "time_zone": "America/Mexico_City"}})
        fake = FakeNotion()
        edits.edit_stop("show", clock="19:00", notes="b", client=client(fake))
        assert list(fake.sent[0][2]["properties"]) == ["Notes"]

    def test_a_new_time_keeps_the_stops_length(self, trip):
        from apps.trip import edits

        _put("show", {"Stop": "Show", "Date": {"start": "2026-10-24T19:00:00", "end": "2026-10-24T21:30:00",
                                              "time_zone": "America/Mexico_City"}})
        fake = FakeNotion()
        edits.edit_stop("show", clock="20:00", client=client(fake))
        assert fake.sent[0][2]["properties"]["Date"] == {"date": {
            "start": "2026-10-24T20:00:00", "end": "2026-10-24T22:30:00", "time_zone": "America/Mexico_City"}}

    def test_a_late_show_runs_past_midnight(self, trip):
        from apps.trip import edits

        _put("late", {"Stop": "Late", "Date": {"start": "2026-10-24T22:00:00", "end": "2026-10-24T23:30:00",
                                              "time_zone": "America/Mexico_City"}})
        fake = FakeNotion()
        edits.edit_stop("late", clock="23:00", client=client(fake))
        assert fake.sent[0][2]["properties"]["Date"]["date"]["end"] == "2026-10-25T00:30:00"

    def test_a_stop_with_no_date_can_have_its_notes_edited(self, trip):
        from apps.trip import edits

        _put("nodate", {"Stop": "Somewhere", "Day": "Sat Oct 24"})
        fake = FakeNotion()
        edits.edit_stop("nodate", clock="", time="", notes="call first", client=client(fake))
        assert list(fake.sent[0][2]["properties"]) == ["Notes"]

    def test_nothing_changed_writes_nothing(self, trip):
        from apps.trip import edits

        _put("same", {"Stop": "Same", "Time": "Dinner", "Notes": "n", "Date": {"start": "2026-10-24"}})
        fake = FakeNotion()
        out = edits.edit_stop("same", clock="", time="Dinner", notes="n", client=client(fake))
        assert fake.sent == [] and out["id"] == "same"


# ── Flights: #3 repeated states, #4 double tracking, #5 the ident and failures, low #2 an unsent push, #11 ──

from datetime import datetime, timedelta, timezone  # noqa: E402

import httpx  # noqa: E402

from apps.trip.tests.test_flights import DEPARTS, L, aero, answer, keyed, lisbon, told  # noqa: E402,F401


class TestFlights:
    def test_a_state_it_was_in_before_is_told_again(self, lisbon, keyed, told):
        from apps.trip import flights

        flights.run_once(DEPARTS - timedelta(hours=3), client=aero([answer()], []), plans={})
        steps = [("2026-12-01T00:30:00Z", 150), ("2026-12-01T01:30:00Z", 120), ("2026-12-01T00:30:00Z", 90)]
        for est, minutes in steps:
            flights.run_once(DEPARTS - timedelta(minutes=minutes - 1), client=aero([answer(estimated_out=est)], []),
                             plans={})
        assert [t for t, _, _ in told] == ["TP202 JFK → LIS: Delayed 30m: now departs 7:30pm",
                                           "TP202 JFK → LIS: Delayed 1h 30m: now departs 8:30pm",
                                           "TP202 JFK → LIS: Delayed 30m: now departs 7:30pm"]
        assert len({kw["once"] for _, _, kw in told}) == 3

    def test_a_booking_and_a_stop_for_one_flight_are_one(self, lisbon):
        from apps.trip import flights

        lisbon.execute("UPDATE bookings SET stop_id = NULL, state = 'attached'")
        lisbon.commit()
        # 7:00pm at JFK is midnight on Lisbon's clock, the trip's, which is the clock a stop is on.
        plans = {L: {"days": [{"date": "2026-12-01", "stops": [
            {"id": "typed", "name": "Flight TP 202 JFK → LIS", "starts": 0}]}]}}
        found = flights.tracked(lisbon, DEPARTS, plans)
        assert [(f["key"], f["stop_id"]) for f in found] == [("b:1", "typed")]

    @pytest.mark.parametrize("number", ["TP\t202", "AA1/../../history/flights/X", "TP 202?x=1", ""])
    def test_a_flight_number_that_is_not_one_is_never_asked_about(self, lisbon, number):
        from apps.trip import flights

        lisbon.execute("UPDATE bookings SET fields_json = json_set(fields_json, '$.flight_number', ?)", (number,))
        lisbon.commit()
        assert flights.tracked(lisbon, DEPARTS, {}) == []

    def test_an_answer_that_cannot_be_read_is_counted_and_the_next_flight_still_asked(self, lisbon, keyed, told):
        from apps.trip import flights

        lisbon.execute("INSERT INTO bookings (message_id, kind, natural, fields_json, source, trip_id, state) "
                       "VALUES ('m2', 'flight', 'n2', ?, 'jsonld', ?, 'attached')",
                       (json.dumps({"flight_number": "TP204", "from": "JFK", "to": "LIS",
                                    "departs_utc": "2026-12-01T00:00:00Z"}), L))
        lisbon.commit()
        seen = []

        def handler(request):
            seen.append(request.url.path)
            if request.url.path.endswith("TP202"):
                return httpx.Response(200, json={"flights": [], "num_pages": "lots"})
            return httpx.Response(200, json=[1, 2])

        out = flights.run_once(DEPARTS - timedelta(hours=3), client=httpx.Client(transport=httpx.MockTransport(handler)),
                               plans={})
        assert seen == ["/aeroapi/flights/TP202", "/aeroapi/flights/TP204"]
        # The month the calls were made in, not the real one (it read the real clock, and failed from Dec 1).
        assert flights.spend(lisbon, DEPARTS - timedelta(hours=3))["calls"] == 2 and "TP204" in out
        # Kept as polled: the next run inside the checkpoint asks nothing again.
        assert flights.run_once(DEPARTS - timedelta(hours=2, minutes=55),
                                client=httpx.Client(transport=httpx.MockTransport(handler)), plans={}) == "nothing due"

    def test_a_push_that_did_not_go_out_is_told_at_the_next_poll(self, lisbon, keyed, monkeypatch):
        from apps.trip import flights
        from core import push

        replies = [{"sent": 0, "failed": 1}, {"sent": 1}]
        sent = []
        monkeypatch.setattr(push, "send", lambda title, body, **kw: sent.append(title) or replies.pop(0))
        cancelled = answer(cancelled=True, status="Cancelled")
        flights.run_once(DEPARTS - timedelta(hours=3), client=aero([cancelled], []), plans={})
        flights.run_once(DEPARTS - timedelta(hours=2, minutes=29), client=aero([cancelled], []), plans={})
        assert sent == ["TP202 JFK → LIS: Cancelled"] * 2

    def test_an_airport_not_listed_is_found_by_its_own_wall_clock(self, lisbon, keyed, told):
        from apps.trip import flights

        # 11:00 at an airport airports.py does not list (Graz, Europe/Vienna): 10:00 UTC, not 11:00 Lisbon.
        lisbon.execute("UPDATE bookings SET stop_id = NULL, state = 'attached', fields_json = ?",
                       (json.dumps({"flight_number": "OS902", "from": "GRZ", "to": "LIS",
                                    "departs": "2026-12-01T11:00"}),))
        lisbon.commit()
        (f,) = flights.tracked(lisbon, DEPARTS, {})
        assert f["local"] == "2026-12-01T11:00"
        real = {"ident": "AUA902", "scheduled_out": "2026-12-01T10:00:00Z", "estimated_out": "2026-12-01T10:00:00Z",
                "origin": {"code_iata": "GRZ", "timezone": "Europe/Vienna"}, "destination": {"code_iata": "LIS"}}
        other = dict(real, scheduled_out="2026-12-01T13:00:00Z", estimated_out="2026-12-01T13:00:00Z")
        assert flights.pick([other, real], f["departs"], "GRZ", f["local"])["scheduled_out"] == real["scheduled_out"]

    def test_a_city_name_for_the_origin_does_not_refuse_every_flight(self):
        from apps.trip import flights

        cand = answer()["flights"][0]
        assert flights.pick([cand], DEPARTS, "New York") is not None


# ── #6: the Travel Plans watch put a just-made-private trip back ───────────

@pytest.fixture
def fake_trips(tmp_path, monkeypatch):
    from apps.trip.tests import test_trip_create

    return test_trip_create.fake.__wrapped__(tmp_path, monkeypatch)


class TestTheWatchDoesNotUndoTheAppsChange:
    def test_a_trip_made_private_during_a_look_stays_private(self, fake_trips, monkeypatch):
        import copy

        from apps.trip import creation, discovery
        from apps.trip import db as trip_db
        from apps.trip.tests.test_trip_create import REQUEST, TRAVEL_PLANS

        fake = fake_trips
        out = creation.create(fake, dict(REQUEST))
        real_query = fake.query
        done = {}

        def query_then_private(source, filter=None):
            rows = [copy.deepcopy(r) for r in real_query(source, filter)]   # the look's copy, read first
            if source == TRAVEL_PLANS and not done:
                done["yes"] = creation.update(fake, out["id"], {"private": True})   # then "Plan privately"
            return iter(rows)

        monkeypatch.setattr(fake, "query", query_then_private)
        discovery.watch(fake)
        c = trip_db.connect()
        try:
            assert c.execute("SELECT private FROM trips WHERE id = ?", (out["id"],)).fetchone()["private"] == 1
        finally:
            c.close()
        monkeypatch.setattr(fake, "query", real_query)
        discovery.watch(fake)                       # the next look reads Notion's own row: still private
        c = trip_db.connect()
        try:
            assert c.execute("SELECT private FROM trips WHERE id = ?", (out["id"],)).fetchone()["private"] == 1
        finally:
            c.close()


# ── #7: alerts tied to one five-minute window, and none for a stop before 1:00am ─────────────────────────

class TestAlertsCatchUpAndCrossMidnight:
    from datetime import date as _date

    TODAY = _date(2026, 10, 28)

    def _built(self):
        from apps.trip.tests.test_alerts import stop

        return {"days": [{"date": "2026-10-28", "stops": [stop("dinner", "Dinner", 20 * 60, booking={"status": "booked"})]},
                         {"date": "2026-10-29", "stops": [stop("redeye", "Flight AM 2", 10, booking={"status": "booked"})]}],
                "reminders": [{"stop": "Hotel", "stop_id": "h", "date": "2026-10-29", "minute": 30, "kind": "cancel",
                               "task": True, "text": "Cancel by 12:30am"}]}

    def test_a_run_after_a_restart_still_says_the_hour_alert(self):
        from apps.trip import alerts

        # 7:03pm, the first run after a restart at 6:58pm: the hour alert for 8:00pm is said late, not never.
        assert [m["once"] for m in alerts.due(self._built(), self.TODAY, 19 * 60 + 8)] == ["stop:dinner:2026-10-28:60"]

    def test_a_stop_just_after_midnight_has_its_hour_alert_the_evening_before(self):
        from apps.trip import alerts

        found = [m["once"] for m in alerts.due(self._built(), self.TODAY, 23 * 60 + 12)]
        assert "stop:redeye:2026-10-29:60" in found
        assert "deadline:h:2026-10-29:cancel" not in found
        assert "deadline:h:2026-10-29:cancel" in [m["once"] for m in alerts.due(self._built(), self.TODAY, 23 * 60 + 31)]


# ── low #9: the rate and forecast kept per trip, whatever currency or pin they were for ─────────────────

class TestKeptCopiesAnswerTheQuestionAskedNow:
    def test_a_rate_kept_for_another_currency_is_not_used(self, tmp_path, monkeypatch):
        from apps.trip import config, outside
        from apps.trip import db as trip_db
        from apps.trip.tests.test_outside import transport

        monkeypatch.setattr(trip_db, "DB_PATH", str(tmp_path / "trip.db"))
        monkeypatch.setattr(trip_db, "_booted", False)
        trip_db.boot()
        client, calls = transport()
        assert outside.rate(client=client)["base"] == "MXN"
        real = config.get
        monkeypatch.setattr(config, "get", lambda trip_id=None, conn=None: dataclasses.replace(real(trip_id, conn),
                                                                                             currency="EUR"))
        euro, _ = transport(fx={"date": "2026-10-18", "base": "EUR", "quote": "USD", "rate": 1.08})
        assert outside.rate(client=euro)["base"] == "EUR"

    def test_a_forecast_kept_for_another_pin_is_not_used(self, tmp_path, monkeypatch):
        from apps.trip import config, outside
        from apps.trip import db as trip_db
        from apps.trip.tests.test_outside import transport

        monkeypatch.setattr(trip_db, "DB_PATH", str(tmp_path / "trip.db"))
        monkeypatch.setattr(trip_db, "_booted", False)
        trip_db.boot()
        client, calls = transport()
        outside.forecast(client=client)
        outside.forecast(client=client)
        assert calls == ["api.open-meteo.com"]
        real = config.get
        monkeypatch.setattr(config, "get", lambda trip_id=None, conn=None: dataclasses.replace(real(trip_id, conn),
                                                                                             home=(19.0, -99.0)))
        outside.forecast(client=client)
        assert len(calls) == 2


# ── low #10: a rescheduled flight left the old booking attached and tracked ─────────────────────────────

class TestARescheduledFlight:
    def test_the_booking_it_replaces_goes_to_the_tray(self, conn):
        from apps.trip import bookings

        add(conn, "dddddddd-0000-0000-0000-00000000000a", "Mexico", "2026-12-01", "2026-12-08",
            city="Mexico City", timezone="America/Mexico_City")
        first = {"flight_number": "AM401", "from": "JFK", "to": "MEX", "departs": "2026-12-01T07:00",
                 "confirmation": "Q7"}
        old, _ = _store(conn, "flight", first)
        new, outcome = _store(conn, "flight", dict(first, departs="2026-12-02T07:00"))
        back, _ = _store(conn, "flight", dict(first, **{"from": "MEX", "to": "JFK"}, departs="2026-12-08T09:00"))
        assert outcome == "attached"
        listed = [b["id"] for b in bookings.for_trip("dddddddd-0000-0000-0000-00000000000a", conn)]
        assert listed == [new["id"], back["id"]]
        (tray,) = bookings.unfiled(conn)
        assert (tray["id"], tray["how"]) == (old["id"], "replaced")


class TestAnOlderEmailChangesNothing:
    """Read newest first after a gap, a booking's confirmation undid its
    cancellation, and a moved flight was retired for the one it replaced (Dec 23)."""

    TRIP = "dddddddd-0000-0000-0000-00000000000a"
    FIRST = {"flight_number": "AM401", "from": "JFK", "to": "MEX", "departs": "2026-12-01T07:00", "confirmation": "Q7"}

    def trip(self, conn):
        add(conn, self.TRIP, "Mexico", "2026-12-01", "2026-12-08", city="Mexico City", timezone="America/Mexico_City")

    def test_a_canceled_flight_stays_canceled(self, conn):
        from apps.trip import bookings

        self.trip(conn)
        _store(conn, "flight", dict(self.FIRST, status="cancelled"), "2026-11-20T10:00:00Z")
        row, outcome = _store(conn, "flight", dict(self.FIRST, status="confirmed"), "2026-11-10T10:00:00Z")
        assert outcome == "older" and row["cancelled"] is True
        # A later one still says more.
        _, outcome = _store(conn, "flight", dict(self.FIRST, status="confirmed"), "2026-11-21T10:00:00Z")
        assert outcome == "kept" and bookings.for_trip(self.TRIP, conn)[0]["cancelled"] is False

    def test_the_older_of_a_moved_flight_is_the_one_replaced(self, conn):
        from apps.trip import bookings

        self.trip(conn)
        moved, _ = _store(conn, "flight", dict(self.FIRST, departs="2026-12-02T07:00"), "2026-11-20T10:00:00Z")
        old, outcome = _store(conn, "flight", self.FIRST, "2026-11-10T10:00:00Z")
        assert outcome == "older" and old["how"] == "replaced"
        assert [b["id"] for b in bookings.for_trip(self.TRIP, conn)] == [moved["id"]]

    def test_two_flights_filed_before_their_trip_leave_only_the_later_one_on_it(self, conn):
        from apps.trip import bookings

        both = [(self.FIRST, "2026-11-10T10:00:00Z"), (dict(self.FIRST, departs="2026-12-02T07:00"), "2026-11-20T10:00:00Z")]
        for fields, at in both:
            assert _store(conn, "flight", fields, at)[1] == "unfiled"
        self.trip(conn)
        for fields, at in both:                       # core/mail.py's retry, oldest first
            _store(conn, "flight", fields, at)
        assert [b["date"] for b in bookings.for_trip(self.TRIP, conn)] == ["2026-12-02"]


# ── low #12: the Routes cap was read, then written ──────────────────────────

class TestTheRoutesCapIsOneStatement:
    def test_two_legs_asked_at_once_cannot_both_take_the_last_call(self, conn, monkeypatch):
        from apps.trip import transit
        from apps.trip.tests.test_transit import ALFAMA, BELEM, NEXT_DOOR, NOW, google

        monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "test-maps-key")
        conn.execute("INSERT INTO settings (key, value) VALUES (?, '1')", (transit.CAP_KEY,))
        conn.commit()
        # Both requests read the count before either wrote it: each sees 0 of 1 used.
        stale = transit.usage(conn, NOW)
        monkeypatch.setattr(transit, "usage", lambda c, now=None: dict(stale))
        seen = []
        transit.route(ALFAMA, BELEM, depart=NOW, conn=conn, client=google(seen), now=NOW)
        transit.route(ALFAMA, NEXT_DOOR, depart=NOW, conn=conn, client=google(seen), now=NOW)
        assert len(seen) == 1


# ── low #13: a deadline in the December before took the stop's year ─────────────────────────────────────

def test_a_cancel_by_in_the_december_before_a_january_stop_is_that_december():
    from apps.trip import reminders

    found = reminders.extract({"id": "s", "name": "Stay", "date": "2027-01-03", "notes": "Cancel by Dec 28."}, 2027)
    assert [r["date"] for r in found] == ["2026-12-28"]


# ── low #15: "Add to the itinerary" could make two stops; low #11: an unlisted airport's clock ──────────

class TestAddToTheItinerary:
    def _attached(self, conn, fields):
        add(conn, "eeeeeeee-0000-0000-0000-00000000000a", "Lisbon", "2026-12-01", "2026-12-08",
            city="Lisbon", timezone="Europe/Lisbon")
        conn.execute("INSERT INTO bookings (message_id, idx, kind, natural, fields_json, source, state, trip_id) "
                     "VALUES ('m', 0, 'flight', 'n', ?, 'jsonld', 'attached', 'eeeeeeee-0000-0000-0000-00000000000a')",
                     (json.dumps(fields),))
        conn.commit()
        return conn.execute("SELECT id FROM bookings").fetchone()["id"]

    def test_a_second_press_while_the_first_is_in_notion_makes_no_second_stop(self, conn, monkeypatch):
        from apps.trip import bookings, edits

        booking_id = self._attached(conn, {"flight_number": "TP202", "from": "JFK", "to": "LIS",
                                           "departs": "2026-11-30T19:00", "confirmation": "C"})
        made, second = [], {}

        def create(day, **kw):
            made.append(day)
            if len(made) == 1:                          # the second tap arrives while Notion is answering the first
                with pytest.raises(bookings.Refused):
                    bookings.add_to_itinerary(booking_id)
                second["refused"] = True
            return {"id": "stop-{}".format(len(made))}

        monkeypatch.setattr(edits, "create_stop", create)
        monkeypatch.setattr(edits, "mark_booked", lambda *a, **k: None)
        out = bookings.add_to_itinerary(booking_id)
        assert made == ["2026-12-01"] and second == {"refused": True}
        assert out["state"] == "added" and out["stop_id"] == "stop-1"

    def test_a_crash_after_the_stop_was_made_resumes_from_it(self, conn, monkeypatch):
        from apps.trip import bookings, edits

        booking_id = self._attached(conn, {"flight_number": "TP202", "from": "JFK", "to": "LIS",
                                           "departs": "2026-11-30T19:00", "confirmation": "C"})
        # What a crash between Notion's create and the end leaves: the stop kept, the claim long lapsed.
        conn.execute("UPDATE bookings SET stop_id = 'stop-1' WHERE id = ?", (booking_id,))
        conn.execute("INSERT INTO settings (key, value) VALUES (?, '2026-01-01T00:00:00+00:00')",
                     (bookings.ADDING_PREFIX + str(booking_id),))
        conn.commit()
        made, booked = [], []
        monkeypatch.setattr(edits, "create_stop", lambda day, **kw: made.append(day) or {"id": "stop-2"})
        monkeypatch.setattr(edits, "mark_booked", lambda stop_id, conf, client=None: booked.append(stop_id))
        out = bookings.add_to_itinerary(booking_id)
        assert made == [] and booked == ["stop-1"] and out["stop_id"] == "stop-1"

    def test_an_unlisted_airport_gives_the_stop_no_guessed_clock(self, conn, monkeypatch):
        from apps.trip import bookings, edits

        booking_id = self._attached(conn, {"flight_number": "OS902", "from": "GRZ", "to": "LIS",
                                           "departs": "2026-12-01T11:00", "confirmation": "C"})
        made = []
        monkeypatch.setattr(edits, "create_stop", lambda day, **kw: made.append(kw) or {"id": "s"})
        monkeypatch.setattr(edits, "mark_booked", lambda *a, **k: None)
        bookings.add_to_itinerary(booking_id)
        assert made[0]["clock"] is None and made[0]["time"] == "Departs GRZ 11:00am local time"


# ── lower #1: /menu read the whole upload and skipped the AI budget ─────────────────────────────────────

class _Photo:
    content_type = "image/jpeg"

    def __init__(self, data):
        self.data, self.asked = data, []

    async def read(self, size=-1):
        self.asked.append(size)
        return self.data if size is None or size < 0 else self.data[:size]

    async def close(self):
        pass


class TestTheMenuRoute:
    def test_the_upload_is_read_only_to_one_byte_past_the_limit(self, monkeypatch):
        import asyncio

        from fastapi import HTTPException

        from apps.trip import menu, routes

        photo = _Photo(b"x" * (menu.MAX_BYTES + 100))
        with pytest.raises(HTTPException) as caught:
            asyncio.run(routes.read_menu(photo))
        assert caught.value.status_code == 400 and photo.asked == [menu.MAX_BYTES + 1]

    def test_a_spent_budget_is_a_429_and_nothing_is_sent(self, monkeypatch):
        import asyncio

        from fastapi import HTTPException

        from apps.trip import routes
        from core import budget, llm

        called = []
        monkeypatch.setattr(llm, "call_gemini_vision", lambda *a, **k: called.append(1))
        monkeypatch.setattr(budget, "within_budget", lambda key, feature=None, limit=None, shared=True: False)
        with pytest.raises(HTTPException) as caught:
            asyncio.run(routes.read_menu(_Photo(b"\xff\xd8jpeg")))
        assert caught.value.status_code == 429 and called == []


# ── lower #3: logs that grew for good ───────────────────────────────────────

def test_old_rows_nothing_reads_are_pruned_and_the_latest_kept(conn):
    from apps.trip import db as trip_db

    old = "2025-01-01T00:00:00Z"
    conn.execute("INSERT INTO flight_calls (at, month, ident, cents, ok) VALUES (?, '2025-01', 'X1', 0.5, 1)", (old,))
    conn.execute("INSERT INTO transit_cache (key, minutes, meters, fetched_at) VALUES ('k', 5, 100, ?)", (old,))
    for ok in (1, 1, 0):
        conn.execute("INSERT INTO syncs (trip_id, ok, started_at) VALUES ('t', ?, ?)", (ok, old))
    conn.commit()
    out = trip_db.prune(conn)
    assert out == {"flight calls": 1, "transit answers": 1, "syncs": 1}
    assert [r["ok"] for r in conn.execute("SELECT ok FROM syncs WHERE trip_id = 't' ORDER BY id")] == [1, 0]


# ── lower #4: a sync that began before an app edit put its older read back ──────────────────────────────

class TestASyncKeepsWhatTheAppWroteMeanwhile:
    def test_a_stop_added_from_the_app_during_a_sync_stays_on_the_plan(self, tmp_path, monkeypatch):
        from datetime import datetime, timezone

        from apps.trip import db as trip_db
        from apps.trip import sync
        from apps.trip.tests import test_notion_sync as t

        t.configured.__wrapped__(tmp_path, monkeypatch)
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")

        class Meanwhile(t.FakeNotion):
            def __call__(self, request):
                answer = super().__call__(request)
                if request.url.path.endswith("/query") and t.ITIN in request.url.path:
                    c = trip_db.connect()                     # edits._store, while the sync is still reading
                    c.execute("INSERT OR REPLACE INTO pages (source, id, url, edited, props, trip_id) VALUES "
                              "('itinerary', 'new-stop', NULL, ?, '{\"Stop\": \"Added\"}', ?)",
                              (stamp, sync.scope.DEFAULT_TRIP_ID))
                    c.execute("INSERT OR REPLACE INTO pages (source, id, url, edited, props, trip_id) VALUES "
                              "('itinerary', 'gone', NULL, '2026-01-01T00:00:00.000Z', '{}', ?)",
                              (sync.scope.DEFAULT_TRIP_ID,))
                    c.commit()
                    c.close()
                return answer

        sync.run(t.client_for(Meanwhile()))
        c = trip_db.connect()
        try:
            ids = {r["id"] for r in c.execute("SELECT id FROM pages WHERE source = 'itinerary'")}
        finally:
            c.close()
        assert "new-stop" in ids and "gone" not in ids and len(ids) == 5


# ── lower #5: a replayed request id answered another person's trip ──────────────────────────────────────

class TestAReplayedRequestId:
    def test_her_create_with_his_private_trips_request_id_is_told_nothing_of_it(self, fake_trips):
        from apps.trip import creation
        from apps.trip.tests.test_trip_create import REQUEST

        his = creation.create(fake_trips, {**REQUEST, "request_id": "r-1", "private": True})
        with pytest.raises(creation.Invalid) as caught:
            creation.create(fake_trips, {**REQUEST, "name": "Rome", "request_id": "r-1"}, person="partner")
        assert his["id"] not in str(caught.value) and REQUEST["name"] not in str(caught.value)
        # His own tap twice still answers his trip.
        assert creation.create(fake_trips, {**REQUEST, "request_id": "r-1", "private": True})["id"] == his["id"]


# ── low #16: a new stop's day not held to the trip; Order restarting at 1 for added days ─────────────────

class TestDaysOfTheTrip:
    def test_a_stop_far_outside_the_trip_is_refused_before_notion(self, trip):
        from apps.trip import db as trip_db
        from apps.trip import edits, scope

        c = trip_db.connect()
        c.execute("UPDATE trips SET start_date = '2026-10-23', end_date = '2026-11-02' WHERE id = ?",
                  (scope.DEFAULT_TRIP_ID,))
        c.commit()
        c.close()
        fake = FakeNotion()
        with pytest.raises(edits.EditRefused, match="not one of the trip's days"):
            edits.create_stop("2027-10-25", name="Typo", client=client(fake))
        assert fake.sent == []
        edits.create_stop("2026-10-22", name="Flight out", client=client(fake))     # the day before: the flight
        assert len(fake.sent) == 1

    def test_the_apps_day_rows_are_numbered_again_when_the_start_moves_earlier(self):
        from apps.trip import creation

        class Days:
            def __init__(self):
                self.rows = {"d2": ("2026-12-02", 1), "d3": ("2026-12-03", 2)}
                self.orders = {}

            def query(self, source):
                return [{"id": i, "properties": {"Day": {"type": "title", "title": [{"plain_text": "x"}]},
                                                 "Date": {"type": "date", "date": {"start": d}},
                                                 "Order": {"type": "number", "number": o}}}
                        for i, (d, o) in self.rows.items()]

            def create_page(self, source, props):
                self.orders[props["Date"]["date"]["start"]] = props["Order"]["number"]
                return {"id": "new"}

            def update_page(self, page_id, props=None, in_trash=False):
                self.orders[self.rows[page_id][0]] = props["Order"]["number"]

        days = Days()
        state = {"ids": {"databases": {"days": {"data_source_id": "ds"}}},
                 "day_row_ids": {"2026-12-02": "d2", "2026-12-03": "d3"}}
        creation._sync_day_rows(days, state, "2026-12-01", "2026-12-03")
        assert days.orders == {"2026-12-01": 1, "2026-12-02": 2, "2026-12-03": 3}
