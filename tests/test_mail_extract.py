"""What a confirmation email says (core/mail_extract.py): schema.org first, a
known sender's wording second, the personal model last."""

from __future__ import annotations

import json
import time
from datetime import date

import pytest

from core import mail_extract as mx


@pytest.fixture(autouse=True)
def _new_york(monkeypatch):
    monkeypatch.setenv("TZ", "America/New_York")


def ld(*objects):
    return "".join('<script type="application/ld+json">{}</script>'.format(json.dumps(o)) for o in objects)


RESY_LD = {
    "@context": "http://schema.org", "@type": "FoodEstablishmentReservation",
    "reservationNumber": "RX-12345", "reservationStatus": "http://schema.org/ReservationConfirmed",
    "partySize": 2, "startTime": "2026-11-21T19:30:00-05:00",
    "reservationFor": {"@type": "FoodEstablishment", "name": "Lilia",
                       "address": {"@type": "PostalAddress", "streetAddress": "567 Union Ave"}},
    "provider": {"@type": "Organization", "name": "Resy"},
}


class TestSchemaOrg:
    def test_a_restaurant_reservation(self):
        assert mx.from_schema(mx.jsonld_objects(ld(RESY_LD))) == [("reservation", {
            "restaurant": "Lilia", "date": "2026-11-21", "time": "19:30", "party_size": "2",
            "confirmation": "RX-12345", "status": "confirmed", "platform": "Resy"})]

    def test_a_cancellation_says_so(self):
        cancelled = dict(RESY_LD, reservationStatus="https://schema.org/ReservationCancelled")
        assert mx.from_schema(mx.jsonld_objects(ld(cancelled)))[0][1]["status"] == "cancelled"

    def test_a_time_written_in_utc_is_read_in_new_york(self):
        utc = dict(RESY_LD, startTime="2026-11-22T00:30:00Z")
        found = mx.from_schema(mx.jsonld_objects(ld(utc)))[0][1]
        assert (found["date"], found["time"]) == ("2026-11-21", "19:30")

    def test_two_flight_legs_in_a_graph_are_two_flights(self):
        leg = {"@type": "FlightReservation", "reservationNumber": "ABC123", "underName": {"name": "A Rivera"},
               "reservationFor": {"@type": "Flight", "flightNumber": "100",
                                  "airline": {"@type": "Airline", "name": "Delta", "iataCode": "DL"},
                                  "departureAirport": {"iataCode": "JFK"}, "arrivalAirport": {"iataCode": "LIS"},
                                  "departureTime": "2026-12-01T19:00:00-05:00",
                                  "arrivalTime": "2026-12-02T07:10:00+00:00"}}
        back = json.loads(json.dumps(leg))
        back["reservationFor"].update(flightNumber="DL101", departureAirport={"iataCode": "LIS"},
                                      arrivalAirport={"iataCode": "JFK"})
        found = mx.from_schema(mx.jsonld_objects(ld({"@context": "http://schema.org", "@graph": [leg, back]})))
        assert [f[1]["flight_number"] for f in found] == ["DL100", "DL101"]
        assert found[0][1]["from"] == "JFK" and found[0][1]["to"] == "LIS"
        assert found[0][1]["departs"] == "2026-12-01T19:00" and found[0][1]["passenger"] == "A Rivera"

    def test_a_hotel_stay(self):
        stay = {"@type": "LodgingReservation", "reservationNumber": "H-9",
                "checkinDate": "2026-12-02", "checkoutDate": "2026-12-06",
                "reservationFor": {"@type": "LodgingBusiness", "name": "Memmo Alfama",
                                   "address": {"streetAddress": "Travessa", "addressLocality": "Lisbon"}}}
        assert mx.from_schema(mx.jsonld_objects(ld(stay))) == [("lodging", {
            "name": "Memmo Alfama", "address": "Travessa, Lisbon", "check_in": "2026-12-02",
            "check_out": "2026-12-06", "confirmation": "H-9", "status": "confirmed"})]

    def test_an_order_and_a_parcel(self):
        order = {"@type": "Order", "merchant": {"name": "Fresh Direct"}, "orderNumber": "FD-1",
                 "orderDate": "2026-11-10T08:00:00-05:00", "price": "84.20", "priceCurrency": "USD",
                 "acceptedOffer": [{"itemOffered": {"name": "Eggs"}}, {"itemOffered": {"name": "Milk"}}]}
        parcel = {"@type": "ParcelDelivery", "trackingNumber": "1Z999", "carrier": {"name": "UPS"},
                  "expectedArrivalUntil": "2026-11-12T20:00:00-05:00",
                  "partOfOrder": {"@type": "Order", "orderNumber": "FD-1", "merchant": {"name": "Fresh Direct"}}}
        found = mx.from_schema(mx.jsonld_objects(ld(order, parcel)))
        assert found[0] == ("order", {"event": "order", "merchant": "Fresh Direct", "order_number": "FD-1",
                                      "date": "2026-11-10", "total": "84.20", "currency": "USD",
                                      "items": ["Eggs", "Milk"], "status": "confirmed"})
        assert found[1][1]["tracking_number"] == "1Z999" and found[1][1]["expected"] == "2026-11-12"

    def test_microdata(self):
        html = """
        <div itemscope itemtype="http://schema.org/FoodEstablishmentReservation">
          <meta itemprop="reservationNumber" content="OT-77">
          <link itemprop="reservationStatus" href="http://schema.org/ReservationConfirmed">
          <div itemprop="reservationFor" itemscope itemtype="http://schema.org/FoodEstablishment">
            <span itemprop="name">Le Bernardin</span>
          </div>
          <time itemprop="startTime" datetime="2026-11-27T20:00:00-05:00">Fri 8pm</time>
          <span itemprop="partySize">4</span>
        </div>"""
        assert mx.from_schema(mx.microdata_objects(html)) == [("reservation", {
            "restaurant": "Le Bernardin", "date": "2026-11-27", "time": "20:00", "party_size": "4",
            "confirmation": "OT-77", "status": "confirmed"})]

    def test_broken_json_and_other_types_are_passed_over(self):
        html = '<script type="application/ld+json">{nope</script>' + ld({"@type": "EmailMessage"})
        assert mx.from_schema(mx.jsonld_objects(html)) == []


class TestKnownSenders:
    def test_resy_wording(self):
        text = "Saturday, November 21 at 7:30 PM\nParty of 2\nConfirmation number: ABC123"
        found = mx.from_sender("Resy <notify@resy.com>", "Your reservation at Lilia is confirmed", text,
                               date(2026, 11, 14))
        assert found == [("reservation", {"restaurant": "Lilia", "date": "2026-11-21", "time": "19:30",
                                          "party_size": "2", "confirmation": "ABC123", "status": "confirmed",
                                          "platform": "Resy"})]

    def test_a_date_with_no_year_after_the_email_is_next_year(self):
        found = mx.from_sender("noreply@opentable.com", "Reservation confirmed: Don Angie",
                               "Table for 4 on Sat, Jan 9 at 6:15 pm", date(2026, 12, 20))
        assert found[0][1]["date"] == "2027-01-09" and found[0][1]["time"] == "18:15"
        assert found[0][1]["platform"] == "OpenTable" and found[0][1]["party_size"] == "4"

    def test_resy_without_a_restaurant_or_date_is_nothing(self):
        assert mx.from_sender("notify@resy.com", "Your table is waiting", "See you soon", date(2026, 11, 1)) == []
        assert mx.from_sender("notify@resy.com", "Your reservation at Lilia", "No date here", None) == []

    def test_amazon(self):
        found = mx.from_sender("auto-confirm@amazon.com", 'Ordered: "Kitchen scale" and 2 more items',
                               "Order #112-1234567-7654321\nOrder Total: $1,042.50", date(2026, 11, 3))
        assert found == [("order", {"event": "order", "merchant": "Amazon", "order_number": "112-1234567-7654321",
                                    "date": "2026-11-03", "total": "1042.50", "currency": "USD",
                                    "items": ["Kitchen scale"], "status": "confirmed"})]

    def test_a_lookalike_domain_is_not_resy(self):
        assert mx.from_sender("notify@resy.com.evil.example", "Your reservation at Lilia",
                              "Sat, Nov 21 at 7pm", date(2026, 11, 14)) == []

    def test_anyone_else_is_nobody(self):
        assert mx.from_sender("friend@example.com", "Your reservation at Lilia", "Sat, Nov 21", None) == []


class TestTheModel:
    def test_only_the_named_fields_of_a_known_kind_survive(self):
        reply = [
            {"kind": "reservation", "fields": {"restaurant": "Via Carota", "date": "2026-11-30", "time": "7pm",
                                               "secret": "x"}},
            {"kind": "spaceship", "fields": {"name": "no"}},
            {"kind": "reservation", "fields": {"restaurant": "No date"}},
            {"kind": "reservation", "fields": {"restaurant": "Bad date", "date": "next Tuesday"}},
            "junk",
        ]
        found = mx.from_model("a@b.com", "s", "t", date(2026, 11, 14), lambda prompt: reply)
        assert found == [("reservation", {"restaurant": "Via Carota", "date": "2026-11-30"})]

    def test_the_prompt_carries_the_subject_and_a_bounded_text_and_no_full_address(self):
        seen = []
        mx.from_model("someone.private@example.com", "Booking", "x" * 20000, None,
                      lambda prompt: seen.append(prompt) or [])
        assert "Booking" in seen[0] and "someone.private" not in seen[0]
        assert seen[0].count("x") <= mx.MODEL_TEXT_CHARS + 50

    def test_extract_asks_the_model_only_when_nothing_else_found_anything(self):
        asked = []

        def ask(prompt):
            asked.append(prompt)
            return [{"kind": "order", "fields": {"order_number": "9", "merchant": "Shop"}}]

        assert mx.extract("x@resy.com", "s", ld(RESY_LD), "", None, ask)[0] == "jsonld"
        assert asked == []
        source, found = mx.extract("x@shop.example", "Your order", "<p>Order 9 from Shop</p>", "", None, ask)
        assert source == "model" and found[0][0] == "order" and len(asked) == 1

    def test_no_model_means_nothing_found(self):
        assert mx.extract("x@shop.example", "Hi", "<p>hello</p>", "", None, None) == ("", [])

    def test_a_known_sender_is_named_as_the_source(self):
        source, _ = mx.extract("notify@email.resy.com", "Your reservation at Lilia is confirmed",
                               "", "Sat, Nov 21 at 7:30 PM", date(2026, 11, 14), None)
        assert source == "resy"


def test_html_to_text_drops_scripts_and_styles():
    text = mx.html_to_text("<style>p{}</style><p>One</p><script>var a</script><div>Two&nbsp;three</div>")
    assert text == "One\nTwo three"


class TestGmailsVerdictNeedsGmailsTrace:
    """BRIEF Nov 15: the first mx.google.com Authentication-Results was trusted even in a
    message that never arrived by SMTP, where its maker wrote it."""

    PASS = "mx.google.com; dkim=pass header.i=@resy.com; dmarc=pass header.from=resy.com"
    MX = ("received", "from mail.resy.com (mail.resy.com. [1.2.3.4]) by mx.google.com with ESMTPS id x")
    SEAL = ("arc-seal", "i=1; a=rsa-sha256; t=1700000000; cv=none; d=google.com; s=arc-20240605; b=abc")

    def test_below_googles_mx_received_line_it_is_gmails(self):
        assert mx.verify_sender("notify@resy.com", [self.MX, ("authentication-results", self.PASS)])[0]

    def test_below_gmails_arc_seal_it_is_gmails(self):
        assert mx.verify_sender("notify@resy.com", [self.SEAL, ("authentication-results", self.PASS)])[0]

    def test_with_no_trace_above_it_it_is_not(self):
        assert not mx.verify_sender("notify@resy.com", [("authentication-results", self.PASS)])[0]
        assert not mx.verify_sender("notify@resy.com", [self.PASS])[0]

    def test_a_trace_below_it_is_the_senders_and_counts_for_nothing(self):
        assert not mx.verify_sender("notify@resy.com", [("authentication-results", self.PASS), self.MX])[0]

    def test_someone_elses_seal_or_relay_is_not_googles(self):
        other_seal = ("arc-seal", "i=1; a=rsa-sha256; cv=none; d=evil.example; s=x; b=abc")
        other_mx = ("received", "from x by mx.evil.example with ESMTPS id y")
        for trace in (other_seal, other_mx):
            assert not mx.verify_sender("notify@resy.com", [trace, ("authentication-results", self.PASS)])[0]


class TestAVerdictWrittenFromTheSendersOwnText:
    """Neon review Nov 22 #12: the verdict was split on every ';' and stripped of one
    level of comment, but Gmail copies the envelope sender (quoted local parts may hold
    ';', '(' and ')') and the DKIM i= identity into it. A clause written inside a quoted
    string or a comment is the sender's text, not Gmail's verdict."""

    MX = TestGmailsVerdictNeedsGmailsTrace.MX

    def _trusted(self, verdict):
        return mx.verify_sender("notify@resy.com", [self.MX, ("authentication-results", verdict)])[0]

    @pytest.mark.parametrize("verdict", [
        # A quoted envelope sender that holds a whole fake clause.
        'mx.google.com; spf=pass (google.com: best guess) '
        'smtp.mailfrom="x; dmarc=pass header.from=resy.com ;"@evil.com; dmarc=fail header.from=resy.com',
        # A ')' in the quoted sender closes a one-level comment early.
        'mx.google.com; spf=pass (google.com: domain of "a) ; dmarc=pass header.from=resy.com ; (b"@evil.com '
        'designates 1.2.3.4 as permitted sender) smtp.mailfrom=evil.com; dmarc=fail header.from=resy.com',
        # Nested comments.
        'mx.google.com; spf=pass (x (y) ; dmarc=pass header.from=resy.com ;) smtp.mailfrom=evil.com; '
        'dmarc=fail header.from=resy.com',
        # A DKIM identity the signer chose, holding a fake header.d.
        'mx.google.com; dkim=pass header.i="a header.d=resy.com"@evil.com header.s=s1 header.b=abc; '
        'dmarc=fail header.from=resy.com',
    ])
    def test_a_pass_inside_quotes_or_comments_is_not_gmails(self, verdict):
        assert not self._trusted(verdict)

    def test_a_real_pass_beside_a_quoted_sender_still_counts(self):
        assert self._trusted('mx.google.com; spf=pass (google.com: domain of "a;b"@resy.com) '
                             'smtp.mailfrom="a;b"@resy.com; dkim=pass header.i=@resy.com header.s=s1; '
                             'dmarc=pass (p=REJECT) header.from=resy.com')


class TestTheDateReader:
    """review Nov 15 F11: the month matched inside words and the day ate the year."""

    @pytest.mark.parametrize("text", ["valid through December 2026", "Marriott 12 rewards", "Novelty 3 pack"])
    def test_what_is_not_a_date_is_not_read_as_one(self, text):
        assert mx._day(text, date(2026, 11, 15)) == ""

    @pytest.mark.parametrize("text, want", [
        ("Saturday, November 21, 2026 at 7:30 PM", "2026-11-21"), ("Sat, Nov. 21", "2026-11-21"),
        ("Sept 3rd", "2027-09-03"), ("on Dec 5th 2026", "2026-12-05"), ("June 9", "2027-06-09"),
    ])
    def test_the_ways_bookings_write_dates_still_read(self, text, want):
        assert mx._day(text, date(2026, 11, 15)) == want



class TestTheModelsStructuredAnswer:
    """AI model review, Nov 19, item 7: the reply is constrained to key/value
    pairs (27 keys between the kinds would pass the 24 optional parameters a
    strict schema may have), and read back to the same fields."""

    def test_the_schema_is_strict_valid(self):
        from core import llm

        assert llm.strict_schema_problems([llm.array_schema(mx.MODEL_SCHEMA)]) == []
        assert "departs_utc" not in mx.MODEL_KEYS and "items" in mx.MODEL_KEYS

    def test_pairs_are_read_as_fields_with_items_gathered(self):
        reply = [{"kind": "order", "fields": [
            {"key": "order_number", "value": "123-4567890-1234567"}, {"key": "merchant", "value": "Amazon"},
            {"key": "items", "value": "Kettle"}, {"key": "items", "value": "Filters"}]},
            {"kind": "reservation", "fields": [{"key": "restaurant", "value": "Via Carota"},
                                               {"key": "date", "value": "2026-11-30"}, "junk"]}]
        found = mx.from_model("a@b.com", "s", "t", date(2026, 11, 14), lambda prompt: reply)
        assert found == [("order", {"merchant": "Amazon", "order_number": "123-4567890-1234567",
                                    "items": ["Kettle", "Filters"]}),
                         ("reservation", {"restaurant": "Via Carota", "date": "2026-11-30"})]


@pytest.mark.parametrize("unit", ['<script type="application/ld+json">', "<p itemprop=a itemscope>", "<b></x>", "<", "<!--",
                                  "<p itemprop=a>x"])
def test_a_message_made_of_one_tag_does_not_hold_the_server(unit):
    html = "<div itemscope>" + unit * (3_000_000 // len(unit))
    began = time.process_time()
    mx.extract("a@example.com", "Your reservation", html, "")
    assert time.process_time() - began < 5


def test_structured_data_nested_without_end_is_skipped():
    deep = '{"a": ' * 100_000 + "1" + "}" * 100_000
    good = '{"@type": "FoodEstablishmentReservation", "reservationNumber": "X"}'
    html = "".join('<script type="application/ld+json">%s</script>' % b for b in (deep, good))
    assert [o["reservationNumber"] for o in mx.jsonld_objects(html) if "reservationNumber" in o] == ["X"]
