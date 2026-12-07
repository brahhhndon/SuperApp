"""Scheduled Discoveries run.

Just the job body — scheduling lives in jobs/scheduler.py, matching
calendar_sync_job's split. Calls the identical run_discovery_pipeline the
manual "Check now" button calls (app/routers/discoveries.py); a scheduled
run and a click are the same pipeline, just different triggers.
"""

import logging
from typing import Optional

from app.database import SessionLocal
from app.schemas import DiscoveryRunResult
from app.services import discoveries

log = logging.getLogger(__name__)

_last_result: Optional[DiscoveryRunResult] = None


class DiscoveryRunFailed(RuntimeError):
    """Every tier failed, or the pipeline otherwise reported a bad run.

    A distinct type so the scheduler's message says what happened rather than
    naming a Python error nobody can act on.
    """


def run_discovery() -> str:
    """Run the pipeline, and say what it found.

    It used to swallow everything, on the grounds that a failed run must not
    kill the scheduler. That is `core/scheduler.py`'s job and it does it —
    `_wrap` catches everything, which is the whole reason it exists — and
    swallowing it here meant a run that raised was recorded as a *successful*
    one whose message was the word "ok".

    The message is what the schedules screen shows and what a notification
    carries, so "3 new discoveries found" is worth more than "ok" even on the
    days nothing went wrong.
    """
    global _last_result
    db = SessionLocal()
    try:
        _last_result = discoveries.run_discovery_pipeline(db)
    finally:
        db.close()

    message = getattr(_last_result, "message", None) or "ran"
    if getattr(_last_result, "ok", True) is False:
        # The pipeline reports failure in its result rather than by raising —
        # right for the endpoint, which wants to show every tier's reason, and
        # invisible to the scheduler, which only sees exceptions. So a night
        # when every tier failed was recorded as a clean run whose message
        # happened to begin "Every tier failed".
        raise DiscoveryRunFailed(message)
    return message


def run_research() -> str:
    """Just the opening-date research pass, on its own timer between
    discovery runs — it's the slow, patient half of the pipeline and
    shouldn't only get one turn a day. Overlap with the in-pipeline call is
    handled by a lock in the service (see _process_research).

    Raises rather than swallowing, for the same reason run_discovery does.
    """
    db = SessionLocal()
    try:
        result = discoveries.run_research_only(db)
        if result is None:
            return "nothing waiting on a date"
        log.info("scheduled research: %s rows, %s updated",
                 result.articles_found, result.updated)
        return "{} row(s) looked at, {} updated".format(
            result.articles_found, result.updated)
    finally:
        db.close()


def last_result() -> Optional[DiscoveryRunResult]:
    return _last_result
