"""Database backups: list, take one now, download, delete.

Downloading matters as much as taking them — a backup that only exists on the
same array as the database is half a backup.
"""

import logging
from typing import List

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.config import settings
from app.jobs import backup_job
from app.schemas import BackupInfo, BackupStatus
from app.services import backup

log = logging.getLogger(__name__)

router = APIRouter(prefix="/backups", tags=["backups"])


@router.get("", response_model=BackupStatus)
def list_backups() -> BackupStatus:
    files = backup.list_backups()
    return BackupStatus(
        enabled=settings.backup_enabled,
        directory=backup.backup_dir(),
        keep=settings.backup_keep,
        schedule=backup_job.describe() if settings.backup_enabled else "disabled",
        last_run=backup_job.last_result(),
        backups=[BackupInfo(**f.as_dict()) for f in files],
    )


@router.post("", response_model=BackupInfo, status_code=201)
def create_backup() -> BackupInfo:
    try:
        created = backup.create_backup()
    except Exception as exc:
        log.exception("manual backup failed")
        raise HTTPException(status_code=500, detail="Backup failed: {}".format(exc))
    return BackupInfo(**created.as_dict())


@router.get("/{name}/download")
def download_backup(name: str) -> FileResponse:
    try:
        path = backup.resolve(name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="No backup named {}".format(name))
    return FileResponse(path, media_type="application/octet-stream", filename=name)


@router.delete("/{name}", status_code=204)
def delete_backup(name: str) -> None:
    try:
        backup.delete_backup(name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except (FileNotFoundError, OSError):
        raise HTTPException(status_code=404, detail="No backup named {}".format(name))
