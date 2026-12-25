"""dining's jobs, registered with the shared scheduler.

The APScheduler wrapper moved to `core/scheduler.py`; what stays here is which
jobs dining wants and under what conditions — which is the part that is actually
dining's business.

Nothing scheduled here ever contacts a reservation platform. That's not an
omission, it's the rule (README.md): availability is checked only when a person
presses Check now, so there is no scheduled job that could quietly become a
scraper of Resy/OpenTable/Tock. Discoveries' automation
only ever reads news and press (see app/services/discoveries.py's module
docstring) — a different category of thing entirely, the same boundary the
manual "Check now" button already holds to.

One thing every job gains from the move: a failure is caught, logged and
recorded rather than escaping. `backup_job` did that by hand; the calendar sync
and discovery jobs did not, and now cannot forget to.
"""

import logging
from typing import Any, Dict, List, Optional

from core import schedules as coreschedules
from core.scheduler import Scheduler

from app.config import settings
from app.jobs import (backup_job, calendar_sync_job, discovery_job,
                      drop_push_job, link_check_job, notion_sync_job)
from app.services import google_calendar

log = logging.getLogger(__name__)

FEATURE = "dining"

_scheduler: Optional[Scheduler] = None


def _partner_calendar_possible() -> bool:
    """The server has what her own calendar connection needs
    (services/partner_calendar.missing_settings), so she can hold a token.
    Whether drop alarms are on is the job's own first question, at each run."""
    from app.services import partner_calendar

    return not partner_calendar.missing_settings()


def _register(scheduler: Scheduler) -> None:
    """Which jobs dining wants, given its configuration."""
    if google_calendar.token_available():
        hours = max(1, settings.sync_interval_hours)
        scheduler.add(
            "google_calendar_sync",
            FEATURE,
            calendar_sync_job.run_sync,
            "interval",
            description="every {} hours".format(hours),
            hours=hours,
        )
    else:
        log.info(
            "no Google token at %s — calendar sync not scheduled. Authorize, then restart.",
            settings.token_path,
        )
        if _partner_calendar_possible():
            # Her own calendar is hers (2026-11-15): with his job not
            # scheduled, hers runs on its own, whenever the server could hold a
            # token of hers (whether she has connected is read at each run).
            # With his, it runs at the end of his (calendar_sync_job.run_sync),
            # after the blocks her drops skip.
            hours = max(1, settings.sync_interval_hours)
            scheduler.add(
                "partner_calendar_sync",
                FEATURE,
                calendar_sync_job.run_partner_sync,
                "interval",
                description="every {} hours: her own calendar's drop alarms".format(hours),
                hours=hours,
            )

    if settings.backup_enabled:
        scheduler.add(
            "nightly_backup",
            FEATURE,
            backup_job.run_backup,
            "cron",
            description=backup_job.describe(),
            hour=settings.backup_hour,
            minute=15,
            catch_up=60,
        )

    if settings.link_check_enabled:
        # 02:40 — before the backup at 03:15, and nowhere near a drop hour.
        # Restaurants' own sites only: a booking platform's page is never
        # requested on a schedule (link_check.check_links; Check now asks it).
        scheduler.add(
            "booking_link_check",
            FEATURE,
            link_check_job.run_link_check,
            "cron",
            description="nightly at 02:40",
            hour=2,
            minute=40,
        )

    if settings.dining_notion_sync_enabled:
        # Hourly, both ways: Notion holds the record of the restaurant list
        # and the app's own edits already went there as they were made.
        scheduler.add(
            "restaurants_notion_sync",
            FEATURE,
            notion_sync_job.run_sync,
            "interval",
            description="hourly: the restaurant list in Notion, both ways",
            hours=1,
        )
        # Planned nights, every five minutes: a night planned in Notion should be
        # in the app before anyone goes looking for it.
        scheduler.add(
            "planned_nights_notion_sync",
            FEATURE,
            notion_sync_job.run_planned_sync,
            "interval",
            description="every 5 minutes: planned nights in Notion, both ways",
            quiet=True,
            minutes=5,
        )

    if settings.drop_push_enabled:
        # Every minute, on the minute: the T−2 last call has a two-minute
        # window, which a five-minute tick missed more often than it hit, and
        # a drop is on a minute, so a tick on :00 lands T−15 and T−2 to the
        # second. The start date only pins the ticks to :00 (an interval
        # counts from it). Cheap — one indexed query returning nothing, almost
        # always — and quiet, or it is 1,440 log lines a day.
        scheduler.add(
            "drop_alarm_push",
            FEATURE,
            drop_push_job.run_drop_push,
            "interval",
            description=drop_push_job.describe(),
            quiet=True,
            minutes=1,
            start_date="2026-01-01 00:00:00",
        )

    if settings.discovery_enabled:
        scheduler.add(
            "daily_discovery",
            FEATURE,
            discovery_job.run_discovery,
            "cron",
            description="daily at {:02d}:30".format(settings.discovery_hour),
            hour=settings.discovery_hour,
            minute=30,
        )

        if settings.discovery_research_enabled and settings.discovery_research_interval_hours > 0:
            # Separate from the daily run because chasing opening dates is
            # patient, incremental work — a backlog of thirty rows shouldn't
            # wait a week for daily turns of twenty-five. The service holds a
            # lock so this can't overlap the pass at the end of a run.
            scheduler.add(
                "discovery_research",
                FEATURE,
                discovery_job.run_research,
                "interval",
                description="every {} hours".format(settings.discovery_research_interval_hours),
                hours=settings.discovery_research_interval_hours,
            )


def start() -> Optional[Scheduler]:
    global _scheduler
    if _scheduler is not None:
        return _scheduler

    scheduler = Scheduler(timezone=settings.app_timezone)
    coreschedules.register(scheduler)
    _register(scheduler)

    # Joins the cross-section registry and takes any schedule you have set
    # on screen. Applied before `start`, so a rescheduled job is already on
    # the new schedule rather than one cycle late.
    coreschedules.apply_saved(scheduler)
    if scheduler.start() is None:
        return None
    _scheduler = scheduler

    if settings.sync_on_startup and google_calendar.token_available():
        # Deliberately not through `add`: a one-shot boot run is not a schedule,
        # and giving it an id in the registry would make it look like one.
        _scheduler._scheduler.add_job(
            calendar_sync_job.run_sync, id="google_calendar_sync_boot"
        )
    elif settings.sync_on_startup and _partner_calendar_possible():
        _scheduler._scheduler.add_job(
            calendar_sync_job.run_partner_sync, id="partner_calendar_sync_boot"
        )

    return _scheduler


def shutdown() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown()
        # `start()` registers a fresh scheduler every time it builds one, so a
        # stopped one left in the registry is listed beside its successor.
        coreschedules.unregister(_scheduler)
        _scheduler = None


def is_running() -> bool:
    return _scheduler is not None and _scheduler.running


def jobs() -> List[Dict[str, Any]]:
    """Shape kept for `app/routers/calendar.py`, which reads `id` and `next_run`
    to tell the calendar screen when the next sync is due."""
    if _scheduler is None:
        return []
    return [{"id": entry["id"], "next_run": entry["next_run"]} for entry in _scheduler.describe()]


def describe() -> List[Dict[str, Any]]:
    """The fuller view: trigger, description, and how each job last went."""
    return _scheduler.describe() if _scheduler else []
