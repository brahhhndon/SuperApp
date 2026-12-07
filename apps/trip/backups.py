"""trip's nightly backup.

Arrived with the research tables, as `db.py` said it would. The snapshot of
Notion comes back from one sync and was never worth backing up; a finding is a
search, a page fetch and a model call, and losing a few weeks of them before a
trip is losing the checking that was done.

04:30, between career at 04:00 and city at 04:45. kitchen has 03:00 and dining
03:15. `BACKUP_HOUR` is read by every section with its own default and is
deliberately not forwarded by compose, so these defaults *are* the staggering.
The host's own Appdata Backup stops every container at 05:00, which is the
other end of the window. Scheduled by `jobs.py`.
"""

from __future__ import annotations

import logging
import os

from core.backup import SQLITE, BackupStore, BackupTarget, default_directory

log = logging.getLogger("trip.backups")

FEATURE = "trip"
HOUR = 4
MINUTE = 30


def _env_int(name: str, default: int) -> int:
    try:
        return int((os.environ.get(name) or "").strip())
    except (TypeError, ValueError):
        return default


def store() -> BackupStore:
    from apps.trip import db

    path = db.path()
    targets = []
    if os.path.isfile(path):
        targets.append(BackupTarget("trip", SQLITE, path, keep=_env_int("BACKUP_KEEP", 14)))
    # The phones' push subscriptions and the VAPID pair (core/push.py). They
    # belong to no section, but this is the job that runs on trip days and a
    # lost pair orphans every phone; the host's tarball is the only other copy.
    from core import push

    if os.path.isfile(push._path()):
        targets.append(BackupTarget("push", SQLITE, push._path(), keep=_env_int("BACKUP_KEEP", 14)))
    return BackupStore(directory=os.environ.get("BACKUP_DIR") or default_directory(path),
                       targets=targets)


class BackupIncomplete(RuntimeError):
    """The target did not get archived. See apps/city/backups.py."""


def run_backup_job() -> str:
    """Raises when the archive failed, so the scheduler records a failure.

    A returned string saying "failed" is recorded as a successful run — the
    lesson apps/city/backups.py carries at length.
    """
    results = store().create_all()
    if not results:
        return "nothing to back up"
    failed = {name: r["message"] for name, r in results.items() if not r["ok"]}
    if failed:
        raise BackupIncomplete("trip backup failed: {}".format(failed))
    return "backed up: " + ", ".join(results)
