"""The nudge that does not go through Google.

Drop alarms have only ever reached you as calendar events. That is the right
primary channel — Google's own reminders do the work — but it is a single point
of failure this app cannot see: an expired token, or sync never authorized, and
the alarms are rows in a database and nothing else.

Job body only; scheduling lives in jobs/scheduler.py, matching the split every
other job here uses.
"""

import logging
import threading

from app.database import SessionLocal
from app.services import drop_alarms

log = logging.getLogger(__name__)

# One run at a time. `max_instances=1` covers the scheduled ticks only, not a
# "Run now" from the Schedules screen (core/scheduler.py), and two runs that
# both read an alarm as unsent both send it. Every minute, that overlap is a
# real chance rather than a five-minute one.
_running = threading.Lock()


def run_drop_push() -> str:
    """Never raises — a failed push must not stop the scheduler."""
    if not _running.acquire(blocking=False):
        return "already running"
    db = SessionLocal()
    try:
        his = drop_alarms.push_due_alarms(db)
        # Hers apart (2026-11-14): her own stars' drops, to her phones alone.
        # After his, so a failure of hers (raised, for the scheduler to record)
        # never stops his.
        hers = drop_alarms.push_partner_drops(db)
        return "{}; {}".format(his, hers)
    finally:
        db.close()
        _running.release()


def describe() -> str:
    return "every minute: a push {} and {} minutes before a drop".format(
        drop_alarms.PUSH_LEAD_MINUTES, drop_alarms.LAST_CALL_MINUTES)
