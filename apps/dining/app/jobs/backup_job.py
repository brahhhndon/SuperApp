"""Nightly database snapshot."""

import logging
from typing import Optional

from app.config import settings
from app.services import backup

log = logging.getLogger(__name__)

_last_result: Optional[dict] = None


def run_backup() -> str:
    """Job body.

    It used to swallow the failure, on the grounds that a failed backup must
    not stop the scheduler. That is `core/scheduler.py`'s job and it does it —
    `_wrap` catches everything — and swallowing it here meant the two records
    of one fact were free to disagree: `_last_result` said the backup failed
    while the schedules screen, which reads the scheduler's own record, said
    "last run fine".
    """
    global _last_result
    try:
        created = backup.create_backup()
        _last_result = {
            "ok": True,
            "name": created.name,
            "size_bytes": created.size_bytes,
            "created_at": created.created_at,
            "message": "Backed up to {}".format(created.name),
        }
    except Exception as exc:
        log.exception("backup failed")
        _last_result = {
            "ok": False,
            "name": None,
            "message": "Backup failed: {}".format(exc),
        }
        raise
    return _last_result["message"]


def last_result() -> Optional[dict]:
    return _last_result


def describe() -> str:
    return "nightly at {:02d}:15, keeping {}".format(settings.backup_hour, settings.backup_keep)
