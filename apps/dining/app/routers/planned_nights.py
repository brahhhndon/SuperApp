"""Planned nights: plan, unplan, export, and the explicit calendar hold.

Creating a real Google Calendar event is always a button press (SPEC §8) — no
code path here writes to your calendar on its own.
"""

import logging
from datetime import date as date_type
from datetime import datetime, timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from sqlalchemy import select, text
from sqlalchemy.exc import InvalidRequestError
from sqlalchemy.orm import Session

from app import viewer
from core import attribution

from app.config import settings as env_settings
from app.database import get_db
from app.models import CalendarBlock, PlannedNight, Restaurant, now_stamp
from app.schemas import (
    ConfirmRequest,
    HoldRequest,
    PlannedNightCreate,
    PlannedNightRead,
    PlannedNightUpdate,
)
from app.services import drop_alarms, google_calendar, ics_export, planned_nights_sync, removals, surprises
from app.services.booking_window import today_local
from app.services.google_calendar import GoogleCalendarError
from app.updates import reject_impossible_nulls

log = logging.getLogger(__name__)

def _then_notion(request: Request):
    """Every change to a night goes to Notion's Planned nights a few seconds
    later (app/services/planned_nights_sync.py); a read sends nothing."""
    yield
    if request.method != "GET":
        planned_nights_sync.after_change()
        # A night planned or changed moves her drops too (a surprise takes its
        # restaurant off her calendar): her own calendar follows in seconds.
        from app.services import partner_calendar

        partner_calendar.after_change()
        # His calendar's alarms too: a night booked is no longer chased.
        drop_alarms.after_change()


router = APIRouter(prefix="/planned-nights", tags=["planned nights"], dependencies=[Depends(_then_notion)])


def _load(db: Session, night_id: int) -> PlannedNight:
    night = db.get(PlannedNight, night_id)
    if night is None:
        raise HTTPException(status_code=404, detail="No planned night with id {}".format(night_id))
    return night


@router.get("", response_model=List[PlannedNightRead])
def list_nights(
    db: Session = Depends(get_db),
    include_past: bool = False,
    include_canceled: bool = False,
) -> List[PlannedNight]:
    stmt = select(PlannedNight)
    if not include_past:
        stmt = stmt.where(PlannedNight.date >= today_local())
    if not include_canceled:
        stmt = stmt.where(PlannedNight.status != "cancelled")
    rows = db.scalars(stmt.order_by(PlannedNight.date)).all()
    if viewer.partner():
        # A surprise called off is not hers to know of: not even as "Busy".
        rows = [r for r in rows if not viewer.called_off(r)]
    return viewer.nights(rows)


def _not_hers(night: PlannedNight, missing: str) -> None:
    """The partner may not open, change or delete a surprise, and says nothing of it.
    One he called off is not there at all to her, as its reads say (get_night):
    the same 404 as a free date (`missing`), not the 403 that would tell her a
    surprise had been planned there (Neon review 2026-11-22, #44)."""
    if viewer.called_off(night):
        raise HTTPException(status_code=404, detail=missing)
    if viewer.locked(night):
        raise HTTPException(status_code=403, detail="That night isn't yours to change.")


def _writing(db: Session) -> None:
    """Take SQLite's one write lock before a night is read, so what was checked of it
    is what is changed. Never held while Google is waited for: commit first."""
    db.execute(text("UPDATE planned_nights SET id = id WHERE 0"))


def _reread(db: Session, night: PlannedNight, missing: str) -> None:
    """The night as it is now: someone else may have changed or removed it."""
    try:
        db.refresh(night)
    except InvalidRequestError:
        db.rollback()
        raise HTTPException(status_code=404, detail=missing)


def _hold_times(night: PlannedNight, minutes: int = 120) -> dict:
    """When a hold runs: from the reservation, or the 7-9 PM placeholder without one."""
    hour, minute = (int(part) for part in (night.reservation_time or "19:00").split(":"))
    start = datetime(night.date.year, night.date.month, night.date.day, hour, minute)
    zone = env_settings.app_timezone
    return {
        "start": {"dateTime": start.isoformat(), "timeZone": zone},
        "end": {"dateTime": (start + timedelta(minutes=minutes)).isoformat(), "timeZone": zone},
    }


# What the partner reads when his calendar did not follow: Google's own words can hold its address.
_NOT_MOVED = "Saved, but that night's calendar event didn't move."


def _patch_hold(db: Session, night: PlannedNight, fields: dict, missing: str) -> Optional[Exception]:
    """Write to the night's own event, as the app: it is on the owner's calendar, and
    the partner's change of a night moves it too (the owner, 2026-12-28).

    The night is saved before this, and read again on each side of the wait: one no
    longer the asker's to change moves nothing, and one removed is a 404. One changed
    during the wait has its event written again from the night as it is, once: Google
    keeps whichever write lands last. Returns why Google refused, if it did."""
    from core import access

    def write(body: dict) -> Optional[Exception]:
        try:
            with access.as_the_app():
                google_calendar.patch_event(db, night.calendar_event_id, body,
                                            **google_calendar.event_calendar(db, night))
        except Exception as exc:                   # noqa: BLE001 — the night is saved either way
            log.warning("planned night %s: its calendar hold did not follow", night.id, exc_info=True)
            return exc
        return None

    _reread(db, night, missing)
    _not_hers(night, missing)
    event, time = night.calendar_event_id, night.reservation_time
    if not event:
        return None
    says = google_calendar.surprise_fields(night)
    refused = write(fields)
    _reread(db, night, missing)
    now = google_calendar.surprise_fields(night)
    if night.calendar_event_id == event and (now, night.reservation_time) != (says, time):
        # A hold given hours of its own keeps them until a time is recorded.
        timed = "start" in fields or night.reservation_time != time
        refused = write({**now, **(_hold_times(night) if timed else {})})
        _reread(db, night, missing)
    if viewer.called_off(night):
        raise HTTPException(status_code=404, detail=missing)
    return refused


def _hold_follows(db: Session, night: PlannedNight, fields: dict, missing: str) -> None:
    """Patch the night's own hold. The night is saved either way, and says so."""
    exc = _patch_hold(db, night, fields, missing)
    if exc is not None:
        raise HTTPException(
            status_code=502,
            detail=_NOT_MOVED if viewer.partner()
            else "Saved, but the calendar still shows the old plan: {}".format(exc),
        )


@router.post("", response_model=PlannedNightRead, status_code=201)
def create_night(payload: PlannedNightCreate, db: Session = Depends(get_db)) -> PlannedNight:
    """One plan per night, so posting a date you've already planned replaces it.
    The partner's post never replaces a surprise: the evening is taken (409),
    and she cannot make a night a surprise."""
    _writing(db)
    if viewer.partner():
        if payload.surprise:
            raise HTTPException(status_code=403, detail="A surprise is planned from the owner's side.")
        held = db.scalar(select(PlannedNight).where(PlannedNight.date == payload.date))
        if held is not None and viewer.holds_evening(held):
            raise HTTPException(status_code=409, detail=viewer.LOCKED)
    if payload.restaurant_id is not None and db.get(Restaurant, payload.restaurant_id) is None:
        raise HTTPException(
            status_code=422, detail="No restaurant with id {}".format(payload.restaurant_id)
        )

    existing = db.scalar(select(PlannedNight).where(PlannedNight.date == payload.date))
    if existing is not None:
        if viewer.locked(existing):
            # Hers over his cancelled surprise (the only one she may replace):
            # the row is her night now, with nothing left of what it was. An event
            # is left on his calendar as it is: he may have kept it, and calling a
            # night off never takes one away.
            for key in viewer.SURPRISE_FIELDS:
                setattr(existing, key, False if key == "surprise" else None)
            existing.calendar_event_id = existing.calendar_id = None
            existing.created_at = now_stamp()
        before = google_calendar.surprise_fields(existing) if existing.calendar_event_id else None
        was_live = existing.status != "cancelled"
        was_surprise = was_live and bool(existing.surprise)
        same_place = (existing.restaurant_id, existing.custom_name) == (payload.restaurant_id, payload.custom_name)
        old_time = existing.reservation_time
        existing.restaurant_id = payload.restaurant_id
        existing.custom_name = payload.custom_name
        existing.status = payload.status
        existing.notes = payload.notes
        # The old night's table is not the new one's: a reservation time reads
        # as booked (drop_alarms.booked), so keeping it would leave the new
        # place unchased, no alarm and no push (review of 2026-11-20, M2).
        if payload.reservation_time or not (was_live and same_place):
            existing.reservation_time = payload.reservation_time
        # A live surprise stays a surprise unless the post says otherwise: the
        # Plan button on a card never sends the flag, and planning another
        # place over a surprise's evening must not name it to her (review of
        # 2026-11-15, H3). Ending a surprise is an explicit `surprise: false`.
        # A cancelled one is over, so a plan over it starts from what the post
        # says: a plain Plan there is a night he means to share (2026-11-20, M1).
        if "surprise" in payload.model_fields_set or not was_live:
            existing.surprise = payload.surprise
        db.commit()
        db.refresh(existing)
        attribution.note(db, attribution.edited, "night", existing.id, commit=True)
        surprises.changed(existing, was_surprise)
        if not (was_live and same_place):
            drop_alarms.unskip(db, existing)
            db.commit()
        # The hold follows the night it now holds (its title, or "Busy").
        if before is not None:
            after = google_calendar.surprise_fields(existing)
            if payload.reservation_time or existing.reservation_time != old_time:
                after = {**after, **_hold_times(existing)}
            if after != before:
                _hold_follows(db, existing, after, "Nothing planned for {}".format(payload.date))
        return viewer.night(existing)

    night = PlannedNight(id=planned_nights_sync.next_id(db), **payload.model_dump())
    db.add(night)
    db.commit()
    db.refresh(night)
    attribution.note(db, attribution.added, "night", night.id, commit=True)
    surprises.changed(night)
    drop_alarms.unskip(db, night)
    db.commit()
    return viewer.night(night)


@router.get("/export.ics")
def export_ics(
    db: Session = Depends(get_db),
    include_past: bool = False,
    start_time: str = Query(default="19:00"),
    end_time: str = Query(default="21:00"),
) -> Response:
    stmt = select(PlannedNight).where(PlannedNight.status != "cancelled")
    if not include_past:
        stmt = stmt.where(PlannedNight.date >= today_local())
    nights = list(db.scalars(stmt.order_by(PlannedNight.date)).all())

    body = ics_export.build_ics(nights, start_time=start_time, end_time=end_time)
    return Response(
        content=body,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="date-nights.ics"'},
    )


@router.get("/{night_id}", response_model=PlannedNightRead)
def get_night(night_id: int, db: Session = Depends(get_db)) -> PlannedNight:
    night = _load(db, night_id)
    if viewer.called_off(night):
        raise HTTPException(status_code=404, detail="No planned night with id {}".format(night_id))
    return viewer.night(night)


@router.patch("/{night_id}", response_model=PlannedNightRead)
def update_night(
    night_id: int, payload: PlannedNightUpdate, db: Session = Depends(get_db)
) -> PlannedNight:
    _writing(db)
    night = _load(db, night_id)
    _not_hers(night, "No planned night with id {}".format(night_id))
    changes = payload.model_dump(exclude_unset=True, exclude={"left_as"})
    if payload.left_as is not None:
        # An Undo: only of what is still there. One sent twice has nothing left to do.
        def differs(want: dict) -> bool:
            return any((getattr(night, key) or None) != (value or None) for key, value in want.items())

        if differs(payload.left_as.model_dump()) and differs(changes):
            raise HTTPException(status_code=409, detail="That night was changed since, so it was left as it is.")
    if viewer.partner() and changes.get("surprise"):
        raise HTTPException(status_code=403, detail="A surprise is planned from the owner's side.")
    reject_impossible_nulls(night, changes)
    if changes.get("restaurant_id") is not None and db.get(Restaurant, changes["restaurant_id"]) is None:
        raise HTTPException(status_code=422, detail="No restaurant with id {}".format(changes["restaurant_id"]))
    was_surprise = bool(night.surprise)
    chased = (night.date, night.restaurant_id, night.status == "cancelled")
    held = (night.restaurant_id, night.custom_name, night.reservation_time)
    for key, value in changes.items():
        setattr(night, key, value)
    db.commit()
    db.refresh(night)
    attribution.note(db, attribution.edited, "night", night.id, commit=True)
    surprises.changed(night, was_surprise)
    if chased != (night.date, night.restaurant_id, night.status == "cancelled"):
        drop_alarms.unskip(db, night)
        db.commit()
    # A hold already on the calendar follows the night: made a surprise, it
    # says only "Busy" from now on; a surprise no longer, its title is back.
    # Another place or time (Undo of a replaced plan sets both back) moves it too.
    if night.calendar_event_id and (
            bool(night.surprise) != was_surprise
            or held != (night.restaurant_id, night.custom_name, night.reservation_time)):
        # The partner's new time moves the event; its words change only with the place.
        same_place = held[:2] == (night.restaurant_id, night.custom_name)
        fields = {} if viewer.partner() and same_place else google_calendar.surprise_fields(night)
        if night.reservation_time != held[2]:
            fields = {**fields, **_hold_times(night)}
        _hold_follows(db, night, fields, "No planned night with id {}".format(night_id))
    return viewer.night(night)


@router.delete("/{night_id}", status_code=204)
def delete_night(
    night_id: int,
    db: Session = Depends(get_db),
    remove_hold: bool = Query(
        default=False,
        description="Also delete the Google Calendar event, if this night has one",
    ),
) -> None:
    if not remove_hold:                            # that one waits for Google first
        _writing(db)
    night = _load(db, night_id)
    _not_hers(night, "No planned night with id {}".format(night_id))
    if remove_hold and viewer.partner():
        # The hold is an event on HIS Google Calendar.
        raise HTTPException(status_code=403, detail="A calendar hold is removed from the owner's side.")
    if remove_hold and night.calendar_event_id:
        try:
            google_calendar.delete_hold(db, night.calendar_event_id, **google_calendar.event_calendar(db, night))
        except GoogleCalendarError as exc:
            raise HTTPException(status_code=500, detail=str(exc))
        _free_evening(db, night)
        _forget(db, night)
        return
    _remove(db, night)


def _forget(db: Session, night: PlannedNight) -> None:
    planned_nights_sync.deleted(night.id)
    attribution.note(db, attribution.forget, "night", night.id)
    db.delete(night)
    db.commit()


def _remove(db: Session, night: PlannedNight) -> None:
    """A night going away takes its hold with it, best effort, as the app.

    Once the row is gone nothing holds the event id, and the event, tagged as
    the app's hold, is read back by every sync as a booked block: the evening
    shows unavailable and its drops lose their alarms for good (review of
    2026-11-15, M5). The partner's delete and the card's un-plan reach here.

    The night goes first, with its event written down to be removed
    (services/removals.py), so nobody changes it while Google is waited for. What
    Google refuses stays written down, and is tried at each sync."""
    from core import access

    event = night.calendar_event_id
    if not event:
        _forget(db, night)
        return
    where = google_calendar.event_calendar(db, night)
    removals.remember_event(db, removals.OWNER, event, night.date,
                            night.calendar_id or google_calendar.calendar_id(db))
    _free_evening(db, night)
    _forget(db, night)
    try:
        with access.as_the_app():
            google_calendar.delete_hold(db, event, **where)
    except Exception:                              # noqa: BLE001 — the night is gone either way
        log.warning("planned night %s: its calendar hold %s could not be removed", night.id, event, exc_info=True)
        return
    removals.event_removed(db, removals.OWNER, event)


def _free_evening(db: Session, night: PlannedNight) -> None:
    """The hold was read back as a "booked" evening; without it the evening is
    free now, not at the next sync. His calendar is read again in seconds, in
    case something else is on that night."""
    titles = google_calendar.hold_titles(night)
    block = db.scalar(select(CalendarBlock).where(CalendarBlock.date == night.date))
    if block is not None and block.source == "google_sync" and block.block_type == "booked" and block.label in titles:
        db.delete(block)
    drop_alarms.reread_calendar()


@router.delete("/by-date/{target}", status_code=204)
def delete_by_date(target: date_type, db: Session = Depends(get_db)) -> None:
    """What the "✓ Planned" toggle on a restaurant card calls to un-plan."""
    _writing(db)
    night = db.scalar(select(PlannedNight).where(PlannedNight.date == target))
    if night is None:
        raise HTTPException(status_code=404, detail="Nothing planned for {}".format(target))
    _not_hers(night, "Nothing planned for {}".format(target))
    _remove(db, night)


# ── Calendar holds ───────────────────────────────────────────────────────────


@router.post("/{night_id}/hold", response_model=PlannedNightRead)
def create_hold(
    night_id: int, payload: Optional[HoldRequest] = None, db: Session = Depends(get_db)
) -> PlannedNight:
    """Write a real event to Google Calendar for this night."""
    night = _load(db, night_id)
    if night.calendar_event_id:
        raise HTTPException(
            status_code=409,
            detail="This night already has a calendar hold ({}). Delete it first.".format(
                night.calendar_event_id
            ),
        )

    payload = payload or HoldRequest()

    start_time, end_time = payload.start_time, payload.end_time
    # If the reservation time is already known, the hold should be the real
    # thing rather than a placeholder you then have to correct.
    if night.reservation_time and start_time == "19:00" and end_time == "21:00":
        hour, minute = (int(part) for part in night.reservation_time.split(":"))
        start_time = night.reservation_time
        end_time = "{:02d}:{:02d}".format((hour + 2) % 24, minute)

    try:
        event_id = google_calendar.create_hold(
            db,
            night,
            start_time=start_time,
            end_time=end_time,
            title=payload.title,
            description=payload.description,
        )
    except GoogleCalendarError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Google Calendar rejected the event: {}".format(exc))

    night.calendar_event_id = event_id
    night.calendar_id = google_calendar.calendar_id(db)
    db.commit()
    db.refresh(night)
    return night


@router.post("/{night_id}/confirm", response_model=PlannedNightRead)
def confirm_night(
    night_id: int, payload: ConfirmRequest, db: Session = Depends(get_db)
) -> PlannedNight:
    """Record the time you actually got, and correct the hold to match.

    Until this happens a hold is a 7-9 PM placeholder. Leaving it that way
    means the calendar quietly disagrees with the reservation, which is the
    sort of thing you discover at 7 PM.

    The partner records one too (the owner, 2026-12-28): hers moves the start and end
    of the event that is there, and nothing else of it. A surprise is not hers.
    """
    missing = "No planned night with id {}".format(night_id)
    _writing(db)
    night = _load(db, night_id)
    _not_hers(night, missing)
    night.reservation_time = payload.reservation_time
    night.status = "confirmed"
    if payload.notes:
        night.notes = payload.notes
    db.commit()
    db.refresh(night)
    attribution.note(db, attribution.edited, "night", night.id, commit=True)

    if night.calendar_event_id:
        fields = _hold_times(night, payload.duration_minutes)
        if not viewer.partner():
            fields = {"summary": google_calendar.surprise_fields(night)["summary"], **fields, "status": "confirmed"}
        exc = _patch_hold(db, night, fields, missing)
        if exc is not None:
            # The booking is recorded either way; the calendar just didn't catch up.
            warning = str(exc) if isinstance(exc, GoogleCalendarError) else "Google Calendar refused the update: {}".format(exc)
            raise HTTPException(
                status_code=500,
                detail=_NOT_MOVED if viewer.partner() else "Saved {} for {}, but the calendar event wasn't updated: {}".format(
                    payload.reservation_time, night.display_name, warning
                ),
            )
    return viewer.night(night)


@router.delete("/{night_id}/hold", response_model=PlannedNightRead)
def remove_hold(night_id: int, db: Session = Depends(get_db)) -> PlannedNight:
    night = _load(db, night_id)
    if not night.calendar_event_id:
        raise HTTPException(status_code=404, detail="This night has no calendar hold.")

    try:
        google_calendar.delete_hold(db, night.calendar_event_id, **google_calendar.event_calendar(db, night))
    except GoogleCalendarError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Google Calendar refused the delete: {}".format(exc))

    night.calendar_event_id = None
    night.calendar_id = None
    db.commit()
    db.refresh(night)
    return night
