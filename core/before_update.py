"""A copy of a database, taken just before a migration changes it.

Checking out an older commit undoes a deploy's code, not what the deploy did to
the data, and last night's backup lacks today's edits. So a database that is
about to be migrated is copied first, to ``backups/before-update/``, named for
the first migration it had not run. docs/runbooks/restore.md ("Undoing a
deploy") says how to go back to one.

A copy that can't be made is logged and the migration goes on: a full disk
should not also keep the app from starting.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Optional

log = logging.getLogger("core.before_update")

FOLDER = "before-update"
KEEP = 3


def copy(conn: Any, migration: str) -> Optional[str]:
    """Copy the database `conn` (sqlite3's, or SQLAlchemy's wrapper of one) has open. None when there is no file, or it holds nothing yet."""
    try:
        source = next((row[2] for row in conn.execute("PRAGMA database_list") if row[1] == "main"), "")
        tables = conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
                              "AND name != 'schema_migrations'").fetchone()[0]
        if not source or not tables:
            return None
        return _write(source, migration)
    except Exception:                                 # noqa: BLE001
        log.exception("could not copy the database before %s; last night's backup is the newest", migration)
        return None


def _write(source: str, migration: str) -> str:
    from core.backup import BackupStore, default_directory

    folder = os.path.join(os.environ.get("BACKUP_DIR") or default_directory(source), FOLDER)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    stem = os.path.splitext(os.path.basename(source))[0]
    path = os.path.join(folder, "{}.{}.db".format(stem, os.path.splitext(migration)[0]))
    partial = path + ".partial"
    try:
        os.close(os.open(partial, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600))
        BackupStore._snapshot_sqlite(source, partial)
        os.replace(partial, path)
    finally:
        if os.path.exists(partial):
            os.unlink(partial)
    log.info("copied %s to %s before %s", source, path, migration)
    mine = sorted((os.path.join(folder, name) for name in os.listdir(folder)
                   if name.startswith(stem + ".") and name.endswith(".db")), key=os.path.getmtime)
    for old in mine[:-KEEP]:
        os.unlink(old)
    return path
