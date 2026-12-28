"""What a two-way Notion sync wants the owner to know, kept until it is resolved.

The per-section syncs (Recipe Box, Date Night's planned nights) decide most
things on their own: a field changed on one side since the last sync goes to
the other. Three things they cannot decide, and say here instead, for
Needs-you (`server/attention.py`) to show:

  * **both sides changed one field** — Notion's value is kept (a person's
    field: Notion wins) and the app's is written down here, so it is not lost
    without a word;
  * **a recipe from Notion fails the validator** — kept as written, flagged;
    the app never "fixes" it;
  * **a planned night with a calendar hold moved in Notion** — the app does not
    write to the calendar on its own (Date Night's SPEC §8), so the hold is now
    wrong and someone has to press the button.

One row per `key`, so the same problem raised by every five-minute pass is one
note, not a pile. A sync clears a note when the problem is gone; anything left
expires after two weeks. The file sits beside the schedules database, the one
directory every section already shares.
"""

from __future__ import annotations

import os
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from core import backup_loss
from core import schedules as coreschedules

LEVELS = ("today", "fyi")
KEEP_DAYS = 14

_lock = threading.Lock()


def path() -> str:
    return os.path.join(os.path.dirname(coreschedules.db_path()) or ".", "sync-notes.db")


def _connect() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(os.path.abspath(path())), exist_ok=True)
    conn = sqlite3.connect(path())
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE IF NOT EXISTS notes (key TEXT PRIMARY KEY, section TEXT NOT NULL, "
                 "level TEXT NOT NULL, title TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '', "
                 "href TEXT NOT NULL DEFAULT '', at TEXT NOT NULL)")
    backup_loss.stamp(conn)
    return conn


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def note(key: str, section: str, title: str, detail: str = "", href: str = "", level: str = "fyi") -> None:
    """Raise or refresh one note. The time is when it was first raised."""
    if level not in LEVELS:
        raise ValueError("level must be one of {}".format(LEVELS))
    with _lock:
        conn = _connect()
        try:
            conn.execute("INSERT INTO notes (key, section, level, title, detail, href, at) VALUES (?,?,?,?,?,?,?) "
                         "ON CONFLICT(key) DO UPDATE SET section=excluded.section, level=excluded.level, "
                         "title=excluded.title, detail=excluded.detail, href=excluded.href",
                         (key, section, level, title, detail or "", href or "", _now()))
            conn.commit()
        finally:
            conn.close()


def clear(key: str) -> None:
    with _lock:
        conn = _connect()
        try:
            conn.execute("DELETE FROM notes WHERE key = ?", (key,))
            conn.commit()
        finally:
            conn.close()


def open_notes() -> List[Dict[str, Any]]:
    """Every note younger than two weeks, oldest first; older ones are dropped."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with _lock:
        conn = _connect()
        try:
            conn.execute("DELETE FROM notes WHERE at < ?", (cutoff,))
            conn.commit()
            return [dict(r) for r in conn.execute("SELECT * FROM notes ORDER BY at, key")]
        finally:
            conn.close()
