"""What is left to do after a delete, kept until it is done (2026-12-24).

A deleted restaurant leaves two things outside this database: its drop alarms
on one or two Google Calendars, and its page in Notion. Neither can be waited
for inside the delete (either service may be down), and neither could be found
again once the row had gone: the alarm ledgers cascade with the restaurant.
So the delete writes down what it owes, in the same transaction:

  * `PendingEventDelete`: an event to take off a calendar, his or hers, by the
    id and calendar it was written with. `drain` takes them off, each person's
    with that person's own calls, at every sync of that calendar; one that
    fails stays for the next. A planned night's hold that could not be removed
    is kept here too.
  * `DeletedRestaurant`: the App id of a restaurant deleted on purpose. The
    Notion pass trashes that page, once, instead of reading it as a new row.
    **Only a delete in the app writes one.** A database that was lost, emptied
    or rebuilt has none, so it can never be read as deletions; and once the
    page has gone the record no longer applies to it, so a page restored from
    Notion's trash is imported again.

A recorded id is never given to another restaurant (`keep_ids_apart`): SQLite
hands the highest id out again, and the old page would then be the new place's.
"""

from __future__ import annotations

import logging
from datetime import date as date_type, datetime, timedelta
from typing import Dict, List, Optional

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import (DeletedRestaurant, DropAlarm, PartnerDropAlarm, PendingEventDelete, PlannedNight,
                        Restaurant, now_stamp)

log = logging.getLogger(__name__)

OWNER, PARTNER = "owner", "partner"

# An event this long past is history on a calendar, not an alarm to remove.
KEPT_PAST_DAYS = 7
# Failures in a row that say the calendar is unreachable, not one event odd.
GIVE_UP_AFTER = 3


def remember_event(db: Session, person: str, event_id: Optional[str], day: Optional[date_type] = None,
                   calendar: Optional[str] = None) -> None:
    """An event to take off `person`'s calendar. The caller commits."""
    if not event_id:
        return
    known = db.scalar(select(PendingEventDelete.id).where(
        PendingEventDelete.person == person, PendingEventDelete.event_id == event_id))
    if known is None:
        db.add(PendingEventDelete(person=person, event_id=event_id, day=day, calendar_id=calendar))
        db.flush()


def event_removed(db: Session, person: str, event_id: str) -> None:
    """An event remembered above is off the calendar: nothing is owed."""
    db.execute(delete(PendingEventDelete).where(
        PendingEventDelete.person == person, PendingEventDelete.event_id == event_id))
    db.commit()


def forget_restaurant(db: Session, restaurant: Restaurant) -> None:
    """Delete a restaurant, writing down what is left to do elsewhere. The
    caller commits, then calls `notion_sync.after_change(deleted=True)` and
    `drop_alarms.drops_changed()`, which do it in the background."""
    from app.services import google_calendar

    # First, and flushed: it takes the write lock, so no reconcile can add an
    # alarm to a ledger between reading it here and the commit.
    db.merge(DeletedRestaurant(app_id=restaurant.id, name=restaurant.name, deleted_at=now_stamp(),
                               page_gone_at=None))
    db.flush()
    current = google_calendar.calendar_id(db)
    for person, ledger in ((OWNER, DropAlarm), (PARTNER, PartnerDropAlarm)):
        for row in db.scalars(select(ledger).where(ledger.restaurant_id == restaurant.id)).all():
            where = (row.calendar_id or current) if ledger is DropAlarm else None
            remember_event(db, person, row.calendar_event_id, row.drop_at.date(), where)
    # A night planned there stays planned, and keeps the name it was planned by.
    for night in db.scalars(select(PlannedNight).where(PlannedNight.restaurant_id == restaurant.id)).all():
        night.custom_name = night.custom_name or restaurant.name
    db.flush()
    db.delete(restaurant)


def pending(db: Session, person: str) -> List[str]:
    """The ids of the events still to come off `person`'s calendar."""
    return list(db.scalars(select(PendingEventDelete.event_id).where(PendingEventDelete.person == person)).all())


def drain(db: Session, person: str) -> int:
    """Take the remembered events off `person`'s calendar, with that person's
    own connection. Each is settled by itself; what fails stays. Never raises.

    On a job's or a timer's thread, or a sync he pressed: never in a delete."""
    from app.services import google_calendar, partner_calendar

    try:
        horizon = now_stamp().date() - timedelta(days=KEPT_PAST_DAYS)
        db.execute(delete(PendingEventDelete).where(PendingEventDelete.day < horizon))
        db.commit()
        rows = db.execute(select(PendingEventDelete.id, PendingEventDelete.event_id, PendingEventDelete.calendar_id)
                          .where(PendingEventDelete.person == person)
                          .order_by(PendingEventDelete.attempts, PendingEventDelete.id)).all()
        if not rows:
            return 0
        if person == PARTNER:
            if not partner_calendar.connected(db):
                return 0
        elif not google_calendar.token_available():
            return 0
        current = google_calendar.calendar_id(db)
    except Exception:                                 # noqa: BLE001 — a sync must not fail for this
        db.rollback()
        log.exception("could not read the calendar events left to remove")
        return 0

    done = failed = 0
    for row_id, event_id, calendar in rows:
        try:
            if person == PARTNER:
                partner_calendar.delete_event(db, event_id)
            elif calendar and calendar != current:
                google_calendar.delete_event(db, event_id, calendar=calendar)
            else:
                google_calendar.delete_event(db, event_id)
        except Exception as exc:                      # noqa: BLE001 — kept, and tried at the next sync
            db.rollback()
            failed += 1
            log.warning("a calendar event is still to be removed (%s): %s", person, type(exc).__name__)
            _settle(db, row_id, gone=False)
            if failed >= GIVE_UP_AFTER and not done:
                break
            continue
        _settle(db, row_id, gone=True)
        done += 1
    return done


def _settle(db: Session, row_id: int, gone: bool) -> None:
    """One row at a time: no write is left open across the next Google call."""
    try:
        if gone:
            db.execute(delete(PendingEventDelete).where(PendingEventDelete.id == row_id))
        else:
            row = db.get(PendingEventDelete, row_id)
            if row is not None:
                row.attempts = (row.attempts or 0) + 1
        db.commit()
    except Exception:                                 # noqa: BLE001 — tried again at the next sync
        db.rollback()
        log.exception("could not record a removed calendar event")


# ── The Notion page ──────────────────────────────────────────────────────────


def deleted_ids(db: Session) -> Dict[int, DeletedRestaurant]:
    return {row.app_id: row for row in db.scalars(select(DeletedRestaurant)).all()}


def page_gone(db: Session, app_id: int) -> None:
    """The page is in Notion's trash, or was never there: the record has done
    its work. Kept for its id (`keep_ids_apart`). The caller commits."""
    row = db.get(DeletedRestaurant, app_id)
    if row is not None and row.page_gone_at is None:
        row.page_gone_at = now_stamp()


def is_that_page(record: DeletedRestaurant, name: Optional[str]) -> bool:
    """Whether a page carrying a deleted App id is the deleted restaurant's: a
    page renamed to somewhere else is not trashed on the id alone."""
    return (record.name or "").strip().casefold() == (name or "").strip().casefold()


def keep_ids_apart(session: Session, _context, _instances) -> None:
    """Before a flush: a new restaurant never takes a deleted one's App id."""
    fresh = [row for row in session.new if isinstance(row, Restaurant) and row.id is None]
    if not fresh:
        return
    floor = session.scalar(select(func.max(DeletedRestaurant.app_id)))
    if floor is None:
        return
    live = session.scalar(select(func.max(Restaurant.id))) or 0
    for number, row in enumerate(fresh, start=max(floor, live) + 1):
        row.id = number


def gone_before(record: DeletedRestaurant, moment: datetime) -> bool:
    """The page had already gone at `moment`, so one read since was restored."""
    return record.page_gone_at is not None and record.page_gone_at < moment
