"""Who else must act when a night is a surprise. Date Night knows nothing of
Money; the merged server registers what hides the charge (server/nights.py).

`keep_ended` writes down a surprise that is deleted, moved or planned over, so
what was hidden because of it stays hidden (models.EndedSurprise)."""

from __future__ import annotations

from typing import Any, Callable, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

# Each is called with (night id, whether Surprise was just switched on) after the night is saved.
CHANGED: List[Callable[[int, bool], None]] = []


def changed(night, was: bool = False) -> None:
    """`night` was planned or edited; `was`: whether it was a surprise before."""
    if night.surprise and night.status != "cancelled":
        for tell in CHANGED:
            tell(night.id, not was)


def _name(db: Session, restaurant_id: Optional[int], custom_name: Optional[str]) -> str:
    """A night's name as `PlannedNight.display_name` gives it, from its columns."""
    from app.models import Restaurant

    table = Restaurant.__table__
    place = db.connection().execute(
        select(table.c.name).where(table.c.id == restaurant_id)).scalar() if restaurant_id is not None else None
    return place or custom_name or ""


def keep_ended(db: Session) -> None:
    """Before a flush: record each surprise this flush ends. One place for every
    way it happens (either delete, a plan or a Booked over it, a move or a delete
    made in Notion), so a new one can't forget.

    A live surprise he switches off where it stands is a night he chose to share,
    so it is not one of these. A called-off one still in its row is not either:
    the row itself says so (viewer.surprise_dates)."""
    from app.models import EndedSurprise, PlannedNight

    table = PlannedNight.__table__
    gone = [n for n in db.deleted if isinstance(n, PlannedNight)]
    changed = [n for n in db.dirty if isinstance(n, PlannedNight)]
    for night in gone + changed:
        was: Any = db.connection().execute(select(table).where(table.c.id == night.id)).mappings().first()
        if was is None or not was["surprise"]:
            continue
        name = _name(db, was["restaurant_id"], was["custom_name"])
        same_night = night.date == was["date"] and name == _name(db, night.restaurant_id, night.custom_name)
        if night not in gone and same_night and (night.surprise or was["status"] != "cancelled"):
            continue
        db.add(EndedSurprise(date=was["date"], name=name or None, planned_at=was["created_at"]))
