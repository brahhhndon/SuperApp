"""dining's binding to the shared backup store.

The implementation moved to `core/backup.py`, which generalizes it in two ways
dining does not use yet but city does: configuration is passed in rather than
read from one app's settings, and a **directory** can be archived as well as a
database snapshotted. city's saved digests have never been backed up at all.

What dining's own behavior still relies on, unchanged:

  * SQLite is snapshotted through the **online backup API**, never copied. With
    WAL enabled — and it is, see database.py — copying tracker.db while anything
    holds a write lock gives you a file missing whatever lives in the -wal, and
    you find that out at the worst possible moment.
  * Every backup is integrity-checked as it is written, because a file nobody
    opens until disaster strikes should be verified on the day it is made.
  * `resolve` treats the filename as hostile. It arrives from a URL.

What is worth protecting here is not the restaurant list, which is seeded from
code. It is the scan history: every 6-8 PM check actually run, the one thing in
this app that cannot be regenerated.
"""

from typing import List, Optional

from core import backup as _backup
from core.backup import BackupFile  # noqa: F401  (re-exported for the router)

from app.config import settings

TARGET = "tracker"

# Kept for callers that referred to them. The suffix now belongs to the target's
# kind rather than to a module constant.
FILENAME_PREFIX = "tracker-"
FILENAME_SUFFIX = ".db"


def backup_dir() -> str:
    """Where backups live. Defaults to a sibling of the database file, which on
    the server means the bind mount — so they survive the container."""
    return settings.backup_dir or _backup.default_directory(settings.db_path)


def store() -> _backup.BackupStore:
    """Built per call, not cached: `settings.db_path`, `backup_dir` and
    `backup_keep` are all monkeypatched in tests and readable from the
    environment at runtime, so binding once at import would freeze whichever
    values happened to load first."""
    return _backup.BackupStore(
        directory=backup_dir(),
        targets=[
            _backup.BackupTarget(
                TARGET, _backup.SQLITE, settings.db_path, keep=settings.backup_keep
            )
        ],
    )


def is_backup_file(name: str) -> bool:
    return store().is_backup_file(name)


def list_backups() -> List[BackupFile]:
    return store().list(TARGET)


def resolve(name: str) -> str:
    return store().resolve(name)


def create_backup(keep: Optional[int] = None) -> BackupFile:
    """Snapshot the database, verify it, prune old ones. Returns the new file."""
    return store().create(TARGET, keep=keep)


def prune(keep: int) -> List[str]:
    return store().prune(TARGET, keep)


def delete_backup(name: str) -> None:
    store().delete(name)
