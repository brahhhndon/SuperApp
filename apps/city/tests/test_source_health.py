"""The diagnostic that says which scrapers are still working.

It had no tests at all, which is worth saying plainly: this is the function
recommended for deciding whether a source has died, and nothing checked what it
reports. Reading it turned up a comparison that can be made meaningless from
the query string.
"""

from __future__ import annotations

import time

import pytest

import city as app


@pytest.fixture
def health_db(tmp_path, monkeypatch):
    """A health database per test, and never the real one."""
    monkeypatch.setattr(app, "HEALTH_DB", str(tmp_path / "health.db"))
    monkeypatch.setattr(app, "_health_ready", False)
    monkeypatch.setattr(app, "HEALTH_MIN_RUNS", 3)
    yield


def record(source: str, count: int, days_ago: float, weekend: int = 0) -> None:
    conn = app._health_conn()
    conn.execute(
        "INSERT INTO source_runs (ts, source, count, date_str, weekend) VALUES (?,?,?,?,?)",
        (time.time() - days_ago * 86400, source, count, "2026-09-03", weekend),
    )
    conn.commit()
    conn.close()


def status_of(report: dict, source: str) -> str:
    return next(r["status"] for r in report["sources"] if r["source"] == source)


class TestJudgingASourceAgainstItself:
    def test_a_steady_source_reads_ok(self, health_db):
        for day in range(1, 12):
            record("Eventbrite", 30, day)
        record("Eventbrite", 28, 0.1)
        assert status_of(app.source_health(), "Eventbrite") == "ok"

    def test_a_source_that_stopped_reads_silent(self, health_db):
        for day in range(2, 12):
            record("Dice.fm", 9, day)
        record("Dice.fm", 0, 0.1)
        assert status_of(app.source_health(), "Dice.fm") == "silent"

    def test_a_source_at_a_third_of_its_usual_reads_degraded(self, health_db):
        for day in range(2, 12):
            record("Luma", 30, day)
        record("Luma", 8, 0.1)
        assert status_of(app.source_health(), "Luma") == "degraded"

    def test_weekend_searches_do_not_raise_the_bar_for_a_one_day_night(self, health_db):
        """Nov 15 review: a weekend search counts four days under the same
        source as the one-day probe, and inflated its baseline."""
        for day in range(2, 12):
            record("Luma", 30, day)
            record("Luma", 120, day + 0.5, weekend=1)
        record("Luma", 28, 0.1)
        assert status_of(app.source_health(), "Luma") == "ok"

    def test_a_new_source_is_not_accused(self, health_db):
        # A fresh install has one run of everything. Calling that a dead
        # scraper on day one is how a diagnostic gets ignored.
        record("the skint", 12, 0.1)
        report = app.source_health()
        assert status_of(report, "the skint") == "not enough history"
        assert report["healthy"] is True

    def test_volumes_are_not_compared_between_sources(self, health_db):
        # 25 permit rows and 2 Meetup events are both healthy. The whole point.
        for day in range(2, 12):
            record("NYC Events", 25, day)
            record("Meetup", 2, day)
        record("NYC Events", 24, 0.1)
        record("Meetup", 2, 0.1)
        report = app.source_health()
        assert report["healthy"] is True


class TestTheWindowsMustNotOverlap:
    def test_a_recent_window_wider_than_the_baseline_still_judges(self, health_db):
        # The route accepts hours up to 720 and days up to 90, so
        # ?hours=720&days=14 asks for a 30-day "recent" inside a 14-day
        # baseline. With the baseline including the recent rows, every source
        # was compared against itself and reported ok — a dead scraper included.
        for day in range(2, 12):
            record("Songkick", 40, day)
        record("Songkick", 0, 0.1)

        report = app.source_health(recent_hours=720, baseline_days=14)
        assert status_of(report, "Songkick") != "ok", (
            "a silent source read as healthy because recent and baseline were "
            "the same rows"
        )

    def test_a_long_dead_source_is_not_relabeled_as_never_working(self, health_db):
        # Eight days of zeros drag a 14-day baseline's median to zero, and the
        # b_med == 0 branch then reports a source that worked for years as one
        # that never returned anything.
        for day in range(9, 15):
            record("Reddit", 20, day)
        for day in range(0, 9):
            record("Reddit", 0, day + 0.1)

        assert status_of(app.source_health(), "Reddit") == "silent"


class TestFailingSafely:
    def test_an_unwritable_database_says_so_rather_than_raising(
            self, tmp_path, monkeypatch):
        monkeypatch.setattr(app, "HEALTH_DB", "/nonexistent-dir/health.db")
        monkeypatch.setattr(app, "_health_ready", False)
        report = app.source_health()
        assert report["success"] is False

    def test_no_history_at_all_is_not_healthy(self, health_db):
        """It used to be: an empty table read as "healthy", which is how the
        09:10 check stayed quiet the whole time nothing was measured."""
        report = app.source_health()
        assert report["success"] is True
        assert report["sources"] == []
        assert report["healthy"] is False and report["stale"] is True
        assert "nothing to judge" in report["note"]


class TestNoRunsIsNotHealth:
    """Live on 2026-11-13: every source "no recent runs", Do NYC at zero for
    three runs against a median of 33, and the report said healthy."""

    def test_a_week_with_no_runs_is_unhealthy(self, health_db):
        for day in range(8, 14):
            record("Do NYC", 33, day)
            record("Eventbrite", 30, day)
        report = app.source_health(recent_hours=24, baseline_days=14)
        assert status_of(report, "Do NYC") == "no recent runs"
        assert report["healthy"] is False and report["stale"] is True
        assert set(report["needs_attention"]) == {"Do NYC", "Eventbrite"}

    def test_a_probed_source_missing_from_last_night_is_named(self, health_db):
        for day in range(2, 12):
            record("Do NYC", 33, day)
            record("Dice.fm", 9, day)
        record("Dice.fm", 9, 0.1)                 # the probe ran; Do NYC was not in it
        report = app.source_health()
        assert report["stale"] is False
        assert report["needs_attention"] == ["Do NYC"]

    def test_a_model_backed_source_is_not_accused_of_going_unasked(self, health_db):
        """The skint is asked only by a search (it costs a model call), so on a
        quiet week it has no recent runs, and that is not a fault."""
        for day in range(2, 12):
            record("the skint", 30, day)
            record("Dice.fm", 9, day)
        record("Dice.fm", 9, 0.1)
        report = app.source_health()
        assert status_of(report, "the skint") == "no recent runs"
        assert report["healthy"] is True


class TestTheNightlyProbe:
    """Asks every no-model source for tomorrow and records it, so health has a
    run per source every day whether or not anyone searched."""

    @pytest.fixture
    def fetchers(self, monkeypatch, health_db):
        import datetime

        monkeypatch.setattr(app, "_today", lambda: datetime.datetime.now(app.NYC_TZ).date())
        monkeypatch.delenv("TICKETMASTER_API_KEY", raising=False)
        monkeypatch.setattr(app, "MEETUP_API_TOKEN", "")
        asked = []

        def returning(label, events):
            async def fetch(*args, **kwargs):
                asked.append(label)
                if isinstance(events, Exception):
                    raise events
                return events
            return fetch

        here = {"title": "x", "address": "99 Scott Ave, Brooklyn, NY 11237", "zip_code": "11237"}
        london = {"title": "y", "address": "Hackney Wick, London E9"}
        for name, events in {
            "_fetch_eventbrite": [here] * 3, "_fetch_nyc_parks": [here], "_fetch_nyc_parks_programs": [here],
            "_fetch_reddit": [], "_fetch_ra": [london] * 4 + [here], "_fetch_luma": [here],
            "_fetch_meetup": [here], "_fetch_donyc": RuntimeError("site changed"), "_fetch_dice": [here],
            "_fetch_songkick": [here], "_fetch_ticketmaster": [here],
            "_fetch_skint": [here], "_fetch_local_blogs": [here],
        }.items():
            monkeypatch.setattr(app, name, returning(name, events))
        monkeypatch.setattr(app, "ENABLED_BOROUGHS", ["brooklyn"])
        return asked

    def test_it_spends_no_model_call_and_skips_what_is_not_configured(self, fetchers):
        import asyncio

        results = asyncio.run(app.probe_sources())
        assert "_fetch_skint" not in fetchers and "_fetch_local_blogs" not in fetchers
        assert "Ticketmaster" not in results and "Meetup" not in results
        assert results["Eventbrite"] == {"count": 3, "off_city": 0, "error": None}

    def test_zero_and_failure_and_off_city_are_recorded(self, fetchers):
        import asyncio

        results = asyncio.run(app.probe_sources())
        assert results["Reddit"]["count"] == 0
        assert results["Do NYC"]["count"] == 0 and "site changed" in results["Do NYC"]["error"]
        assert results["Resident Advisor"] == {"count": 5, "off_city": 4, "error": None}
        report = app.source_health()
        assert report["stale"] is False
        assert status_of(report, "Resident Advisor") == "off-city"
        assert "Resident Advisor" in report["needs_attention"]

    def test_the_job_fails_when_every_source_is_empty(self, fetchers, monkeypatch):
        import backups

        async def nothing(*a, **k):
            return {"Eventbrite": {"count": 0, "off_city": 0, "error": None}}

        monkeypatch.setattr(app, "probe_sources", nothing)
        with pytest.raises(RuntimeError):
            backups.run_source_probe()


class TestTheRouteKeepsAComparisonPossible:
    """`?hours=720&days=14` is a 30-day recent window in a 14-day baseline."""

    def _report(self, hours, days):
        from fastapi import Request

        class Q:
            def __init__(self, params):
                self._p = params

            def get(self, key, default=None):
                return self._p.get(key, default)

        class Req:
            def __init__(self, params):
                self.query_params = Q(params)

        return app.get_source_health(Req({"hours": str(hours), "days": str(days)}))

    def test_the_baseline_is_widened_to_hold_the_recent_window(self, health_db):
        for day in range(2, 40):
            record("Songkick", 40, day)
        record("Songkick", 0, 0.1)

        report = self._report(720, 14)
        assert report["window"]["baseline_days"] > 30, (
            "asked for a 30-day recent window inside a 14-day baseline and got "
            "no comparison period at all"
        )
        # "ok" is the right answer to the question actually asked: over thirty
        # days this source has a median of 40 and one zero day, which is fine.
        # The point is that a judgment is possible at all — before the split
        # this compared a set to itself, and after it without the widening
        # there was no baseline left to compare against.
        assert status_of(report, "Songkick") == "ok"
        assert report["sources"][0]["baseline_runs"] > 0

    def test_a_wide_window_still_catches_a_source_that_died_inside_it(self, health_db):
        # Thirty days of nothing, after a year of working.
        for day in range(31, 60):
            record("Dice.fm", 9, day)
        for day in range(0, 30):
            record("Dice.fm", 0, day + 0.1)

        assert status_of(self._report(720, 14), "Dice.fm") == "silent"

    def test_the_defaults_are_left_alone(self, health_db):
        record("Luma", 5, 0.1)
        report = self._report(24, 14)
        assert report["window"] == {"recent_hours": 24, "baseline_days": 14}
