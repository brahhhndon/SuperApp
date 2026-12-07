"""The settings key/value table, typed on the way in and out."""

import json
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings as env_settings
from app.models import Setting
from app.schemas import CalendarChoice, SettingsOut, SettingsUpdate

DEFAULTS: Dict[str, str] = {
    "google_calendar_id": "primary",
    "party_size": "2",
    "prime_window_start": "18:00",
    "prime_window_end": "20:00",
    "months_ahead": "4",
}


def get_raw(db: Session, key: str, default: Optional[str] = None) -> Optional[str]:
    row = db.get(Setting, key)
    if row is None or row.value is None:
        return default if default is not None else DEFAULTS.get(key)
    return row.value


def set_raw(db: Session, key: str, value: str) -> None:
    row = db.get(Setting, key)
    if row is None:
        db.add(Setting(key=key, value=value))
    else:
        row.value = value


def get_calendars(db: Session) -> List[Dict[str, str]]:
    """Which calendars the sync reads.

    Falls back to the single calendar this app shipped with, so an existing
    install keeps working without anyone touching a setting.
    """
    raw = get_raw(db, "google_calendars", "")
    if raw:
        try:
            parsed = json.loads(raw)
        except (ValueError, TypeError):
            parsed = None
        if isinstance(parsed, list) and parsed:
            out = []
            for entry in parsed:
                if isinstance(entry, dict) and entry.get("id"):
                    out.append(
                        {"id": str(entry["id"]), "label": str(entry.get("label") or entry["id"])}
                    )
                elif isinstance(entry, str):
                    out.append({"id": entry, "label": entry})
            if out:
                return out

    single = get_raw(db, "google_calendar_id") or env_settings.google_calendar_id or "primary"
    return [{"id": single, "label": "Primary"}]


def set_calendars(db: Session, calendars: List[Dict[str, str]]) -> None:
    cleaned = [
        {"id": str(entry["id"]), "label": str(entry.get("label") or entry["id"])}
        for entry in calendars
        if entry.get("id")
    ]
    set_raw(db, "google_calendars", json.dumps(cleaned))


def get_write_calendar_id(db: Session) -> str:
    """Where holds and drop alarms are written.

    Reading several calendars is useful; writing to several is not — an event
    has to land somewhere specific.
    """
    # Key name matches the API field deliberately: SettingsUpdate writes each
    # field straight through to a row of the same name, so a mismatch here is a
    # setting that saves and does nothing.
    stored = get_raw(db, "write_calendar_id", "")
    calendars = get_calendars(db)
    known = {entry["id"] for entry in calendars}
    if stored and stored in known:
        return stored
    return calendars[0]["id"] if calendars else "primary"


def get_all(db: Session) -> SettingsOut:
    stored = {row.key: row.value for row in db.scalars(select(Setting)).all()}
    merged = dict(DEFAULTS)
    merged.update({k: v for k, v in stored.items() if v is not None})
    calendars = get_calendars(db)
    return SettingsOut(
        google_calendar_id=merged.get("google_calendar_id", "primary"),
        calendars=[CalendarChoice(**entry) for entry in calendars],
        write_calendar_id=get_write_calendar_id(db),
        party_size=int(merged.get("party_size", 2) or 2),
        prime_window_start=merged.get("prime_window_start", "18:00"),
        prime_window_end=merged.get("prime_window_end", "20:00"),
        months_ahead=int(merged.get("months_ahead", 4) or 4),
    )


def update(db: Session, payload: SettingsUpdate) -> SettingsOut:
    changes = payload.model_dump(exclude_unset=True)

    calendars = changes.pop("calendars", None)
    if calendars is not None:
        set_calendars(db, calendars)

    for key, value in changes.items():
        if value is None:
            continue
        set_raw(db, key, str(value))

    db.commit()
    return get_all(db)
