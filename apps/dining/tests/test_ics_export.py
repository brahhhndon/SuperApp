"""The .ics export, which had no tests and one live caller.

It was found by listing functions no test executes — the same method that
turned up `_skint_extract` in city — and it turned out to be the whole module:
`build_ics`, `_escape`, `_fold`, `_utc_stamp` and `_parse_time`, none of them
ever run. The download link was also pointing at a path that 404s in the merged
app, so nothing had exercised this end to end in a while either.

Two real faults came out of it, both pinned below. The rest of this file is the
format itself: an .ics is read by Google Calendar and Apple Calendar and by
nothing we control, so "it produced a string" is not the assertion — the shape
RFC 5545 requires is.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from app.services import ics_export
from app.services.booking_window import app_tz


class Night:
    """A stand-in for a PlannedNight row: build_ics reads five attributes."""

    def __init__(self, day, name, notes=None, status="planned", ident=1):
        self.date = day
        self.display_name = name
        self.notes = notes
        self.status = status
        self.id = ident


def lines(text):
    """The document as content lines. The trailing CRLF leaves an empty last."""
    out = text.split("\r\n")
    assert out[-1] == "", "the document must end with CRLF"
    return out[:-1]


def unfold(text):
    """Rejoin continuation lines, the way a calendar client does."""
    joined = []
    for line in lines(text):
        if line.startswith(" ") and joined:
            joined[-1] += line[1:]
        else:
            joined.append(line)
    return joined


def field(text, name):
    for line in unfold(text):
        if line.startswith(name + ":"):
            return line[len(name) + 1:]
    raise AssertionError("{} not in:\n{}".format(name, text))


ONE = [Night(date(2026, 9, 12), "Le Veau d'Or")]


# ── The two faults ───────────────────────────────────────────────────────────


class TestTheFaultsThisFileWasWrittenFor:
    def test_an_out_of_range_time_does_not_500(self):
        """`start_time` and `end_time` are free-text query parameters on
        `GET /export.ics`. "25:99" parsed cleanly to (25, 99), reached
        `datetime(...)` and raised `hour must be in 0..23` — an unhandled 500
        on a URL anyone could type. Every other unparseable value already fell
        back to the 7 PM default; out-of-range was the shape that got through.
        """
        body = ics_export.build_ics(ONE, start_time="25:99", end_time="99:99")
        assert field(body, "DTSTART")
        assert ics_export._parse_time("25:99") == (19, 0)
        assert ics_export._parse_time("12:60") == (19, 0)
        assert ics_export._parse_time("-1:00") == (19, 0)

    def test_a_pasted_windows_note_does_not_leave_a_bare_cr(self):
        """`_escape` handled `\\n` and not `\\r`, so a note pasted with CRLF put
        a raw CR inside the DESCRIPTION content line. A bare CR is not legal
        there: a parser either truncates the description at that byte or drops
        the event. A note *typed* into the textarea is LF, which is why the
        everyday path looked fine.
        """
        night = Night(date(2026, 9, 12), "X", notes="line one\r\nline two")
        body = ics_export.build_ics([night])
        assert [ln for ln in lines(body) if "\r" in ln] == []
        assert "line one\\nline two" in field(body, "DESCRIPTION")

    def test_a_lone_cr_is_a_line_break_too(self):
        """Classic-Mac endings, and what a stray CR should mean if one arrives."""
        night = Night(date(2026, 9, 12), "X", notes="a\rb")
        body = ics_export.build_ics([night])
        assert [ln for ln in lines(body) if "\r" in ln] == []
        assert "a\\nb" in field(body, "DESCRIPTION")


# ── The format ───────────────────────────────────────────────────────────────


class TestTheDocument:
    def test_it_is_a_calendar(self):
        body = ics_export.build_ics(ONE)
        got = unfold(body)
        assert got[0] == "BEGIN:VCALENDAR"
        assert got[-1] == "END:VCALENDAR"
        assert "VERSION:2.0" in got

    def test_every_line_ends_crlf_and_nothing_else(self):
        """RFC 5545 is explicit about this, and a bare LF is the most common way
        an otherwise-correct file is rejected."""
        body = ics_export.build_ics(ONE)
        assert "\n" not in body.replace("\r\n", "")

    def test_an_empty_calendar_is_still_a_calendar(self):
        """Nothing planned is a normal state — the link is on the page whether
        or not there are nights."""
        got = unfold(ics_export.build_ics([]))
        assert got == ["BEGIN:VCALENDAR", "VERSION:2.0",
                       "PRODID:" + ics_export.PRODID,
                       "CALSCALE:GREGORIAN", "METHOD:PUBLISH", "END:VCALENDAR"]

    def test_one_event_per_night(self):
        nights = [Night(date(2026, 9, 12), "A", ident=1),
                  Night(date(2026, 9, 13), "B", ident=2)]
        body = ics_export.build_ics(nights)
        assert unfold(body).count("BEGIN:VEVENT") == 2
        assert unfold(body).count("END:VEVENT") == 2

    def test_no_content_line_exceeds_the_octet_cap(self):
        """75 octets, and it is octets rather than characters — a restaurant
        name in accented Latin or in Japanese is longer on the wire than it
        looks."""
        for name in ["Q" * 300, "é" * 200, "寿司" * 120]:
            body = ics_export.build_ics([Night(date(2026, 9, 12), name)])
            widest = max(len(ln.encode("utf-8")) for ln in lines(body))
            assert widest <= 75, "{} produced a {}-octet line".format(name[:4], widest)

    def test_folding_does_not_split_a_character(self):
        """The cap is in octets and the fold is written in characters. Splitting
        a multi-byte character across two lines produces bytes that are not
        UTF-8 at all, and the file stops being readable rather than merely being
        wrong."""
        body = ics_export.build_ics([Night(date(2026, 9, 12), "é" * 200)])
        body.encode("utf-8").decode("utf-8")
        assert "é" * 200 in field(body, "SUMMARY")

    def test_unfolding_restores_the_original_value(self):
        """Byte for byte, including the spaces. A fold boundary that lands on a
        space is the case to get right: the continuation adds a space of its
        own, and an unfolder that strips one too many silently eats the
        original."""
        name = "A very long restaurant name " * 6
        body = ics_export.build_ics([Night(date(2026, 9, 12), name)])
        assert field(body, "SUMMARY") == "Date night — " + name


class TestTheEvent:
    def test_the_summary_names_the_restaurant(self):
        body = ics_export.build_ics(ONE)
        assert "Le Veau d'Or" in field(body, "SUMMARY")

    def test_a_comma_and_a_semicolon_are_escaped(self):
        """Unescaped, either one ends the property value early and the rest of
        the name is read as another parameter."""
        body = ics_export.build_ics([Night(date(2026, 9, 12), "Bar, Grill; Room")])
        assert field(body, "SUMMARY").endswith(r"Bar\, Grill\; Room")

    def test_a_backslash_is_escaped_before_anything_else(self):
        r"""Order matters: escaping commas first and backslashes second would
        turn `\,` into `\\,` and the comma would come back literal."""
        body = ics_export.build_ics([Night(date(2026, 9, 12), r"A\B")])
        assert field(body, "SUMMARY").endswith("A\\\\B")

    def test_the_notes_follow_the_description(self):
        night = Night(date(2026, 9, 12), "X", notes="Ask for the corner table")
        body = ics_export.build_ics([night])
        assert field(body, "DESCRIPTION").endswith("Ask for the corner table")

    def test_a_confirmed_night_is_confirmed_and_everything_else_tentative(self):
        for status, expected in [("confirmed", "CONFIRMED"), ("planned", "TENTATIVE"),
                                 ("held", "TENTATIVE"), ("", "TENTATIVE")]:
            body = ics_export.build_ics([Night(date(2026, 9, 12), "X", status=status)])
            assert field(body, "STATUS") == expected, status

    def test_each_event_carries_a_uid(self):
        body = ics_export.build_ics(ONE)
        assert field(body, "UID").endswith("@datenighttracker")

    def test_a_name_with_no_letters_falls_back_to_the_row_id(self):
        body = ics_export.build_ics([Night(date(2026, 9, 12), "!!!", ident=77)])
        assert field(body, "UID") == "2026-09-12-77@datenighttracker"


class TestTheClock:
    def test_times_are_stamped_in_utc(self):
        for name in ("DTSTART", "DTEND", "DTSTAMP"):
            assert field(ics_export.build_ics(ONE), name).endswith("Z"), name

    def test_seven_pm_in_new_york_is_stamped_as_new_york_summer_time(self):
        """The docstring's whole claim: the offset is resolved for the date
        rather than hardcoded, so it is right on both sides of the DST line.
        September is EDT, UTC-4, so 19:00 local is 23:00Z."""
        body = ics_export.build_ics([Night(date(2026, 9, 12), "X")])
        assert field(body, "DTSTART") == "20260912T230000Z"

    def test_the_same_hour_in_winter_is_an_hour_further_from_utc(self):
        """January is EST, UTC-5, so 19:00 local is 00:00Z the *next day* — the
        case a hardcoded -04:00 gets wrong, and gets wrong silently."""
        body = ics_export.build_ics([Night(date(2027, 1, 12), "X")])
        assert field(body, "DTSTART") == "20270113T000000Z"

    def test_an_end_before_its_start_becomes_a_two_hour_block(self):
        body = ics_export.build_ics(ONE, start_time="19:00", end_time="18:00")
        assert field(body, "DTSTART") == "20260912T230000Z"
        assert field(body, "DTEND") == "20260913T010000Z"

    def test_the_stamp_is_now_not_the_event(self):
        body = ics_export.build_ics(ONE)
        stamp = datetime.strptime(field(body, "DTSTAMP"), "%Y%m%dT%H%M%SZ")
        delta = abs((datetime.now(timezone.utc).replace(tzinfo=None) - stamp).total_seconds())
        assert delta < 120


class TestParsingATime:
    @pytest.mark.parametrize("value,expected", [
        ("19:00", (19, 0)),
        ("00:00", (0, 0)),
        ("23:59", (23, 59)),
        ("9:05", (9, 5)),
        ("19:00:30", (19, 0)),      # seconds ignored
        ("19", (19, 0)),            # no colon -> the default, which is 19:00
        ("", (19, 0)),
        ("7:30 PM", (19, 0)),       # not a 24-hour clock; falls back
        (None, (19, 0)),
    ])
    def test_it_reads_a_wall_clock_or_falls_back(self, value, expected):
        assert ics_export._parse_time(value) == expected


class TestThroughTheRoute:
    """The link on the page, end to end."""

    def test_it_downloads_as_a_calendar(self, client):
        r = client.get("/api/planned-nights/export.ics")
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/calendar")
        assert "attachment" in r.headers["content-disposition"]
        assert r.text.startswith("BEGIN:VCALENDAR")

    def test_a_nonsense_time_is_not_a_500(self):
        """The parameters are free text in a URL."""
        from fastapi.testclient import TestClient
        from app.main import app as fastapi_app

        with TestClient(fastapi_app) as c:
            r = c.get("/api/planned-nights/export.ics",
                      params={"start_time": "25:99", "end_time": "banana"})
            assert r.status_code == 200
            assert r.text.startswith("BEGIN:VCALENDAR")
