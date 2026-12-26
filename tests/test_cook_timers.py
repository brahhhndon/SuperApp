"""Cook timers that ring with the phone locked (core/cook_timers.py)."""

from __future__ import annotations

import threading
import time

import pytest

from core import cook_timers


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(cook_timers, "path", lambda: str(tmp_path / "timers.db"))
    yield
    cook_timers.disarm_all()
    # A test that calls _fire itself leaves the real thread waiting, out of disarm_all's reach. It woke
    # 30s later, in another test, and made a database in that one's folder (Dec 24, on a busy Mac).
    for thread in threading.enumerate():
        if isinstance(thread, threading.Timer):
            thread.cancel()


def test_a_timer_sends_one_push_at_its_end_and_is_gone():
    sent = []
    cook_timers.schedule("t1", "Simmer the pork", time.time() + 30)
    assert [t["name"] for t in cook_timers.running()] == ["Simmer the pork"]
    cook_timers._fire("t1", send=lambda timer: sent.append(timer) or {"sent": 1})
    assert [t["name"] for t in sent] == ["Simmer the pork"]
    assert cook_timers.running() == []
    # Fired twice (a re-arm racing the first): nothing more is sent.
    assert cook_timers._fire("t1", send=lambda timer: sent.append(timer)) is None
    assert len(sent) == 1


def test_the_push_is_a_timer_alert_said_once(monkeypatch):
    from core import push

    calls = []
    monkeypatch.setattr(push, "send", lambda *a, **kw: calls.append((a, kw)) or {"sent": 1})
    cook_timers.schedule("t2", "Bread crust", 2_000_000_000.0, now=1_999_999_000.0)
    cook_timers._fire("t2")
    (args, kw), = calls
    assert args == ("Timer done", "Bread crust")
    assert kw["kind"] == "timer" and kw["once"] == "timer:t2:2000000000" and kw["url"] == "/kitchen"


@pytest.mark.parametrize("ago,kept", [(0, 900), (600, 300), (5000, 1)])
def test_a_late_timer_is_kept_only_to_the_end_of_its_grace(monkeypatch, ago, kept):
    from core import push

    calls = []
    monkeypatch.setattr(cook_timers.time, "time", lambda: 2_000_000_000.0 + ago)
    monkeypatch.setattr(push, "send", lambda *a, **kw: calls.append(kw) or {"sent": 1})
    cook_timers._send({"id": "t9", "name": "Rice", "ends_at": 2_000_000_000.0})
    assert calls[0]["ttl"] == kept


def test_a_real_thread_fires_on_time(monkeypatch):
    fired = []
    done = threading.Event()
    monkeypatch.setattr(cook_timers, "_send", lambda timer: fired.append(timer["id"]) or {})

    # _fire's default was bound at definition; arm through the module so it uses the patched send.
    def fire(tid, send=None, ends_at=None):
        fired.append(tid)
        done.set()

    monkeypatch.setattr(cook_timers, "_fire", fire)
    cook_timers.schedule("fast", "Toast", time.time() + 0.2)
    # Waited for, not slept on (Nov 20): a 0.5s sleep left the timer thread 300ms, which a loaded
    # Mac running the hooks in parallel can take. A thread that never fires still fails, at 5s.
    assert done.wait(5)
    assert fired == ["fast"]


def test_pause_or_reset_cancels_the_push():
    cook_timers.schedule("t3", "Rest", time.time() + 60)
    assert cook_timers.cancel("t3") is True
    assert cook_timers.running() == []
    assert cook_timers.cancel("t3") is False


def test_plus_a_minute_moves_the_end_not_a_second_timer():
    end = time.time() + 60
    cook_timers.schedule("t4", "Rest", end)
    cook_timers.schedule("t4", "Rest", end + 60)
    assert [t["ends_at"] for t in cook_timers.running()] == [end + 60]


@pytest.mark.parametrize("timer_id, ends_in", [("bad id!", 60), ("t5", -5), ("t5", 13 * 3600)])
def test_bad_timers_are_refused(timer_id, ends_in):
    with pytest.raises(cook_timers.TimerError):
        cook_timers.schedule(timer_id, "x", time.time() + ends_in)
    with pytest.raises(cook_timers.TimerError):
        cook_timers.schedule("t6", "x", "soon")


def test_a_link_elsewhere_is_not_followed():
    cook_timers.schedule("t7", "x", time.time() + 60, url="https://evil.example")
    assert cook_timers.running()[0]["url"] == "/kitchen"


def test_a_restart_rearms_running_timers_and_drops_long_overdue_ones():
    now = 1_000_000.0
    cook_timers.schedule("soon", "a", now + 60, now=now)
    cook_timers.schedule("late", "b", now + 60, now=now)
    cook_timers.disarm_all()
    # The server was down 20 minutes: "late" ended 19 minutes ago, "soon" too.
    assert cook_timers.rearm(now=now + 60 + 19 * 60) == 0
    assert cook_timers.running() == []
    cook_timers.schedule("next", "c", now + 600, now=now)
    cook_timers.disarm_all()
    assert cook_timers.rearm(now=now + 10) == 1


def test_no_more_than_twenty_at_once():
    for n in range(cook_timers.MAX_RUNNING):
        cook_timers.schedule("t{}".format(n), "x", time.time() + 60)
    with pytest.raises(cook_timers.TimerError):
        cook_timers.schedule("one-more", "x", time.time() + 60)


def test_an_old_end_waking_after_plus_one_minute_neither_rings_nor_forgets_it():
    """Neon review Nov 22 #28: a Timer thread already running cannot be canceled. One
    that woke at the old end and waited on the lock while "+1 min" re-armed the timer
    then took the new Timer out of _armed, deleted the new row and rang a minute early."""
    sent = []
    now = 1_999_999_000.0
    cook_timers.schedule("t9", "Rest the steak", now + 100, now=now)
    old = cook_timers._armed["t9"]
    cook_timers.schedule("t9", "Rest the steak", now + 160, now=now)
    new = cook_timers._armed["t9"]
    # The old thread's call, made as its Timer would make it.
    old.function(*old.args, send=lambda timer: sent.append(timer) or {}, **old.kwargs)
    assert sent == []
    assert [t["ends_at"] for t in cook_timers.running()] == [now + 160]
    assert cook_timers._armed.get("t9") is new
    new.function(*new.args, send=lambda timer: sent.append(timer) or {}, **new.kwargs)
    assert [t["ends_at"] for t in sent] == [now + 160]


def test_a_push_that_reached_no_phone_is_tried_again_until_it_does(monkeypatch):
    """The timer was forgotten before its push was sent, so one bad moment on the network and the pot burned."""
    monkeypatch.setattr(cook_timers, "RETRY_SECONDS", 0.05)
    outcomes = [{"sent": 0, "failed": 1}, {"sent": 0, "failed": 1}, {"sent": 1, "failed": 0}]
    heard = threading.Event()

    def send(timer):
        outcome = outcomes.pop(0)
        if outcome["sent"]:
            heard.set()
        return outcome

    cook_timers.schedule("t1", "Rice", time.time() + 30)
    cook_timers._fire("t1", send=send)
    assert [t["name"] for t in cook_timers.running()] == ["Rice"], "kept, so a restart would pick it up"
    assert heard.wait(5)
    end = time.time() + 5
    while cook_timers.running() and time.time() < end:
        time.sleep(0.01)
    assert outcomes == [] and cook_timers.running() == []


def test_a_timer_nobody_could_be_told_of_is_dropped_at_the_end_of_its_grace(monkeypatch):
    cook_timers.schedule("t1", "Rice", time.time() + 30)
    late = time.time() + 30 + cook_timers.LATE_GRACE
    monkeypatch.setattr(cook_timers.time, "time", lambda: late)
    cook_timers._fire("t1", send=lambda timer: {"sent": 0, "failed": 1})
    assert cook_timers.running() == []
