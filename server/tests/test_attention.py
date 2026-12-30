"""Needs-you (phase 2.7): one list, by level, that survives a broken source."""

from datetime import datetime

import pytest

from server import attention


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    monkeypatch.setenv("MIRROR_DB_PATH", str(tmp_path / "mirror.db"))
    attention.forget()
    yield
    attention.forget()


def only(monkeypatch, **sources):
    monkeypatch.setattr(attention, "SOURCES", sources)


def test_items_come_now_first_and_the_badge_counts_now_only(monkeypatch):
    only(monkeypatch,
         a=lambda: [attention.item("x", "fyi", "sync", "A failed edit")],
         b=lambda: [attention.item("y", "now", "dining", "Lilia releases at 10am"),
                    attention.item("z", "today", "trip", "Cancel by today")])
    got = attention.collect(fresh=True)
    assert [i["level"] for i in got["items"]] == ["now", "today", "fyi"]
    assert got["counts"] == {"now": 1, "today": 1, "fyi": 1}
    assert got["badge"] == 1


def test_a_broken_source_is_skipped_and_named(monkeypatch):
    def broken():
        raise RuntimeError("no database")
    only(monkeypatch, good=lambda: [attention.item("x", "today", "trip", "Due")], bad=broken)
    got = attention.collect(fresh=True)
    assert [i["id"] for i in got["items"]] == ["x"]
    assert got["unread_sources"] == ["bad"]


def test_the_answer_is_kept_for_a_while_and_forgotten_after_an_action(monkeypatch):
    calls = []
    only(monkeypatch, a=lambda: calls.append(1) or [])
    attention.collect()
    attention.collect()
    assert len(calls) == 1
    attention.forget()
    attention.collect()
    assert len(calls) == 2


def test_trip_deadlines_by_how_soon(monkeypatch):
    from apps.trip import plan, trips

    reminders = [
        {"stop": "Handshake", "stop_id": "h", "date": "2026-10-25", "minute": 21 * 60 + 30, "kind": "cancel",
         "text": "Cancel by 22:30", "days_left": 0},
        {"stop": "Rosetta", "stop_id": "r", "date": "2026-10-25", "minute": 23 * 60 + 30, "kind": "cancel",
         "text": "", "days_left": 0},
        {"stop": "Em", "stop_id": "e", "date": "2026-10-26", "minute": None, "kind": "reconfirm",
         "text": "", "days_left": 1},
        {"stop": "Voraz", "stop_id": "v", "date": "2026-10-30", "minute": None, "kind": "cancel",
         "text": "", "days_left": 5},
    ]
    monkeypatch.setattr(trips, "active", lambda lead_days=0, today=None, conn=None: ["a-trip"])
    monkeypatch.setattr(plan, "build", lambda today, conn=None, trip_id=None: {"synced": True, "reminders": reminders})
    got = attention.trip_deadlines(now=datetime(2026, 10, 25, 21, 0))
    assert [(i["title"], i["level"]) for i in got] == [
        ("Cancel by today: Handshake", "now"),          # 30 minutes away
        ("Cancel by today: Rosetta", "today"),
        ("Reconfirm tomorrow: Em", "fyi"),
    ]


class TestBookingsThatWait:
    def test_both_kinds_say_how_many_and_where(self, monkeypatch):
        from apps.trip import bookings
        from core import mail

        monkeypatch.setattr(mail, "enabled", lambda: True)
        monkeypatch.setattr(mail, "counts", lambda: {"draft": 2, "applied": 9})
        monkeypatch.setattr(bookings, "unfiled", lambda: [{"id": 1}])
        got = attention.bookings_waiting()
        assert [(i["id"], i["title"], i["actions"][0]["href"]) for i in got] == [
            ("mail:drafts", "2 booking emails to check", "/today?display=mail"),
            ("mail:unfiled", "1 booking without a trip", "/trip#book")]
        assert "bookings" not in attention.PARTNER_SOURCES, "his mailbox is his"

    def test_with_none_it_is_quiet(self, monkeypatch):
        from apps.trip import bookings
        from core import mail

        monkeypatch.setattr(mail, "enabled", lambda: False)
        monkeypatch.setattr(bookings, "unfiled", lambda: [])
        assert attention.bookings_waiting() == []


def test_the_model_check_failing_is_said_in_plain_words(monkeypatch):
    from core import schedules
    failed = {"ok": False, "message": "NVIDIA (probe failed: 404)", "ran_at": None}
    monkeypatch.setattr(schedules, "describe", lambda: [
        {"id": "model_callable_probe", "feature": "models", "last_result": failed,
         "description": "nightly: a rung that answers 402 or fails is skipped by the free ladder"},
        {"id": "some_backup", "feature": "kitchen", "last_result": failed, "description": "nightly at 03:00"}])
    probe, other = attention.job_failures()
    assert probe["title"] == "The free AI model check found a problem"
    assert probe["detail"] == "NVIDIA (probe failed: 404)"
    assert other["title"] == "nightly at 03:00 is failing"
