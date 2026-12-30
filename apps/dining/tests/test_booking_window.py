"""Parity tests for the windowFor() / verdictFor() port.

Every expected value here is what the JavaScript in date-night-tracker-v9.jsx
would produce for the same input — that's the whole point of the file. If one
of these fails, the Python has drifted from the artifact the data came from.
"""

import json
from datetime import date, datetime, timedelta

import pytest

from app.services.booking_window import (
    by_odds,
    build_night,
    fmt_short,
    js_weekday,
    verdict_for,
    window_for,
    winnable_count,
)


class FakeRestaurant:
    """The attributes window_for/verdict_for actually touch."""

    def __init__(
        self,
        name="Test",
        drop_type="rolling",
        days_out=30,
        drop_hour=9,
        drop_minute=0,
        open_days=None,
        speed_tier=2,
        prime_speed_tier=None,
        platform="resy",
    ):
        self.name = name
        self.drop_type = drop_type
        self.days_out = days_out
        self.drop_hour = drop_hour
        self.drop_minute = drop_minute
        self._open_days = open_days
        self.speed_tier = speed_tier
        self.prime_speed_tier = prime_speed_tier
        self.platform = platform

    @property
    def open_days_list(self):
        return self._open_days

    @property
    def drop_label(self):
        from core import clock

        return clock.twelve(self.drop_hour or 0, self.drop_minute or 0)

    @property
    def platform_name(self):
        return {"resy": "Resy", "opentable": "OpenTable", "tock": "Tock"}[self.platform]

    @property
    def effective_speed_tier(self):
        return self.speed_tier if self.prime_speed_tier is None else self.prime_speed_tier


NOW = datetime(2026, 7, 31, 12, 0)


# ── Weekday and formatting conventions ───────────────────────────────────────


def test_weekday_is_sunday_zero_like_javascript():
    # 2026-08-09 is a Sunday. The open_days arrays came from JS getDay().
    assert js_weekday(date(2026, 8, 9)) == 0
    assert js_weekday(date(2026, 8, 10)) == 1
    assert js_weekday(date(2026, 8, 15)) == 6


def test_fmt_short_matches_artifact():
    assert fmt_short(date(2026, 8, 6)) == "Thu Aug 6"
    assert fmt_short(date(2026, 12, 25)) == "Fri Dec 25"


# ── window_for ───────────────────────────────────────────────────────────────


def test_monthly_1_opens_first_of_previous_month():
    r = FakeRestaurant(drop_type="monthly_1", drop_hour=7)
    w = window_for(r, date(2026, 8, 15), NOW)
    assert w.opens == datetime(2026, 7, 1, 7, 0)
    assert w.state == "open"  # 1 July is behind us


def test_monthly_1_rolls_the_year_at_january():
    r = FakeRestaurant(drop_type="monthly_1", drop_hour=10)
    w = window_for(r, date(2026, 1, 10), NOW)
    assert w.opens == datetime(2025, 12, 1, 10, 0)


def test_monthly_15_opens_fifteenth_of_previous_month():
    r = FakeRestaurant(drop_type="monthly_15", drop_hour=9)
    w = window_for(r, date(2026, 9, 3), NOW)
    assert w.opens == datetime(2026, 8, 15, 9, 0)
    assert w.state == "upcoming"


def test_rolling_counts_back_days_out():
    r = FakeRestaurant(drop_type="rolling", days_out=30, drop_hour=10)
    w = window_for(r, date(2026, 9, 10), NOW)
    assert w.opens == datetime(2026, 8, 11, 10, 0)
    assert w.state == "upcoming"
    assert w.lead_days == 11


def test_rolling_midnight_drop():
    r = FakeRestaurant(drop_type="rolling", days_out=13, drop_hour=0)
    w = window_for(r, date(2026, 8, 20), NOW)
    assert w.opens == datetime(2026, 8, 7, 0, 0)
    assert r.drop_label == "12:00am (midnight)"


def test_since_days_counts_whole_days_from_midnight():
    r = FakeRestaurant(drop_type="rolling", days_out=30, drop_hour=8)
    # Window opened 2026-07-29 08:00, now is 2026-07-31 12:00 → 2 days.
    w = window_for(r, date(2026, 8, 28), NOW)
    assert w.state == "open"
    assert w.since_days == 2


def test_closed_when_the_night_is_not_an_open_day():
    # Le Chêne: Tue-Sat, i.e. weekdays 2,3,4,5,6 in JS terms.
    r = FakeRestaurant(open_days=[2, 3, 4, 5, 6])
    assert window_for(r, date(2026, 8, 9), NOW).state == "closed"  # Sunday
    assert window_for(r, date(2026, 8, 11), NOW).state != "closed"  # Tuesday


def test_guestlist_short_circuits_before_anything_else():
    r = FakeRestaurant(drop_type="none", open_days=[1])
    w = window_for(r, date(2026, 8, 9), NOW)
    assert w.state == "guestlist"
    assert w.opens is None


def test_open_days_stored_as_json_round_trip():
    """The column holds JSON; the logic expects a list of ints."""
    from app.models import Restaurant

    r = Restaurant(name="x", open_days=json.dumps([3, 4, 5]))
    assert r.open_days_list == [3, 4, 5]
    assert Restaurant(name="x", open_days=None).open_days_list is None


# ── verdict_for ──────────────────────────────────────────────────────────────


def test_upcoming_verdicts_by_speed():
    target = date(2026, 9, 10)

    fast = FakeRestaurant(speed_tier=0, days_out=30, drop_hour=10)
    v = verdict_for(fast, window_for(fast, target, NOW))
    assert v.cls == "hot"
    assert v.head == "Your only real shot — Tue Aug 11 at 10:00am"
    assert "clears in seconds" in v.sub

    minutes = FakeRestaurant(speed_tier=1, days_out=30, drop_hour=10)
    v = verdict_for(minutes, window_for(minutes, target, NOW))
    assert v.head == "Opens Tue Aug 11 at 10:00am"
    assert "first few minutes" in v.sub

    relaxed = FakeRestaurant(speed_tier=3, days_out=30, drop_hour=10)
    v = verdict_for(relaxed, window_for(relaxed, target, NOW))
    assert "No alarm needed" in v.sub


@pytest.mark.parametrize(
    "speed,since,expected_cls,expected_head_fragment",
    [
        (0, 0, "cold", "Gone — window opened today"),
        (0, 5, "cold", "Gone — window opened 5 days ago"),
        (1, 0, "", "a slim chance remains"),
        (1, 1, "", "a slim chance remains"),
        (1, 2, "cold", "Long gone"),
        (2, 0, "ok", "good odds"),
        (2, 7, "ok", "good odds"),
        (2, 8, "", "thinning out"),
        (2, 21, "", "thinning out"),
        (2, 22, "cold", "likely tight"),
        (3, 30, "ok", "should just be there"),
    ],
)
def test_open_window_thresholds(speed, since, expected_cls, expected_head_fragment):
    """The decay thresholds are the model. They must match the JS exactly."""
    r = FakeRestaurant(speed_tier=speed, days_out=30, drop_hour=8)
    # A target whose 30-day window opened exactly `since` days before NOW.
    target = NOW.date() + timedelta(days=30 - since)
    w = window_for(r, target, NOW)
    assert w.state == "open"
    assert w.since_days == since

    v = verdict_for(r, w)
    assert v.cls == expected_cls
    assert expected_head_fragment in v.head


def test_singular_day_wording():
    r = FakeRestaurant(speed_tier=2, days_out=30, drop_hour=8)
    target = (NOW.date() - timedelta(days=1)) + timedelta(days=30)
    v = verdict_for(r, window_for(r, target, NOW))
    assert v.head == "Opened 1 day ago — good odds"      # it said "Open opened 1 day ago"
    assert "1 days" not in v.head


def test_guestlist_and_closed_verdicts():
    r = FakeRestaurant(drop_type="none")
    v = verdict_for(r, window_for(r, date(2026, 9, 1), NOW))
    assert v.head == "Guest list only, no public drop"

    closed = FakeRestaurant(open_days=[1])
    v = verdict_for(closed, window_for(closed, date(2026, 8, 9), NOW))
    assert v.head == "Closed this night"


# ── The prime_speed_tier override ────────────────────────────────────────────


def test_prime_tier_overrides_the_whole_night_reputation():
    """Raoul's case: rates 'holds a while', scans gone at 6-8 PM."""
    raouls = FakeRestaurant(
        name="Raoul's", speed_tier=2, prime_speed_tier=0, days_out=30, drop_hour=8
    )
    target = (NOW.date() - timedelta(days=3)) + timedelta(days=30)
    w = window_for(raouls, target, NOW)

    prime_verdict = verdict_for(raouls, w)
    assert prime_verdict.cls == "cold"
    assert "Gone" in prime_verdict.head
    assert prime_verdict.speed_used == 0
    assert "6-8 PM" in (prime_verdict.prime_override or "")

    # The artifact's whole-night answer is still available on request.
    whole_night = verdict_for(raouls, w, speed=raouls.speed_tier)
    assert whole_night.cls == "ok"
    assert "good odds" in whole_night.head
    assert whole_night.prime_override is None


def test_no_override_note_when_the_two_agree():
    r = FakeRestaurant(speed_tier=3, prime_speed_tier=3)
    v = verdict_for(r, window_for(r, date(2026, 9, 10), NOW))
    assert v.prime_override is None


# ── Buckets ──────────────────────────────────────────────────────────────────


def test_build_night_groups_and_finds_clashes():
    target = date(2026, 9, 10)
    a = FakeRestaurant(name="A", speed_tier=0, days_out=30, drop_hour=10)
    b = FakeRestaurant(name="B", speed_tier=1, days_out=30, drop_hour=10)  # same moment
    c = FakeRestaurant(name="C", speed_tier=2, days_out=90, drop_hour=9)  # already open
    d = FakeRestaurant(name="D", drop_type="none")
    e = FakeRestaurant(name="E", open_days=[1])  # 2026-09-10 is a Thursday

    night = build_night([a, b, c, d, e], target, NOW)

    assert [row.restaurant.name for row in night.alarm] == ["A", "B"]
    assert [row.restaurant.name for row in night.open_now] == ["C"]
    assert sorted(row.restaurant.name for row in night.out) == ["D", "E"]
    assert len(night.clashes) == 1
    assert sorted(row.restaurant.name for row in night.clashes[0]) == ["A", "B"]


def test_open_places_come_best_chance_first():
    """Fastest-selling first opened every night on the places that were gone (2026-12-28)."""
    target = date(2026, 9, 10)
    places = [
        FakeRestaurant(name="Gone", speed_tier=0, days_out=60),
        FakeRestaurant(name="Long gone", speed_tier=1, days_out=60),
        FakeRestaurant(name="Tight", speed_tier=2, days_out=60),
        FakeRestaurant(name="Always there", speed_tier=3, days_out=60),
    ]
    since = window_for(places[0], target, NOW).since_days
    places.append(FakeRestaurant(name="Good odds", speed_tier=2, days_out=60 - since + 3))
    places.append(FakeRestaurant(name="Thinning", speed_tier=2, days_out=60 - since + 12))
    assert [row.restaurant.name for row in build_night(places, target, NOW).open_now] == [
        "Always there", "Good odds", "Thinning", "Tight", "Long gone", "Gone"]


def test_a_live_check_moves_a_place_up_or_down():
    window = {"since_days": 3}
    usual = {"cls": "ok", "speed_used": 3}
    found = {"cls": "ok", "speed_used": 0, "live": True}
    gone = {"cls": "cold", "speed_used": 3, "live": True}
    assert sorted([gone, usual, found], key=lambda v: by_odds(v, window)) == [found, usual, gone]


def test_winnable_counts_only_fast_and_not_yet_dropped():
    target = date(2026, 9, 10)
    fast_upcoming = FakeRestaurant(speed_tier=0, days_out=30, drop_hour=10)
    slow_upcoming = FakeRestaurant(speed_tier=3, days_out=30, drop_hour=10)
    fast_already_open = FakeRestaurant(speed_tier=1, days_out=90, drop_hour=10)

    assert winnable_count([fast_upcoming, slow_upcoming, fast_already_open], target, NOW) == 1


def test_winnable_uses_prime_tier_when_scans_have_established_one():
    """Borgo rates 2 for the night and 0 at 6-8 PM: it is now alarm-worthy."""
    target = date(2026, 9, 10)
    borgo = FakeRestaurant(name="Borgo", speed_tier=2, prime_speed_tier=0, days_out=21, drop_hour=10)
    assert winnable_count([borgo], target, NOW) == 1
