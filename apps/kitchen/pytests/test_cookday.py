"""#22: the cook log's days are the household's days, not UTC's."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from kitchen import cookday


@pytest.fixture(autouse=True)
def _new_york(monkeypatch):
    monkeypatch.setenv("TZ", "America/New_York")


@pytest.mark.parametrize("raw, expected", [
    # The old datetime('now') default: UTC without a zone written down.
    ("2026-11-14 01:30:00", "2026-11-13"),        # 8:30pm EST on the 13th
    ("2026-07-15 03:59:59", "2026-07-14"),        # 11:59pm EDT
    ("2026-07-15 04:00:00", "2026-07-15"),        # midnight EDT
    ("2026-08-05 23:47:29", "2026-08-05"),        # the one live row: 7:47pm EDT, same day
    # What the app writes now, and what a client may send.
    ("2026-11-13 20:30:00-05:00", "2026-11-13"),
    ("2026-11-14T01:30:00Z", "2026-11-13"),
    ("2026-11-14T01:30:00+00:00", "2026-11-13"),
    ("2026-11-13", "2026-11-13"),
    ("", None),
    (None, None),
    ("not a date", None),
])
def test_the_local_day_of_a_stamp(raw, expected):
    assert cookday.day(raw) == expected


def test_a_new_stamp_is_local_and_says_its_offset():
    at = datetime(2026, 11, 14, 1, 30, tzinfo=timezone.utc)
    assert cookday.stamp(at) == "2026-11-13 20:30:00-05:00"
    assert cookday.day(cookday.stamp(at)) == "2026-11-13"
    summer = datetime(2026, 7, 15, 1, 30, tzinfo=timezone.utc)
    assert cookday.stamp(summer) == "2026-07-14 21:30:00-04:00"


def test_the_new_format_sorts_with_the_old_by_its_text():
    """A space, like datetime('now'), so ORDER BY cooked_on still works."""
    old, new = "2026-08-05 23:47:29", cookday.stamp(datetime(2026, 11, 14, 1, 30, tzinfo=timezone.utc))
    assert sorted([new, old]) == [old, new]


@pytest.mark.parametrize("raw, stored", [
    ("2026-11-13", "2026-11-13"),
    ("2026-11-13 18:00:00", "2026-11-13 18:00:00-05:00"),      # the cook's own clock
    ("2026-11-14T01:30:00Z", "2026-11-13 20:30:00-05:00"),
])
def test_a_supplied_cooked_on_is_stored_the_app_s_way(raw, stored):
    assert cookday.normalize(raw) == stored


@pytest.mark.parametrize("raw", ["yesterday", "2026-13-01", "2026-02-30"])
def test_an_unreadable_cooked_on_is_refused(raw):
    with pytest.raises(ValueError):
        cookday.normalize(raw)


def test_another_zone_is_honored(monkeypatch):
    monkeypatch.setenv("TZ", "America/Los_Angeles")
    assert cookday.day("2026-11-14 04:30:00") == "2026-11-13"


def test_a_bad_zone_falls_back_to_new_york(monkeypatch):
    monkeypatch.setenv("TZ", "Not/AZone")
    assert cookday.day("2026-11-14 01:30:00") == "2026-11-13"
