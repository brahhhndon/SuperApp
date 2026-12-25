"""One event as a calendar file, built by the server.

The button used to build this in the browser: an .ics string, a Blob, an object
URL and a synthetic `<a download>` click. Fine on a desktop, close to useless on
a phone — iOS Safari does not reliably honor `download` on a blob: URL, so the
tap showed "Added to your downloads" and often produced neither. The phone
browser is a first-class target here, so the file arrives as a real navigation
to a real response with a real `Content-Disposition`, which iOS then offers to
open in Calendar.

The format itself is `core/ics.py`, shared with dining and tested there against
RFC 5545 — escaping order, the 75-*octet* fold, CRLF endings. What is tested
here is this route's own decisions: which fields become which properties, what
an event with no usable start time turns into, and that a missing date is a
refusal rather than an invented day.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import city as app


@pytest.fixture
def client():
    with TestClient(app.app) as c:
        yield c


def post(client, **fields):
    return client.post("/api/event.ics", data=fields)


def props(body):
    """Unfold, then split into (name, value). Parameters stay on the name, so
    `DTSTART;VALUE=DATE` is its own key — which is the point of testing it."""
    lines = []
    for line in body.split("\r\n")[:-1]:
        if line.startswith(" ") and lines:
            lines[-1] += line[1:]
        else:
            lines.append(line)
    out = {}
    for line in lines:
        if ":" in line:
            name, value = line.split(":", 1)
            out[name] = value
    return out


AN_EVENT = {
    "title": "Sammy Virji",
    "date": "2026-09-12",
    "time": "8:00 PM",
    "venue": "Elsewhere",
    "address": "599 Johnson Ave",
    "url": "https://example.test/e",
    "description": "A night",
    "source": "dice",
    "lineup": "Interplanetary Criminal",
}


class TestItArrivesAsADownload:
    def test_the_response_is_a_calendar_attachment(self, client):
        r = post(client, **AN_EVENT)
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/calendar")
        assert r.headers["content-disposition"].startswith("attachment;")

    def test_the_filename_comes_from_the_title(self, client):
        r = post(client, **AN_EVENT)
        assert 'filename="Sammy-Virji.ics"' in r.headers["content-disposition"]

    def test_a_hostile_title_cannot_shape_the_filename(self, client):
        """The name reaches a header. Anything but alphanumerics collapses to a
        hyphen, so a quote or a newline cannot end the parameter early."""
        r = post(client, **{**AN_EVENT, "title": 'a"; drop\r\nX-Evil: 1'})
        disposition = r.headers["content-disposition"]
        assert disposition.count('"') == 2
        assert "\n" not in disposition and "\r" not in disposition

    def test_a_title_of_nothing_but_punctuation_still_downloads(self, client):
        r = post(client, **{**AN_EVENT, "title": "!!!"})
        assert 'filename="event.ics"' in r.headers["content-disposition"]

    def test_json_works_too(self, client):
        """A form is what the button sends; JSON keeps the route usable from
        anything else without a second endpoint."""
        r = client.post("/api/event.ics", json=AN_EVENT)
        assert r.status_code == 200
        assert props(r.text)["SUMMARY"] == "Sammy Virji"


class TestTheEvent:
    def test_it_is_a_calendar_with_one_event(self, client):
        body = post(client, **AN_EVENT).text
        assert body.startswith("BEGIN:VCALENDAR\r\n")
        assert body.count("BEGIN:VEVENT") == 1
        assert body.rstrip().endswith("END:VCALENDAR")

    def test_eight_pm_in_september_is_midnight_utc(self, client):
        """New York in September is EDT, UTC-4, so 8 PM is 00:00Z the next day.
        The date rolling forward is the case a fixed offset gets wrong."""
        p = props(post(client, **AN_EVENT).text)
        assert p["DTSTART"] == "20260913T000000Z"

    def test_the_same_clock_in_winter_is_an_hour_further_out(self, client):
        p = props(post(client, **{**AN_EVENT, "date": "2027-01-12"}).text)
        assert p["DTSTART"] == "20270113T010000Z"

    def test_an_event_with_no_end_time_gets_two_hours(self, client):
        p = props(post(client, **AN_EVENT).text)
        assert p["DTSTART"] == "20260913T000000Z"
        assert p["DTEND"] == "20260913T020000Z"

    def test_a_late_start_does_not_spill_past_the_day_it_names(self, client):
        """23:30 + 2h would be 01:30 on a date this VEVENT never mentions. The
        clamp keeps the end inside the same local day."""
        p = props(post(client, **{**AN_EVENT, "time": "11:30 PM"}).text)
        assert p["DTSTART"] == "20260913T033000Z"
        assert p["DTEND"] == "20260913T035900Z"

    def test_a_twenty_four_hour_clock_is_read_too(self, client):
        """NYC Parks writes "20:00" straight out of its feed."""
        p = props(post(client, **{**AN_EVENT, "time": "20:00"}).text)
        assert p["DTSTART"] == "20260913T000000Z"

    def test_an_event_with_no_usable_time_becomes_an_all_day_entry(self, client):
        """Guessing an hour would put it in the reader's day at a time no source
        ever published. A date-valued DTSTART says what is actually known."""
        p = props(post(client, **{**AN_EVENT, "time": "All day"}).text)
        assert p["DTSTART;VALUE=DATE"] == "20260912"
        assert "DTEND" not in p
        assert "DTSTART" not in p

    def test_the_venue_and_address_become_one_location(self, client):
        p = props(post(client, **AN_EVENT).text)
        assert p["LOCATION"] == "Elsewhere\\, 599 Johnson Ave"

    def test_a_venue_with_no_address_still_gets_a_location(self, client):
        p = props(post(client, **{**AN_EVENT, "address": ""}).text)
        assert p["LOCATION"] == "Elsewhere"

    def test_an_event_with_neither_has_no_location_line(self, client):
        p = props(post(client, **{**AN_EVENT, "venue": "", "address": ""}).text)
        assert "LOCATION" not in p

    def test_the_description_carries_the_lineup_link_and_source(self, client):
        p = props(post(client, **AN_EVENT).text)
        assert p["DESCRIPTION"] == (
            "A night\\n\\nWith: Interplanetary Criminal\\n\\n"
            "https://example.test/e\\n\\nvia dice"
        )

    def test_empty_parts_are_left_out_rather_than_left_blank(self, client):
        p = props(post(client, title="X", date="2026-09-12", description="Just this").text)
        assert p["DESCRIPTION"] == "Just this"

    def test_the_uid_is_stable_for_the_same_event(self, client):
        """Re-adding must update the entry a calendar already has, not make a
        second one. Same title, venue and date — same UID."""
        first = props(post(client, **AN_EVENT).text)["UID"]
        second = props(post(client, **AN_EVENT).text)["UID"]
        assert first == second

    def test_two_different_events_do_not_share_a_uid(self, client):
        a = props(post(client, **AN_EVENT).text)["UID"]
        b = props(post(client, **{**AN_EVENT, "venue": "Bossa Nova"}).text)["UID"]
        assert a != b


class TestWhatItRefuses:
    def test_an_event_with_no_date_is_a_400_not_a_guess(self, client):
        """Reddit posts carry no date. Inventing today's would put a thing that
        may be weeks away into tonight."""
        r = post(client, title="Someone mentioned a show")
        assert r.status_code == 400
        assert "no date" in r.json()["error"]

    def test_a_malformed_date_is_refused(self, client):
        for bad in ["2026-13-45", "tomorrow", "12/09/2026", "../../etc/passwd", ""]:
            assert post(client, title="X", date=bad).status_code == 400, bad

    def test_an_empty_body_is_refused_rather_than_raising(self, client):
        assert client.post("/api/event.ics").status_code == 400
        assert client.post("/api/event.ics", content=b"not a form").status_code == 400
        assert client.post("/api/event.ics", json=["wrong", "shape"]).status_code == 400

    def test_an_enormous_field_is_truncated_not_rejected(self, client):
        """A description is whatever a scraper found. It should not be able to
        make the response unbounded."""
        r = post(client, **{**AN_EVENT, "description": "x" * 100000})
        assert r.status_code == 200
        assert len(r.text) < 6000


class TestThePublishedEnd:
    def test_a_show_past_midnight_ends_the_next_morning(self, client):
        p = props(post(client, **{**AN_EVENT, "time": "10:00pm – 4:00am"}).text)
        assert (p["DTSTART"], p["DTEND"]) == ("20260913T020000Z", "20260913T080000Z")

    def test_a_shared_pm_starts_in_the_evening(self, client):
        p = props(post(client, **{**AN_EVENT, "time": "7-9pm"}).text)
        assert (p["DTSTART"], p["DTEND"]) == ("20260912T230000Z", "20260913T010000Z")
