"""The platform's own backup jobs: the shared stores, check, off-site, drill.

Each section backs up its own files on its own schedule (kitchen 03:00, dining
03:15, career 04:00, money 04:15, trip 04:30, city 04:45). These four belong
to no section, so they get a scheduler of their own, the way
`core/model_check.py` does:

  * ``shared_backup``  02:55 daily — the small databases no section owns
    (core/shared_stores.py). Off with the sections' own: BACKUP_ENABLED.
  * ``backup_check``   04:50 daily — every target's newest backup is fresh and
    opens (core/offsite.py `run_backup_check`). Healthchecks: ``backup``.
  * ``offsite_backup`` 04:52 daily — the newest verified set, encrypted, to R2.
    Says "not configured" until the R2 keys and BACKUP_ENCRYPTION_KEY are set.
    Healthchecks: ``offsite-backup``.
  * ``restore_drill``  Sundays 07:30 — restore into scratch and compare
    (core/restore_drill.py). Healthchecks: ``restore-drill``.

04:50 and 04:52 because the host's Appdata Backup starts at 05:00 and stops
this container; 07:30 Sunday because by then it has been started again.
A run the container was down for is made up after it starts, in the same order
(`catch_up`, core/scheduler.py), and so are the sections' own backups.
Results go to the run history (core/schedules.py) and failures to the usual
notify path, both through `core.scheduler`.
"""

from __future__ import annotations

import logging
import os

log = logging.getLogger("core.backup_jobs")

FEATURE = "platform"

_scheduler = None


def _flag(name: str, default: bool = True) -> bool:
    raw = (os.environ.get(name) or "").strip().lower()
    if not raw:
        return default
    return raw in ("1", "true", "yes", "on")


def build():
    """The scheduler with whichever of the four jobs are switched on."""
    from core import offsite, restore_drill, shared_stores
    from core import schedules as coreschedules
    from core.scheduler import Scheduler

    scheduler = Scheduler(timezone=os.environ.get("TZ") or "America/New_York")
    coreschedules.register(scheduler)
    if _flag("BACKUP_ENABLED"):
        scheduler.add("shared_backup", FEATURE, shared_stores.run_backup_job, "cron",
                      description="nightly at 02:55: captures, arrangements, schedules and the Notion sync's memory",
                      hour=2, minute=55, catch_up=30)
    if _flag("BACKUP_CHECK_ENABLED"):
        scheduler.add("backup_check", FEATURE, offsite.run_backup_check, "cron",
                      description="nightly at 04:50: every section's newest backup is fresh and opens",
                      hour=4, minute=50, catch_up=300)
    if _flag("OFFSITE_BACKUP_ENABLED"):
        state = "" if offsite.Config.from_env().configured else " (not configured)"
        scheduler.add("offsite_backup", FEATURE, offsite.run_offsite_job, "cron",
                      description="nightly at 04:52: newest backups and .env, encrypted, to R2" + state,
                      hour=4, minute=52, catch_up=420)
    if _flag("RESTORE_DRILL_ENABLED"):
        scheduler.add("restore_drill", FEATURE, restore_drill.run_drill_job, "cron",
                      description="Sundays at 07:30: restore the newest backups to scratch and compare with live",
                      day_of_week="sun", hour=7, minute=30, catch_up=900)
    coreschedules.apply_saved(scheduler)
    return scheduler


def start_scheduler():
    global _scheduler
    if _scheduler is not None:
        return _scheduler
    scheduler = build()
    scheduler.start()
    _scheduler = scheduler
    from core import offsite

    log.info("off-site backup: %s", offsite.status()["state"])
    return scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is None:
        return
    try:
        _scheduler.shutdown()
    except Exception:                                 # noqa: BLE001
        log.exception("backup jobs: the scheduler did not stop cleanly")
    try:
        from core import schedules as coreschedules

        coreschedules.unregister(_scheduler)
    except Exception:                                 # noqa: BLE001
        pass
    _scheduler = None
