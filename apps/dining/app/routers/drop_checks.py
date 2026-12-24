"""Confirming what actually happened when a drop alarm fired.

`flag_note` records that sources disagree about a release time. Nothing has
ever been able to settle one, because settling it means watching the inventory
appear — and the app deliberately does not touch Resy, OpenTable or Tock. The
observer is the person the alarm woke up, and these three endpoints are how
what they saw gets back into the app.
"""

from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Restaurant
from app.services import drop_verify

router = APIRouter(prefix="/drop-checks", tags=["drop-checks"])


class PendingCheck(BaseModel):
    restaurant_id: int
    name: str
    expected_at: datetime
    expected_time: Optional[str] = None
    flag_note: Optional[str] = None


class ObservationIn(BaseModel):
    restaurant_id: int
    expected_at: datetime
    outcome: str = Field(description=" | ".join(drop_verify.OUTCOMES))
    # The board's own HH:MM (24-hour): "25:00" or "9am" would be saved as a
    # drop hour on Accept and break every window computation for the place.
    dropped_at: Optional[str] = Field(default=None, description='"HH:MM" as seen',
                                      pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    note: Optional[str] = None


class VerdictOut(BaseModel):
    restaurant_id: int
    name: str = ""
    observations: int = 0
    configured: Optional[str] = None
    observed: Optional[str] = None
    agrees: bool = True
    settled: bool = False
    conflicting: List[str] = []
    flag_note: Optional[str] = None
    proposes_change: bool = False
    clears_flag: bool = False


def _out(verdict: drop_verify.Verdict) -> VerdictOut:
    return VerdictOut(
        restaurant_id=verdict.restaurant_id, name=verdict.name,
        observations=verdict.observations, configured=verdict.configured,
        observed=verdict.observed, agrees=verdict.agrees, settled=verdict.settled,
        conflicting=verdict.conflicting, flag_note=verdict.flag_note,
        proposes_change=verdict.proposes_change, clears_flag=verdict.clears_flag,
    )


@router.get("/pending", response_model=List[PendingCheck])
def pending(db: Session = Depends(get_db)) -> List[PendingCheck]:
    """Alarms whose moment has passed with nothing recorded against them."""
    return [PendingCheck(**row) for row in drop_verify.pending_confirmations(db)]


def proposals(db: Session) -> List[VerdictOut]:
    """What the observations have settled and nobody has applied yet: part of
    the first screen, so a reload does not lose the button."""
    return [_out(verdict) for verdict in drop_verify.proposals(db)]


@router.post("", response_model=VerdictOut)
def record(payload: ObservationIn, db: Session = Depends(get_db)) -> VerdictOut:
    """Record one observation and answer with what the set now says."""
    if db.get(Restaurant, payload.restaurant_id) is None:
        raise HTTPException(status_code=404, detail="No such restaurant")
    try:
        drop_verify.record(
            db, payload.restaurant_id, payload.expected_at,
            outcome=payload.outcome, dropped_at=payload.dropped_at, note=payload.note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    db.commit()
    return _out(drop_verify.verdict_for(db, payload.restaurant_id))


@router.get("/{restaurant_id}", response_model=VerdictOut)
def verdict(restaurant_id: int, db: Session = Depends(get_db)) -> VerdictOut:
    return _out(drop_verify.verdict_for(db, restaurant_id))


@router.post("/{restaurant_id}/accept", response_model=VerdictOut)
def accept(restaurant_id: int, db: Session = Depends(get_db)) -> VerdictOut:
    """Apply what the observations say, and clear the flag they settled.

    Separate from recording on purpose. The drop hour drives calendar alarms,
    and an alarm silently moved by one misremembered morning is worse than a
    flag left standing — so the change is proposed by the data and applied by a
    person.
    """
    verdict = drop_verify.verdict_for(db, restaurant_id)
    restaurant = db.get(Restaurant, restaurant_id)
    if restaurant is None:
        raise HTTPException(status_code=404, detail="No such restaurant")
    if not (verdict.proposes_change or verdict.clears_flag):
        raise HTTPException(
            status_code=409,
            detail="The observations do not settle anything yet.",
        )
    # Flag note, and the drop time when it moved: all the partner's Accept may change (2026-11-20).
    sent = ["Flag note"]
    if verdict.proposes_change and verdict.observed:
        try:
            hour, minute = (int(part) for part in verdict.observed.split(":"))
        except ValueError:
            hour = minute = -1
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            # An observation saved before the time was validated.
            raise HTTPException(status_code=422, detail="The observed time isn't a time of day.")
        restaurant.drop_hour, restaurant.drop_minute = hour, minute
        sent += ["Drop hour", "Drop minute"]
    restaurant.flag_note = None
    db.commit()
    # Drop hour and Flag note are Notion's columns too: without this the next
    # hourly sync put Notion's old values back over the accepted ones.
    from app.services import drop_alarms, notion_sync

    notion_sync.after_change(restaurant, fields=sent)
    drop_alarms.drops_changed()
    return _out(drop_verify.verdict_for(db, restaurant_id))
