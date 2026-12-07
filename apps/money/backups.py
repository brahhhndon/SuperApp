"""money's nightly backup.

04:15, between career at 04:00 and trip at 04:30; the host's Appdata Backup
stops every container at 05:00. What it protects is what Plaid cannot give
back: your categories, rules, private marks, labels and notes. The bank's own
history comes back from Plaid; those do not.

The access tokens inside are already encrypted, and the key (MONEY_TOKEN_KEY)
is never in a backup.
"""

from __future__ import annotations

import os

from core.backup import SQLITE, BackupStore, BackupTarget, default_directory

FEATURE = "money"
HOUR = 4
MINUTE = 15


def _env_int(name: str, default: int) -> int:
    try:
        return int((os.environ.get(name) or "").strip())
    except (TypeError, ValueError):
        return default


def store() -> BackupStore:
    from apps.money import db

    path = db.path()
    targets = []
    if os.path.isfile(path):
        targets.append(BackupTarget("money", SQLITE, path, keep=_env_int("BACKUP_KEEP", 14)))
    return BackupStore(directory=os.environ.get("BACKUP_DIR") or default_directory(path), targets=targets)


class BackupIncomplete(RuntimeError):
    """The target did not get archived. See apps/city/backups.py."""


def run_backup_job() -> str:
    results = store().create_all()
    if not results:
        return "nothing to back up"
    failed = {name: r["message"] for name, r in results.items() if not r["ok"]}
    if failed:
        raise BackupIncomplete("money backup failed: {}".format(failed))
    return "backed up: " + ", ".join(results)
