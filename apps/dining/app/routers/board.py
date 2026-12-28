"""The airport board: targets, Drop mode's outcomes, the Missed flow, history.

Everything here is the person asking's own: his board, or (the partner) hers,
which never names a surprise (services/board.py derive). The writes change
only BoardTarget rows of that person, and Booked also marks the night planned
and booked, the same as Confirm without a calendar write.

Nothing books and nothing asks a platform: the board links out to the booking
page with the night and party filled in (services/booking_links.py), and the
person says what happened.
"""

import json
from datetime import date as date_type
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import viewer
from app.database import get_db
from app.models import PlannedNight, now_stamp
from app.services import board as service
from app.services import planned_nights_sync
from app.services.booking_window import fmt_short, now_local

router = APIRouter(prefix="/board", tags=["board"])

NOT_ON_BOARD = "That drop isn't on your board."
HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"


class TargetRef(BaseModel):
    restaurant_id: int
    drop_at: datetime


class TargetEdit(TargetRef):
    party: Optional[int] = Field(default=None, ge=1, le=20)
    window_start: Optional[str] = Field(default=None, pattern=HHMM)
    window_end: Optional[str] = Field(default=None, pattern=HHMM)
    skipped: Optional[bool] = None


class Outcome(TargetRef):
    outcome: Optional[str] = Field(default=None, pattern=r"^(booked|missed)$")   # None takes it back
    night: Optional[date_type] = None
    booked_time: Optional[str] = Field(default=None, pattern=HHMM)
    gone_at: Optional[str] = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d(:[0-5]\d)?$")


class Notify(TargetRef):
    on: bool = True


def _target(db: Session, ref: TargetRef, now: datetime) -> service.Target:
    target = service.find(db, ref.restaurant_id, ref.drop_at.replace(tzinfo=None), now, viewer.partner())
    if target is None:
        raise HTTPException(status_code=404, detail=NOT_ON_BOARD)
    return target


def _one(db: Session, target: service.Target, now: datetime) -> dict:
    """The target as the board draws it now, after a change (also when the
    change took it off the board: Notify turned off long after the drop)."""
    return service.describe_one(db, target, now)


@router.get("")
def get_board(db: Session = Depends(get_db)) -> dict:
    return service.board(db, now_local(), viewer.partner())


@router.get("/history")
def get_history(db: Session = Depends(get_db)) -> dict:
    return service.history(db, now_local(), viewer.partner())


@router.patch("/target")
def edit_target(payload: TargetEdit, db: Session = Depends(get_db)) -> dict:
    """Edit window, party, Skip (and its Undo): saved at once, the screen's own Undo puts it back."""
    now = now_local()
    target = _target(db, payload, now)
    changes = payload.model_dump(exclude_unset=True, exclude={"restaurant_id", "drop_at"})
    # Against what the board would draw: the row's window, else the default
    # (21:00 against the default end of 20:00 is a window that ends first).
    _, default_start, default_end = service._defaults(db)
    start = changes.get("window_start", (target.row.window_start if target.row else None)) or default_start
    end = changes.get("window_end", (target.row.window_end if target.row else None)) or default_end
    if start and end and not service.valid_window(start, end):
        raise HTTPException(status_code=422, detail="The window has to end after it starts.")
    row = service.row_for(db, target, viewer.partner())
    for key, value in changes.items():
        setattr(row, key, bool(value) if key == "skipped" else value)
    db.commit()
    if "skipped" in changes:
        from app.services import drop_alarms

        drop_alarms.drops_changed()            # the calendar event goes, or comes back; the pushes read the row
    return _one(db, target, now)


def _nights_changed() -> None:
    try:
        from app.services import drop_alarms, partner_calendar

        planned_nights_sync.after_change()
        partner_calendar.after_change()
        drop_alarms.after_change()                 # his alarms stop chasing a booked night
    except Exception:                                  # noqa: BLE001 — the five-minute pass carries it
        pass


def _mark_night_booked(db: Session, target: service.Target, row, night: date_type, at: Optional[str]) -> str:
    """Booked on the board is booked in Date Night: the planned night for that
    evening is confirmed with the time (as Confirm and a confirmation email do,
    server/mail_nights.py), or planned and confirmed when nothing was planned.
    Another plan on that evening is left as it is and said; for the partner a
    surprise's evening is never touched (she never sees one on her board).

    What it changed is kept on the board row (`booked_change`), so Undo puts
    the night back as it was (_undo_booked)."""
    held = db.scalar(select(PlannedNight).where(PlannedNight.date == night))
    if held is not None and viewer.holds_evening(held):
        raise HTTPException(status_code=409, detail=viewer.LOCKED)
    elsewhere = held is not None and held.restaurant_id != target.restaurant.id and (
        held.restaurant_id is not None or bool(held.custom_name))
    if elsewhere and held.status != "cancelled":
        return "Saved. {} already has another plan, so it was left as it is.".format(fmt_short(night))
    from core import attribution

    if held is None:
        held = PlannedNight(id=planned_nights_sync.next_id(db), date=night, restaurant_id=target.restaurant.id,
                            status="confirmed", reservation_time=at)
        db.add(held)
        db.commit()
        row.booked_change = json.dumps({**_which(held), "created": True})
        db.commit()
        attribution.note(db, attribution.added, "night", held.id, commit=True)
    else:
        change = {**_which(held), "created": False, "restaurant_id": held.restaurant_id,
                  "status": held.status, "reservation_time": held.reservation_time}
        if held.status == "cancelled":
            # A Booked over a called-off night starts it fresh, as a plan over
            # one does (planned_nights.create_night): not a surprise, and none
            # of the old name, notes or time. Hers over his cancelled surprise
            # leaves her nothing of what it was; his over it is a night he
            # means to share, which kept as surprise=True would read "Busy" to
            # her with the old surprise's time (second review of 2026-11-20,
            # M2). Undo puts it back as it was.
            change["was_surprise"] = {key: getattr(held, key) for key in viewer.SURPRISE_FIELDS}
            if viewer.locked(held):
                # Hers is a night of its own (planned_nights.create_night): the event
                # left on his calendar is not hers, nor is the row's first date.
                change["was_event"] = {"calendar_event_id": held.calendar_event_id, "calendar_id": held.calendar_id,
                                       "created_at": change["made"]}
                held.calendar_event_id = held.calendar_id = None
                held.created_at = now_stamp()
                change.update(_which(held))
            for key in viewer.SURPRISE_FIELDS:
                setattr(held, key, False if key == "surprise" else None)
        row.booked_change = json.dumps(change)
        held.restaurant_id = target.restaurant.id
        held.status = "confirmed"
        if at:
            held.reservation_time = at
        db.commit()
        attribution.note(db, attribution.edited, "night", held.id, commit=True)
    _nights_changed()
    return "Booked {} for {}.".format(target.restaurant.name, fmt_short(night))


def _which(night: PlannedNight) -> dict:
    """The night a Booked press changed. Its id alone could be another night's by the time of an Undo."""
    return {"night_id": night.id, "date": night.date.isoformat(),
            "made": night.created_at.isoformat() if night.created_at else None}


def _undo_booked(db: Session, row) -> bool:
    """Put back the planned night a Booked press changed: delete the one it
    made, or give the one it confirmed back its restaurant, status and time.
    A night changed since by someone else (another restaurant or day now) is
    left as it is. Whether anything was put back."""
    raw, row.booked_change = row.booked_change, None
    try:
        change = json.loads(raw) if raw else None
    except ValueError:
        change = None
    if not isinstance(change, dict):
        return False
    held = db.get(PlannedNight, change.get("night_id"))
    if held is None or held.restaurant_id != row.restaurant_id or viewer.locked(held):
        return False
    if any(key in change and change[key] != value for key, value in _which(held).items()):
        return False
    event = change.get("was_event")
    if isinstance(event, dict) and held.calendar_event_id:
        return False                               # a hold of its own since: it stays, as below
    if change.get("created"):
        if held.calendar_event_id:
            # A hold was added to it since: deleting the night would leave the
            # hold on his calendar with nothing to remove it, so it stays.
            return False
        from core import attribution

        planned_nights_sync.deleted(held.id)
        attribution.note(db, attribution.forget, "night", held.id)
        db.delete(held)
    else:
        held.restaurant_id = change.get("restaurant_id")
        held.status = change.get("status") or held.status
        held.reservation_time = change.get("reservation_time")
        was = change.get("was_surprise")
        if isinstance(was, dict):
            for key in viewer.SURPRISE_FIELDS:
                if key in was:
                    setattr(held, key, was[key])
        if isinstance(event, dict):
            held.calendar_event_id, held.calendar_id = event.get("calendar_event_id"), event.get("calendar_id")
            made = event.get("created_at")
            held.created_at = datetime.fromisoformat(made) if made else None
    return True


@router.post("/outcome")
def record_outcome(payload: Outcome, db: Session = Depends(get_db)) -> dict:
    """Drop mode's two buttons after T0, Booked (asks the time) and Missed, or
    None to take the answer back. A miss is an attempt in the history and
    nowhere else; it answers with the Missed flow's next steps."""
    now = now_local()
    target = _target(db, payload, now)
    night = payload.night or (target.nights[0] if target.nights else None)
    if payload.outcome and (night is None or (target.nights and night not in target.nights)):
        raise HTTPException(status_code=422, detail="Choose one of the nights this drop is for.")
    if payload.outcome == service.BOOKED:
        # Refused before anything is saved: a Booked the evening can't take
        # was committed to her board (and counted) before the 409.
        held = db.scalar(select(PlannedNight).where(PlannedNight.date == night))
        if held is not None and viewer.holds_evening(held):
            raise HTTPException(status_code=409, detail=viewer.LOCKED)
    row = service.row_for(db, target, viewer.partner())
    row.nights = row.nights if row.nights and row.nights != "[]" else json.dumps(
        [d.isoformat() for d in target.nights])
    message = "Answer taken back."
    # Any new answer first takes back what an earlier Booked did to the night.
    put_back = row.outcome == service.BOOKED and _undo_booked(db, row)
    if payload.outcome is None:
        row.outcome = row.outcome_at = row.outcome_night = row.booked_time = row.gone_at = None
        row.notify_on_at = None
    else:
        row.outcome = payload.outcome
        row.outcome_at = now
        row.outcome_night = night
        if payload.outcome == service.BOOKED:
            row.booked_time = payload.booked_time
            row.gone_at = None
            row.notify_on_at = None
        else:
            row.booked_time = None
            row.gone_at = payload.gone_at
            message = "Saved as missed. Everything you entered stays."
    db.commit()
    if put_back:
        _nights_changed()
    if payload.outcome == service.BOOKED:
        message = _mark_night_booked(db, target, row, night, payload.booked_time)
    whole = service.board(db, now, viewer.partner())
    shown = next((d for d in whole["targets"] + whole["skipped"] if d["key"] == target.key), None)
    if shown is None:
        shown = _one(db, target, now)
    steps = shown.get("next_steps", []) if payload.outcome == service.MISSED else []
    return {"target": shown, "message": message, "next_steps": steps}


@router.post("/notify")
def set_notify(payload: Notify, db: Session = Depends(get_db)) -> dict:
    """"Notify is on" at the platform (set there, by the person: nothing here
    signs in), or off again. Only after a miss: before the drop there is
    nothing to be notified of."""
    now = now_local()
    target = _target(db, payload, now)
    if payload.on and (target.row is None or target.row.outcome != service.MISSED):
        raise HTTPException(status_code=409, detail="Notify is for after a miss. Say it was missed first.")
    row = service.row_for(db, target, viewer.partner())
    row.notify_on_at = now if payload.on else None
    db.commit()
    return _one(db, target, now)
