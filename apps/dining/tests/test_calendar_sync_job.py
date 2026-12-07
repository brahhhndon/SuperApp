"""The scheduled calendar sync, as the scheduler sees it.

Drop alarms live entirely in Google Calendar and are reconciled from this pass,
so this job failing is the whole alarm feature silently stopping. It used to
report those failures as clean runs: `core/scheduler.py` decides success by
whether the body *raised*, and this one swallowed everything and also ignored
`result.ok` — a sync that reported failure was logged as a warning and then
returned normally.
"""

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.jobs import calendar_sync_job as job


@pytest.fixture(autouse=True)
def _results_put_back(monkeypatch):
    """The fakes below land on the job's `last_result`, and a later test that
    asks /calendar/sync/status got one where a SyncResult belongs (an
    AttributeError in test_first_screen, Nov 2). monkeypatch puts back what
    was there."""
    monkeypatch.setattr(job, "_last_result", job._last_result)
    monkeypatch.setattr(job, "_last_alarm_result", job._last_alarm_result)


def _result(ok, message="synced", created=0, updated=0, removed=0):
    return SimpleNamespace(ok=ok, message=message, created=created,
                           updated=updated, removed=removed)


def test_a_sync_that_did_not_run_is_a_failed_job(db):
    """The expired-token case, which is the one that matters: the alarms stop
    being created or removed and nothing else says so."""
    with patch.object(job, "SessionLocal", return_value=db), \
         patch.object(job.google_calendar, "sync_calendar",
                      return_value=_result(False, "token expired")):
        with pytest.raises(job.CalendarSyncFailed, match="token expired"):
            job.run_sync()

    # And it is still on `last_result` for the section's own screen.
    assert job.last_result().ok is False


def test_alarms_failing_is_a_failure_even_when_the_calendar_synced(db, monkeypatch):
    """The alarms are the half you actually rely on."""
    monkeypatch.setattr(job.settings, "alarms_enabled", True)
    with patch.object(job, "SessionLocal", return_value=db), \
         patch.object(job.google_calendar, "sync_calendar",
                      return_value=_result(True, "2 nights")), \
         patch.object(job.drop_alarms, "sync_alarms",
                      return_value=SimpleNamespace(ok=False, message="quota exceeded")):
        with pytest.raises(job.CalendarSyncFailed, match="quota exceeded"):
            job.run_sync()


def test_a_clean_run_says_what_it_did(db, monkeypatch):
    """"ok" is what the wrapper says when a job returns nothing. This one knows
    how many nights it reconciled."""
    monkeypatch.setattr(job.settings, "alarms_enabled", True)
    with patch.object(job, "SessionLocal", return_value=db), \
         patch.object(job.google_calendar, "sync_calendar",
                      return_value=_result(True, "2 nights synced")), \
         patch.object(job.drop_alarms, "sync_alarms",
                      return_value=SimpleNamespace(ok=True, message="3 alarms scheduled")):
        assert job.run_sync() == "2 nights synced · 3 alarms scheduled"


def test_the_scheduler_still_survives_a_failure(db):
    """The concern the old swallow was written for, met where it belongs."""
    from core.scheduler import Scheduler

    scheduler = Scheduler()
    scheduler.add("google_calendar_sync", "dining", job.run_sync, "interval", hours=6)
    with patch.object(job, "SessionLocal", return_value=db), \
         patch.object(job.google_calendar, "sync_calendar",
                      return_value=_result(False, "token expired")):
        result = scheduler.run_now("google_calendar_sync")

    assert result["ok"] is False
    assert "token expired" in result["message"]


# ── Her own calendar, without his token (2026-11-15) ─────────────────────────


class _Registry:
    def __init__(self):
        self.added = {}

    def add(self, job_id, feature, func, *args, **kwargs):
        self.added[job_id] = func


def _registered(monkeypatch, his_token, missing=()):
    from app.jobs import scheduler as dining_scheduler
    from app.services import partner_calendar

    monkeypatch.setattr(dining_scheduler.google_calendar, "token_available", lambda: his_token)
    monkeypatch.setattr(dining_scheduler.settings, "alarms_enabled", True)
    monkeypatch.setattr(partner_calendar, "missing_settings", lambda: missing)
    registry = _Registry()
    dining_scheduler._register(registry)
    return registry.added


def test_her_calendar_is_scheduled_without_his_token(monkeypatch):
    """Her sync ran only inside his job, which needs his token.json: without
    it her calendar was never reconciled on a schedule."""
    added = _registered(monkeypatch, his_token=False)
    assert "google_calendar_sync" not in added
    assert added["partner_calendar_sync"] is job.run_partner_sync


def test_no_job_of_hers_when_the_server_cannot_connect_her_calendar(monkeypatch):
    added = _registered(monkeypatch, his_token=False, missing=["GOOGLE_CLIENT_ID"])
    assert "partner_calendar_sync" not in added


def test_with_his_token_hers_runs_inside_his(monkeypatch):
    added = _registered(monkeypatch, his_token=True)
    assert added["google_calendar_sync"] is job.run_sync and "partner_calendar_sync" not in added


def test_her_job_syncs_her_calendar_and_raises_when_it_fails(db, monkeypatch):
    from app.services import partner_calendar

    monkeypatch.setattr(job.settings, "alarms_enabled", True)
    monkeypatch.setattr(partner_calendar, "account", lambda db: object())
    with patch.object(job, "SessionLocal", return_value=db), \
         patch.object(job.drop_alarms, "sync_partner_alarms",
                      return_value=SimpleNamespace(ok=True, message="2 alarms", skipped_unauthorized=False)):
        assert job.run_partner_sync() == "her calendar: 2 alarms"
    with patch.object(job, "SessionLocal", return_value=db), \
         patch.object(job.drop_alarms, "sync_partner_alarms",
                      return_value=SimpleNamespace(ok=False, message="HTTP 500", skipped_unauthorized=False)):
        with pytest.raises(job.CalendarSyncFailed, match="HTTP 500"):
            job.run_partner_sync()


def test_her_job_does_nothing_when_she_has_not_connected(db, monkeypatch):
    from app.services import partner_calendar

    monkeypatch.setattr(job.settings, "alarms_enabled", True)
    monkeypatch.setattr(partner_calendar, "account", lambda db: None)
    with patch.object(job, "SessionLocal", return_value=db), \
         patch.object(job.drop_alarms, "sync_partner_alarms") as synced:
        assert job.run_partner_sync() == "her calendar is not connected"
    synced.assert_not_called()
