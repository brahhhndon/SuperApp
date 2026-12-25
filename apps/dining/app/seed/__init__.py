"""First-boot seeding.

Every step is skipped if its table already has rows, so this is safe to leave
enabled: it fills an empty database and does nothing to a live one.
"""

import json
import logging
from datetime import datetime
from typing import Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CalendarBlock, Restaurant, Scan, Setting
from app.seed.data import (
    CALENDAR_BLOCKS,
    DEFAULT_SETTINGS,
    RESTAURANTS,
    SEED_SCAN_CHECKED_AT,
    SEED_SCANS,
)

log = logging.getLogger(__name__)


def seed_restaurants(db: Session) -> int:
    if db.scalar(select(Restaurant).limit(1)) is not None:
        return 0
    for row in RESTAURANTS:
        payload = dict(row)
        open_days = payload.pop("open_days", None)
        db.add(
            Restaurant(
                open_days=None if open_days is None else json.dumps(open_days),
                **payload,
            )
        )
    db.commit()
    return len(RESTAURANTS)


def seed_calendar_blocks(db: Session) -> int:
    if db.scalar(select(CalendarBlock).limit(1)) is not None:
        return 0
    for day, block_type, label in CALENDAR_BLOCKS:
        db.add(
            CalendarBlock(
                date=day,
                block_type=block_type,
                label=label,
                source="manual",
                synced_at=datetime.now(),
            )
        )
    db.commit()
    return len(CALENDAR_BLOCKS)


def seed_scans(db: Session) -> int:
    if db.scalar(select(Scan).limit(1)) is not None:
        return 0

    by_name: Dict[str, Restaurant] = {
        r.name: r for r in db.scalars(select(Restaurant)).all()
    }
    checked_at = datetime(
        SEED_SCAN_CHECKED_AT.year, SEED_SCAN_CHECKED_AT.month, SEED_SCAN_CHECKED_AT.day, 12, 0
    )

    added = 0
    for name, day, result, detail in SEED_SCANS:
        restaurant = by_name.get(name)
        if restaurant is None:
            log.warning("seed: no restaurant named %s, skipping its scan rows", name)
            continue
        db.add(
            Scan(
                date=day,
                restaurant_id=restaurant.id,
                window_start="18:00",
                window_end="20:00",
                result=result,
                detail=detail,
                checked_at=checked_at,
                checked_by="seed",
            )
        )
        added += 1
    db.commit()
    return added


def seed_settings(db: Session) -> int:
    added = 0
    for key, value in DEFAULT_SETTINGS.items():
        if db.get(Setting, key) is None:
            db.add(Setting(key=key, value=value))
            added += 1
    if added:
        db.commit()
    return added


def seed_all(db: Session, restaurants: bool = True) -> Dict[str, int]:
    counts = {
        "restaurants": seed_restaurants(db) if restaurants else 0,
        "calendar_blocks": seed_calendar_blocks(db),
        "scans": seed_scans(db) if restaurants else 0,
        "settings": seed_settings(db),
    }
    if any(counts.values()):
        log.info("seeded %s", counts)
    return counts
