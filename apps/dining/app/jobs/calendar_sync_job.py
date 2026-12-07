"""Pull Google Calendar into calendar_blocks.

Just the job body — scheduling lives in jobs/scheduler.py, so that the backup
job can run on a box that has never been authorized with Google.
"""

import logging
from typing import Optional

from app.config import settings
from app.database import SessionLocal
from app.schemas import SyncResult
from app.services import drop_alarms, google_calendar

log = logging.getLogger(__name__)

_last_result: Optional[SyncResult] = None
_last_alarm_result = None


class CalendarSyncFailed(RuntimeError):
    """The sync did not happen, or the alarms it feeds did not get reconciled.

    A distinct type so the scheduler's record names what went wrong rather than
    a Python error nobody can act on.
    """


def run_sync() -> str:
    """Reconcile the calendar, and say so when it did not happen.

    This used to swallow everything, on the grounds that a failed sync must not
    kill the scheduler — which `core/scheduler.py` already guarantees. Worse,
    it also ignored `result.ok`: a sync that *reported* failure was logged as a
    warning and then returned normally, so the scheduler recorded a clean run
    with the message "ok".

    That mattered more here than anywhere else. Drop alarms exist entirely in
    Google Calendar, and they are reconciled from this pass — so an expired
    token stops every alarm from being created or removed, and the screen said
    "last run fine". The push job added beside it was written on the premise
    that calendar is "a channel this app cannot see the health of". It can see
    it; it was throwing the answer away.
    """
    db = SessionLocal()
    try:
        try:
            said = _his(db)
        finally:
            # Hers runs whatever became of his (an expired token of his must
            # not stop her alarms), and never fails his run: it is said, and
            # her panel shows her own connection's state.
            hers = _hers(db)
        if hers:
            said.append(hers)
        return " · ".join(said)
    finally:
        db.close()


def run_partner_sync() -> str:
    """HER calendar on its own schedule (2026-11-15), for a server with no
    token of his: her alarms were reconciled only inside his job, which is not
    scheduled without his token.json, so drops that had passed and nights since
    booked stayed on her calendar. Whether she is connected is read at each run,
    so a calendar she connects later is kept without a restart.

    Not connected, or her connection ended, is a run that did nothing (her
    panel says so); a sync that failed raises, so the scheduler records it."""
    from app.services import partner_calendar

    if not settings.alarms_enabled:
        return "drop alarms are disabled"
    db = SessionLocal()
    try:
        if partner_calendar.account(db) is None:
            return "her calendar is not connected"
        result = drop_alarms.sync_partner_alarms(db)
        log.info("partner drop alarms: %s", result.message)
        if not result.ok and not result.skipped_unauthorized:
            raise CalendarSyncFailed("her calendar: {}".format(result.message))
        return "her calendar: {}".format(result.message)
    finally:
        db.close()


def _hers(db) -> str:
    """The partner's own calendar (2026-11-14): her drops, her token, her
    calendar. "" when she has not connected one. Never raises."""
    from app.services import partner_calendar

    if not settings.alarms_enabled:
        return ""
    try:
        if partner_calendar.account(db) is None:
            return ""
        result = drop_alarms.sync_partner_alarms(db)
    except Exception as exc:                          # noqa: BLE001 — hers never stops his
        log.warning("partner drop alarms: %s", type(exc).__name__)
        return "her calendar: failed ({})".format(type(exc).__name__)
    log.info("partner drop alarms: %s", result.message)
    return "her calendar: {}".format(result.message)


def _his(db) -> list:
    global _last_result, _last_alarm_result
    result = google_calendar.sync_calendar(db)
    _last_result = result
    if not result.ok:
        raise CalendarSyncFailed(result.message)

    log.info(
        "calendar sync: %s (+%s ~%s -%s)",
        result.message,
        result.created,
        result.updated,
        result.removed,
    )
    said = [result.message]

    # Alarms are reconciled here rather than on their own timer because
    # they depend entirely on what the sync just learned: a night that
    # turned busy should lose its alarm in the same pass that discovered it.
    if settings.alarms_enabled:
        alarm_result = drop_alarms.sync_alarms(db)
        _last_alarm_result = alarm_result
        log.info("drop alarms: %s", alarm_result.message)
        if not alarm_result.ok:
            # The calendar is fine and the alarms are not, which is its own
            # failure: the alarms are the half you actually rely on.
            raise CalendarSyncFailed(
                "calendar synced, alarms did not: {}".format(alarm_result.message))
        said.append(alarm_result.message)

    return said


def last_result() -> Optional[SyncResult]:
    return _last_result


def last_alarm_result():
    return _last_alarm_result
