"""The app's own records, in one small database: how fast it was (`core.vitals`), every
model call and its cost (`core.ai_log`), and the owner's Gmail link (`core.mail`).

The file is `/data/mirror.db`, named for the copy of Notion it also held until Dec 2026.
That copy was never read by a screen and is gone (docs/ARCHITECTURE.md §2); each section
keeps its own rows in step with Notion (`core.two_way`). Its tables stay in the file,
empty: dropping them would stop the version before this one from starting.
"""

from __future__ import annotations

import os
import sqlite3
from typing import Dict, List
from urllib.parse import quote

from core import migrate

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(os.path.dirname(HERE), "data", "mirror.db")
MIGRATIONS_DIR = os.path.join(HERE, "mirror_migrations")   # named as the file is

# What a backup holds: these tables, and of the AI log everything but the words. A prompt
# can hold an email's text, which is deleted here after a set time and on Disconnect; a
# backup would keep it for months. The Gmail link and the mail are left out whole.
BACKED_UP = ("schema_migrations", "vitals", "usage", "opens", "ai_log")
BLANKED: Dict[str, tuple] = {"ai_log": ("prompt", "response")}

_migrated: set = set()


def path() -> str:
    return os.environ.get("MIRROR_DB_PATH") or DEFAULT_DB_PATH


def connect() -> sqlite3.Connection:
    """The database, migrated once per file per process. A file that was deleted or
    replaced is migrated again."""
    target = path()
    os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
    fresh = not os.path.exists(target)
    conn = sqlite3.connect(target, timeout=5)
    conn.row_factory = sqlite3.Row
    if fresh or target not in _migrated:
        # No copy first: it would hold the mail and the prompts that BACKED_UP leaves out.
        migrate.run(conn, MIGRATIONS_DIR, copy_first=False)
        _migrated.add(target)
    return conn


def _quoted(name: str) -> str:
    return '"{}"'.format(name.replace('"', '""'))


def write_backup(source_path: str, destination_path: str) -> None:
    """A copy that can be put back as it is: every table, with rows only in BACKED_UP.
    Built up from nothing, so what is left out was never in the file at all."""
    conn = sqlite3.connect(destination_path, uri=True)
    try:
        conn.execute("ATTACH DATABASE ? AS live", ("file:{}?mode=ro".format(quote(os.path.abspath(source_path))),))
        conn.execute("BEGIN")
        made = conn.execute("SELECT type, name, sql FROM live.sqlite_master WHERE sql IS NOT NULL "
                            "AND name NOT LIKE 'sqlite_%' ORDER BY type = 'table' DESC").fetchall()
        for _type, _name, sql in made:
            conn.execute(sql)
        for table in [name for kind, name, _sql in made if kind == "table" and name in BACKED_UP]:
            columns: List[str] = [r[1] for r in conn.execute("PRAGMA live.table_info({})".format(_quoted(table)))]
            blank = BLANKED.get(table, ())
            conn.execute("INSERT INTO main.{0} ({1}) SELECT {2} FROM live.{0}".format(
                _quoted(table), ", ".join(map(_quoted, columns)),
                ", ".join("''" if c in blank else _quoted(c) for c in columns)))
        conn.commit()
    finally:
        conn.close()
