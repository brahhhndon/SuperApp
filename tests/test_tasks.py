"""The shared background runner.

Every assertion here is about one of the two things that made the synchronous
version wrong: that `start` comes back before the work is done, and that the
answer is still findable afterwards. A backgrounded task whose result cannot be
retrieved has not fixed the 524 — it has moved the lost answer somewhere else.
"""

from __future__ import annotations

import threading
import time

import pytest

from core import tasks


@pytest.fixture(autouse=True)
def clean():
    tasks.reset()
    yield
    tasks.reset()


def settle(key, timeout=5.0):
    """Wait for a task to finish, bounded. Never a bare `while`."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not tasks.running(key):
            return True
        time.sleep(0.005)
    return False


class TestItComesBackBeforeTheWorkIsDone:
    def test_start_returns_while_the_work_is_still_going(self):
        entered, release = threading.Event(), threading.Event()

        def slow():
            entered.set()
            release.wait(5)
            return {"found": 3}

        tasks.start("discovery", slow)
        assert entered.wait(5), "the work never started"
        try:
            # The whole point: back here, with it still running.
            assert tasks.running("discovery") is True
            state = tasks.state("discovery")
            assert state["running"] is True
            assert state["result"] is None
            assert state["elapsed_seconds"] >= 0
        finally:
            release.set()

        assert settle("discovery")
        assert tasks.state("discovery")["result"] == {"found": 3}

    def test_a_second_start_is_refused_rather_than_run_alongside(self):
        entered, release = threading.Event(), threading.Event()
        tasks.start("discovery", lambda: (entered.set(), release.wait(5))[0])
        assert entered.wait(5)
        try:
            with pytest.raises(tasks.AlreadyRunning, match="discovery"):
                tasks.start("discovery", lambda: None)
        finally:
            release.set()
        assert settle("discovery")

    def test_it_can_be_started_again_once_it_has_finished(self):
        tasks.start("discovery", lambda: "first")
        assert settle("discovery")
        tasks.start("discovery", lambda: "second")
        assert settle("discovery")
        assert tasks.state("discovery")["result"] == "second"


class TestAFailedSpawnIsNotAStuckTask:
    """`running` is set under the lock *before* there is a thread to clear it.

    So a spawn that fails — thread exhaustion, memory pressure — leaves the
    task marked running with nothing about to finish it, and every later start
    answers "already running" until the process restarts. Rare and permanent,
    which is the bad combination: the screen would say a discovery run was in
    flight, for ever, and the button would refuse to do anything.
    """

    def _refuse_threads(self, monkeypatch):
        import threading

        class Refuses(threading.Thread):
            def start(self):
                raise RuntimeError("can't start new thread")

        monkeypatch.setattr(tasks.threading, "Thread", Refuses)

    def test_the_failure_reaches_the_caller(self, monkeypatch):
        self._refuse_threads(monkeypatch)
        with pytest.raises(RuntimeError, match="can't start new thread"):
            tasks.start("k", lambda: "ok")

    def test_it_does_not_leave_the_task_running(self, monkeypatch):
        self._refuse_threads(monkeypatch)
        with pytest.raises(RuntimeError):
            tasks.start("k", lambda: "ok")
        assert tasks.running("k") is False
        assert tasks.state("k")["error"] == "could not start"

    def test_it_can_be_started_again_afterwards(self, monkeypatch):
        self._refuse_threads(monkeypatch)
        with pytest.raises(RuntimeError):
            tasks.start("k", lambda: "ok")
        monkeypatch.undo()

        tasks.start("k", lambda: "recovered")
        assert settle("k")
        assert tasks.state("k")["result"] == "recovered"


class TestTheAnswerOutlivesTheRun:
    """Backgrounding the work only helps if the result is still there when
    someone comes back — a phone that locked mid-run has to be able to ask."""

    def test_a_finished_task_keeps_its_result(self):
        tasks.start("k", lambda: [1, 2, 3])
        assert settle("k")
        state = tasks.state("k")
        assert state["running"] is False
        assert state["result"] == [1, 2, 3]
        assert state["error"] is None
        assert state["finished_at"] is not None

    def test_a_failure_is_recorded_rather_than_lost(self):
        tasks.start("k", lambda: 1 / 0)
        assert settle("k")
        state = tasks.state("k")
        assert state["running"] is False
        assert "ZeroDivisionError" in state["error"]
        assert state["result"] is None

    def test_running_is_cleared_even_when_the_work_raises(self):
        """It is what a polling screen waits on. A task that raised past this
        would read as running for ever."""
        tasks.start("k", lambda: 1 / 0)
        assert settle("k"), "left running after raising"

    def test_an_unknown_task_has_no_state_rather_than_a_fake_one(self):
        assert tasks.state("never-started") is None
        assert tasks.running("never-started") is False

    def test_elapsed_stops_climbing_once_it_has_finished(self):
        tasks.start("k", lambda: "done")
        assert settle("k")
        first = tasks.state("k")["elapsed_seconds"]
        time.sleep(0.05)
        assert tasks.state("k")["elapsed_seconds"] == first


class TestProgress:
    def test_work_can_say_where_it_has_got_to(self):
        entered, release = threading.Event(), threading.Event()

        def slow():
            tasks.report("k", tier="pages", tier_index=1, tier_total=3)
            entered.set()
            release.wait(5)
            tasks.report("k", tier_index=3)
            return "done"

        tasks.start("k", slow)
        assert entered.wait(5)
        try:
            assert tasks.state("k")["progress"] == {
                "tier": "pages", "tier_index": 1, "tier_total": 3}
        finally:
            release.set()
        assert settle("k")
        # Merged, not replaced: reporting an index later does not erase the
        # tier name reported earlier.
        assert tasks.state("k")["progress"] == {
            "tier": "pages", "tier_index": 3, "tier_total": 3}

    def test_reporting_against_an_unstarted_key_is_harmless(self):
        """The same pipeline runs from a schedule, where nothing started a
        task. Progress calls inside it must not raise there."""
        tasks.report("not-started", tier="pages")
        assert tasks.state("not-started") is None
