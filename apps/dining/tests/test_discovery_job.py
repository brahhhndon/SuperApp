"""The scheduled job wrapper — thin glue, but the one thing worth pinning is
where its error boundary lives.

It used to be here: a bad pipeline run must never escape `run_discovery()`,
because APScheduler kills a job's future runs if it raises. That concern is
real and is met one layer up — `core/scheduler.py`'s `_wrap` catches
everything, which is the whole reason it exists. Catching it here as well meant
the scheduler could not tell a failed run from a clean one, and recorded every
night the pipeline blew up as a success whose message was "ok".
"""

import pytest
from types import SimpleNamespace
from unittest.mock import patch

from app.jobs import discovery_job


def test_run_discovery_delegates_to_the_pipeline_and_stores_the_result(db):
    from app.schemas import DiscoveryRunResult
    from app.services.booking_window import now_local

    fake_result = DiscoveryRunResult(ok=True, message="2 new discoveries found.", started_at=now_local())

    with patch.object(discovery_job, "SessionLocal", return_value=db), \
         patch("app.services.discoveries.run_discovery_pipeline", return_value=fake_result) as mock_run:
        discovery_job.run_discovery()

    mock_run.assert_called_once_with(db)
    assert discovery_job.last_result() is fake_result


def test_a_pipeline_that_blows_up_is_reported_as_a_failed_run(db):
    """It used to swallow the exception so the scheduler could not be killed.

    `core/scheduler.py` already guarantees that — `_wrap` catches everything —
    and swallowing it here meant the scheduler recorded a run that raised as a
    *successful* one, message "ok". So the schedules screen showed the nightly
    discovery as fine, in green, on the nights it had blown up, and nothing was
    announced.
    """
    with patch.object(discovery_job, "SessionLocal", return_value=db), \
         patch("app.services.discoveries.run_discovery_pipeline",
               side_effect=RuntimeError("boom")):
        with pytest.raises(RuntimeError, match="boom"):
            discovery_job.run_discovery()


def test_the_scheduler_still_survives_it(db):
    """The concern the old swallow was written for, met where it belongs."""
    from core.scheduler import Scheduler

    scheduler = Scheduler()
    scheduler.add("daily_discovery", "dining", discovery_job.run_discovery,
                  "cron", hour=7)
    with patch.object(discovery_job, "SessionLocal", return_value=db), \
         patch("app.services.discoveries.run_discovery_pipeline",
               side_effect=RuntimeError("boom")):
        result = scheduler.run_now("daily_discovery")

    assert result["ok"] is False
    assert "boom" in result["message"]


def test_a_clean_run_reports_what_it_found(db):
    """"ok" is what `_wrap` says when a job returns nothing. The pipeline knows
    more than that and the screen has room for it."""
    fake = SimpleNamespace(message="3 new discoveries found")
    with patch.object(discovery_job, "SessionLocal", return_value=db), \
         patch("app.services.discoveries.run_discovery_pipeline", return_value=fake):
        assert discovery_job.run_discovery() == "3 new discoveries found"


def test_a_run_where_every_tier_failed_is_not_a_success(db):
    """The pipeline reports a bad run in its *result*, not by raising — right
    for the endpoint, which shows every tier's reason, and invisible to the
    scheduler, which only sees exceptions. So a night when nothing worked was
    recorded as a clean run whose message happened to begin "Every tier
    failed"."""
    fake = SimpleNamespace(ok=False, message="Every tier failed — pages: ...")
    with patch.object(discovery_job, "SessionLocal", return_value=db), \
         patch("app.services.discoveries.run_discovery_pipeline", return_value=fake):
        with pytest.raises(discovery_job.DiscoveryRunFailed, match="Every tier failed"):
            discovery_job.run_discovery()

    # And it is still on `last_result` for the endpoint to render in full.
    assert discovery_job.last_result() is fake


def test_a_run_that_found_nothing_is_still_a_success(db):
    """Nothing new on a Tuesday is an answer, not a failure."""
    fake = SimpleNamespace(ok=True, message="no new openings found")
    with patch.object(discovery_job, "SessionLocal", return_value=db), \
         patch("app.services.discoveries.run_discovery_pipeline", return_value=fake):
        assert discovery_job.run_discovery() == "no new openings found"
