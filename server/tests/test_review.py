"""The weekly review and goals (server/review.py), without the app: which
week, when it is offered, how the goals count, and what each step shows.
The endpoint is covered in test_merged.py.

docs/specs/today.md: "Weekly goals compute from Plans with unit tests; the
weekly review walks its four steps and a skip carries to Monday."
"""

from __future__ import annotations

import os
import sys
from datetime import date, timedelta

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for path in (REPO, os.path.join(REPO, "server")):
    if path not in sys.path:
        sys.path.insert(0, path)

from server import review  # noqa: E402

SUN = date(2026, 11, 8)
MON = date(2026, 11, 9)
WED = date(2026, 11, 11)


class TestTheWeek:
    def test_sunday_reviews_the_week_it_closes_and_monday_the_one_before(self):
        assert review.week_of(SUN) == {"key": "2026-11-08", "from": "2026-11-02", "to": "2026-11-08",
                                       "label": "Nov 2–8"}
        assert review.week_of(MON)["key"] == "2026-11-08"
        assert review.week_of(WED)["key"] == "2026-11-08"

    def test_a_week_across_two_months_names_both(self):
        assert review.week_of(date(2026, 11, 1))["label"] == "Oct 26 – Nov 1"


class TestWhenItIsOffered:
    def test_sunday_until_it_is_done(self):
        assert review.is_due(SUN, None) is True
        assert review.is_due(SUN, {"at": "x", "skipped": ["ahead"]}) is False

    def test_a_skip_or_a_missed_sunday_carries_to_monday(self):
        assert review.is_due(MON, None) is True
        assert review.is_due(MON, {"at": "x", "skipped": ["ahead"]}) is True
        assert review.is_due(MON, {"at": "x", "skipped": []}) is False

    def test_after_monday_it_lapses_quietly(self):
        """A missed week resets nothing and nags no one."""
        assert review.is_due(WED, None) is False
        assert review.is_due(date(2026, 11, 14), None) is False


class TestGoals:
    def goals(self, today=WED, **over):
        facts = dict(cooked_dates=[], night_dates=[], targets={})
        facts.update(over)
        return {g["id"]: g for g in review.goals(today, **facts)}

    def test_cooked_at_home_counts_this_week_s_days_up_to_today(self):
        g = self.goals(cooked_dates=["2026-11-08", "2026-11-09", "2026-11-10", "2026-11-10",
                                     "2026-11-11", "2026-11-12"])["cooked"]
        # Sunday was last week; Thursday has not happened; two on the 10th count once.
        assert (g["count"], g["target"], g["line"]) == (3, 3, "Cooked at home 3 of 3 this week")
        assert g["met"] is True


    def test_date_nights_count_this_month(self):
        g = self.goals(night_dates=["2026-10-31", "2026-11-01", "2026-11-07", "2026-11-20"])["dates"]
        assert (g["count"], g["target"], g["met"]) == (2, 2, True)

    def test_targets_are_the_owners_and_checked(self):
        assert self.goals(targets={"cooked": 5})["cooked"]["line"] == "Cooked at home 0 of 5 this week"
        assert review.check_target("dates", 3) == 3
        for gid, value in (("cooked", 0), ("cooked", 8), ("dates", "2"), ("dates", True), ("steps", 1)):
            with pytest.raises(ValueError):
                review.check_target(gid, value)

    def test_nothing_ever_says_behind(self):
        """Celebrate milestones; never show "behind last week" (spec)."""
        text = repr(review.goals(MON, cooked_dates=[], night_dates=[], targets={}))
        assert "behind" not in text.lower() and "last week" not in text.lower()


class TestTheSteps:
    WEEK = review.week_of(SUN)

    def test_looking_back_is_the_week_in_order_with_cancellations_said(self):
        rows = review.look_back(
            self.WEEK,
            nights=[{"date": "2026-11-07", "name": "Lilia", "status": "confirmed"},
                    {"date": "2026-11-05", "name": "Torrisi", "status": "cancelled"},
                    {"date": "2026-11-14", "name": "Next week", "status": "planned"}],
            meals=[{"date": "2026-11-03", "title": "Short ribs"}],
            events=[{"date": "2026-11-07", "title": "Jazz", "venue": "Smalls"}],
            trip_days=[{"date": "2026-11-01", "title": "Last day", "stops": [{}]}])
        assert [(r["day"], r["title"], r["detail"]) for r in rows] == [
            ("Tue Nov 3", "Short ribs", ""), ("Thu Nov 5", "Torrisi", "Canceled"),
            ("Sat Nov 7", "Lilia", ""), ("Sat Nov 7", "Jazz", "Smalls")]

    def test_looking_ahead_is_five_weeks_without_canceled_nights(self):
        ahead = review.look_ahead(SUN, trips=[{"name": "Kyoto", "start": "2026-12-01", "end": "2026-12-09"},
                                              {"name": "Lisbon", "start": "2026-12-11"},
                                              {"name": "Later", "start": "2027-03-01"}],
                                  nights=[{"date": "2026-11-20", "name": "Lilia", "status": "planned"},
                                          {"date": "2026-11-21", "name": "Gone", "status": "cancelled"},
                                          {"date": "2026-12-20", "name": "Too far", "status": "planned"}],
                                  events=[])
        assert ahead["trip"]["when"] == "in 23 days"
        assert [t["name"] for t in ahead["trips"]] == ["Kyoto", "Lisbon"]
        assert [n["name"] for n in ahead["nights"]] == ["Lilia"]
        assert review.look_ahead(SUN, trips=[{"name": "Later", "start": "2027-03-01"}], nights=[], events=[])["trip"] is None

    def test_someday_is_recipes_to_try_and_starred_places_with_nothing_planned(self):
        out = review.someday(
            recipes=[{"title": "Pozole", "status": "Want to try"}, {"title": "Ragù", "status": "In rotation"}],
            restaurants=[{"name": "Lilia", "starred": True}, {"name": "Torrisi", "starred": True},
                         {"name": "Shut", "starred": True, "closed": True}, {"name": "Meh", "starred": False}],
            planned_names=["lilia"])
        assert out == {"recipes": ["Pozole"], "recipes_total": 1, "restaurants": ["Torrisi"], "restaurants_total": 1}


class TestTheStore:
    def test_finishing_keeps_the_skips_and_a_second_pass_clears_them(self, tmp_path, monkeypatch):
        monkeypatch.setattr(review, "path", lambda: str(tmp_path / "review.db"))
        assert review.record("2026-11-08") is None
        review.finish("2026-11-08", ["someday", "nonsense", "ahead"])
        assert review.record("2026-11-08")["skipped"] == ["ahead", "someday"]
        review.finish("2026-11-08", [])
        assert review.record("2026-11-08")["skipped"] == []
        assert review.set_targets({"cooked": 4}) == {"cooked": 4}


def test_the_goals_of_the_week_under_review_are_that_weeks():
    """On Monday the review of last week showed the week that had just begun: 0 of 3."""
    ate = {"cooked_dates": ["2026-11-03", "2026-11-05", "2026-11-08", "2026-11-09"], "night_dates": ["2026-11-06"],
           "targets": {"cooked": 3, "dates": 2}}
    then = {g["id"]: g for g in review.goals_then(SUN, SUN + timedelta(days=1), **ate)}
    assert (then["cooked"]["count"], then["cooked"]["line"]) == (3, "Cooked at home 3 of 3 that week")
    assert then["dates"]["period"] == "this month"
    assert next(g for g in review.goals(SUN + timedelta(days=1), **ate) if g["id"] == "cooked")["count"] == 1
    after = {g["id"]: g for g in review.goals_then(date(2026, 11, 29), date(2026, 12, 1), **ate)}
    assert after["dates"]["period"] == "in November"
