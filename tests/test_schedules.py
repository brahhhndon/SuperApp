"""Schedules a person can change, across four schedulers in one process.

The thing worth testing here is not the store — it is that an override laid
over a *restart* wins. A schedule is registered by the code that owns the job,
every boot, from the same line that has always said `hour=3`. If the stored
choice did not beat that line, every edit would last exactly until the next
`docker compose up`, and the symptom would be a screen showing the schedule you
picked while the job ran on the old one.
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from core import schedules
from core.scheduler import Scheduler


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    # The environment variable, not the module attribute: the point of
    # `db_path()` is that it is read per call, and a test that patched around
    # it would not be exercising what the app does.
    monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
    schedules.reset()
    yield
    schedules.reset()


def a_section(feature, job_id, **kwargs):
    """One section's scheduler, built the way the real ones are."""
    scheduler = schedules.register(Scheduler(timezone="America/New_York"))
    scheduler.add(job_id, feature, lambda: None, "cron",
                  description="a job", **kwargs)
    return scheduler


class TestSeeingAllFourAtOnce:
    """There is not one scheduler, there are four — a leftover from four
    containers that the merge did not join. Listing what is scheduled cannot be
    a method on any of them."""

    def test_every_scheduler_shows_up_in_one_list(self):
        a_section("city", "city_backup", hour=4, minute=45)
        a_section("kitchen", "kitchen_backup", hour=3)
        a_section("dining", "nightly_backup", hour=3, minute=15)

        rows = schedules.describe()
        assert {r["feature"] for r in rows} == {"city", "kitchen", "dining"}
        # Sorted for a screen, not in registration order.
        assert [r["feature"] for r in rows] == ["city", "dining", "kitchen"]

    def test_registering_the_same_scheduler_twice_shows_it_once(self):
        """A section imported twice during startup must not appear twice."""
        scheduler = a_section("city", "city_backup", hour=4)
        schedules.register(scheduler)
        assert len(schedules.describe()) == 1

    def test_a_stopped_scheduler_is_forgotten_so_its_successor_is_not_listed_twice(self):
        """A section that stops and starts in one process builds a new
        scheduler each time (dining does). The stopped one must leave the list
        or every job id appears twice and `find()` answers with the dead copy."""
        first = a_section("dining", "nightly_backup", hour=3)
        schedules.unregister(first)
        second = a_section("dining", "nightly_backup", hour=3)

        assert [r["id"] for r in schedules.describe()] == ["nightly_backup"]
        assert schedules.find("nightly_backup")[0] is second
        schedules.unregister(first)               # forgetting twice is harmless

    def test_find_routes_to_the_owning_scheduler(self):
        city = a_section("city", "city_backup", hour=4)
        kitchen = a_section("kitchen", "kitchen_backup", hour=3)

        assert schedules.find("kitchen_backup")[0] is kitchen
        assert schedules.find("city_backup")[0] is city
        assert schedules.find("nope") == (None, None)


class TestAnOverrideBeatsTheCodeDefault:
    def test_it_survives_a_restart(self):
        a_section("kitchen", "kitchen_backup", hour=3)
        schedules.remember("kitchen_backup", "cron", {"day_of_week": "sun", "hour": 6})

        # The process restarts: every section registers its jobs again, from
        # the same line of code that has always said hour=3.
        schedules.reset()
        scheduler = a_section("kitchen", "kitchen_backup", hour=3)
        schedules.apply_saved(scheduler)

        [row] = scheduler.describe()
        assert row["kwargs"] == {"day_of_week": "sun", "hour": 6}

    def test_it_is_applied_before_the_scheduler_starts(self):
        """Not one cycle late. A job rescheduled to Sunday should not run on
        Monday first because the override arrived after `start`."""
        schedules.remember("kitchen_backup", "cron", {"day_of_week": "sun", "hour": 6})
        scheduler = a_section("kitchen", "kitchen_backup", hour=3)
        schedules.apply_saved(scheduler)
        scheduler.start()
        try:
            assert scheduler.next_run("kitchen_backup").endswith(
                ("06:00:00-04:00", "06:00:00-05:00"))
        finally:
            scheduler.shutdown()

    def test_a_job_with_no_override_keeps_its_default(self):
        schedules.remember("kitchen_backup", "cron", {"hour": 6})
        scheduler = a_section("city", "city_backup", hour=4, minute=45)
        schedules.apply_saved(scheduler)
        assert scheduler.describe()[0]["kwargs"] == {"hour": 4, "minute": 45}

    def test_forgetting_returns_it_to_the_default_on_the_next_boot(self):
        schedules.remember("kitchen_backup", "cron", {"hour": 6})
        schedules.forget("kitchen_backup")

        scheduler = a_section("kitchen", "kitchen_backup", hour=3)
        schedules.apply_saved(scheduler)
        assert scheduler.describe()[0]["kwargs"] == {"hour": 3}

    def test_a_disabled_job_stays_disabled_across_a_restart(self):
        """Asserted on when it next fires, not on the flag that says paused.

        This test existed, passed, and did not catch the bug it was written
        for. `enabled` is bookkeeping — `apply_saved` had always set it, so the
        flag was right — while `start()` ignored it and handed the job to
        APScheduler with a live fire time. The screen said paused, and the job
        ran every night. The only question that distinguishes the two is
        whether it is going to run.
        """
        schedules.remember("kitchen_backup", "cron", {"hour": 3}, enabled=False)
        scheduler = a_section("kitchen", "kitchen_backup", hour=3)
        schedules.apply_saved(scheduler)
        scheduler.start()
        try:
            assert scheduler.describe()[0]["enabled"] is False
            assert scheduler.next_run("kitchen_backup") is None, \
                "paused on the screen, but scheduled to run"
            # And it is present rather than skipped, so it can be resumed.
            assert scheduler._scheduler.get_job("kitchen_backup") is not None
            scheduler.set_enabled("kitchen_backup", True)
            assert scheduler.next_run("kitchen_backup") is not None
        finally:
            scheduler.shutdown()

    def test_an_enabled_job_is_not_paused_by_the_same_path(self):
        """The other half, so the fix above cannot pause everything."""
        scheduler = a_section("kitchen", "kitchen_backup", hour=3)
        schedules.apply_saved(scheduler)
        scheduler.start()
        try:
            assert scheduler.next_run("kitchen_backup") is not None
        finally:
            scheduler.shutdown()

    def test_an_override_for_a_job_that_no_longer_exists_is_kept(self):
        """Job ids come and go across versions. A schedule you set is cheaper
        to keep than to ask for again if the job comes back."""
        schedules.remember("a_job_from_last_year", "cron", {"hour": 6})
        scheduler = a_section("city", "city_backup", hour=4)

        assert schedules.apply_saved(scheduler) == 0
        assert "a_job_from_last_year" in schedules.saved()


class TestTheStoreDoesNotTakeAJobDown:
    def test_an_unreadable_row_falls_back_rather_than_hiding_the_job(self):
        """A row that cannot be parsed is worse than no row: it would leave a
        job unscheduled with nothing said about why."""
        schedules.remember("kitchen_backup", "cron", {"hour": 6})
        conn = sqlite3.connect(schedules.db_path())
        conn.execute("UPDATE schedule_overrides SET kwargs = 'not json'")
        conn.commit()
        conn.close()

        scheduler = a_section("kitchen", "kitchen_backup", hour=3)
        schedules.apply_saved(scheduler)
        assert scheduler.describe()[0]["kwargs"] == {"hour": 3}

    @pytest.mark.parametrize("stored", ["null", "[1, 2]", '"hour=5"', "3"])
    def test_a_row_of_the_wrong_shape_also_falls_back(self, stored):
        """Valid JSON that is not an object, which the parse check lets through.

        The guard above catches text that will not parse. These all parse, and
        all of them then raised out of `dict()` inside `apply_saved` — which
        runs at startup, so one bad row stopped all four sections from booting
        instead of costing one job its override. A guard that covers most of
        what it guards reads exactly like one that covers all of it.
        """
        schedules.remember("kitchen_backup", "cron", {"hour": 6})
        conn = sqlite3.connect(schedules.db_path())
        conn.execute("UPDATE schedule_overrides SET kwargs = ?", (stored,))
        conn.commit()
        conn.close()

        scheduler = a_section("kitchen", "kitchen_backup", hour=3)
        assert schedules.apply_saved(scheduler) == 0
        assert scheduler.describe()[0]["kwargs"] == {"hour": 3}

    def test_the_file_is_created_on_first_use(self):
        assert schedules.saved() == {}
        schedules.remember("j", "cron", {"hour": 1})
        assert json.loads(json.dumps(schedules.saved()))["j"]["kwargs"] == {"hour": 1}


class TestRunHistoryOutlivesARestart:
    """#29: `Job.last_result` lived in memory only, so after a deploy every
    nightly job read `last_result: None` and "did last night's backup run?"
    had no answer."""

    def _restart(self):
        """A new process: the schedulers are rebuilt from code, empty."""
        schedules.reset()

    def test_a_run_is_still_known_after_a_restart(self):
        scheduler = a_section("dining", "nightly_backup", hour=3)
        scheduler.run_now("nightly_backup")
        self._restart()

        a_section("dining", "nightly_backup", hour=3)
        row = schedules.describe()[0]
        assert row["last_result"]["ok"] is True
        assert row["last_result"]["ran_at"]
        assert row["last_result"]["ended_at"]

    def test_a_failure_keeps_its_reason(self):
        scheduler = schedules.register(Scheduler())

        def broken():
            raise sqlite3.OperationalError("database is locked")

        scheduler.add("career_backup", "career", broken, "cron", hour=2)
        scheduler.run_now("career_backup")
        self._restart()

        again = schedules.register(Scheduler())
        again.add("career_backup", "career", broken, "cron", hour=2)
        last = schedules.describe()[0]["last_result"]
        assert last["ok"] is False
        assert last["message"] == "OperationalError: database is locked"

    def test_a_run_the_restart_cut_off_says_so(self, monkeypatch):
        from datetime import datetime, timedelta

        schedules.HISTORY.started("money_backup", "money", datetime.now() - timedelta(hours=2))
        monkeypatch.setattr(schedules, "PROCESS_STARTED", datetime.now() - timedelta(minutes=5))
        a_section("money", "money_backup", hour=1)
        last = schedules.describe()[0]["last_result"]
        assert last["ok"] is False and last["interrupted"] is True
        assert "did not finish" in last["message"]

    def test_this_processs_own_run_wins_over_the_history(self):
        scheduler = a_section("city", "city_backup", hour=4)
        scheduler.run_now("city_backup")
        scheduler.jobs["city_backup"].func = lambda: "second"
        scheduler.run_now("city_backup")
        assert schedules.describe()[0]["last_result"]["message"] == "second"
        assert [r["message"] for r in schedules.runs("city_backup")] == ["second", "ok"]

    def test_the_history_is_bounded_per_job(self, monkeypatch):
        monkeypatch.setattr(schedules, "RUNS_KEPT", 3)
        scheduler = a_section("kitchen", "kitchen_backup", hour=3)
        for _ in range(5):
            scheduler.run_now("kitchen_backup")
        conn = sqlite3.connect(schedules.db_path())
        try:
            assert conn.execute("SELECT COUNT(*) FROM job_runs").fetchone()[0] == 3
        finally:
            conn.close()

    def test_a_quiet_job_writes_failures_but_not_every_success(self):
        scheduler = schedules.register(Scheduler())
        state = {"fail": False}

        def tick():
            if state["fail"]:
                raise RuntimeError("down")

        scheduler.add("outbox", "mirror", tick, "interval", quiet=True, seconds=5)
        for _ in range(5):
            scheduler.run_now("outbox")
        state["fail"] = True
        scheduler.run_now("outbox")
        state["fail"] = False
        scheduler.run_now("outbox")
        assert [r["ok"] for r in schedules.runs("outbox")] == [True, False, True]

    def test_a_history_that_cannot_be_written_does_not_break_the_job(self, monkeypatch):
        scheduler = a_section("trip", "trip_sync", hour=5)

        class Broken:
            def started(self, *a):
                raise sqlite3.OperationalError("disk I/O error")

            def finished(self, *a):
                raise sqlite3.OperationalError("disk I/O error")

        scheduler.recorder = Broken()
        assert scheduler.run_now("trip_sync")["ok"] is True

    def test_a_bare_scheduler_keeps_its_runs_in_memory(self, tmp_path):
        """Only a registered scheduler writes; a unit test's does not."""
        scheduler = Scheduler()
        scheduler.add("j", "f", lambda: None, "cron", hour=1)
        scheduler.run_now("j")
        assert scheduler.recorder is None
