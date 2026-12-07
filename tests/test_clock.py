"""core/clock.py: the app's one way of writing a time, "8:00pm".

The examples live in tests/clock_examples.json, and web/src/shared/time.test.js
reads the same file, so the server and the browser cannot drift apart.
"""

import json
from datetime import datetime
from pathlib import Path

import pytest

from core import clock

EXAMPLES = json.loads((Path(__file__).parent / "clock_examples.json").read_text())


@pytest.mark.parametrize("hour,minute,expected", EXAMPLES["twelve"])
def test_an_hour_and_minute(hour, minute, expected):
    assert clock.twelve(hour, minute) == expected


@pytest.mark.parametrize("when,today,expected", EXAMPLES["day"])
def test_a_calendar_day(when, today, expected):
    assert clock.day(when, today) == expected


def test_a_day_from_a_date():
    from datetime import date
    assert clock.day(date(2026, 10, 24), date(2026, 10, 22)) == "Sat Oct 24"
    assert clock.day(None) == ""


@pytest.mark.parametrize("text,expected", EXAMPLES["text"])
def test_times_inside_text(text, expected):
    assert clock.twelve_hour(text) == expected
    # Twice is the same as once: the server writes it and the browser reads it again.
    assert clock.twelve_hour(expected) == expected


def test_the_helpers_for_minutes_and_datetimes():
    assert clock.minutes(21 * 60 + 30) == "9:30pm"
    assert clock.minutes(1440 + 540) == "9:00am"
    at = datetime(2026, 10, 22, 13, 26)
    assert clock.at(at) == "1:26pm"
    assert clock.moment(at) == "Oct 22, 1:26pm"
    assert clock.span(at, datetime(2026, 10, 22, 15, 0)) == "1:26pm – 3:00pm"
    noon = datetime(2026, 10, 22, 12, 0)
    assert clock.at(noon) == "12:00pm (noon)" and clock.at(noon, False) == "12:00pm"
    assert clock.span(noon, datetime(2026, 10, 22, 15, 0)) == "12:00pm – 3:00pm"
    assert clock.twelve_hour(None) is None and clock.twelve_hour("") == ""
