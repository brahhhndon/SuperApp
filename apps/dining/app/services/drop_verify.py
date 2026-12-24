"""Turning what you saw into a verdict on what the app believes.

`flag_note` records that sources disagree. It has never had a way to stop
disagreeing: the note is prose, written by hand, and nothing reads it. Asking
the sources again does not help, because asking the sources is what produced
the conflict — Tock's own FAQ and its own infobox give different release times
for the same restaurant, and both are Tock.

What settles it is having been there. An alarm fires, you are at a keyboard
watching for inventory, and until now the app never asked what you saw. This
module is that question and what to do with the answers.

Three rules shape it:

  * **A single observation is not a correction.** Platforms have bad mornings,
    and one late drop is not a schedule. `MIN_OBSERVATIONS` agreeing is.
  * **Disagreement is a result.** Two observations at different times mean the
    drop is genuinely inconsistent, which is worth knowing and is not a reason
    to pick the more recent one.
  * **Nothing is changed automatically.** This proposes; a person accepts. The
    drop hour drives calendar alarms, and an alarm silently moved by a
    misremembered observation is worse than a flag left standing.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import viewer
from app.models import (DropAlarm, DropObservation, OwnerReleasePush, PartnerDropAlarm, PartnerReleasePush,
                        Restaurant)

# How many observations agreeing before a correction is worth proposing. Two is
# the smallest number that can distinguish a pattern from an incident.
MIN_OBSERVATIONS = 2

OUTCOMES = ("on_time", "early", "late", "no_drop", "already_open")


@dataclass
class Verdict:
    """What the observations say about one restaurant's drop time."""

    restaurant_id: int
    name: str = ""
    observations: int = 0
    configured: Optional[str] = None      # "HH:MM" the app currently believes
    observed: Optional[str] = None        # "HH:MM" the observations agree on
    agrees: bool = True
    settled: bool = False                 # enough agreeing observations to act
    conflicting: List[str] = field(default_factory=list)
    flag_note: Optional[str] = None

    @property
    def proposes_change(self) -> bool:
        return bool(self.settled and self.observed and not self.agrees)

    @property
    def clears_flag(self) -> bool:
        """Enough agreement, and it matches what the app already believes."""
        return bool(self.settled and self.agrees and self.flag_note)


def _configured_time(restaurant: Restaurant) -> Optional[str]:
    hour = getattr(restaurant, "drop_hour", None)
    if hour is None:
        return None
    return "%02d:%02d" % (int(hour), int(getattr(restaurant, "drop_minute", 0) or 0))


def verdict_for(db: Session, restaurant_id: int) -> Verdict:
    """What the recorded observations say about one restaurant."""
    restaurant = db.get(Restaurant, restaurant_id)
    if restaurant is None:
        return Verdict(restaurant_id=restaurant_id)

    rows = list(db.scalars(
        select(DropObservation)
        .where(DropObservation.restaurant_id == restaurant_id)
        .order_by(DropObservation.observed_at.desc())
    ))

    verdict = Verdict(
        restaurant_id=restaurant_id,
        name=restaurant.name,
        observations=len(rows),
        configured=_configured_time(restaurant),
        flag_note=restaurant.flag_note,
    )
    if not rows:
        return verdict

    # "Watched and nothing appeared" is evidence about the configured time, but
    # it names no alternative, so it cannot carry a correction on its own.
    times = [r.dropped_at for r in rows if r.dropped_at]
    if not times:
        verdict.agrees = False
        return verdict

    counts = Counter(times)
    top, n = counts.most_common(1)[0]
    verdict.observed = top
    verdict.conflicting = sorted(t for t in counts if t != top)
    # Agreement means agreeing with each other, not merely being numerous: two
    # sightings at 09:00 and one at 13:00 is a restaurant to keep watching, not
    # a settled 09:00.
    verdict.settled = n >= MIN_OBSERVATIONS and not verdict.conflicting
    verdict.agrees = verdict.configured is None or top == verdict.configured
    return verdict


def _told(partner: bool) -> tuple:
    """The rows that say which drops a person was told of: theirs alone."""
    return (PartnerDropAlarm, PartnerReleasePush) if partner else (DropAlarm, OwnerReleasePush)


def proposals(db: Session) -> List[Verdict]:
    """The verdicts waiting on a person: a time to use, or a flag to clear.

    Read from the observations each time, so the button is there after a reload
    as well as after the answer that settled it. The partner sees those of
    drops she was told of only, as in `pending_confirmations`."""
    ids = set(db.scalars(select(DropObservation.restaurant_id).distinct()))
    if viewer.partner():
        hers = {rid for ledger in _told(True) for rid in db.scalars(select(ledger.restaurant_id))}
        ids &= hers
    found = [verdict_for(db, rid) for rid in sorted(ids)]
    return [v for v in found if v.proposes_change or v.clears_flag]


def pending_confirmations(
    db: Session, now: Optional[datetime] = None, limit: int = 20
) -> List[dict]:
    """Drops whose moment has passed with nothing recorded against it.

    This is the prompt. Without it the question has to occur to a person at the
    moment it is answerable, which is exactly when they are busy trying to book
    a table.

    Each person's own alarms: his ledger (DropAlarm) is his alone, since a star
    of his can be the start of a surprise and a drop's moment gives its night
    away, so the partner is asked only about the drops on HER ledger
    (PartnerDropAlarm, her stars, written without a surprise's night).

    The calendar ledger alone lost the question: a reconcile deletes a row once
    its drop has passed or its night is booked, and without a calendar there are
    no rows. The release push's own mark is read too: that person was told of
    that drop, and it is kept two days after it.
    """
    now = now or datetime.now()
    seen = {
        (row.restaurant_id, row.expected_at)
        for row in db.scalars(select(DropObservation))
    }
    out = []
    fired = [row for ledger in _told(viewer.partner())
             for row in db.scalars(select(ledger).where(ledger.drop_at <= now)).all()]
    for alarm in sorted(fired, key=lambda row: row.drop_at, reverse=True):
        if (alarm.restaurant_id, alarm.drop_at) in seen:
            continue
        seen.add((alarm.restaurant_id, alarm.drop_at))
        restaurant = db.get(Restaurant, alarm.restaurant_id)
        if restaurant is None:
            continue
        out.append({
            "restaurant_id": alarm.restaurant_id,
            "name": restaurant.name,
            "expected_at": alarm.drop_at,
            "expected_time": _configured_time(restaurant),
            "flag_note": restaurant.flag_note,
        })
        if len(out) >= limit:
            break
    return out


def record(
    db: Session,
    restaurant_id: int,
    expected_at: datetime,
    outcome: str,
    dropped_at: Optional[str] = None,
    note: Optional[str] = None,
) -> DropObservation:
    """Store one observation. Idempotent per (restaurant, expected moment)."""
    if outcome not in OUTCOMES:
        raise ValueError("unknown outcome: %r" % (outcome,))

    existing = db.scalars(
        select(DropObservation).where(
            DropObservation.restaurant_id == restaurant_id,
            DropObservation.expected_at == expected_at,
        )
    ).first()

    if existing is not None:
        # Answering twice for one moment is a correction, not a second data
        # point — counting both would let one alarm outvote a real pattern.
        existing.outcome = outcome
        existing.dropped_at = dropped_at
        existing.note = note
        db.flush()
        return existing

    row = DropObservation(
        restaurant_id=restaurant_id,
        expected_at=expected_at,
        outcome=outcome,
        dropped_at=dropped_at,
        note=note,
    )
    db.add(row)
    db.flush()
    return row
