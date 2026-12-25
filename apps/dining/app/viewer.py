"""What Date Night shows the person asking (2026-11-11: the owner's partner may
use it, and a surprise night is the one thing she must not read).

The owner sees everything, as before. For the partner (core/access.py: only a
verified, listed partner email is ever one):

  * **A surprise night is "Busy".** No restaurant, no name, no notes, no time,
    no calendar event: only that the date is taken. She cannot open it, change
    it, delete it, or plan over it (the routes refuse her with a 409/403 that
    names nothing). `locked` says so for the screen to draw it as taken.
  * **A scan is hidden on a surprise's date.** An availability check for the
    evening of a surprise says which restaurant it is, so the scans of that
    date, one by one and in the summaries, are not hers to read, nor are they
    once the surprise is removed or moved (`hidden_scans`).
  * **A calendar block has no title.** A block is a day on HIS calendar (an
    appointment, a trip, a hold); she sees that the day is busy, not why.

Everything here reads `core.access.is_partner()`, set by the gate for the length
of the request, so a job the scheduler runs, with no request, is the owner's.
"""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from typing import Any, Callable, Dict, Iterable, Optional, Set, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from core import access

BUSY = "Busy"
LOCKED = "That evening is already taken."          # says nothing of what holds it


def partner() -> bool:
    return access.is_partner()


def locked(night: Any) -> bool:
    """A night the person asking may not open, change or plan over."""
    return partner() and bool(getattr(night, "surprise", False))


def holds_evening(night: Any) -> bool:
    """A surprise that still takes its evening from the partner: one not called
    off. A cancelled surprise is a free evening to her, as it is to her drops
    (drop_alarms.plan_alarms reads only nights not cancelled), so her Booked or
    plan there goes ahead (2026-11-15) over a row wiped of what it was
    (`SURPRISE_FIELDS`)."""
    return locked(night) and getattr(night, "status", None) != "cancelled"


# What a cancelled surprise's row says of it, cleared before the partner's own
# night is written over it, so nothing of his reaches her through that row.
SURPRISE_FIELDS = ("surprise", "custom_name", "notes", "reservation_time")


def night(row: Any) -> Any:
    """A planned night as the person asking may see it: the row itself, or for the
    partner a surprise as a bare "Busy" holding its date."""
    if row is None or not locked(row):
        return row
    return SimpleNamespace(
        id=row.id, date=row.date, date_label=row.date_label, restaurant_id=None, custom_name=None,
        display_name=BUSY, status="planned", calendar_event_id=None, reservation_time=None, notes=None,
        surprise=False, locked=True, created_at=None, updated_at=None,
    )


def called_off(row: Any) -> bool:
    """A surprise he called off, which the partner is not told of at all (not
    even as "Busy"): to her the evening is simply free."""
    return locked(row) and getattr(row, "status", None) == "cancelled"


def nights(rows: Iterable[Any]) -> list:
    return [night(r) for r in rows]


def block(row: Any) -> Any:
    """A calendar block as the person asking may see it: for the partner, no title
    and no calendar names (they are his calendar's)."""
    if row is None or not partner():
        return row
    return SimpleNamespace(id=row.id, date=row.date, block_type=row.block_type, label=None, source=row.source,
                           origins_list=[], synced_at=row.synced_at)


def block_label(label: Any) -> Any:
    return None if partner() else label


def surprise_dates(db: Session) -> Set[Any]:
    """The dates whose scans the partner does not see (empty for the owner):
    every surprise's, a called-off one included. A `Scan` records no person, so
    on a cancelled surprise's date his live checks of the surprise restaurant
    cannot be told from hers; showing them would name the place he had planned
    for an evening that reads free to her, which `called_off` says she is not
    to know of at all (second review of 2026-11-20, M1, undoing the scan half
    of that day's L4). The cost: her own scans of such a date stay out of her
    lists, as they already stay off that night's card (`viewer.locked`).
    Blocks read `held_dates`, which leaves a called-off surprise out."""
    if not partner():
        return set()
    from app.models import PlannedNight
    return {n.date for n in db.scalars(select(PlannedNight).where(PlannedNight.surprise.is_(True))).all()}


def hidden_scans(db: Session) -> Callable[[Any], bool]:
    """Whether a scan is not the partner's to see (never so for the owner). The
    one rule for every list, count, card and delete of scans: all of a surprise's
    evening while its night is there (`surprise_dates`), and once that night was
    deleted, moved or planned over, the ones made up to then
    (models.EndedSurprise). A later check of that evening is an ordinary one:
    hiding it would swallow her own, and say something had been there."""
    if not partner():
        return lambda scan: False
    from app.models import EndedSurprise
    taken = surprise_dates(db)
    ended: Dict[Any, datetime] = {}
    for row in db.scalars(select(EndedSurprise)).all():
        ended[row.date] = max(row.ended_at, ended.get(row.date, row.ended_at))
    return lambda scan: scan.date in taken or (
        scan.date in ended and (scan.checked_at is None or scan.checked_at <= ended[scan.date]))


def held_dates(db: Session) -> Set[Any]:
    """The dates a live surprise holds from the partner (empty for the owner):
    where her calendar block is refused or kept. A called-off one is left out:
    to her that evening is simply free (`called_off`, `holds_evening`), so her
    block there goes ahead like any other. Refusing her on a date that shows
    nothing was itself the tell (review of 2026-11-20, L4)."""
    if not partner():
        return set()
    from app.models import PlannedNight
    return {n.date for n in db.scalars(select(PlannedNight).where(
        PlannedNight.surprise.is_(True), PlannedNight.status != "cancelled")).all()}


def star_of(row: Any) -> bool:
    """The star on a restaurant as the person asking sees it: their own."""
    return bool(getattr(row, "partner_starred" if partner() else "starred", False))


VOTES = ("yes", "no")


def votes_of(row: Any) -> Tuple[Optional[str], Optional[str]]:
    """(mine, theirs) for the person asking. A vote names a restaurant and no
    night, so both are shown as they are, a surprise's restaurant included: a
    vote that vanished from her screen the day he planned one there would be
    the tell (2026-11-14, see routers/restaurants.vote)."""
    owner, hers = getattr(row, "owner_vote", None), getattr(row, "partner_vote", None)
    return (hers, owner) if partner() else (owner, hers)
