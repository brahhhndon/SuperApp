"""trip's scheduled jobs: the nightly backup, the morning nudge, the alerts, the trips watch.

trip owns its own Scheduler, as career, city and kitchen do; `core/schedules.py`
spans them so both jobs appear on the /schedules screen and can be moved there.

Each job is switched off on its own. The backup follows `BACKUP_ENABLED` like
every section's; the nudge (08:30 on each trip's own clock) follows `TRIP_DIGEST_ENABLED`; the alerts to the
phone (`alerts.py`, every few minutes on trip days) follow
`TRIP_PUSH_ALERTS_ENABLED`; the watch of Notion's Travel Plans for new and changed
trips (`discovery.py`, every half hour and once shortly after start-up) follows
`TRIP_WATCH_ENABLED`; flight status (`flights.py`, every five minutes, and asking FlightAware only
at the polls a flight in the next 48 hours is due, and only with `AEROAPI_KEY` set) follows
`TRIP_FLIGHTS_ENABLED`. A test suite turns off all five, and then no scheduler is started at all.
"""

from __future__ import annotations

import logging
import os

from core import schedules as coreschedules
from core.scheduler import Scheduler

log = logging.getLogger("trip.jobs")

FEATURE = "trip"
DIGEST_HOUR = 8         # on the trip's clock: digest.DIGEST_HOUR
DIGEST_MINUTE = 30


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
    want_digest = _env_flag("TRIP_DIGEST_ENABLED", True)
    want_alerts = _env_flag("TRIP_PUSH_ALERTS_ENABLED", True)
    want_watch = _env_flag("TRIP_WATCH_ENABLED", True)
    want_flights = _env_flag("TRIP_FLIGHTS_ENABLED", True)
    if not (want_backup or want_digest or want_alerts or want_watch or want_flights):
        log.info("trip: backups, the morning digest, the alerts and the trips watch are all off")
        return None

    # Named plainly, not aliased: the guard that every job body raises on
    # failure finds a job's source by its module name.
    from apps.trip import alerts, backups, digest, discovery, flights

    scheduler = Scheduler(timezone=os.environ.get("TZ") or "America/New_York")
    coreschedules.register(scheduler)
    if want_backup:
        scheduler.add("trip_backup", FEATURE, backups.run_backup_job, "cron",
                      description="nightly at {:02d}:{:02d}".format(backups.HOUR, backups.MINUTE),
                      hour=backups.HOUR, minute=backups.MINUTE, catch_up=60)
    if want_digest:
        # After the night's backups and the host's 05:00 container stop, and
        # early enough that "book by today" still leaves the day to do it.
        # Every quarter hour, and each trip's message once a day at 08:30 on that trip's own clock
        # (digest.run_digest_scheduled): a cron at 08:30 here reached Tokyo at 22:30.
        scheduler.add("trip_digest", FEATURE, digest.run_digest_scheduled, "cron",
                      description="daily at {:02d}:{:02d} on each trip's own clock, only when something "
                                  "is due".format(DIGEST_HOUR, DIGEST_MINUTE),
                      minute="*/15")
    if want_alerts:
        scheduler.add("trip_alerts", FEATURE, alerts.run_alerts_job, "interval",
                      description="every {} minutes on trip days: a booked stop an hour and 15 minutes out, "
                                  "a deadline an hour out, to the phone".format(alerts.EVERY),
                      minutes=alerts.EVERY)
    if want_watch:
        scheduler.add("trip_watch", FEATURE, discovery.run_watch_job, "interval",
                      description="every {} minutes: new and changed trips in Notion's Travel Plans, and the "
                                  "ones that matter now kept in step".format(discovery.EVERY_MINUTES),
                      minutes=discovery.EVERY_MINUTES)
    if want_flights:
        scheduler.add("trip_flights", FEATURE, flights.run_job, "interval",
                      description="every {} minutes: a flight in the next 48 hours is asked about at 24, 6 and 3 "
                                  "hours out, then every 30 minutes (FlightAware AeroAPI, within its monthly "
                                  "budget; quiet without AEROAPI_KEY)".format(flights.EVERY),
                      minutes=flights.EVERY)
    coreschedules.apply_saved(scheduler)
    scheduler.start()
    _scheduler = scheduler
    if want_watch and scheduler.jobs["trip_watch"].enabled:
        # Once now, in the background, so a trip added while the app was down shows up
        # without waiting half an hour.
        try:
            scheduler.start_now("trip_watch")
        except RuntimeError:
            pass
    log.info("trip scheduled: %s", ", ".join(scheduler.jobs))
    return scheduler
