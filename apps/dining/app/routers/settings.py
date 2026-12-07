"""The small key/value settings store."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.config import settings as env_settings
from app.database import get_db
from app.schemas import SettingsOut, SettingsUpdate
from app.services import settings_store

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("", response_model=SettingsOut)
def read_settings(db: Session = Depends(get_db)) -> SettingsOut:
    return settings_store.get_all(db)


@router.patch("", response_model=SettingsOut)
def update_settings(payload: SettingsUpdate, db: Session = Depends(get_db)) -> SettingsOut:
    return settings_store.update(db, payload)


@router.get("/environment")
def read_environment() -> dict:
    """Read-only view of the env-level configuration, for the UI's status line.

    Deliberately excludes the client secret.
    """
    return {
        "timezone": env_settings.app_timezone,
        "google_configured": env_settings.google_configured,
        "google_calendar_id": env_settings.google_calendar_id,
        "oauth_redirect_uri": env_settings.oauth_redirect_uri or None,
        "sync_interval_hours": env_settings.sync_interval_hours,
        "sync_lookahead_days": env_settings.sync_lookahead_days,
    }
