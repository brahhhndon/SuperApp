"""Connection, boot, and where the file lives.

Imported as `apps.career.db` rather than put on `sys.path` the way dining,
kitchen and city are. Those three predate the merge and each owns a top-level
name (`app`, `kitchen`, `city`), which is why `apps/city/app.py` had to be
renamed — two modules cannot share a name in one interpreter. A new section has
no such history, so it stays a package under `apps.` and adds no new top-level
name to collide with later.
"""

from __future__ import annotations

import logging
import os
import sqlite3
import threading
from typing import Optional

from apps.career import importer
from core import migrate

log = logging.getLogger("career.db")

HERE = os.path.dirname(os.path.abspath(__file__))
MIGRATIONS_DIR = os.path.join(HERE, "migrations")

# `/data/career/career.db` in the container, set by compose. The local default
# keeps the repo working without a volume — and `apps/career/data/` is already
# ignored by the bare `data/` rule in .gitignore, which is what keeps a real
# career out of git by accident as well as on purpose.
DB_PATH = os.environ.get("CAREER_DB_PATH") or os.path.join(HERE, "data", "career.db")

# Where a one-time history import is looked for. Sits at the root of the volume
# rather than under `career/` so that dropping the file in is one obvious step
# and does not require creating a directory first.
IMPORT_PATH = os.environ.get("CAREER_IMPORT_PATH") or os.path.join(HERE, "data", "career-import.json")

_boot_lock = threading.Lock()
_booted = False


def connect() -> sqlite3.Connection:
    """A connection with foreign keys on and rows accessible by name.

    `PRAGMA foreign_keys` is per-connection and off by default, so every
    `REFERENCES` clause in the schema is decoration without this line — the
    cascades that clean up an achievement's tags when a role is deleted simply
    would not happen, and nothing would say so.
    """
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    # WAL so a long read (rendering a résumé) does not block the editor saving.
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def boot() -> dict:
    """Migrate, then import history if a file is waiting. Idempotent.

    Called once at import. Guarded by a lock and a flag because a module can be
    imported from more than one place during startup, and two threads running
    the same migration against one file is a way to lose data rather than a
    redundancy.

    A broken import file raises — see `importer.import_from_file` for why that
    is the right way round. A missing one does not.
    """
    global _booted
    with _boot_lock:
        if _booted:
            return {"already": True}
        conn = connect()
        try:
            applied = migrate.run(conn, MIGRATIONS_DIR)
            if applied:
                log.info("career: applied %s", ", ".join(applied))
            report = importer.import_from_file(conn, IMPORT_PATH)
        finally:
            conn.close()
        _booted = True

    # Outside the lock: starting a scheduler is not part of preparing the
    # database, and holding a lock across it would serialize nothing useful.
    #
    # career.db is the one database here that cannot be rebuilt from anything.
    # dining's restaurants come back from a scan, kitchen's from a seed file,
    # city's listings from ten public sources — a career does not come back
    # from asking again.
    from apps.career import backups, notion_sync

    # Edits made here go to Notion first, from now on (notion_sync.after_change).
    notion_sync.install()
    backups.start_scheduler()
    return {"applied": applied, "import": report}


def count(table: str) -> int:
    """A number only a query could produce, for /healthz.

    The table name is interpolated because SQLite cannot parameterise an
    identifier; every caller passes a literal from the healthz block, never
    anything from a request.
    """
    conn = connect()
    try:
        return conn.execute("SELECT COUNT(*) FROM {}".format(table)).fetchone()[0]
    finally:
        conn.close()
