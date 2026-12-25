"""The shared scheduler.

Registration and failure containment are tested without APScheduler running —
that is the part features depend on, and it is deterministic. `start()` is
exercised once to prove the wiring holds.
"""

from __future__ import annotations

import logging
import time

import pytest

from core.scheduler import JOB_DEFAULTS, Scheduler


@pytest.fixture
def scheduler():
    return Scheduler(timezone="America/New_York")


# ── Registration ─────────────────────────────────────────────────────────────


class TestRegistration:
    def test_features_register_their_own_jobs(self, scheduler):
        scheduler.add("nightly_backup", "dining", lambda: None, "cron", hour=3)
        scheduler.add("digest_backup", "city", lambda: None, "cron", hour=4)
        assert {j["feature"] for j in scheduler.describe()} == {"dining", "city"}

    def test_a_duplicate_id_is_refused(self, scheduler):
        """Two features silently claiming one id would mean only one job runs,
        and no sign of which."""
        scheduler.add("backup", "dining", lambda: None, "cron", hour=3)
        with pytest.raises(ValueError, match="duplicate job id"):
            scheduler.add("backup", "city", lambda: None, "cron", hour=4)

    def test_nothing_registered_starts_nothing(self, scheduler):
        assert scheduler.start() is None
        assert scheduler.running is False

    def test_describe_reports_before_anything_has_run(self, scheduler):
        scheduler.add("x", "dining", lambda: None, "cron", description="nightly at 3")
        entry = scheduler.describe()[0]
        assert entry["description"] == "nightly at 3"
        assert entry["last_result"] is None

    def test_description_defaults_to_the_id(self, scheduler):
        scheduler.add("nightly_backup", "dining", lambda: None, "cron")
        assert scheduler.describe()[0]["description"] == "nightly_backup"


# ── Failure containment ──────────────────────────────────────────────────────


class TestFailuresAreContained:
    def test_a_raising_job_does_not_escape(self, scheduler, caplog):
        """One job's exception must not be able to stop every other job from
        ever running again."""

        def boom():
            raise RuntimeError("provider down")

        scheduler.add("bad", "dining", boom, "cron")
        with caplog.at_level(logging.ERROR):
            result = scheduler.run_now("bad")
        assert result["ok"] is False
        assert "provider down" in result["message"]
        assert "scheduled job bad failed" in caplog.text

    def test_a_failure_is_recorded_not_just_swallowed(self, scheduler):
        """A job that hides its failures is invisible: something has to be able
        to answer "did the backup run last night, and did it work"."""
        scheduler.add("bad", "city", lambda: 1 / 0, "cron")
        scheduler.run_now("bad")
        assert scheduler.describe()[0]["last_result"]["ok"] is False

    def test_success_is_recorded_too(self, scheduler):
        scheduler.add("good", "dining", lambda: "wrote tracker-1.db", "cron")
        result = scheduler.run_now("good")
        assert result["ok"] is True
        assert result["message"] == "wrote tracker-1.db"

    def test_a_job_returning_nothing_still_reads_as_ok(self, scheduler):
        """Most job bodies return None. That must not read as failure."""
        scheduler.add("quiet", "dining", lambda: None, "cron")
        result = scheduler.run_now("quiet")
        assert result["ok"] is True
        assert result["message"] == "ok"
        assert result["ran_at"] is not None

    def test_one_job_failing_leaves_the_others_runnable(self, scheduler):
        ran = []
        scheduler.add("bad", "dining", lambda: 1 / 0, "cron")
        scheduler.add("good", "city", lambda: ran.append("city"), "cron")
        scheduler.run_now("bad")
        scheduler.run_now("good")
        assert ran == ["city"]

    def test_running_an_unknown_job_is_refused(self, scheduler):
        with pytest.raises(ValueError, match="no such job"):
            scheduler.run_now("nope")


# ── Options for a box that sleeps ────────────────────────────────────────────


class TestSleepingBoxDefaults:
    def test_the_defaults_are_the_ones_dining_chose(self):
        """A home server sleeps. Without coalesce a wake-up fires every missed
        run at once; without max_instances a slow run overlaps its own next
        start; without a grace time a late run is skipped entirely."""
        assert JOB_DEFAULTS == {
            "max_instances": 1,
            "coalesce": True,
            "misfire_grace_time": 3600,
        }

    def test_a_job_can_override_a_default(self, scheduler):
        job = scheduler.add("x", "dining", lambda: None, "cron", misfire_grace_time=60)
        assert job.kwargs["misfire_grace_time"] == 60


# ── Real APScheduler ─────────────────────────────────────────────────────────

pytest.importorskip("apscheduler", reason="APScheduler not installed")


class TestStart:
    def test_starting_and_stopping(self, scheduler):
        scheduler.add("x", "dining", lambda: None, "interval", hours=6)
        started = scheduler.start()
        try:
            assert started is not None and scheduler.running is True
            assert [j.id for j in started.get_jobs()] == ["x"]
        finally:
            scheduler.shutdown()
        assert scheduler.running is False

    def test_starting_twice_returns_the_same_scheduler(self, scheduler):
        scheduler.add("x", "dining", lambda: None, "interval", hours=6)
        first = scheduler.start()
        try:
            assert scheduler.start() is first
        finally:
            scheduler.shutdown()

    def test_the_defaults_reach_the_real_job(self, scheduler):
        scheduler.add("x", "dining", lambda: None, "interval", hours=6)
        started = scheduler.start()
        try:
            job = started.get_job("x")
            assert job.max_instances == 1
            assert job.coalesce is True
            assert job.misfire_grace_time == 3600
        finally:
            scheduler.shutdown()

    def test_describe_reports_when_a_job_next_runs(self, scheduler):
        """dining's calendar screen shows the next sync time, so this has to
        survive the move onto the shared scheduler."""
        scheduler.add("x", "dining", lambda: None, "interval", hours=6)
        scheduler.start()
        try:
            assert scheduler.describe()[0]["next_run"] is not None
        finally:
            scheduler.shutdown()

    def test_next_run_is_none_before_starting(self, scheduler):
        scheduler.add("x", "dining", lambda: None, "interval", hours=6)
        assert scheduler.next_run("x") is None

    def test_next_run_for_an_unknown_job_is_none(self, scheduler):
        assert scheduler.next_run("nope") is None


class TestAFailingJobSaysSo:
    """`_wrap` is the one place every scheduled job in all three sections passes
    through, which makes it the only place that can notice something has been
    failing. Before this, a job could fail every six hours for a week and leave
    nothing but a line in `docker logs` — a place nobody looks until they
    already suspect a problem.
    """

    @pytest.fixture(autouse=True)
    def _clean(self, monkeypatch):
        from core import notify

        notify.reset()
        monkeypatch.setenv("NOTIFY_URL", "https://ntfy.example/topic")
        yield
        notify.reset()

    def _capture(self, monkeypatch):
        from core import notify

        sent = []
        monkeypatch.setattr(notify, "send",
                            lambda title, body, **k: sent.append((title, body, k)) or True)
        return sent

    def _run_once(self, func):
        from core.scheduler import Scheduler

        s = Scheduler()
        job = s.add("j", "dining", func, "cron", hour=3, description="Nightly backup")
        s._wrap(job)()
        return job

    def test_a_failure_is_announced(self, monkeypatch):
        sent = self._capture(monkeypatch)

        def boom():
            raise RuntimeError("disk full")

        self._run_once(boom)
        assert len(sent) == 1
        title, body, kwargs = sent[0]
        assert "failing" in title
        assert "disk full" in body
        assert kwargs.get("priority") == "high"

    def test_a_success_after_a_failure_is_announced(self, monkeypatch):
        sent = self._capture(monkeypatch)

        def boom():
            raise RuntimeError("disk full")

        self._run_once(boom)
        self._run_once(lambda: "wrote 3 files")
        assert len(sent) == 2
        assert "working again" in sent[1][0]

    def test_a_job_that_has_always_worked_says_nothing(self, monkeypatch):
        sent = self._capture(monkeypatch)
        for _ in range(3):
            self._run_once(lambda: "ok")
        assert sent == []

    def test_the_same_failure_every_run_sends_one_message(self, monkeypatch):
        sent = self._capture(monkeypatch)

        def boom():
            raise RuntimeError("still broken")

        for _ in range(5):
            self._run_once(boom)
        assert len(sent) == 1

    def test_the_job_still_records_its_result(self, monkeypatch):
        """The notification is an addition. Whatever read `last_result` before
        must keep working."""
        self._capture(monkeypatch)

        def boom():
            raise RuntimeError("nope")

        job = self._run_once(boom)
        assert job.last_result["ok"] is False
        assert "nope" in job.last_result["message"]

    def test_a_broken_notifier_cannot_break_the_job(self, monkeypatch):
        """It runs inside the wrapper. If reporting can raise, one unreachable
        endpoint stops every scheduled job in the process.

        The job has to *fail first*: a first success is not a transition, so
        nothing is sent and the first version of this test proved nothing at
        all — it monkeypatched an exploding sender and then took a path that
        never called it.
        """
        from core import notify

        def explode(*a, **k):
            raise RuntimeError("notifier is down")

        monkeypatch.setattr(notify, "send", explode)

        def boom():
            raise RuntimeError("the job itself failed")

        failing = self._run_once(boom)          # transition -> tries to send
        assert failing.last_result["ok"] is False
        assert "the job itself failed" in failing.last_result["message"]

        recovering = self._run_once(lambda: "fine")   # transition again
        assert recovering.last_result["ok"] is True


class TestStartingARunInTheBackground:
    """`run_now` runs a job in the caller's thread. That is right for a test and
    wrong for a request: these jobs do web searches and model calls, and
    Cloudflare's proxy abandons a request after 100 seconds — so a "Run now"
    pressed through the tunnel answered 524 while the job carried on and
    succeeded, which is exactly what makes someone press it again."""

    def _blocking(self, scheduler, job_id="slow"):
        import threading

        release = threading.Event()
        entered = threading.Event()

        def body():
            entered.set()
            release.wait(5)
            return "done"

        scheduler.add(job_id, "test", body, "interval", hours=1)
        return entered, release

    def test_it_returns_before_the_job_has_finished(self, scheduler):
        entered, release = self._blocking(scheduler)
        try:
            scheduler.start_now("slow")
            assert entered.wait(5), "the job never started"
            # The whole point: back here with the job still going.
            assert scheduler.jobs["slow"].running is True
            assert scheduler.describe()[0]["running"] is True
            assert scheduler.jobs["slow"].last_result is None
        finally:
            release.set()

        for _ in range(500):
            if not scheduler.jobs["slow"].running:
                break
            time.sleep(0.01)
        assert scheduler.jobs["slow"].running is False
        # And the result lands where a scheduled run's does.
        assert scheduler.jobs["slow"].last_result["ok"] is True
        assert scheduler.jobs["slow"].last_result["message"] == "done"

    def test_a_second_run_is_refused_while_one_is_in_flight(self, scheduler):
        """Not queued and not run alongside. `max_instances=1` only protects the
        scheduled path, so without this a "Run now" during a nightly backup put
        two writers on one database."""
        entered, release = self._blocking(scheduler)
        try:
            scheduler.start_now("slow")
            assert entered.wait(5)
            with pytest.raises(RuntimeError, match="already running"):
                scheduler.start_now("slow")
        finally:
            release.set()

    def test_the_schedule_does_not_start_a_second_copy_during_a_run_now(self, scheduler):
        """review Nov 15 F5: the cron path never looked at `running`, so a fire
        during a manual run started a second copy, and whichever finished first
        cleared `running` while the other still wrote."""
        calls = []
        entered, release = self._blocking(scheduler)
        original = scheduler.jobs["slow"].func
        scheduler.jobs["slow"].func = lambda: calls.append(1) or original()
        try:
            scheduler.start_now("slow")
            assert entered.wait(5)
            scheduler._wrap(scheduler.jobs["slow"])()       # what APScheduler calls on a fire
            assert len(calls) == 1
            assert scheduler.jobs["slow"].running is True
        finally:
            release.set()

    def test_running_is_cleared_even_when_the_job_raises(self, scheduler):
        """It is what a waiting screen polls on. A job that raised past this
        would read as running forever, and the screen would poll until someone
        closed the tab."""
        scheduler.add("bad", "test", lambda: 1 / 0, "interval", hours=1)
        scheduler.start_now("bad")

        for _ in range(500):
            if not scheduler.jobs["bad"].running:
                break
            time.sleep(0.01)
        assert scheduler.jobs["bad"].running is False
        assert scheduler.jobs["bad"].last_result["ok"] is False
        # And it can be started again afterwards.
        scheduler.start_now("bad")

    def test_a_spawn_that_fails_does_not_leave_the_job_running(self, scheduler, monkeypatch):
        """`running` is set before there is a thread to clear it in its
        `finally`, so a failed spawn would mark the job running for ever and
        "Run now" would answer 409 until the process restarted."""
        import threading

        import core.scheduler as module

        class Refuses(threading.Thread):
            def start(self):
                raise RuntimeError("can't start new thread")

        scheduler.add("j", "test", lambda: "ok", "cron", hour=3)
        monkeypatch.setattr(module.threading, "Thread", Refuses)
        with pytest.raises(RuntimeError, match="can't start new thread"):
            scheduler.start_now("j")
        assert scheduler.jobs["j"].running is False

        monkeypatch.undo()
        scheduler.start_now("j")          # and it is startable again

    def test_starting_something_that_is_not_there(self, scheduler):
        with pytest.raises(ValueError, match="no such job"):
            scheduler.start_now("nope")

    def test_a_scheduled_run_also_reports_running(self, scheduler):
        """`running` is set by the wrapper, not by `start_now`, so the screen
        follows a nightly job that happens to be going while it is open."""
        entered, release = self._blocking(scheduler)
        try:
            import threading

            thread = threading.Thread(target=scheduler._wrap(scheduler.jobs["slow"]))
            thread.start()
            assert entered.wait(5)
            assert scheduler.describe()[0]["running"] is True
        finally:
            release.set()
            thread.join(5)
        assert scheduler.jobs["slow"].running is False


class TestChangingAScheduleWhileItRuns:
    """`add` only works before `start` — it builds the APScheduler jobs once
    and never looks again. That was right while a schedule was a line of code
    and a rebuild; it is not once a schedule is something a person edits,
    because the edit has to take effect without restarting a process four
    sections share."""

    def _running(self):
        scheduler = Scheduler(timezone="America/New_York")
        scheduler.add("j", "demo", lambda: None, "cron", hour=3, minute=0,
                      description="nightly")
        scheduler.start()
        return scheduler

    def test_the_live_schedule_actually_moves(self):
        scheduler = self._running()
        try:
            before = scheduler.next_run("j")
            scheduler.reschedule("j", "cron", day_of_week="fri", hour=8, minute=30)
            assert scheduler.next_run("j") != before
            assert scheduler.next_run("j").endswith(("08:30:00-04:00", "08:30:00-05:00"))
        finally:
            scheduler.shutdown()

    def test_the_stored_job_moves_with_it(self):
        """Two records of one fact: the live scheduler decides when it fires,
        `self.jobs` is what `describe()` reports and what a restart rebuilds
        from. Letting them disagree means a screen showing one schedule while
        another one runs."""
        scheduler = self._running()
        try:
            scheduler.reschedule("j", "cron", day_of_week="fri", hour=8)
            [row] = scheduler.describe()
            assert row["kwargs"] == {"day_of_week": "fri", "hour": 8}
        finally:
            scheduler.shutdown()

    def test_a_trigger_the_scheduler_refuses_changes_nothing(self):
        """Validated before anything is kept. A cron expression that does not
        parse should leave the old schedule running rather than stopping the
        job and storing something unusable."""
        scheduler = self._running()
        try:
            before = scheduler.describe()[0]["kwargs"]
            with pytest.raises(Exception):  # noqa: B017 — any refusal will do
                scheduler.reschedule("j", "cron", day_of_week="notaday")
            assert scheduler.describe()[0]["kwargs"] == before
            assert scheduler.next_run("j") is not None
        finally:
            scheduler.shutdown()

    def test_pausing_keeps_the_schedule_it_had(self):
        """Paused rather than removed, so turning it back on does not require
        knowing what it used to be — which is the whole reason someone turns a
        job off for a week rather than deleting it."""
        scheduler = self._running()
        try:
            scheduler.set_enabled("j", False)
            assert scheduler.next_run("j") is None
            assert scheduler.describe()[0]["enabled"] is False

            scheduler.set_enabled("j", True)
            assert scheduler.next_run("j") is not None
            assert scheduler.describe()[0]["kwargs"] == {"hour": 3, "minute": 0}
        finally:
            scheduler.shutdown()

    def test_rescheduling_a_paused_job_leaves_it_paused(self):
        """Changing when something would run if it were on is not turning it on.

        `reschedule_job` assigns a next fire time, and a job with a fire time is
        not paused — so editing a paused job's schedule silently resumed it
        while `enabled`, and therefore the screen, still said paused.
        """
        scheduler = Scheduler()
        scheduler.add("j", "test", lambda: "ok", "interval", hours=6)
        scheduler.start()
        try:
            scheduler.set_enabled("j", False)
            scheduler.reschedule("j", "cron", hour=4)

            assert scheduler.jobs["j"].enabled is False
            assert scheduler.next_run("j") is None, "editing the schedule resumed it"
            # The new schedule was still recorded, so resuming uses it.
            assert scheduler.jobs["j"].kwargs == {"hour": 4}
            scheduler.set_enabled("j", True)
            assert scheduler.next_run("j") is not None
        finally:
            scheduler.shutdown()

    def test_restoring_the_default_resumes_a_paused_job(self):
        """`restore_default` clears the override, and a pause is part of one."""
        scheduler = Scheduler()
        scheduler.add("j", "test", lambda: "ok", "cron", hour=3)
        scheduler.start()
        try:
            scheduler.reschedule("j", "cron", hour=9)
            scheduler.set_enabled("j", False)
            scheduler.restore_default("j")

            assert scheduler.jobs["j"].enabled is True
            assert scheduler.jobs["j"].kwargs == {"hour": 3}
            assert scheduler.next_run("j") is not None
        finally:
            scheduler.shutdown()

    def test_rescheduling_something_that_is_not_there(self):
        scheduler = self._running()
        try:
            with pytest.raises(ValueError, match="no such job"):
                scheduler.reschedule("nope", "cron", hour=1)
        finally:
            scheduler.shutdown()

    def test_execution_settings_are_not_passed_as_trigger_options(self):
        """JOB_DEFAULTS carries misfire grace, coalescing and max instances,
        which belong to add_job and which reschedule_job rejects."""
        scheduler = self._running()
        try:
            scheduler.reschedule("j", "interval", minutes=30)
            assert scheduler.next_run("j") is not None
        finally:
            scheduler.shutdown()

    def test_a_job_remembers_what_its_own_code_asked_for(self):
        """"Put it back" cannot be answered otherwise: `trigger` and `kwargs`
        have been overwritten by the time anyone asks, and the default lives in
        a function that already ran."""
        scheduler = self._running()
        try:
            scheduler.reschedule("j", "cron", day_of_week="sun", hour=6)
            scheduler.set_enabled("j", False)

            scheduler.restore_default("j")

            [row] = scheduler.describe()
            assert row["kwargs"] == {"hour": 3, "minute": 0}
            assert row["enabled"] is True
            assert scheduler.next_run("j") is not None
        finally:
            scheduler.shutdown()

    def test_an_unknown_trigger_alias_raises_lookup_error(self):
        """Pinned because the route catches it by name. APScheduler raises a
        bare LookupError, which is KeyError's *parent* — catching the child let
        a typo through as a 500."""
        scheduler = self._running()
        try:
            with pytest.raises(LookupError):
                scheduler.reschedule("j", "crn", hour=3)
        finally:
            scheduler.shutdown()


# ── Runs the app was down for ────────────────────────────────────────────────


class TestMissedRuns:
    """The host stops the container at 05:00 every night, and APScheduler keeps its jobs in memory."""

    @pytest.fixture
    def history(self, monkeypatch, tmp_path):
        from core import schedules

        monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
        return schedules.HISTORY

    @staticmethod
    def _made_up(history, catch_up=0, enabled=True, hours_ago=1, **kwargs):
        """Whether a job due an hour ago is run at the start."""
        import threading
        from datetime import datetime, timedelta
        from zoneinfo import ZoneInfo

        ran = threading.Event()
        due = datetime.now(ZoneInfo("America/New_York")) - timedelta(hours=hours_ago)
        scheduler = Scheduler(timezone="America/New_York")
        scheduler.recorder = history
        kwargs = kwargs or {"hour": due.hour, "minute": due.minute}
        scheduler.add("money_sync", "money", ran.set, "cron", catch_up=catch_up, **kwargs).enabled = enabled
        scheduler.start()
        try:
            return ran.wait(0.6)
        finally:
            scheduler.shutdown()

    @staticmethod
    def _ran(history, hours_ago, finished=True, ok=True):
        from datetime import datetime, timedelta

        at = datetime.now() - timedelta(hours=hours_ago)
        run = history.started("money_sync", "money", at)
        if finished:
            history.finished(run, "money_sync", "money", at, at, ok, "")

    def test_a_missed_run_is_made_up(self, history):
        self._ran(history, 13)
        assert self._made_up(history)

    def test_a_run_the_stop_cut_short_is_made_up(self, history):
        self._ran(history, 13)
        self._ran(history, 0.99, finished=False)
        assert self._made_up(history)

    @pytest.mark.parametrize("ok", [True, False])
    def test_one_that_finished_is_not_run_again(self, history, ok):
        self._ran(history, 0.99, ok=ok)
        assert not self._made_up(history)

    def test_a_new_install_makes_nothing_up(self, history):
        assert not self._made_up(history)

    def test_a_paused_job_and_one_that_did_not_ask_are_left_alone(self, history):
        self._ran(history, 13)
        assert not self._made_up(history, enabled=False)
        assert not self._made_up(history, catch_up=None)

    def test_a_history_that_cannot_be_read_does_not_stop_the_start(self, history, monkeypatch):
        monkeypatch.setattr(type(history), "finished_since", lambda *a: 1 / 0)
        assert not self._made_up(history)
