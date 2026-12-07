"""Connection, boot, and where the file lives.

A package under `apps.` like career, for the same reason: a new section has no
top-level name to inherit and should not add one for a later section to
collide with.

**Backed up nightly since the research tables arrived** (`backups.py`). The
Notion snapshot alone comes back from one sync; findings cost model calls.
"""

from __future__ import annotations

import logging
import os
import sqlite3
import threading

from core import migrate

log = logging.getLogger("trip.db")

HERE = os.path.dirname(os.path.abspath(__file__))
MIGRATIONS_DIR = os.path.join(HERE, "migrations")

# `/data/trip/trip.db` in the container, set by compose. The local default sits
# under `apps/trip/data/`, which the bare `data/` rule in .gitignore already
# keeps out of git — a trip's bookings and confirmation numbers are personal.
#
# Resolved at connect rather than at import: whichever test imports this module
# first would otherwise freeze the path before a fixture could set it. Tests
# that want their own file set `DB_PATH` directly, and that still wins.
DB_PATH = ""


def path() -> str:
    return DB_PATH or os.environ.get("TRIP_DB_PATH") or os.path.join(HERE, "data", "trip.db")

_boot_lock = threading.Lock()
# The file boot() last migrated, or False; a path rather than a flag, as money's is (db.py there).
_booted = False


def connect() -> sqlite3.Connection:
    target = path()
    os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
    conn = sqlite3.connect(target, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def prune(conn: sqlite3.Connection) -> dict:
    """Drop the rows nothing reads any more, at each start (the container is restarted nightly), so the logs
    do not grow for good (review 2026-11-15): AeroAPI calls older than 13 months (the screen shows this month's
    spend), transit answers past their week, and syncs and research runs older than 90 days except each trip's
    latest (and latest good) one, which the screens read. Findings are kept: an hours check is read until a
    newer one replaces it."""
    out = {}
    steps = (
        ("flight calls", "DELETE FROM flight_calls WHERE at < strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-400 days')"),
        ("transit answers", "DELETE FROM transit_cache WHERE fetched_at < strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-8 days')"),
        ("syncs", "DELETE FROM syncs WHERE started_at < strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-90 days') "
                  "AND id NOT IN (SELECT MAX(id) FROM syncs GROUP BY trip_id) "
                  "AND id NOT IN (SELECT MAX(id) FROM syncs WHERE ok = 1 GROUP BY trip_id)"),
        ("research runs", "DELETE FROM research_runs WHERE started_at < strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-90 days') "
                          "AND id NOT IN (SELECT MAX(id) FROM research_runs GROUP BY kind, trip_id)"),
    )
    for name, sql in steps:
        try:
            n = conn.execute(sql).rowcount
        except sqlite3.Error as exc:                # a table a test or an old file lacks: nothing to prune there
            log.warning("trip: could not prune %s: %s", name, exc)
            continue
        if n:
            out[name] = n
    conn.commit()
    return out


def boot() -> None:
    """Migrate. Idempotent, and called at startup rather than at import."""
    global _booted
    with _boot_lock:
        if _booted == path():
            return
        conn = connect()
        try:
            applied = migrate.run(conn, MIGRATIONS_DIR)
            if applied:
                log.info("trip: applied %s", ", ".join(applied))
            # A run that was going when the process stopped is not still going.
            # Left as 'running', it would block every later run of its kind.
            stale = conn.execute(
                "UPDATE research_runs SET state = 'interrupted', "
                "finished_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') "
                "WHERE state = 'running'").rowcount
            conn.commit()
            if stale:
                log.info("trip: marked %s unfinished research run(s) interrupted", stale)
            pruned = prune(conn)
            if pruned:
                log.info("trip: pruned %s", ", ".join("{} {}".format(n, t) for t, n in pruned.items()))
        finally:
            conn.close()
        _booted = path()

    # Outside the lock, as career's is: starting a scheduler is not part of
    # preparing the database.
    from apps.trip import jobs

    jobs.start_scheduler()
