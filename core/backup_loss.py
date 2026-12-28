"""Has a database lost its rows since the copies already kept?

A lost file is made again, empty, by the next start: the app answers, and that
night's backup opens and verifies like any other. Fourteen nights later the
last good copy was pruned (review of 2026-12-24, #26). So the newest backup is
compared with **every** older one still kept, not only last night's, which is
empty too by the second night:

  * a table that had 20 rows or more and has fewer than half of them, or
  * a database whose first migration is more recent than it was: a new file.

While either holds, the check fails, the off-site set is marked incomplete and
nothing older is pruned (`core/backup.py`, `core/offsite.py`). Rows removed on
purpose, or an older copy restored on purpose, are accepted by name:

    python -m core.offsite accept <target>
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import quote

log = logging.getLogger("core.backup_loss")

SHRINK_RATIO = 0.5
SHRINK_MIN_ROWS = 20
ACCEPTED = "accepted.json"
# Rows that run out by the clock, so an ordinary week empties them. `mail_messages` is also in
# no backup at all (core/records.py), so the drill would always find it short.
TRANSIENT = {"ai_log", "flight_status", "follow_baseline", "follow_shows", "mail_messages", "needs_seen", "needs_sent", "needs_state",
             "notion_pending", "once", "passkey_challenges", "relink_held", "relink_waiting", "transit_cache",
             "triage", "undo_batches", "unlocks", "vitals"}
SHOWN = 3


def open_ro(path: str, immutable: bool = True) -> sqlite3.Connection:
    uri = "file:{}?mode=ro{}".format(quote(os.path.abspath(path)), "&immutable=1" if immutable else "")
    return sqlite3.connect(uri, uri=True, timeout=10)


def table_counts(conn: sqlite3.Connection) -> Dict[str, Optional[int]]:
    counts: Dict[str, Optional[int]] = {}
    names = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    for name in names:
        try:
            counts[name] = conn.execute('SELECT count(*) FROM "{}"'.format(name.replace('"', '""'))).fetchone()[0]
        except sqlite3.Error:
            # A virtual table whose module this build lacks; counted as unknown.
            counts[name] = None
    return counts


def shrunk(table: str, before: Optional[int], after: Optional[int]) -> bool:
    return (table not in TRANSIENT and before is not None and after is not None
            and before >= SHRINK_MIN_ROWS and after < before * SHRINK_RATIO)


@dataclass
class Facts:
    name: str
    counts: Dict[str, Optional[int]]
    began: str                                  # when its first migration ran, or ""


def facts(path: str) -> Optional[Facts]:
    """None for a file that does not open: another check's problem, not a loss."""
    try:
        conn = open_ro(path)
        try:
            counts = table_counts(conn)
            began = ""
            if "schema_migrations" in counts:
                began = conn.execute("SELECT MIN(applied_at) FROM schema_migrations").fetchone()[0] or ""
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    return Facts(os.path.basename(path), counts, str(began))


def compare(newest: Facts, older: Sequence[Facts]) -> List[str]:
    """What `newest` has lost against any of `older`, in words."""
    out: List[str] = []
    recreated = next((f for f in older if f.began and newest.began and newest.began > f.began), None)
    if recreated is not None:
        out.append("the database was made anew on {}; {} is from before that".format(
            newest.began[:10], recreated.name))
    most: Dict[str, Tuple[int, str]] = {}
    for f in older:
        for table, count in f.counts.items():
            # A table that is gone altogether was dropped by a migration.
            if shrunk(table, count, newest.counts.get(table)) and (count or 0) > most.get(table, (0, ""))[0]:
                most[table] = (count or 0, f.name)
    worst = sorted(most.items(), key=lambda item: -item[1][0])
    out.extend("{} has {} rows, {} in {}".format(table, newest.counts[table], count, name)
               for table, (count, name) in worst[:SHOWN])
    if len(worst) > SHOWN:
        out.append("and {} more tables".format(len(worst) - SHOWN))
    return out


def _accepted(directory: str) -> Dict[str, Any]:
    try:
        with open(os.path.join(directory, ACCEPTED), encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def lost(directory: str, target: str) -> List[str]:
    """What the newest backup of `target` has lost against the older ones kept."""
    from core import offsite

    items = [b for b in offsite.scan(directory).get(target, []) if b.is_sqlite]
    if len(items) < 2:
        return []
    newest = facts(items[0].path)
    if newest is None:
        return []
    since = _accepted(directory).get(target)
    match = offsite.BACKUP_NAME.match(since) if isinstance(since, str) else None
    floor = (match.group("stamp"), int(match.group("n") or 1)) if match else ("", 0)
    older = [facts(b.path) for b in items[1:] if b.order >= floor]
    return compare(newest, [f for f in older if f is not None])


def accept(directory: str, target: str) -> str:
    """From now on, compare with the newest backup of `target` and what follows it."""
    from core import offsite

    items = [b for b in offsite.scan(directory).get(target, []) if b.is_sqlite]
    if not items:
        raise ValueError("no backup of {!r} in {}".format(target, directory))
    data = _accepted(directory)
    data[target] = items[0].name
    path = os.path.join(directory, ACCEPTED)
    with open(path + ".partial", "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, sort_keys=True)
    os.replace(path + ".partial", path)
    return items[0].name
