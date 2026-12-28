"""The small databases no section owns, and their nightly backup.

They sit beside `schedules.db` (/data in the container). Until 2026-12-23 no
backup held them: only the host's 7-day tarball did, on the same array, so
losing the server lost every kept capture and arrangement for good.

02:55, just before Recipe Box (03:00) and Date Night (03:15): `notion-base`
says what those two last agreed with Notion. Taken after them it could hold an
edit their copies lack, and a restore of both would then read the older value
as an edit to send to Notion (docs/runbooks/restore.md). Taken before, the
worst it can be is behind them, and the next sync settles that.
"""

from __future__ import annotations

import os

from core import records, schedules
from core.backup import SQLITE, BackupStore, BackupTarget, default_directory

STORES = ("capture", "mirror", "notion-base", "prefs", "review", "schedules", "sync-notes", "today")

# In no backup on purpose. tests/test_shared_stores.py fails on a database that is neither
# a target nor named here with the reason.
# (`mirror` is the app's own records, copied without the mail and the AI log's words: core/records.py.)
EXCUSED = {
    "meaning.db": "search vectors, built again from the sections",
    "search.db": "a cache of web searches",
    "timers.db": "cook timers, over within hours",
}


def path(name: str) -> str:
    return os.path.join(os.path.dirname(schedules.db_path()) or ".", name + ".db")


def store() -> BackupStore:
    try:
        keep = int((os.environ.get("BACKUP_KEEP") or "").strip())
    except ValueError:
        keep = 14
    # Only those that exist: a store nobody has used yet is not a failed backup every night.
    targets = [BackupTarget(name, SQLITE, path(name), keep=keep, write=records.write_backup if name == "mirror" else None)
               for name in STORES if os.path.isfile(path(name))]
    return BackupStore(directory=os.environ.get("BACKUP_DIR") or default_directory(schedules.db_path()),
                       targets=targets)


class BackupIncomplete(RuntimeError):
    """At least one store was not archived. See apps/city/backups.py."""


def run_backup_job() -> str:
    """Raises when a store failed, so the scheduler records a failure."""
    results = store().create_all()
    failed = {name: r["message"] for name, r in results.items() if not r["ok"]}
    if failed:
        raise BackupIncomplete("shared backup failed: {}".format(failed))
    return "backed up: " + ", ".join(results) if results else "nothing to back up"
