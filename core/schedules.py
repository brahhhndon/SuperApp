"""Schedules a person can change, across four schedulers in one process.

Two facts about this app make the obvious approach wrong.

**There is not one scheduler, there are four.** career, city, dining and
kitchen each build their own `Scheduler` — they were four containers once, and
the merge did not join them. So "list what is scheduled" and "change when that
runs" cannot be methods on a scheduler; they need something that knows about
all of them. That is the registry below.

**A schedule was a line of code.** `hour=3, minute=15` lived in the function
that registered the job, which was right while changing one meant a rebuild
anyway. It is wrong once a schedule is something you edit on a screen: the edit
has to survive a restart, and the restart rebuilds every job from that same
line of code. So an override is stored here and applied *over* the code
default at registration time — the code keeps saying what a sensible default
is, and the store says what you chose instead.

The store is deliberately tiny and deliberately separate from the four section
databases. A schedule belongs to no section — half the point is seeing all of
them in one list — and putting the table in one section's database would make
that section's backup responsible for another section's settings.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

log = logging.getLogger("core.schedules")

DEFAULT_DB_PATH = os.path.join("data", "schedules.db")


def db_path() -> str:
    """Where the overrides live, read per call rather than at import.

    The same rule `llm_providers` states for its settings, and for the same
    reason: a value captured at import is whatever happened to be set the first
    time something imported this module, which in a four-section process is not
    a moment anyone controls. It also meant a test that set the variable got
    the repository's own `data/` directory instead, and left real schedule
    overrides behind in it.
    """
    return os.environ.get("SCHEDULES_DB_PATH") or DEFAULT_DB_PATH

# How many runs of each job the history keeps. Enough for "did it run every
# night this month", small enough that the file never needs looking after.
RUNS_KEPT = 60
# A run's message is a status line, not a log: "OperationalError: database is
# locked", not a traceback.
MESSAGE_LIMIT = 300

# When this process started. A run in the history that started before this and
# never finished was cut off by the restart (a deploy mid-backup), and says so.
PROCESS_STARTED = datetime.now()

# Every `Scheduler` in the process, in registration order. Not a dict keyed by
# feature: a feature could legitimately run two, and the id is what identifies
# a job anyway.
_registry: List[Any] = []
_lock = threading.Lock()


def register(scheduler: Any) -> Any:
    """Add a scheduler to the list this module can see.

    Called by each section as it builds one. Idempotent, because a section that
    is imported twice during startup should not appear twice on the screen.
    """
    with _lock:
        if scheduler not in _registry:
            _registry.append(scheduler)
    # Every registered scheduler writes its runs down (#29). The results used to
    # live only on `Job.last_result`, in memory, so after a deploy "did last
    # night's backup run?" had no answer at all.
    if getattr(scheduler, "recorder", None) is None:
        try:
            scheduler.recorder = HISTORY
        except AttributeError:
            pass
    return scheduler


def unregister(scheduler: Any) -> None:
    """Forget one scheduler: the owner calls this as it shuts that scheduler down.

    A section that stops and starts again in one process builds a *new*
    scheduler each time. Without this the stopped one stays in the list, still
    describing its jobs, and every job id then appears twice on the screen and
    `find()` answers with the dead scheduler's copy. That only happens where a
    process boots the app more than once (a test run), which is how it hid.
    """
    with _lock:
        if scheduler in _registry:
            _registry.remove(scheduler)


def reset() -> None:
    """Forget every registered scheduler. For tests."""
    with _lock:
        _registry.clear()


def _connect() -> sqlite3.Connection:
    path = db_path()
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    conn = sqlite3.connect(path, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS schedule_overrides (
          job_id     TEXT PRIMARY KEY,
          trigger    TEXT NOT NULL,
          kwargs     TEXT NOT NULL DEFAULT '{}',
          enabled    INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
          updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
    """)
    # One row per run: when it started and ended (local time, as the
    # schedules are), whether it worked, and a one-line reason when it did not.
    # `ended` NULL is a run still going, or one the process never finished.
    conn.execute("""
        CREATE TABLE IF NOT EXISTS job_runs (
          id       INTEGER PRIMARY KEY,
          job_id   TEXT NOT NULL,
          feature  TEXT NOT NULL DEFAULT '',
          started  TEXT NOT NULL,
          ended    TEXT,
          ok       INTEGER CHECK (ok IN (0, 1)),
          message  TEXT NOT NULL DEFAULT ''
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS job_runs_by_job ON job_runs (job_id, started)")
    return conn


def _iso(at: Any) -> str:
    return at.isoformat(timespec="seconds") if isinstance(at, datetime) else str(at)


class RunHistory:
    """The scheduler's `recorder`: every run, written to `job_runs`."""

    def started(self, job_id: str, feature: str, at: Any) -> int:
        conn = _connect()
        try:
            cursor = conn.execute(
                "INSERT INTO job_runs (job_id, feature, started) VALUES (?, ?, ?)",
                (job_id, feature or "", _iso(at)))
            conn.commit()
            return int(cursor.lastrowid)
        finally:
            conn.close()

    def finished(self, run_id: Optional[int], job_id: str, feature: str, started: Any,
                 ended: Any, ok: bool, message: str) -> None:
        message = (message or "")[:MESSAGE_LIMIT]
        conn = _connect()
        try:
            if run_id is not None:
                conn.execute(
                    "UPDATE job_runs SET ended = ?, ok = ?, message = ? WHERE id = ?",
                    (_iso(ended), 1 if ok else 0, message, run_id))
            else:
                conn.execute(
                    "INSERT INTO job_runs (job_id, feature, started, ended, ok, message) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (job_id, feature or "", _iso(started), _iso(ended), 1 if ok else 0, message))
            conn.execute(
                "DELETE FROM job_runs WHERE job_id = ? AND id NOT IN "
                "(SELECT id FROM job_runs WHERE job_id = ? ORDER BY started DESC, id DESC LIMIT ?)",
                (job_id, job_id, RUNS_KEPT))
            conn.commit()
        finally:
            conn.close()


    def finished_since(self, job_id: str, when: datetime) -> Optional[bool]:
        """Has a run that started at `when` or later finished? None for a job that has never run."""
        conn = _connect()
        try:
            newest = conn.execute("SELECT COUNT(*), MAX(CASE WHEN ended IS NOT NULL THEN started END) "
                                  "FROM job_runs WHERE job_id = ?", (job_id,)).fetchone()
        finally:
            conn.close()
        return None if not newest[0] else (newest[1] or "") >= _iso(when)


HISTORY = RunHistory()


def _as_result(row: sqlite3.Row) -> Dict[str, Any]:
    """A history row in the shape of `Job.last_result`, which the screen reads."""
    if row["ended"] is None:
        return {"ok": False, "ran_at": row["started"], "ended_at": None,
                "message": "did not finish: the app restarted while it was running",
                "interrupted": True}
    return {"ok": bool(row["ok"]), "ran_at": row["started"], "ended_at": row["ended"],
            "message": row["message"] or ("ok" if row["ok"] else "failed")}


def runs(job_id: str, limit: int = 10) -> List[Dict[str, Any]]:
    """The newest runs of one job, newest first, from the history."""
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT * FROM job_runs WHERE job_id = ? ORDER BY started DESC, id DESC LIMIT ?",
            (job_id, int(limit))).fetchall()
    finally:
        conn.close()
    out = []
    for row in rows:
        if row["ended"] is None and row["started"] >= _iso(PROCESS_STARTED):
            # Started by this process and still going: `running` says so, and
            # it is not an interrupted run.
            continue
        out.append(_as_result(row))
    return out


def last_runs() -> Dict[str, Dict[str, Any]]:
    """Each job's newest run from the history, by job id. Empty when the
    history cannot be read: the screen still shows what is in memory."""
    try:
        conn = _connect()
    except sqlite3.Error:
        log.warning("could not open the job run history", exc_info=True)
        return {}
    try:
        rows = conn.execute(
            "SELECT * FROM job_runs WHERE id IN (SELECT MAX(id) FROM job_runs "
            "WHERE ended IS NOT NULL OR started < ? GROUP BY job_id)",
            (_iso(PROCESS_STARTED),)).fetchall()
    except sqlite3.Error:
        log.warning("could not read the job run history", exc_info=True)
        return {}
    finally:
        conn.close()
    return {row["job_id"]: _as_result(row) for row in rows}


def saved() -> Dict[str, Dict[str, Any]]:
    """Every stored override, by job id."""
    conn = _connect()
    try:
        out = {}
        for row in conn.execute("SELECT * FROM schedule_overrides"):
            try:
                kwargs = json.loads(row["kwargs"] or "{}")
            except ValueError:
                # A row that cannot be read is worse than no row: it would
                # silently stop a job from being scheduled at all. Fall back to
                # the code default and say so.
                log.warning("unreadable schedule override for %s — ignoring it", row["job_id"])
                continue
            if not isinstance(kwargs, dict):
                # Valid JSON of the wrong shape, which the check above lets
                # through. `null`, `[1, 2]` and `"hour=5"` all parse, and all
                # three then raise out of `dict()` inside `apply_saved` — which
                # runs at startup, so one bad row stopped all four sections
                # from booting rather than costing one job its override.
                log.warning(
                    "schedule override for %s is %s, not an object — ignoring it",
                    row["job_id"], type(kwargs).__name__,
                )
                continue
            out[row["job_id"]] = {
                "trigger": row["trigger"],
                "kwargs": kwargs,
                "enabled": bool(row["enabled"]),
            }
        return out
    finally:
        conn.close()


def remember(job_id: str, trigger: str, kwargs: Dict[str, Any], enabled: bool = True) -> None:
    conn = _connect()
    try:
        conn.execute(
            "INSERT INTO schedule_overrides (job_id, trigger, kwargs, enabled) "
            "VALUES (?, ?, ?, ?) ON CONFLICT(job_id) DO UPDATE SET "
            "trigger = excluded.trigger, kwargs = excluded.kwargs, "
            "enabled = excluded.enabled, updated_at = datetime('now')",
            (job_id, trigger, json.dumps(kwargs or {}), 1 if enabled else 0),
        )
        conn.commit()
    finally:
        conn.close()


def forget(job_id: str) -> None:
    """Drop an override, returning the job to whatever the code says.

    The way back from a schedule you regret, without having to remember what
    the default was.
    """
    conn = _connect()
    try:
        conn.execute("DELETE FROM schedule_overrides WHERE job_id = ?", (job_id,))
        conn.commit()
    finally:
        conn.close()


def apply_saved(scheduler: Any) -> int:
    """Lay stored overrides over a scheduler's registered jobs.

    Called after a section has added its jobs and *before* it starts them, so
    the first run of a rescheduled job is already on the new schedule rather
    than one cycle late.

    A stored override for a job that no longer exists is left alone rather than
    deleted. Job ids come and go across versions, and a schedule you set is
    cheaper to keep than to ask for again if the job comes back.
    """
    applied = 0
    for job_id, override in saved().items():
        job = scheduler.jobs.get(job_id)
        if job is None:
            continue
        job.trigger = override["trigger"]
        job.kwargs = dict(override["kwargs"])
        job.enabled = override["enabled"]
        applied += 1
    if applied:
        log.info("applied %d saved schedule override(s)", applied)
    return applied


def find(job_id: str) -> Tuple[Optional[Any], Optional[Any]]:
    """The scheduler owning a job, and the job. `(None, None)` if unknown."""
    with _lock:
        schedulers = list(_registry)
    for scheduler in schedulers:
        job = scheduler.jobs.get(job_id)
        if job is not None:
            return scheduler, job
    return None, None


def describe() -> List[Dict[str, Any]]:
    """Every job in the process, from every scheduler, sorted for a screen."""
    with _lock:
        schedulers = list(_registry)
    rows: List[Dict[str, Any]] = []
    for scheduler in schedulers:
        rows.extend(scheduler.describe())
    # A job that has not run since this process started reads its last run
    # from the history rather than showing nothing: after a deploy, last
    # night's backup is still last night's backup.
    history = last_runs() if any(row.get("last_result") is None for row in rows) else {}
    for row in rows:
        if row.get("last_result") is None and row.get("id") in history:
            row["last_result"] = history[row["id"]]
    rows.sort(key=lambda row: (row.get("feature") or "", row.get("id") or ""))
    return rows


def changed_from_default() -> List[str]:
    """Jobs whose *schedule* differs from what their own code asked for.

    Not "has a stored row". A row is also written when a job is paused, and a
    paused job on its default schedule has not had its schedule changed — the
    screen's "changed" badge and its "back to the default" button would both
    be lying about it.

    Compared against the live job rather than the store, so it describes what
    is actually running. That also makes it right for a job whose stored
    override could not be applied, and for one whose code default moved in a
    release after the override was written.
    """
    with _lock:
        schedulers = list(_registry)
    out = []
    for scheduler in schedulers:
        for job in scheduler.jobs.values():
            if (job.trigger, job.kwargs) != (job.default_trigger, job.default_kwargs):
                out.append(job.id)
    return out
