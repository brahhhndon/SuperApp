"""The morning of a day with a saved event, one message; otherwise quiet."""

import sqlite3
from datetime import date

import pytest

import backups
import city
from core import notify


@pytest.fixture
def saved(tmp_path, monkeypatch):
    path = str(tmp_path / "saved.db")
    monkeypatch.setattr(city, "SAVED_DB", path)
    monkeypatch.setattr(city, "_today", lambda: date(2026, 9, 12))
    conn = city._saved_conn()
    rows = [("u", "k1", "2026-09-12", "Loft Show", "Elsewhere", "9:00 PM"),
            ("u", "k2", "2026-09-12", "Morning Market", "McCarren", "10:00 AM"),
            ("u", "k3", "2026-09-13", "Tomorrow Thing", "Somewhere", "8:00 PM")]
    for user, key, day, title, venue, time_ in rows:
        conn.execute("INSERT INTO saved_events (user_key, event_key, event_date, title, venue, time, saved_at) "
                     "VALUES (?, ?, ?, ?, ?, ?, 1)", (user, key, day, title, venue, time_))
    conn.commit()
    conn.close()
    sent = []
    monkeypatch.setattr(notify, "configured", lambda: True)
    monkeypatch.setattr(notify, "send", lambda title, body, **kw: sent.append((title, body, kw)) or True)
    return sent


def test_says_what_is_on_today_in_time_order(saved):
    assert backups.run_saved_today_job() == "sent: Today: 2 things you saved"
    title, body, kw = saved[0]
    assert body.split("\n") == ["10:00 AM · Morning Market · McCarren", "9:00 PM · Loft Show · Elsewhere"]
    assert kw["url"] == "/city"


def test_quiet_on_a_day_with_nothing(saved, monkeypatch):
    monkeypatch.setattr(city, "_today", lambda: date(2026, 9, 20))
    assert backups.run_saved_today_job() == "nothing saved for today"
    assert saved == []


def test_a_send_that_did_not_go_is_a_failed_run(saved, monkeypatch):
    monkeypatch.setattr(notify, "send", lambda *a, **k: False)
    with pytest.raises(RuntimeError):
        backups.run_saved_today_job()


def test_a_cancelled_or_moved_event_says_so_first(saved):
    conn = city._saved_conn()
    conn.execute("UPDATE saved_events SET status = 'cancelled' WHERE event_key = 'k1'")
    conn.execute("UPDATE saved_events SET status = 'moved' WHERE event_key = 'k2'")
    conn.commit()
    conn.close()
    backups.run_saved_today_job()
    _, body, _ = saved[0]
    assert body.split("\n") == ["Moved: 10:00 AM · Morning Market · McCarren",
                                "Cancelled: 9:00 PM · Loft Show · Elsewhere"]


def test_each_person_hears_only_their_own_saves(saved, monkeypatch):
    """Her saves never reach his ntfy or phones; they go to her phones alone."""
    from core import push

    monkeypatch.setenv("CF_ACCESS_PARTNER_EMAILS", "her@example.test")
    hers = city.access_gate.user_key_for_email("her@example.test")
    conn = city._saved_conn()
    conn.execute("INSERT INTO saved_events (user_key, event_key, event_date, title, venue, time, saved_at) "
                 "VALUES (?, 'k9', '2026-09-12', 'Surprise Concert', 'Kings Theatre', '8:00 PM', 1)", (hers,))
    conn.commit()
    conn.close()
    to_her = []
    monkeypatch.setattr(push, "send", lambda title, body, **kw: to_her.append((title, body, kw)) or {"sent": 1})
    said = backups.run_saved_today_job()
    assert len(saved) == 1 and "Surprise Concert" not in saved[0][1]
    assert saved[0][0] == "Today: 2 things you saved"
    assert to_her == [("Tonight: Surprise Concert", "8:00 PM · Surprise Concert · Kings Theatre",
                       {"url": "/city", "tag": "star", "person": "partner"})]
    assert said == "sent: Today: 2 things you saved; partner: sent"


def test_a_day_with_only_her_saves_sends_him_nothing(saved, monkeypatch):
    from core import push

    monkeypatch.setenv("CF_ACCESS_PARTNER_EMAILS", "her@example.test")
    monkeypatch.setattr(city.access_gate, "partner_user_keys", lambda: ["u"])   # every row today is hers
    to_her = []
    monkeypatch.setattr(push, "send", lambda title, body, **kw: to_her.append(title) or {"sent": 1})
    backups.run_saved_today_job()
    assert saved == [] and to_her == ["Today: 2 things you saved"]


def test_his_failed_send_does_not_stop_hers(saved, monkeypatch):
    from core import push

    monkeypatch.setenv("CF_ACCESS_PARTNER_EMAILS", "her@example.test")
    hers = city.access_gate.user_key_for_email("her@example.test")
    conn = city._saved_conn()
    conn.execute("INSERT INTO saved_events (user_key, event_key, event_date, title, venue, time, saved_at) "
                 "VALUES (?, 'k9', '2026-09-12', 'Her Show', 'Kings Theatre', '8:00 PM', 1)", (hers,))
    conn.commit()
    conn.close()
    to_her = []
    monkeypatch.setattr(notify, "send", lambda *a, **k: False)
    monkeypatch.setattr(push, "send", lambda title, body, **kw: to_her.append(title) or {"sent": 1})
    with pytest.raises(RuntimeError, match="did not send"):
        backups.run_saved_today_job()
    assert to_her == ["Tonight: Her Show"]
