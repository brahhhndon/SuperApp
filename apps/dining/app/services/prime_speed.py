"""Recompute prime_speed_tier from accumulated manual scans (SPEC §10, phase 5).

The honest framing: this is a running tally over a handful of human checks, not
statistics. Two scans of a restaurant tell you almost nothing, so the rules are
deliberately conservative:

  * one evening is one sample, however often it was checked: the latest answer
    counts (three taps on one full night used to propose the worst tier)
  * a restaurant needs MIN_SAMPLES of them before its tier can move at all
  * 'unknown' results are evidence of nothing and are dropped
  * every proposal reports its own sample size and confidence, and `apply` is
    an explicit choice — previewing never writes

The score is the share of checks where 6-8 PM was actually bookable: open = 1,
partial = 0.5, gone and sold_out = 0. That share maps back onto the same 0-3
tier scale the rest of the app speaks.
"""

import logging
from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, Iterable, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import viewer
from app.models import Restaurant, Scan
from app.schemas import PrimeSpeedProposal, PrimeSpeedReport, ScanGap

log = logging.getLogger(__name__)

MIN_SAMPLES = 3
DEFAULT_WINDOW_DAYS = 365

RESULT_SCORES = {
    "open": 1.0,
    "partial": 0.5,
    "gone": 0.0,
    "sold_out": 0.0,
}


def _none(_scan: Scan) -> bool:
    return False


def _tier_from_score(score: float) -> int:
    """Availability share → the 0-3 tier the cards already speak.

    Calibrated against SPEC §7: all-open becomes 3 (Chez Ma Tante, Fausto),
    never-available becomes 0 (Confidant, Theodora, Raoul's, Borgo), and one
    dead night plus one patchy night lands on 1 (Le Chêne).
    """
    if score >= 0.75:
        return 3
    if score >= 0.45:
        return 2
    if score >= 0.15:
        return 1
    return 0


def _confidence(sample_size: int) -> str:
    if sample_size >= 6:
        return "good"
    if sample_size >= 4:
        return "fair"
    if sample_size >= MIN_SAMPLES:
        return "weak"
    return "insufficient"


def _scan_moment(scan: Scan) -> date:
    if scan.checked_at is not None:
        return scan.checked_at.date()
    return scan.date


def _one_per_night(scans: Iterable[Scan]) -> List[Scan]:
    """The latest usable scan of each restaurant and night."""
    latest: Dict[Any, Scan] = {}
    for scan in scans:
        if scan.restaurant_id is None or scan.result not in RESULT_SCORES:
            continue  # 'unknown' and anything unrecognized: no evidence
        key = (scan.restaurant_id, scan.date)
        held = latest.get(key)
        if held is None or (scan.checked_at or datetime.min, scan.id) > (held.checked_at or datetime.min, held.id):
            latest[key] = scan
    return list(latest.values())


def build_proposals(
    db: Session, window_days: int = DEFAULT_WINDOW_DAYS, skip: Callable[[Scan], bool] = _none
) -> List[PrimeSpeedProposal]:
    """`skip`: whether a scan is left out (the partner's report, a surprise's: a scan of that
    evening says which restaurant it is, app/viewer.py `hidden_scans`)."""
    cutoff = datetime.now().date() - timedelta(days=window_days)

    restaurants = {r.id: r for r in db.scalars(select(Restaurant)).all()}
    scans = [s for s in db.scalars(select(Scan)).all() if not skip(s)]

    grouped: Dict[int, List[Scan]] = {}
    for scan in _one_per_night(scans):
        if _scan_moment(scan) < cutoff:
            continue
        grouped.setdefault(scan.restaurant_id, []).append(scan)

    proposals: List[PrimeSpeedProposal] = []
    for restaurant_id, rows in grouped.items():
        restaurant = restaurants.get(restaurant_id)
        if restaurant is None:
            continue

        breakdown: Dict[str, int] = {}
        for scan in rows:
            breakdown[scan.result] = breakdown.get(scan.result, 0) + 1

        sample_size = len(rows)
        score = sum(RESULT_SCORES[s.result] for s in rows) / sample_size
        proposed = _tier_from_score(score)
        confidence = _confidence(sample_size)
        enough = sample_size >= MIN_SAMPLES

        if not enough:
            reason = (
                "{} night{} checked — needs {} before the tier moves. "
                "Availability so far: {:.0%}.".format(
                    sample_size, "" if sample_size == 1 else "s", MIN_SAMPLES, score
                )
            )
        elif proposed == restaurant.prime_speed_tier:
            reason = "{} nights checked, {:.0%} available at 6-8 PM — confirms the current tier.".format(
                sample_size, score
            )
        else:
            reason = "{} nights checked, {:.0%} available at 6-8 PM ({}).".format(
                sample_size,
                score,
                ", ".join("{} {}".format(v, k) for k, v in sorted(breakdown.items())),
            )

        proposals.append(
            PrimeSpeedProposal(
                restaurant_id=restaurant.id,
                restaurant_name=restaurant.name,
                current_prime_speed_tier=restaurant.prime_speed_tier,
                proposed_prime_speed_tier=proposed,
                whole_night_speed_tier=restaurant.speed_tier,
                sample_size=sample_size,
                window_days=window_days,
                breakdown=breakdown,
                confidence=confidence,
                reason=reason,
                would_change=enough and proposed != restaurant.prime_speed_tier,
            )
        )

    proposals.sort(key=lambda p: (not p.would_change, -p.sample_size, p.restaurant_name))
    return proposals


def scan_gaps(db: Session, limit: int = 12, skip: Callable[[Scan], bool] = _none) -> List[ScanGap]:
    """Where checking would actually buy something.

    `build_proposals` can only speak about restaurants that already have scans,
    because it groups the scans table — so a starred restaurant with *none* is
    absent from the report entirely. Those are exactly the rows where a check is
    worth most: the first observation takes a tier from "no idea" to "one
    datapoint", and nothing anywhere in the app was asking for it.

    Ordered by how much a scan moves things: nothing known first, then rows one
    short of `MIN_SAMPLES`, then two short. Starred before unstarred at every
    level, because the shortlist is where the effort belongs.
    """
    counts: Dict[int, int] = {}
    # Left out first: a hidden scan that was the night's latest must not take a shown one with it.
    for scan in _one_per_night(s for s in db.scalars(select(Scan)).all() if not skip(s)):
        counts[scan.restaurant_id] = counts.get(scan.restaurant_id, 0) + 1

    gaps: List[ScanGap] = []
    for restaurant in db.scalars(select(Restaurant).where(Restaurant.closed.is_(False))).all():
        have = counts.get(restaurant.id, 0)
        if have >= MIN_SAMPLES:
            continue
        needed = MIN_SAMPLES - have
        if have == 0:
            reason = "Never checked — one look starts the record."
        else:
            reason = "{} night{} checked so far; {} more before the tier can move.".format(
                have, "" if have == 1 else "s", needed
            )
        gaps.append(ScanGap(
            restaurant_id=restaurant.id,
            restaurant_name=restaurant.name,
            starred=viewer.star_of(restaurant),          # the asker's own star, never his for her
            scans=have,
            needed=needed,
            reason=reason,
        ))

    gaps.sort(key=lambda g: (not g.starred, g.scans, g.restaurant_name))
    return gaps[:limit]


def recompute(
    db: Session,
    window_days: int = DEFAULT_WINDOW_DAYS,
    apply: bool = False,
    restaurant_id: Optional[int] = None,
    skip: Callable[[Scan], bool] = _none,
) -> PrimeSpeedReport:
    proposals = build_proposals(db, window_days=window_days, skip=skip)
    if restaurant_id is not None:
        proposals = [p for p in proposals if p.restaurant_id == restaurant_id]

    changed = 0
    if apply:
        for proposal in proposals:
            if not proposal.would_change:
                continue
            restaurant = db.get(Restaurant, proposal.restaurant_id)
            if restaurant is None:
                continue
            log.info(
                "prime_speed_tier %s: %s -> %s (%s scans)",
                restaurant.name,
                restaurant.prime_speed_tier,
                proposal.proposed_prime_speed_tier,
                proposal.sample_size,
            )
            restaurant.prime_speed_tier = proposal.proposed_prime_speed_tier
            changed += 1
        if changed:
            db.commit()

    movable = sum(1 for p in proposals if p.would_change)
    note = (
        "{} restaurant{} with at least {} nights checked would move; "
        "{} proposal{} in total over the last {} days. "
        "Tiers only change when you apply.".format(
            movable,
            "" if movable == 1 else "s",
            MIN_SAMPLES,
            len(proposals),
            "" if len(proposals) == 1 else "s",
            window_days,
        )
    )

    return PrimeSpeedReport(
        applied=apply, proposals=proposals, changed=changed, note=note,
        gaps=scan_gaps(db, skip=skip),
    )
