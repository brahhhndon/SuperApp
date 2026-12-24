"""The review of 2026-12-24, trip: a booking an email changed or cancelled is followed by its stop, the alerts and the
calendar; the trip's days and dates; a hotel in another city; prices, deadlines and a trip moved to another place.

Notion is `FakeNotion` (the real client over an in-memory one); the push is a recorder.
"""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from apps.trip import alerts, bookings, calendar_sync, config, creation, discovery, edits, flights, menu, plan, reminders, trips
from apps.trip.tests.test_trip_new_ui import TODAY, client, fake, row, trip  # noqa: F401
from core import mail, mail_extract, push

PARIS = ZoneInfo("Europe/Paris")
# A flight home on the trip's last day: 17:00 at Paris.
HOME = {"airline": "Air France", "flight_number": "AF22", "from": "CDG", "to": "JFK", "departs": "2026-12-04T17:00",
        "departs_utc": "2026-12-04T16:00:00Z", "confirmation": "PNR123", "status": "confirmed"}
EARLIER = dict(HOME, departs="2026-12-04T13:00", departs_utc="2026-12-04T12:00:00Z")
STAY = {"name": "Hotel Example", "address": "1 Rue Exemple, Paris", "check_in": "2026-12-01T15:00",
        "check_out": "2026-12-03", "confirmation": "H-9", "status": "confirmed"}


def item(kind, fields, source="jsonld", message_id="m1", received="2026-11-01"):
    return mail.Item(message_id, kind, dict(fields), source, "Air France <no-reply@example.com>", "Your trip", received)


def read(kind, fields, message_id="m2", received="2026-11-02", source="jsonld"):
    return bookings.handle(item(kind, fields, source, message_id, received))


@pytest.fixture
def told(monkeypatch, tmp_path):
    monkeypatch.setenv("PUSH_DB_PATH", str(tmp_path / "push.db"))
    sent = []
    monkeypatch.setattr(push, "send", lambda title, body, **kw: sent.append((title, body, kw)) or {"sent": 1})
    monkeypatch.setattr(push, "subscriptions", lambda *a, **k: [{"endpoint": "x"}])
    return sent


@pytest.fixture
def added(trip, client, told):  # noqa: F811
    """The flight home, in the itinerary: its booking."""
    bookings.handle(item("flight", HOME))
    return bookings.add_to_itinerary(bookings.for_trip(trip)[0]["id"])


def stops(trip_id):
    return [s for d in plan.build(TODAY, trip_id=trip_id)["days"] for s in d["stops"]]


def the_stop(trip_id):
    (stop,) = stops(trip_id)
    return stop


def the_booking(trip_id):
    (booking,) = bookings.for_trip(trip_id)
    return booking


def alerts_at(trip_id, told, on, hhmm):
    before = len(told)
    hour, minute = map(int, hhmm.split(":"))
    alerts.run_alerts_for(datetime(on.year, on.month, on.day, hour, minute, tzinfo=PARIS), trip_id)
    return [t for t, _, _ in told[before:]]


LAST = date(2026, 12, 4)


class TestAChangedBooking:
    def test_the_senders_own_data_moves_the_stop_and_tells_him_once(self, trip, added, told):
        assert the_stop(trip)["starts"] == 17 * 60
        read("flight", EARLIER)
        stop = the_stop(trip)
        assert (stop["starts"], stop["time"]) == (13 * 60, "Departs CDG 1:00pm local time")
        assert [(t, b) for t, b, _ in told] == [
            ("Flight AF22 CDG → JFK", "Now departs 1:00pm (was 5:00pm). The itinerary is updated.")]
        assert the_booking(trip)["change"]["state"] == "applied"

    def test_the_same_email_read_again_writes_and_says_nothing(self, trip, added, told, fake):
        read("flight", EARLIER)
        writes, said = fake.made("PATCH /pages"), len(told)
        read("flight", EARLIER)
        assert (fake.made("PATCH /pages"), len(told)) == (writes, said)

    def test_a_cancellation_cancels_the_stop_its_alerts_and_its_event(self, trip, added, told):
        # A cancellation often gives no times.
        read("flight", {"flight_number": "AF22", "from": "CDG", "to": "JFK", "confirmation": "PNR123", "status": "cancelled",
                        "departs": "2026-12-04"})
        assert the_stop(trip)["reservation"]["status"].lower() == "cancelled" and the_stop(trip)["starts"] == 17 * 60
        assert told[-1][1] == "Cancelled. The itinerary is updated."
        assert alerts_at(trip, told, LAST, "16:00") == []
        assert calendar_sync.desired(plan.build(TODAY, trip_id=trip), TODAY, trip) == {}

    def test_the_alert_rings_for_the_new_time_and_not_the_old(self, trip, added, told):
        read("flight", EARLIER)
        assert alerts_at(trip, told, LAST, "16:00") == []
        assert alerts_at(trip, told, LAST, "12:00") == ["In an hour: Flight AF22 CDG → JFK"]

    def test_what_a_model_read_is_offered_and_nothing_moves_until_his_tap(self, trip, added, told, client):  # noqa: F811
        read("flight", EARLIER, source="model")
        booking = the_booking(trip)
        assert the_stop(trip)["starts"] == 17 * 60
        assert booking["change"] == {"text": "Now departs 1:00pm (was 5:00pm)", "state": "offered", "reason": "model",
                                     "cancelled": False}
        assert told[-1][2]["person"] == push.OWNER and "still has it as it was" in told[-1][1]
        assert alerts_at(trip, told, LAST, "16:00") == ["In an hour: Flight AF22 CDG → JFK"]
        said = len(told)
        read("flight", EARLIER, source="model")                                # the same email again
        assert len(told) == said
        r = client.post("/api/trip/bookings/{}/change".format(booking["id"]), json={"apply": True})
        assert r.status_code == 200 and the_stop(trip)["starts"] == 13 * 60

    def test_left_alone_the_stop_stays_and_can_still_follow(self, trip, added, client):  # noqa: F811
        read("flight", EARLIER, source="model")
        where = "/api/trip/bookings/{}/change".format(added["id"])
        assert client.post(where, json={"apply": False}).status_code == 200
        assert the_booking(trip)["change"]["state"] == "left" and the_stop(trip)["starts"] == 17 * 60
        assert client.post(where, json={"apply": True}).status_code == 200
        assert the_stop(trip)["starts"] == 13 * 60
        assert client.post(where, json={"apply": True}).status_code >= 400     # nothing is waiting any more
        assert client.post(where, json={"apply": "yes"}).status_code == 400

    def test_a_time_he_set_on_the_stop_is_never_written_over(self, trip, added, told, client):  # noqa: F811
        edits.edit_stop(the_stop(trip)["id"], clock="16:30")
        read("flight", EARLIER)
        assert the_stop(trip)["starts"] == 16 * 60 + 30
        assert the_booking(trip)["change"]["reason"] == "edited" and the_booking(trip)["change"]["state"] == "offered"
        assert alerts_at(trip, told, LAST, "15:30") == ["In an hour: Flight AF22 CDG → JFK"]        # his time stands
        client.post("/api/trip/bookings/{}/change".format(added["id"]), json={"apply": True})
        assert the_stop(trip)["starts"] == 13 * 60

    def test_a_stop_he_had_already_put_right_is_left_and_he_is_not_told(self, trip, added, told, fake):
        edits.edit_stop(the_stop(trip)["id"], clock="13:00", time="1:00pm, desk 4")
        said = len(told)
        read("flight", EARLIER)
        assert (the_stop(trip)["starts"], the_stop(trip)["time"]) == (13 * 60, "1:00pm, desk 4") and len(told) == said

    def test_a_deleted_stop_is_not_made_again_and_the_booking_is_still_kept(self, trip, added, told, fake):
        fake.update_page(added["stop_id"], in_trash=True)
        pages = fake.made("POST /pages")
        read("flight", EARLIER)
        booking = the_booking(trip)
        assert (booking["state"], booking["stop_id"], booking["change"]) == ("attached", None, None)
        assert booking["fields"]["departs"] == "2026-12-04T13:00"
        assert fake.made("POST /pages") == pages and told == []

    def test_when_notion_refuses_the_alerts_and_the_calendar_follow_the_booking(self, trip, added, told, fake):
        fake.fail("PATCH /pages", status=400, times=9)
        read("flight", EARLIER)
        assert the_stop(trip)["starts"] == 17 * 60 and the_booking(trip)["change"]["reason"] == "notion"
        assert alerts_at(trip, told, LAST, "16:00") == []
        assert alerts_at(trip, told, LAST, "12:00") == ["In an hour: Flight AF22 CDG → JFK"]
        (event,) = calendar_sync.desired(plan.build(TODAY, trip_id=trip), TODAY, trip).values()
        assert event["start"]["dateTime"] == "2026-12-04T13:00:00"

    def test_a_stay_moved_a_day_moves_its_check_in(self, trip, client, told):  # noqa: F811
        bookings.handle(item("lodging", STAY))
        bookings.add_to_itinerary(the_booking(trip)["id"])
        read("lodging", dict(STAY, check_in="2026-12-02T15:00"))
        stop = the_stop(trip)
        assert (stop["date"], stop["starts"]) == ("2026-12-02", 15 * 60)

    def test_an_offer_is_not_shown_to_the_partner(self, trip, added, client, monkeypatch):  # noqa: F811
        read("flight", EARLIER, source="model")
        from core import access
        monkeypatch.setattr(access, "is_partner", lambda *a, **k: True)
        r = client.get("/api/trip/bookings", params={"trip": trip})
        assert r.status_code == 200 and [b["change"] for b in r.json()["bookings"]] == [None]
        assert client.post("/api/trip/bookings/{}/change".format(added["id"]), json={"apply": True}).status_code == 404


class TestARescheduledFlight:
    NEW = dict(HOME, flight_number="AF6", departs="2026-12-04T19:00", departs_utc="2026-12-04T18:00:00Z")

    def tracked(self, trip_id):
        from apps.trip import db
        conn = db.connect()
        try:
            return [f["ident"] for f in flights.tracked(conn, datetime(2026, 12, 3, 12, tzinfo=PARIS),
                                                        {trip_id: plan.build(TODAY, trip_id=trip_id)})]
        finally:
            conn.close()

    def test_the_new_flight_takes_over_the_stop_and_is_the_only_one_tracked(self, trip, added):
        read("flight", self.NEW)
        stop = the_stop(trip)
        assert (stop["name"], stop["starts"]) == ("Flight AF6 CDG → JFK", 19 * 60)
        assert self.tracked(trip) == ["AF6"]

    def test_a_cancelled_flight_is_not_tracked_by_the_name_on_its_stop(self, trip, added):
        assert self.tracked(trip) == ["AF22"]
        read("flight", dict(HOME, status="cancelled"))
        assert self.tracked(trip) == []

    def test_a_cancellation_of_the_old_flight_does_not_retire_the_new_one(self, trip, added):
        read("flight", self.NEW)
        read("flight", dict(HOME, status="cancelled"), message_id="m3", received="2026-11-03")
        live = [b for b in bookings.for_trip(trip) if b["state"] == "added"]
        assert [b["fields"]["flight_number"] for b in live] == ["AF6"]
        assert the_stop(trip)["name"] == "Flight AF6 CDG → JFK"

    def test_one_a_model_read_is_offered_on_the_booking_in_the_itinerary(self, trip, added, client):  # noqa: F811
        read("flight", self.NEW, source="model")
        assert the_stop(trip)["starts"] == 17 * 60
        assert the_booking(trip)["change"]["text"].startswith("Now flight AF6 (was AF22)")
        assert client.post("/api/trip/bookings/{}/change".format(added["id"]), json={"apply": True}).status_code == 200
        assert (the_stop(trip)["name"], the_stop(trip)["starts"]) == ("Flight AF6 CDG → JFK", 19 * 60)
        assert the_booking(trip)["fields"]["flight_number"] == "AF6"


class TestWhatFlightAwareSays:
    def status(self, trip_id, stop_id, **data):
        import json

        from apps.trip import db
        conn = db.connect()
        try:
            conn.execute("INSERT INTO flight_status (key, trip_id, stop_id, ident, departs_at, data_json) VALUES (?,?,?,?,?,?)",
                         ("s:" + stop_id, trip_id, stop_id, "AF22", "2026-12-04T16:00:00Z", json.dumps(
                             {"scheduled_out": "2026-12-04T16:00:00Z", **data})))
            conn.commit()
        finally:
            conn.close()

    def test_a_delayed_flights_alert_is_an_hour_before_it_now_leaves(self, trip, added, told):
        self.status(trip, added["stop_id"], estimated_out="2026-12-04T19:30:00Z")
        assert alerts_at(trip, told, LAST, "16:00") == []
        assert alerts_at(trip, told, LAST, "19:30") == ["In an hour: Flight AF22 CDG → JFK"]

    def test_a_cancelled_flight_has_no_alert(self, trip, added, told):
        self.status(trip, added["stop_id"], cancelled=True)
        assert alerts_at(trip, told, LAST, "16:00") == []


class TestTheTripsDays:
    def test_a_flight_home_the_day_after_the_trip_ends_is_still_the_trip(self, trip, fake, told):
        edits.create_stop("2026-12-05", name="Flight home", kind="Do", clock="10:00", client=fake, trip_id=trip)
        after = date(2026, 12, 5)
        assert trips.active(today=after) == [trip]
        assert plan.build(after, trip_id=trip)["trip"]["end"] == "2026-12-05"
        assert alerts_at(trip, told, after, "09:00") == ["In an hour: Flight home"]
        assert trips.active(today=date(2026, 12, 6)) == []

    def test_a_stop_far_from_the_trips_dates_stretches_nothing(self, trip, fake):
        # Dated before the check on a stop's day existed, or typed in Notion: a year out.
        assert trips.span("2026-12-01", "2026-12-04", ["2026-12-02", "2027-12-02"]) == ("2026-12-01", "2026-12-04")


class TestAHotelSomewhereElse:
    @pytest.mark.parametrize("address,known", [
        ("100 Example Ave, Orlando, Florida, United States", False), ("1 Ocean Dr, Miami, Florida, United States", True)])
    def test_the_same_state_is_not_the_same_city(self, trip, address, known):
        from apps.trip import db
        conn = db.connect()
        try:
            conn.execute("UPDATE trips SET name = 'Winter sun', city = 'Miami, Florida, United States', "
                         "where_ = 'Miami, Florida, United States' WHERE id = ?", (trip,))
            conn.commit()
        finally:
            conn.close()
        bookings.handle(item("lodging", dict(STAY, address=address)))
        assert bool(bookings.for_trip(trip)) is known


class TestAClockWithAZeroOffset:
    def test_a_time_written_plus_zero_is_that_places_clock(self):
        node = {"@type": "LodgingReservation", "reservationNumber": "H1", "checkinTime": "2026-12-01T15:00:00+00:00",
                "checkoutTime": "2026-12-03T11:00:00+00:00", "reservationFor": {"name": "Hotel Example", "address": "London"}}
        ((_, fields),) = mail_extract.from_schema([node])
        assert fields["check_in"][:16] == "2026-12-01T15:00"

    def test_a_flight_stamped_in_utc_is_on_its_airports_clock(self, trip, client, told):  # noqa: F811
        node = {"@type": "FlightReservation", "reservationNumber": "PNR123", "reservationFor": {
            "flightNumber": "22", "airline": {"name": "Air France", "iataCode": "AF"}, "departureAirport": {"iataCode": "CDG"},
            "arrivalAirport": {"iataCode": "JFK"}, "departureTime": "2026-12-04T16:00:00Z"}}
        ((kind, fields),) = mail_extract.from_schema([node])
        bookings.handle(item(kind, fields))
        assert the_booking(trip)["fields"]["departs"] == "2026-12-04T17:00"


class TestDeadlinesAcrossNewYear:
    def due(self, on, notes):
        stop = {"id": "s", "name": "Car", "date": on, "notes": notes, "places": []}
        return [r["date"] for r in reminders.extract(stop, int(on[:4]))]

    def test_early_january_after_a_stop_in_late_december_is_the_next_year(self):
        assert self.due("2026-12-30", "Cancel by Jan 2.") == ["2027-01-02"]

    def test_december_before_a_january_stop_and_months_before_an_autumn_one_are_as_they_were(self):
        assert self.due("2027-01-03", "Cancel by Dec 28.") == ["2026-12-28"]
        assert self.due("2026-11-20", "Cancel by Feb 10.") == ["2026-02-10"]


class TestPricesOnAMenu:
    @pytest.mark.parametrize("written,price", [
        ("12,50 €", 12.5), ("1.200", 1200.0), ("1.234,50", 1234.5), ("$1,234.50", 1234.5), ("5,500", 5500.0), ("85", 85.0),
        ("150.000 ₫", 150000.0), (1250000, 1250000.0), ("1 250", None), ("85-120", None), ("1,2,3", None)])
    def test_a_price_is_read_whichever_way_it_is_written(self, written, price):
        assert menu.tidy([{"original": "Sole", "price": written}])[0]["price"] == price


class TestMovingATrip:
    def test_a_new_place_brings_its_city(self, trip, fake):
        assert config.get(trip).city == "Paris, France"
        creation.update(fake, trip, {"where": "Lyon, France"})
        assert config.get(trip).city == "Lyon, France"
        assert plan.build(TODAY, trip_id=trip)["config"]["map_city"] == "Lyon, France"

    def test_moved_in_notion_too_and_a_city_of_its_own_is_kept_while_the_place_is(self, trip, fake):
        from apps.trip import db
        conn = db.connect()
        try:
            conn.execute("UPDATE trips SET city = 'Paris 4e' WHERE id = ?", (trip,))
            for where, city in (("Paris, France", "Paris 4e"), ("Lyon, France", "Lyon, France")):
                discovery._read_config(conn, {"id": trip, "props": {"Where": where}})
                assert conn.execute("SELECT city FROM trips WHERE id = ?", (trip,)).fetchone()["city"] == city
        finally:
            conn.close()
