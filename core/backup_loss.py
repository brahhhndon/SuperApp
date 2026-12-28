"""Has a database lost its rows since the copies already kept?

A lost file is made again, empty, by the next start: the app answers, and that
night's backup opens and verifies like any other. Fourteen nights later the
last good copy was pruned (review of 2026-12-24, #26). So the newest backup is
compared with **every** older one still kept, not only last night's, which is
empty too by the second night:

  * a table that had 20 rows or more and has fewer than half of them, or
  * a database whose first migration is more recent than it was: a new file. A
    store with no migrations says when it was made itself (`stamp`).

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
import time
from dataclasses import dataclass
from datetime import datetime, timezone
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
# Tables the app clears itself, by (backup, table): which of their rows should last, None for none.
# By backup too, since Career's `notes` are the owner's own words and the sync's run out in two weeks.
CLEARED: Dict[Tuple[str, str], Optional[str]] = {
    ("capture", "captures"): "status = 'kept'",     # drafts and saved ones go after 30 days
    ("recipes", "shopping_items"): None,            # another week's list replaces this one's
    ("sync-notes", "notes"): None,                  # each goes once settled
    ("trip", "calendar_events"): None,              # switching the calendar off empties it
    ("trip", "findings"): "kind <> 'event'",        # each events search replaces the last one's
}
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


def stamp(conn: sqlite3.Connection) -> None:
    """Record in a new file when it was made, for a store with no migrations: without it a lost one, made
    again empty, looks like one whose rows were all cleared. Call it before the first CREATE TABLE. A file that
    has tables is left alone: no stamp means older than any, which stays true of a copy that is restored."""
    if conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone() is None:
        conn.execute("PRAGMA user_version = {}".format(int(time.time())))


@dataclass
class Counts:
    every: Dict[str, Optional[int]]             # by table
    lasting: Dict[str, Optional[int]]           # the same, with only the rows that should last (CLEARED)


def count(conn: sqlite3.Connection, target: str) -> Counts:
    every = table_counts(conn)
    counts = dict(every)
    for (backup, table), lasts in CLEARED.items():
        if backup != target or table not in counts:
            continue
        del counts[table]
        if lasts:
            label = "{} ({})".format(table, lasts)
            try:
                counts[label] = conn.execute('SELECT count(*) FROM "{}" WHERE {}'.format(table, lasts)).fetchone()[0]
            except sqlite3.Error:
                counts[label] = None
    return Counts(every, counts)


def shrunk(table: str, before: Optional[int], after: Optional[int]) -> bool:
    return (table not in TRANSIENT and before is not None and after is not None
            and before >= SHRINK_MIN_ROWS and after < before * SHRINK_RATIO)


def fell(label: str, was: Counts, now: Counts) -> Optional[Tuple[str, int, int]]:
    """(what, rows before, rows now) when `label`, a key of `lasting`, lost its rows."""
    before, after = was.lasting.get(label), now.lasting.get(label)
    if before is not None and after is not None and shrunk(label, before, after):
        return label, before, after
    table = label.split(" (")[0]
    whole, left = was.every.get(table), now.every.get(table)
    if table == label or whole is None or left is None or not shrunk(table, whole, left):
        return None
    # The table went as a lost one does. A few rows that should last, under the minimum on their own, say
    # whether it is one; when they can't be counted, it is taken for one.
    if before is None or after is None:
        return table, whole, left
    return (label, before, after) if after < before * SHRINK_RATIO else None


@dataclass
class Facts:
    name: str
    counts: Counts
    began: str                                  # when its first migration ran, or ""
    stamped: int                                # when it was made (`stamp`); 0 for one from before stamps


def facts(path: str, target: str) -> Optional[Facts]:
    """None for a file that does not open: another check's problem, not a loss."""
    try:
        conn = open_ro(path)
        try:
            counts = count(conn, target)
            began = ""
            if "schema_migrations" in counts.every:
                began = conn.execute("SELECT MIN(applied_at) FROM schema_migrations").fetchone()[0] or ""
            stamped = conn.execute("PRAGMA user_version").fetchone()[0]
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    return Facts(os.path.basename(path), counts, str(began), stamped)


def compare(newest: Facts, older: Sequence[Facts]) -> List[str]:
    """What `newest` has lost against any of `older`, in words."""
    out: List[str] = []
    # Each date only against its own kind: a store that gains migrations later is not a new file.
    remigrated = next((f for f in older if f.began and newest.began and newest.began > f.began), None)
    restamped = next((f for f in older if newest.stamped > f.stamped), None)
    recreated = remigrated or restamped
    if recreated is not None:
        day = newest.began[:10] if remigrated else datetime.fromtimestamp(newest.stamped, timezone.utc).date()
        out.append("the database was made anew on {}; {} is from before that".format(day, recreated.name))
    most: Dict[str, Tuple[int, int, str]] = {}
    for f in older:
        for label in f.counts.lasting:
            # A table that is gone altogether was dropped by a migration.
            loss = fell(label, f.counts, newest.counts)
            if loss and loss[1] > most.get(loss[0], (0, 0, ""))[0]:
                most[loss[0]] = (loss[1], loss[2], f.name)
    worst = sorted(most.items(), key=lambda item: -item[1][0])
    out.extend("{} has {} rows, {} in {}".format(what, after, before, name)
               for what, (before, after, name) in worst[:SHOWN])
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
    newest = facts(items[0].path, target)
    if newest is None:
        return []
    since = _accepted(directory).get(target)
    match = offsite.BACKUP_NAME.match(since) if isinstance(since, str) else None
    floor = (match.group("stamp"), int(match.group("n") or 1)) if match else ("", 0)
    older = [facts(b.path, target) for b in items[1:] if b.order >= floor]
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
