"""core/ai_log.py retention (review Nov 15, core F2; decided Nov 15: 90 days)."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from core import ai_log, mirror


@pytest.fixture(autouse=True)
def own_mirror(tmp_path, monkeypatch):
    monkeypatch.setenv("MIRROR_DB_PATH", str(tmp_path / "mirror.db"))
    monkeypatch.setattr(ai_log, "_pruned_on", "")


def _at(days_ago: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _backdate(feature: str, days_ago: int) -> None:
    conn = mirror.connect()
    try:
        conn.execute("UPDATE ai_log SET at = ? WHERE feature = ?", (_at(days_ago), feature))
        conn.commit()
    finally:
        conn.close()


def _features():
    conn = mirror.connect()
    try:
        return sorted(r[0] for r in conn.execute("SELECT feature FROM ai_log"))
    finally:
        conn.close()


def test_calls_older_than_ninety_days_are_pruned():
    ai_log.record("old", "m", "p", "r", 1, "ok")
    ai_log.record("recent", "m", "p", "r", 1, "ok")
    _backdate("old", 91)
    _backdate("recent", 89)
    assert ai_log.prune() == 1
    assert _features() == ["recent"]


def test_recording_prunes_once_a_day_even_with_the_mirror_jobs_off():
    ai_log.record("old", "m", "p", "r", 1, "ok")
    _backdate("old", 120)
    ai_log._pruned_on = ""
    ai_log.record("new", "m", "p", "r", 1, "ok")
    assert _features() == ["new"]


def test_the_nightly_sweep_prunes_before_it_reads_notion(monkeypatch):
    from core import mirror_jobs

    ai_log.record("old", "m", "p", "r", 1, "ok")
    _backdate("old", 100)
    monkeypatch.setattr(mirror_jobs, "_each", lambda how: {"sources": []})
    mirror_jobs.run_sweep_job()
    assert _features() == []


def test_forget_blanks_one_features_text_and_keeps_its_cost():
    """Review Nov 20, L1: deleting the rows took today's mail dollars out of the
    daily cap's sum, so a Disconnect and reconnect let more paid calls through."""
    ai_log.record("mail", "claude-haiku-5-5", "an email", "r", 1, "ok", tokens_out=100_000)
    ai_log.record("capture", "m", "p", "r", 1, "ok")
    before = ai_log.spent_today()
    assert ai_log.forget("mail") == 1
    conn = mirror.connect()
    try:
        rows = sorted(tuple(r) for r in conn.execute("SELECT feature, prompt, response FROM ai_log"))
    finally:
        conn.close()
    assert rows == [("capture", "p", "r"), ("mail", "", "")]
    ai_log._tally.clear()                             # as after a restart: the ledger alone
    assert ai_log.spent_today() == before > 0
    assert ai_log.forget("mail") == 0


def test_a_call_whose_row_cannot_be_written_still_counts_against_the_cap(monkeypatch):
    def locked():
        raise sqlite3.OperationalError("database is locked")

    with monkeypatch.context() as patched:
        patched.setattr(mirror, "connect", locked)
        ai_log.record("money-ask", "claude-opus-5-5", "p", "r", 1, "ok", tokens_out=15_000)   # $0.30
    assert ai_log.spent_today() == pytest.approx(0.30)


def test_an_unreadable_ledger_refuses_paid_calls(monkeypatch):
    """Fail closed (decided Nov 20): no ceiling is not the safe reading of "could not read"."""
    from core import budget

    monkeypatch.setattr(ai_log, "spent_today", lambda: (_ for _ in ()).throw(
        sqlite3.OperationalError("database is locked")))
    with pytest.raises(budget.DollarCapReached, match="could not be read"):
        budget.check_dollar_cap()
