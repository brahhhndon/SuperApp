"""Drop alarms: what's scheduled, what would be, and a manual reconcile.

The alarms themselves live on your Google Calendar — this is just the ledger of
which ones this app put there.

The launchpad endpoints at the bottom of this file serve a tighter, sub-second
version of the same underlying computation (drop_alarms.plan_alarms), for a
client that wants to act at the exact moment rather than get a calendar
reminder a few minutes early — see their docstrings.
"""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from core import clock

from app.config import settings
from app.database import get_db
from app.models import DropAlarm, Restaurant
from app.schemas import (
    AlarmInfo,
    AlarmStatus,
    AlarmSyncOut,
    LaunchpadEntry,
    LaunchpadNext,
    LaunchpadUpcoming,
)
from app.services import drop_alarms, google_calendar
from app.services.board import utc_iso
from app.services.booking_window import fmt_short, now_local
from app.services.google_calendar import GoogleCalendarError

router = APIRouter(prefix="/alarms", tags=["alarms"])
launchpad_router = APIRouter(prefix="/launchpad", tags=["launchpad"])


def _drop_label(alarm_drop_at) -> str:
    return "{} at {}".format(fmt_short(alarm_drop_at.date()), clock.at(alarm_drop_at))


def _to_info(row: DropAlarm) -> AlarmInfo:
    dates = row.target_dates_list
    name = row.restaurant.name if row.restaurant else "Unknown"
    summary = (
        "Books open: {} — for {}".format(name, fmt_short(dates[0]))
        if len(dates) == 1
        else "Books open: {} — {} nights".format(name, len(dates))
    )
    return AlarmInfo(
        id=row.id,
        restaurant_id=row.restaurant_id,
        restaurant_name=name,
        drop_at=row.drop_at,
        drop_label=_drop_label(row.drop_at),
        target_dates=dates,
        target_labels=[fmt_short(d) for d in dates],
        calendar_event_id=row.calendar_event_id,
        summary=summary,
        effective_speed_tier=(
            row.restaurant.effective_speed_tier if row.restaurant else None
        ),
        drop_at_utc=utc_iso(row.drop_at),
        has_link=bool(row.restaurant and row.restaurant.booking_url),
    )


# What her Alarms panel says while her own calendar is not connected: her drops
# are not his calendar's to carry ("Let her sync to her own calendar, not mine").
CONNECT_CALENDAR = ("Your drops reach your phone as release pushes, 15 and 2 minutes before. Calendar "
                    "alarms go to a calendar of your own, which is not connected yet.")


def _pending_info(alarm) -> AlarmInfo:
    return AlarmInfo(
        id=0,
        restaurant_id=alarm.restaurant.id,
        restaurant_name=alarm.restaurant.name,
        drop_at=alarm.drop_at,
        drop_label=_drop_label(alarm.drop_at),
        target_dates=alarm.target_dates,
        target_labels=[fmt_short(d) for d in alarm.target_dates],
        summary=alarm.summary(),
        effective_speed_tier=alarm.restaurant.effective_speed_tier,
        drop_at_utc=utc_iso(alarm.drop_at),
        has_link=bool(alarm.restaurant.booking_url),
    )


@router.get("", response_model=AlarmStatus)
def list_alarms(db: Session = Depends(get_db)) -> AlarmStatus:
    from app import viewer

    if viewer.partner():
        return _her_alarms(db)

    rows = list(db.scalars(select(DropAlarm).order_by(DropAlarm.drop_at)).all())
    shown = [_to_info(row) for row in rows]
    starred = len(list(db.scalars(select(Restaurant).where(Restaurant.starred.is_(True), Restaurant.closed.is_(False))).all()))
    authorized = google_calendar.token_available()

    # What *would* be scheduled, so the panel is honest before Google is
    # connected and before the first reconcile has run.
    every = drop_alarms.plan_alarms(db)
    pending = [_pending_info(alarm) for alarm in every]

    # The whole drop path (calendar alarms, the Launch pad, the release
    # pushes, the nightly link check) runs on what plan_alarms chooses: the
    # starred restaurants and the planned nights not booked yet. With neither,
    # nothing is armed, and that is said rather than left to a folded panel.
    idle = settings.alarms_enabled and starred == 0 and not every

    if not settings.alarms_enabled:
        message = "Drop alarms are disabled in the environment."
    elif idle:
        message = ("Nothing is starred or planned, so no drop alarms are set: no calendar alarm, "
                   "no Launch pad countdown and no release push. Star a restaurant, or plan a night, "
                   "to get one when its books open.")
    elif not pending:
        message = "No drops in the next {} days for the starred restaurants or planned nights.".format(
            settings.alarm_horizon_days)
    elif not authorized:
        message = "Connect Google Calendar and these {} alarm(s) will be written to it.".format(
            len(pending)
        )
    elif not shown:
        message = "{} alarm(s) ready to schedule.".format(len(pending))
    else:
        message = "{} alarm(s) on your calendar.".format(len(shown))

    return AlarmStatus(
        enabled=settings.alarms_enabled,
        authorized=authorized,
        horizon_days=settings.alarm_horizon_days,
        reminder_minutes=settings.alarm_reminder_minutes,
        starred_count=starred,
        idle=idle,
        message=message,
        alarms=shown,
        pending=pending,
    )


def _her_alarms(db: Session) -> AlarmStatus:
    """The partner's panel (2026-11-14): HER drops, from her stars and the
    nights she can see (drop_alarms.plan_alarms, person="partner"). None of his
    calendar's events are hers to read or remove, and nothing here depends on
    a surprise: her drops never name one, so whether one is armed is not said.

    With her own calendar connected (services/partner_calendar.py) the alarms
    written there are listed, only those still among her drops: a row the next
    sync will take off (a restaurant that became a surprise's) is not shown."""
    from app.models import PartnerDropAlarm
    from app.services import partner_calendar

    starred = len(list(db.scalars(select(Restaurant).where(
        Restaurant.partner_starred.is_(True), Restaurant.closed.is_(False))).all()))
    desired = drop_alarms.her_desired(db)
    mine = list(desired.values())
    pending = [_pending_info(alarm) for alarm in mine]
    own = partner_calendar.status(db)
    connected = own["state"] == "connected"
    written = []
    if connected:
        written = [_to_info(row) for row in db.scalars(select(PartnerDropAlarm).order_by(PartnerDropAlarm.drop_at)).all()
                   if (row.restaurant_id, row.drop_at) in desired]
    idle = settings.alarms_enabled and starred == 0 and not mine
    if not settings.alarms_enabled:
        message = "Drop alarms are disabled in the environment."
    elif idle:
        message = ("Nothing of yours is starred, so no drop alarms are set for you. Star a restaurant "
                   "and you get a push on your phone when its books open.")
    elif not pending:
        message = "No drops in the next {} days for your starred restaurants or planned nights.".format(
            settings.alarm_horizon_days)
    elif own["state"] == "expired":
        message = "{} drop(s) coming up. {}".format(len(pending), partner_calendar.EXPIRED_MESSAGE)
    elif not connected:
        message = "{} drop(s) coming up. {}".format(len(pending), CONNECT_CALENDAR)
    elif not written:
        message = "{} alarm(s) ready for your calendar.".format(len(pending))
    else:
        message = "{} alarm(s) on your calendar.".format(len(written))
    return AlarmStatus(
        enabled=settings.alarms_enabled,
        authorized=connected,
        can_sync=connected,
        can_remove=False,
        own_calendar=own,
        horizon_days=settings.alarm_horizon_days,
        reminder_minutes=settings.alarm_reminder_minutes,
        starred_count=starred,
        idle=idle,
        message=message,
        alarms=written,
        pending=pending,
    )


@router.post("/sync", response_model=AlarmSyncOut)
def sync_alarms(db: Session = Depends(get_db)) -> AlarmSyncOut:
    from app import viewer
    from core import access

    if viewer.partner():
        # The owner, 2026-11-14: "Let her sync to her own calendar, not mine".
        # Hers go to her own connected calendar, through her own token; his
        # token and his alarms are never touched. Not connected: nothing is written.
        from app.services import partner_calendar

        if not partner_calendar.connected(db):
            row = partner_calendar.account(db)
            message = partner_calendar.EXPIRED_MESSAGE if row is not None else CONNECT_CALENDAR
            return AlarmSyncOut(ok=False, message=message, connect_calendar=True)
        with access.as_the_app():
            result = drop_alarms.sync_partner_alarms(db)
        return AlarmSyncOut(ok=result.ok, message=result.message, created=result.created,
                            updated=result.updated, removed=result.removed,
                            connect_calendar=not partner_calendar.connected(db))
    with access.as_the_app():
        result = drop_alarms.sync_alarms(db)
    return AlarmSyncOut(
        ok=result.ok,
        message=result.message,
        created=result.created,
        updated=result.updated,
        removed=result.removed,
    )


@router.delete("/{alarm_id}", status_code=204)
def delete_alarm(alarm_id: int, db: Session = Depends(get_db)) -> None:
    """Drop one alarm.

    Note it will come back on the next reconcile unless the restaurant is
    unstarred — the reconciler's job is to make reality match the stars.
    """
    from app import viewer

    if viewer.partner():
        # An event on HIS calendar (2026-11-14); her gate refuses this too.
        raise HTTPException(status_code=403, detail="The drop alarms on the calendar are not yours to remove.")
    row = db.get(DropAlarm, alarm_id)
    if row is None:
        raise HTTPException(status_code=404, detail="No alarm with id {}".format(alarm_id))
    if row.calendar_event_id:
        try:
            # The calendar it was written to, not the current one: after a
            # change of write calendar the current one answers 404, which
            # delete_event takes as gone, and the event would stay for good.
            google_calendar.delete_event(db, row.calendar_event_id, **google_calendar.event_calendar(db, row))
        except GoogleCalendarError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    db.delete(row)
    db.commit()


# ── Launchpad ────────────────────────────────────────────────────────────────
#
# A calendar reminder gets you to a keyboard within a few minutes of a drop.
# These endpoints exist for the last stretch: a client that wants to be
# looking at the exact booking page at the exact second, not sometime after a
# notification. Two ways to use it —
#
#   * the in-app launch page polls /upcoming and drives its own countdown,
#     navigating itself to booking_url when it hits zero;
#   * scripts/launchpad_daemon.py polls /next, sleeps to the precise moment,
#     and opens booking_url in the default browser, unattended.
#
# Neither one logs in, fills a form, or submits anything — they get a human to
# a normally-loaded page at the right instant and stop there. See SPEC §6 and
# app/routers/scans.py for why that line matters and stays where it is.
#
# Both are filtered to restaurants with a booking_url: there's nothing useful
# to open otherwise, and a client sitting there with nowhere to navigate is
# worse than one that never mentioned it.


NOTHING_UPCOMING = "Nothing starred or planned is coming up with a booking link right now."


def _launchpad_entries(db: Session, now, limit: Optional[int] = None) -> List[LaunchpadEntry]:
    # His drops, or hers (2026-11-14): her Launch pad is her own stars'.
    planned = drop_alarms.planned_for_viewer(db, now)
    usable = [a for a in planned if a.drop_at > now and a.restaurant.booking_url]
    usable.sort(key=lambda a: a.drop_at)
    if limit is not None:
        usable = usable[:limit]

    return [
        LaunchpadEntry(
            restaurant_id=alarm.restaurant.id,
            restaurant_name=alarm.restaurant.name,
            drop_at=alarm.drop_at,
            drop_label=_drop_label(alarm.drop_at),
            booking_url=alarm.restaurant.booking_url,
            target_dates=alarm.target_dates,
            target_labels=[fmt_short(d) for d in alarm.target_dates],
            seconds_until=(alarm.drop_at - now).total_seconds(),
            drop_at_utc=utc_iso(alarm.drop_at),
        )
        for alarm in usable
    ]


@launchpad_router.get("/next", response_model=LaunchpadNext)
def launchpad_next(db: Session = Depends(get_db)) -> LaunchpadNext:
    """The single soonest drop with a booking link (starred, or a planned night's).

    Built for a poll-then-sleep client: fetch this once, compute a wake time
    from `seconds_until`, sleep to it, act, then ask again — rather than
    polling every few seconds forever.
    """
    now = now_local()
    entries = _launchpad_entries(db, now, limit=1)
    entry = entries[0] if entries else None
    message = (
        "Next: {} — {}".format(entry.restaurant_name, entry.drop_label)
        if entry
        else NOTHING_UPCOMING
    )
    return LaunchpadNext(entry=entry, server_time=now, server_now=utc_iso(now), message=message)


@launchpad_router.get("/upcoming", response_model=LaunchpadUpcoming)
def launchpad_upcoming(
    db: Session = Depends(get_db), limit: int = Query(default=10, ge=1, le=50)
) -> LaunchpadUpcoming:
    """The next few, for a page that wants to show what's coming, not just
    drive a single countdown."""
    now = now_local()
    entries = _launchpad_entries(db, now, limit=limit)
    message = (
        NOTHING_UPCOMING
        if not entries
        else "{} upcoming drop{}.".format(len(entries), "" if len(entries) == 1 else "s")
    )
    return LaunchpadUpcoming(entries=entries, server_time=now, server_now=utc_iso(now), message=message)
