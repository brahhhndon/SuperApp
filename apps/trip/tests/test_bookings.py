"""Flights and stays from confirmation emails (bookings.py): schema.org markup on one trip's dates is on that
trip's Bookings, the model's reading and anything matching no one trip waits in the Unfiled tray, and Notion
is written only when the owner presses Add to the itinerary, through edits.py."""

from __future__ import annotations

import json

import pytest

from apps.trip import bookings, edits
from apps.trip.tests.test_trip_list import add, conn  # noqa: F401
from core import mail, mail_extract

L = "aaaaaaaa-0000-0000-0000-00000000000a"     # Lisbon, Dec 1-8
K = "aaaaaaaa-0000-0000-0000-00000000000b"     # Kyoto, Dec 5-12 (overlaps Lisbon)

FLIGHT = {"airline": "TAP", "flight_number": "TP202", "from": "JFK", "to": "LIS", "departs": "2026-11-30T19:00",
          "confirmation": "ABC123", "passenger": "A Rivera", "status": "confirmed",
          "departs_utc": "2026-12-01T00:00:00Z"}
STAY = {"name": "Memmo Alfama", "address": "Travessa, Lisbon", "check_in": "2026-12-06", "check_out": "2026-12-08",
        "confirmation": "H-9", "status": "confirmed"}


def item(kind, fields, source="jsonld", message_id="m1"):
    return mail.Item(message_id, kind, dict(fields), source, "TAP <no-reply@flytap.com>", "Your trip", "2026-11-01")


@pytest.fixture
def lisbon(conn):
    add(conn, L, "Lisbon", "2026-12-01", "2026-12-08", city="Lisbon", timezone="Europe/Lisbon")
    return conn


def rows(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM bookings ORDER BY id")]


class TestTheMailConsumer:
    def test_markup_on_one_trips_dates_is_on_that_trips_bookings(self, lisbon):
        # The red-eye out leaves the evening before the trip starts: still the trip's.
        out = bookings.handle(item("flight", FLIGHT))
        assert out.status == "applied" and "Lisbon's Bookings" in out.note
        (row,) = rows(lisbon)
        assert (row["trip_id"], row["state"], row["how"]) == (L, "attached", "dates and place")
        assert bookings.for_trip(L, lisbon)[0]["title"] == "Flight TP202 JFK → LIS"

    def test_registered_for_flights_and_stays(self):
        saved = dict(mail._handlers)
        try:
            bookings.register()
            assert [n for n, _ in mail.handlers("flight")][-1] == "trip"
            assert [n for n, _ in mail.handlers("lodging")][-1] == "trip"
        finally:
            mail._handlers.clear()
            mail._handlers.update(saved)

    def test_no_trip_on_the_dates_is_unfiled_and_asked_again_later(self, conn):
        out = bookings.handle(item("flight", FLIGHT))
        assert out.status == "no_match" and "Unfiled" in out.note
        assert rows(conn)[0]["state"] == "unfiled" and rows(conn)[0]["trip_id"] is None
        # The trip is made after the email: the mail pipeline's retry files it, and it is still one booking.
        add(conn, L, "Lisbon", "2026-12-01", "2026-12-08", timezone="Europe/Lisbon")
        assert bookings.handle(item("flight", FLIGHT)).status == "applied"
        assert [(r["trip_id"], r["state"]) for r in rows(conn)] == [(L, "attached")]

    def test_what_the_model_read_waits_for_him_with_the_trip_it_would_go_on(self, lisbon):
        out = bookings.handle(item("flight", FLIGHT, source="model"))
        assert out.status == "applied" and "Unfiled tray" in out.note
        (row,) = rows(lisbon)
        assert (row["state"], row["trip_id"], row["suggested_trip"]) == ("unfiled", None, L)
        assert bookings.unfiled(lisbon)[0]["model"] is True

    def test_two_trips_on_the_dates_a_stay_names_its_city(self, lisbon):
        add(lisbon, K, "Kyoto", "2026-12-05", "2026-12-12", city="Kyoto")
        assert bookings.handle(item("lodging", STAY)).status == "applied"
        assert rows(lisbon)[0]["trip_id"] == L and rows(lisbon)[0]["how"] == "dates and place"

    def test_two_trips_and_nothing_to_tell_them_apart_is_unfiled_with_a_guess(self, lisbon):
        add(lisbon, K, "Kyoto", "2026-12-05", "2026-12-12", city="Kyoto")
        flight = dict(FLIGHT, departs="2026-12-06T09:00", departs_utc="", to="ZRH", confirmation="Q1")
        assert bookings.handle(item("flight", flight)).status == "no_match"
        row = rows(lisbon)[0]
        assert row["state"] == "unfiled" and row["suggested_trip"] in (L, K)

    def test_a_change_email_updates_the_booking_instead_of_adding_one(self, lisbon):
        bookings.handle(item("flight", FLIGHT, message_id="m1"))
        bookings.handle(item("flight", dict(FLIGHT, arrives="2026-12-01T07:10"), message_id="m2"))
        (row,) = rows(lisbon)
        assert json.loads(row["fields_json"])["arrives"] == "2026-12-01T07:10"

    def test_two_legs_of_one_email_without_a_confirmation_are_two(self, lisbon):
        out_ = dict(FLIGHT, confirmation="")
        back = dict(FLIGHT, confirmation="", flight_number="TP201", **{"from": "LIS", "to": "JFK"},
                    departs="2026-12-08T11:00", departs_utc="")
        bookings.handle(item("flight", out_))
        bookings.handle(item("flight", back))
        bookings.handle(item("flight", out_))          # asked again: still two
        assert [json.loads(r["fields_json"])["flight_number"] for r in rows(lisbon)] == ["TP202", "TP201"]

    def test_what_he_filed_stays_where_he_put_it(self, lisbon):
        bookings.handle(item("flight", FLIGHT))
        booking_id = rows(lisbon)[0]["id"]
        bookings.file(booking_id, None)
        assert bookings.handle(item("flight", FLIGHT)).status == "applied"
        assert rows(lisbon)[0]["state"] == "unfiled" and rows(lisbon)[0]["how"] == "owner"


class TestWhatTheMarkupGives:
    def test_a_flights_instant_is_kept_when_the_markup_wrote_its_offset(self):
        node = {"@type": "FlightReservation", "reservationNumber": "ABC123",
                "reservationFor": {"flightNumber": "202", "airline": {"name": "TAP", "iataCode": "TP"},
                                   "departureAirport": {"iataCode": "JFK"}, "arrivalAirport": {"iataCode": "LIS"},
                                   "departureTime": "2026-11-30T19:00:00-05:00"}}
        ((kind, fields),) = mail_extract.from_schema([node])
        assert fields["departs"] == "2026-11-30T19:00" and fields["departs_utc"] == "2026-12-01T00:00:00Z"
        node["reservationFor"]["departureTime"] = "2026-11-30T19:00:00"
        assert "departs_utc" not in mail_extract.from_schema([node])[0][1]


class TestHisPresses:
    def test_add_to_the_itinerary_goes_through_edits_on_the_trips_clock(self, lisbon, monkeypatch):
        bookings.handle(item("flight", FLIGHT))
        booking_id = rows(lisbon)[0]["id"]
        made, booked = [], []
        monkeypatch.setattr(edits, "create_stop", lambda day, **kw: made.append((day, kw)) or {"id": "stop-1"})
        monkeypatch.setattr(edits, "mark_booked", lambda stop_id, conf, client=None: booked.append((stop_id, conf)))
        out = bookings.add_to_itinerary(booking_id)
        ((day, kw),) = made
        # 19:00 in New York is midnight in Lisbon: the stop is on the trip's clock, the Time in the airport's words.
        assert day == "2026-12-01" and kw["clock"] == "00:00" and kw["trip_id"] == L
        assert kw["name"] == "Flight TP202 JFK → LIS" and kw["time"] == "Departs JFK 7:00pm local time"
        assert booked == [("stop-1", "ABC123")]
        assert out["state"] == "added" and out["stop_id"] == "stop-1"
        # A second press does nothing more.
        bookings.add_to_itinerary(booking_id)
        assert len(made) == 1

    def test_a_stop_that_could_not_be_marked_booked_is_finished_by_the_next_press(self, lisbon, monkeypatch):
        """It was said to be added all the same, so pressing again did nothing (review, Dec 24)."""
        bookings.handle(item("flight", FLIGHT))
        booking_id = rows(lisbon)[0]["id"]
        made, booked = [], []
        monkeypatch.setattr(edits, "create_stop", lambda day, **kw: made.append(day) or {"id": "stop-1"})

        def fails(*a, **k):
            raise RuntimeError("Notion is busy")
        monkeypatch.setattr(edits, "mark_booked", fails)
        with pytest.raises(RuntimeError):
            bookings.add_to_itinerary(booking_id)
        assert rows(lisbon)[0]["state"] == "attached"
        monkeypatch.setattr(edits, "mark_booked", lambda stop_id, conf, client=None: booked.append(stop_id))
        assert bookings.add_to_itinerary(booking_id)["state"] == "added"
        assert len(made) == 1 and booked == ["stop-1"]

    def test_without_the_instant_the_airports_clock_is_still_read_in_its_zone(self, lisbon, monkeypatch):
        """The model's reading has no departs_utc: 19:00 is still JFK's 19:00, so the stop is at midnight on
        Lisbon's clock (it was 19:00 on Lisbon's, five hours early)."""
        bookings.handle(item("flight", dict(FLIGHT, departs_utc="")))
        lisbon.execute("UPDATE bookings SET trip_id = ?, state = 'attached'", (L,))
        lisbon.commit()
        made = []
        monkeypatch.setattr(edits, "create_stop", lambda day, **kw: made.append((day, kw)) or {"id": "stop-1"})
        monkeypatch.setattr(edits, "mark_booked", lambda *a, **k: None)
        bookings.add_to_itinerary(rows(lisbon)[0]["id"])
        ((day, kw),) = made
        assert day == "2026-12-01" and kw["clock"] == "00:00"
        assert kw["time"] == "Departs JFK 7:00pm local time"

    def test_nothing_is_added_from_the_tray_or_when_cancelled(self, lisbon, monkeypatch):
        monkeypatch.setattr(edits, "create_stop", lambda *a, **k: pytest.fail("wrote to Notion"))
        bookings.handle(item("flight", FLIGHT, source="model"))
        with pytest.raises(bookings.Refused):
            bookings.add_to_itinerary(rows(lisbon)[0]["id"])
        bookings.handle(item("lodging", dict(STAY, status="cancelled")))
        stay = [r for r in rows(lisbon) if r["kind"] == "lodging"][0]
        with pytest.raises(bookings.Refused):
            bookings.add_to_itinerary(stay["id"])

    def test_a_stay_becomes_its_check_in(self, lisbon, monkeypatch):
        bookings.handle(item("lodging", dict(STAY, check_in="2026-12-06T15:00")))
        made = []
        monkeypatch.setattr(edits, "create_stop", lambda day, **kw: made.append((day, kw)) or {"id": "s2"})
        monkeypatch.setattr(edits, "mark_booked", lambda *a, **k: None)
        bookings.add_to_itinerary(rows(lisbon)[0]["id"])
        ((day, kw),) = made
        assert (day, kw["clock"], kw["name"]) == ("2026-12-06", "15:00", "Check in: Memmo Alfama")
        assert "Check out 2026-12-08" in kw["notes"] and "Travessa, Lisbon" in kw["notes"]

    def test_filing_and_dismissing(self, lisbon):
        bookings.handle(item("flight", FLIGHT, source="model"))
        booking_id = rows(lisbon)[0]["id"]
        assert bookings.file(booking_id, L)["state"] == "attached"
        with pytest.raises(LookupError):
            bookings.file(booking_id, "no-such-trip")
        assert bookings.dismiss(booking_id)["state"] == "dismissed"
        assert bookings.for_trip(L, lisbon) == [] and bookings.unfiled(lisbon) == []


class TestThroughThePipeline:
    """The whole way: a labeled email's JSON-LD, read by core/mail.py, lands on the trip; the same flight read
    by the model waits as the pipeline's draft until he presses Apply, then in the Unfiled tray."""

    HTML = ('<html><script type="application/ld+json">{}</script><p>Your flight</p></html>'.format(json.dumps({
        "@context": "http://schema.org", "@type": "FlightReservation", "reservationNumber": "ABC123",
        "reservationFor": {"@type": "Flight", "flightNumber": "202", "airline": {"name": "TAP", "iataCode": "TP"},
                           "departureAirport": {"iataCode": "JFK"}, "arrivalAirport": {"iataCode": "LIS"},
                           "departureTime": "2026-11-30T19:00:00-05:00"}})))

    @pytest.fixture
    def pipeline(self, lisbon, tmp_path, monkeypatch):
        monkeypatch.setenv("MIRROR_DB_PATH", str(tmp_path / "mirror.db"))
        monkeypatch.setenv("MAIL_RAW_DAYS", "0")
        saved = dict(mail._handlers)
        mail._handlers.clear()
        bookings.register()
        yield lisbon
        mail._handlers.clear()
        mail._handlers.update(saved)

    def test_markup_is_applied_at_once(self, pipeline):
        # Gmail's verdict on a genuine TAP mail: markup applies at once only from a sender it authenticated.
        # Google's MX's Received line above it is what makes it Gmail's (core/mail_extract.py _gmail_verdict).
        auth = [("received", "from mail.flytap.com by mx.google.com with ESMTPS id x1"),
                ("authentication-results",
                 "mx.google.com; dkim=pass header.i=@flytap.com; dmarc=pass header.from=flytap.com")]
        row = mail.ingest({"id": "g1", "sender": "TAP <no-reply@flytap.com>", "subject": "Your booking",
                           "html": self.HTML, "text": "", "auth": auth})
        assert row["status"] == "applied" and "Lisbon's Bookings" in row["result"]
        assert bookings.for_trip(L, pipeline)[0]["fields"]["departs_utc"] == "2026-12-01T00:00:00Z"

    def test_the_models_reading_waits_for_apply_then_for_filing(self, pipeline):
        def ask(prompt):
            return [{"kind": "flight", "fields": {"flight_number": "TP202", "from": "JFK", "to": "LIS",
                                                   "departs": "2026-11-30T19:00"}}]
        row = mail.ingest({"id": "g2", "sender": "a@b.com", "subject": "Trip", "html": "", "text": "TP202 JFK"}, ask)
        assert row["status"] == "draft" and rows(pipeline) == []
        assert mail.apply_draft("g2")["status"] == "applied"
        assert bookings.unfiled(pipeline)[0]["suggested_trip"] == L
