"""Today's mode is a pure function of (now, data) (docs/specs/today.md,
"Modes"; acceptance: "unit tests for each row of the table and the
overrides"). One row per line of the spec's table, then the edges, then the
chip's tap."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from server import today_mode

NY = timezone(timedelta(hours=-5))


def at(hhmm: str) -> datetime:
    hour, minute = map(int, hhmm.split(":"))
    return datetime(2026, 11, 14, hour, minute, tzinfo=NY)


def drop(hhmm: str, title: str = "Torrisi releases tables at {}") -> dict:
    return {"at": at(hhmm).isoformat(), "title": title.format(hhmm)}


HANDLED = {"brief_total": 3, "brief_handled": 3}
OPEN = {"brief_total": 3, "brief_handled": 1}

# (why, now, facts, expected mode) — the spec's table, top to bottom.
TABLE = [
    ("Release: a drop within 60 minutes", "09:10", {"releases": [drop("10:00")], **OPEN}, "release"),
    ("Release beats a trip day", "14:30", {"releases": [drop("15:00")], "trip_active": True}, "release"),
    ("Release beats a finished shutdown", "21:30", {"releases": [drop("22:00")], "shutdown_done": True}, "release"),
    ("Release beats the evening", "18:15", {"releases": [drop("19:00")], **HANDLED}, "release"),
    ("Travel: a trip stop today", "09:00", {"trip_active": True, **OPEN}, "travel"),
    ("Travel: a flight today, no trip synced", "13:00", {"flight_today": True}, "travel"),
    ("Morning: before 11:00 with the brief open", "07:45", OPEN, "morning"),
    ("Morning: a brief with no cards is not triaged", "10:30", {"brief_total": 0}, "morning"),
    ("Day: after triage, before 11:00", "09:30", HANDLED, "day"),
    ("Day: from 11:00 even with the brief open", "11:00", OPEN, "day"),
    ("Day: until 17:29", "17:29", HANDLED, "day"),
    ("Evening: from 17:30", "17:30", HANDLED, "evening"),
    ("Evening: once the day's last item has passed", "14:00", {**HANDLED, "last_item_end": 13 * 60}, "evening"),
    ("Closed: shutdown done", "21:00", {**HANDLED, "shutdown_done": True}, "closed"),
]


@pytest.mark.parametrize("why,now,facts,expected", TABLE, ids=[row[0] for row in TABLE])
def test_each_row_of_the_table(why, now, facts, expected):
    assert today_mode.choose(at(now), facts)["id"] == expected, why


class TestTheEdges:
    def test_a_drop_more_than_an_hour_away_is_not_release_yet(self):
        assert today_mode.choose(at("08:59"), {"releases": [drop("10:00")], **OPEN})["id"] == "morning"
        assert today_mode.choose(at("09:00"), {"releases": [drop("10:00")], **OPEN})["id"] == "release"

    def test_a_drop_already_past_is_not_release(self):
        assert today_mode.choose(at("10:01"), {"releases": [drop("10:00")], **HANDLED})["id"] == "day"

    def test_the_soonest_drop_names_the_reason(self):
        mode = today_mode.choose(at("09:30"), {"releases": [drop("10:15", "Don Angie"), drop("10:00", "Torrisi")]})
        assert mode["reason"] == "Torrisi in 30 min"

    def test_drops_read_without_a_zone_are_wall_clock(self):
        naive = {"at": "2026-11-14T10:00:00", "title": "Torrisi"}
        assert today_mode.choose(at("09:20"), {"releases": [naive]})["id"] == "release"
        assert today_mode.choose(at("09:20"), {"releases": [{"at": "not a time"}]})["id"] == "morning"

    def test_the_last_item_still_running_is_not_evening(self):
        assert today_mode.choose(at("12:59"), {**HANDLED, "last_item_end": 13 * 60})["id"] == "day"

    def test_no_items_is_not_evening_at_noon(self):
        assert today_mode.choose(at("12:00"), {**HANDLED, "last_item_end": None})["id"] == "day"

    def test_travel_beats_morning_and_closed_beats_travel(self):
        assert today_mode.choose(at("07:00"), {"trip_active": True, **OPEN})["id"] == "travel"
        assert today_mode.choose(at("22:00"), {"trip_active": True, "shutdown_done": True})["id"] == "closed"

    def test_it_reads_nothing_but_its_arguments(self):
        facts = {"releases": [drop("10:00")], **OPEN}
        assert today_mode.choose(at("09:30"), facts) == today_mode.choose(at("09:30"), dict(facts))


class TestTheChipsTap:
    def test_a_tap_holds_for_the_day(self):
        mode = today_mode.choose(at("08:00"), {**OPEN, "override": "evening"})
        assert mode["id"] == "evening" and mode["auto"] == "morning" and mode["overridden"] is True
        assert "automatic: Morning" in mode["reason"]

    def test_a_tap_on_the_automatic_mode_is_not_an_override(self):
        mode = today_mode.choose(at("08:00"), {**OPEN, "override": "morning"})
        assert mode["id"] == "morning" and mode["overridden"] is False

    def test_release_beats_a_tap(self):
        mode = today_mode.choose(at("09:30"), {"releases": [drop("10:00")], "override": "closed"})
        assert mode["id"] == "release"

    def test_an_unknown_tap_is_ignored(self):
        assert today_mode.choose(at("08:00"), {**OPEN, "override": "party"})["id"] == "morning"

    def test_every_mode_is_offered_on_the_chip(self):
        modes = today_mode.choose(at("08:00"), {})["modes"]
        assert [m["label"] for m in modes] == ["Release", "Travel", "Morning", "Day", "Evening", "Closed"]
