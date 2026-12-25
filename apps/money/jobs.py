"""money's scheduled jobs: the syncs and the nightly backup.

Transactions at 5:00am (in time for the brief), noon, 5:00pm and 10:00pm;
statements, holdings and the day's balances at 5:05am; the backup at 04:15;
the quiet accept of Claude's guesses left 14 days at 3:30am (batch.py).
Plaid's webhooks are left off, since they would need a public path through
the tunnel: these times are the cost of that, a few hours at most.

`MONEY_SYNC_ENABLED` switches the syncs off, `BACKUP_ENABLED` the backup, as
in every section. A test suite turns both off, and then no scheduler starts.
"""

from __future__ import annotations

import logging
import os

from core import schedules as coreschedules
from core.scheduler import Scheduler

log = logging.getLogger("money.jobs")

FEATURE = "money"
SYNC_HOURS = "5,12,17,22"
DAILY_HOUR, DAILY_MINUTE = 5, 5
AUDIT_DAY, AUDIT_HOUR = 1, 9
AUTO_ACCEPT_HOUR, AUTO_ACCEPT_MINUTE = 3, 30


def _env_flag(name: str, default: bool) -> bool:
    raw = (os.environ.get(name) or "").strip().lower()
    if not raw:
        return default
    return raw in ("1", "true", "yes", "on")


_scheduler = None


def start_scheduler():
    """Register what is enabled and start. Idempotent; None when nothing is."""
    global _scheduler
    if _scheduler is not None:
        return _scheduler
    want_backup = _env_flag("BACKUP_ENABLED", True)
    want_sync = _env_flag("MONEY_SYNC_ENABLED", True)
    if not (want_backup or want_sync):
        log.info("money: the syncs and the backup are both off")
        return None

    from apps.money import backups, sync

    scheduler = Scheduler(timezone=os.environ.get("TZ") or "America/New_York")
    coreschedules.register(scheduler)
    if want_backup:
        scheduler.add("money_backup", FEATURE, backups.run_backup_job, "cron",
                      description="nightly at {:02d}:{:02d}".format(backups.HOUR, backups.MINUTE),
                      hour=backups.HOUR, minute=backups.MINUTE, catch_up=60)
    if want_sync:
        scheduler.add("money_sync", FEATURE, sync.run_transactions_job, "cron",
                      description="new transactions at 5am, noon, 5pm and 10pm",
                      hour=SYNC_HOURS, minute=0, catch_up=120)
        scheduler.add("money_daily", FEATURE, sync.run_daily_job, "cron",
                      description="card statements, holdings and balances daily at {:02d}:{:02d}".format(
                          DAILY_HOUR, DAILY_MINUTE),
                      hour=DAILY_HOUR, minute=DAILY_MINUTE, catch_up=240)
    if want_sync:
        from apps.money import batch

        # After the 10pm sync, before the brief: Claude's guesses left alone
        # for 14 days, accepted as one batch with one Undo. Does nothing while
        # Settings' "Accept Claude's sorting after 14 days" is off.
        scheduler.add("money_auto_accept", FEATURE, batch.run_auto_accept_job, "cron",
                      description="Claude's guesses left 14 days, accepted nightly at 3:30am",
                      hour=AUTO_ACCEPT_HOUR, minute=AUTO_ACCEPT_MINUTE)
    if want_sync:
        from apps.money import agent

        # Claude's look at the subscriptions, monthly; switch it off on the
        # Schedules screen like any job.
        scheduler.add("money_audit", FEATURE, agent.run_audit_job, "cron",
                      description="subscription check on the 1st at 9:00",
                      day=AUDIT_DAY, hour=AUDIT_HOUR, minute=0)
    coreschedules.apply_saved(scheduler)
    scheduler.start()
    _scheduler = scheduler
    log.info("money scheduled: %s", ", ".join(scheduler.jobs))
    return scheduler
