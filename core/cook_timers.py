"""Cook timers that ring with the phone locked (docs/specs/recipe-box.md,
"Cook mode": "Each timer's end is scheduled on the server as a push, so it
fires with the phone locked").

A phone stops a backgrounded page's JavaScript, so a timer counted only on
the phone is silent exactly when it matters: the screen off, the phone face
down by the stove. The phone counts down for its own display; this module
holds each running timer's end and sends one push (kind "timer", so a phone
that switched timer alerts off is left out) when it arrives.

One in-process `threading.Timer` per running timer, and a small table so a
restart re-arms what was running (`rearm`, from the app's lifespan). A timer
paused, reset or dismissed on the phone is canceled here; one whose end has
passed by the time the server is back is sent at once, late rather than never.

Writes nothing but its own table, and sends nothing but the push.
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from core import schedules as coreschedules

log = logging.getLogger(__name__)

MAX_SECONDS = 12 * 3600           # the longest a step names (CookMode.jsx timerFor)
MAX_RUNNING = 20
LATE_GRACE = 15 * 60              # a timer more than this overdue is dropped, not sent: on restart, or by the push service
RETRY_SECONDS = 15                # until a push that reached no phone is tried again, within that grace
ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

_armed: Dict[str, threading.Timer] = {}
_lock = threading.Lock()


def path() -> str:
    return os.path.join(os.path.dirname(coreschedules.db_path()) or ".", "timers.db")


def _connect() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(os.path.abspath(path())), exist_ok=True)
    conn = sqlite3.connect(path())
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE IF NOT EXISTS timers (id TEXT PRIMARY KEY, name TEXT NOT NULL, "
                 "ends_at REAL NOT NULL, url TEXT NOT NULL DEFAULT '/kitchen')")
    return conn


class TimerError(ValueError):
    pass


def _send(timer: Dict[str, Any]) -> Dict[str, Any]:
    from core import push

    # Counted from the timer's end, so one sent late after a restart isn't also kept the full grace.
    left = int(timer["ends_at"] + LATE_GRACE - time.time())
    return push.send("Timer done", timer["name"], url=timer.get("url") or "/kitchen", ttl=max(1, min(left, LATE_GRACE)),
                     tag="timer-" + timer["id"], kind="timer",
                     once="timer:{}:{}".format(timer["id"], int(timer["ends_at"])))


def _fire(timer_id: str, send: Callable[[Dict[str, Any]], Dict[str, Any]] = _send,
          ends_at: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """The timer's end: send its push and forget it. One that reached no phone
    is tried again until LATE_GRACE is over: the row stays until then, so a
    restart picks it up and a dismissal on the phone still stops it.

    `ends_at` is the end this call was armed for. A Timer thread already
    running cannot be canceled, so one that woke at the old end while "+1 min"
    re-armed the timer must find a different end in the row and leave the new
    Timer and its row alone, or it rings early and the real end says nothing."""
    with _lock:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM timers WHERE id = ?", (timer_id,)).fetchone()
            if ends_at is not None and row is not None and row["ends_at"] != ends_at:
                return None
            _armed.pop(timer_id, None)
        finally:
            conn.close()
    if row is None:
        return None
    result = None
    try:
        result = send(dict(row))
    except Exception:                               # noqa: BLE001 — a push failing must not take the thread with it
        log.exception("cook timer %s: the push failed", timer_id)
    unheard = bool(result and result.get("failed") and not result.get("sent"))
    with _lock:
        conn = _connect()
        try:
            # Only as it was: re-armed or dismissed while the push was on its way, it is no longer this call's.
            same = conn.execute("SELECT 1 FROM timers WHERE id = ? AND ends_at = ?", (timer_id, row["ends_at"])).fetchone()
            if same and unheard and time.time() + RETRY_SECONDS < row["ends_at"] + LATE_GRACE:
                _arm(timer_id, row["ends_at"], row["ends_at"] - RETRY_SECONDS, send)
            elif same:
                conn.execute("DELETE FROM timers WHERE id = ?", (timer_id,))
                conn.commit()
        finally:
            conn.close()
    return result


def _arm(timer_id: str, ends_at: float, now: float,
         send: Callable[[Dict[str, Any]], Dict[str, Any]] = _send) -> None:
    old = _armed.pop(timer_id, None)
    if old:
        old.cancel()
    again = {} if send is _send else {"send": send}
    t = threading.Timer(max(0.0, ends_at - now), _fire, args=(timer_id,), kwargs={"ends_at": ends_at, **again})
    t.daemon = True
    _armed[timer_id] = t
    t.start()


def schedule(timer_id: str, name: str, ends_at: float, url: str = "/kitchen",
             now: Optional[float] = None) -> Dict[str, Any]:
    """Arm (or re-arm, after a pause or "+1 min") one timer's push."""
    now = time.time() if now is None else now
    if not isinstance(timer_id, str) or not ID.match(timer_id):
        raise TimerError("a timer id is letters, digits, - and _, up to 64")
    name = (name or "").strip()[:80] or "Timer"
    if not isinstance(ends_at, (int, float)) or isinstance(ends_at, bool):
        raise TimerError("ends_at is a time in seconds since 1970")
    if ends_at <= now or ends_at - now > MAX_SECONDS:
        raise TimerError("a timer ends after now and within 12 hours")
    if not isinstance(url, str) or not url.startswith("/") or url.startswith("//"):
        url = "/kitchen"
    with _lock:
        conn = _connect()
        try:
            running = conn.execute("SELECT COUNT(*) FROM timers WHERE id != ?", (timer_id,)).fetchone()[0]
            if running >= MAX_RUNNING:
                raise TimerError("{} timers are already running".format(MAX_RUNNING))
            conn.execute("INSERT INTO timers (id, name, ends_at, url) VALUES (?, ?, ?, ?) "
                         "ON CONFLICT(id) DO UPDATE SET name = excluded.name, ends_at = excluded.ends_at, "
                         "url = excluded.url", (timer_id, name, float(ends_at), url))
            conn.commit()
        finally:
            conn.close()
        _arm(timer_id, float(ends_at), now)
    return {"id": timer_id, "name": name, "ends_at": float(ends_at)}


def cancel(timer_id: str) -> bool:
    """Paused, reset or dismissed on the phone: no push. True if one was running."""
    with _lock:
        t = _armed.pop(timer_id, None)
        if t:
            t.cancel()
        conn = _connect()
        try:
            gone = conn.execute("DELETE FROM timers WHERE id = ?", (timer_id,)).rowcount
            conn.commit()
        finally:
            conn.close()
    return bool(gone or t)


def running() -> List[Dict[str, Any]]:
    conn = _connect()
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM timers ORDER BY ends_at")]
    finally:
        conn.close()


def rearm(now: Optional[float] = None) -> int:
    """After a restart: arm every timer still running; send one that ended
    while the server was down if it is only a little late, drop it if not."""
    now = time.time() if now is None else now
    count = 0
    for timer in running():
        if timer["ends_at"] < now - LATE_GRACE:
            cancel(timer["id"])
            continue
        with _lock:
            _arm(timer["id"], timer["ends_at"], now)
        count += 1
    return count


def disarm_all() -> None:
    """At shutdown: stop the threads; the table keeps the timers for rearm."""
    with _lock:
        for t in _armed.values():
            t.cancel()
        _armed.clear()
