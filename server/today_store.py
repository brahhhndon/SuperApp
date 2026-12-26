"""What each person did with Today: card triage, the feedback log, the mode
they tapped and the evening shutdown (docs/specs/today.md, "Card anatomy",
"Shutdown", acceptance "Feedback ... is stored and visible in a deletable
feedback log").

One small SQLite file (today.db, beside review.db). Every row is one
person's (`owner` or `partner`, core/access.py): she reads and writes hers and
never his, and nothing here is ever pushed anywhere.

    triage     a card done, dismissed or "Less like this" (with a reason),
               one row per person, day and card; Undo deletes the row
    days       per person and day: the mode tapped on the chip, and when the
               shutdown was finished

The SQL is plain enough for the image's SQLite 3.46 (ON CONFLICT upserts,
no RETURNING).
"""

from __future__ import annotations

import os
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

from core import schedules as coreschedules

ACTIONS = ("done", "dismiss", "less")
# The spec's reasons for "Less like this".
REASONS = {
    "not-relevant": "Not relevant",
    "already-knew": "Already knew",
    "wrong-info": "Wrong info",
    "wrong-time": "Wrong time",
}
PEOPLE = ("owner", "partner")
CARD_ID = re.compile(r"^\S{1,200}$")
KIND = re.compile(r"^[a-z][a-z\-]{0,39}$")
LOG_LIMIT = 200


class TodayError(ValueError):
    """A request this store refuses, worded for the person who sent it."""


def path() -> str:
    return os.path.join(os.path.dirname(coreschedules.db_path()) or ".", "today.db")


def _connect() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(os.path.abspath(path())), exist_ok=True)
    conn = sqlite3.connect(path())
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE IF NOT EXISTS triage ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, person TEXT NOT NULL, day TEXT NOT NULL, "
        "card_id TEXT NOT NULL, kind TEXT NOT NULL DEFAULT '', action TEXT NOT NULL, "
        "reason TEXT NOT NULL DEFAULT '', headline TEXT NOT NULL DEFAULT '', at TEXT NOT NULL, "
        "UNIQUE (person, day, card_id))")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS days ("
        "person TEXT NOT NULL, day TEXT NOT NULL, mode TEXT, shutdown_at TEXT, "
        "PRIMARY KEY (person, day))")
    return conn


def _person(person: str) -> str:
    if person not in PEOPLE:
        raise TodayError("unknown person")
    return person


def _day(value: Any) -> str:
    text = str(value or "")
    try:
        if len(text) != 10:
            raise ValueError(text)
        return date.fromisoformat(text).isoformat()
    except ValueError:
        raise TodayError("day must be a real date, as YYYY-MM-DD")


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _row(r: sqlite3.Row) -> Dict[str, Any]:
    return {"id": r["id"], "day": r["day"], "card_id": r["card_id"], "kind": r["kind"],
            "action": r["action"], "reason": r["reason"], "reason_label": REASONS.get(r["reason"], ""),
            "headline": r["headline"], "at": r["at"]}


# ── Triage ───────────────────────────────────────────────────────────────────


def triage(person: str, day: Any, card_id: Any, action: Any, *, kind: Any = "", reason: Any = "",
           headline: Any = "") -> Dict[str, Any]:
    """Done, dismiss or "Less like this" for one card on one day. A second
    action on the same card replaces the first."""
    person, day = _person(person), _day(day)
    card_id, action = str(card_id or ""), str(action or "")
    if not CARD_ID.match(card_id):
        raise TodayError("that is not a card")
    if action not in ACTIONS:
        raise TodayError("action must be done, dismiss or less")
    kind = str(kind or "")
    if kind and not KIND.match(kind):
        raise TodayError("that is not a kind of card")
    reason = str(reason or "")
    if action == "less":
        if reason not in REASONS:
            raise TodayError("Less like this needs a reason: " + ", ".join(REASONS.values()).lower())
    else:
        reason = ""
    headline = " ".join(str(headline or "").split())[:120]
    conn = _connect()
    try:
        conn.execute(
            "INSERT INTO triage (person, day, card_id, kind, action, reason, headline, at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(person, day, card_id) DO UPDATE SET kind = excluded.kind, action = excluded.action, "
            "reason = excluded.reason, headline = excluded.headline, at = excluded.at",
            (person, day, card_id, kind, action, reason, headline, _now()))
        conn.commit()
        row = conn.execute("SELECT * FROM triage WHERE person = ? AND day = ? AND card_id = ?",
                           (person, day, card_id)).fetchone()
    finally:
        conn.close()
    return _row(row)


def undo(person: str, day: Any, card_id: Any) -> bool:
    person, day = _person(person), _day(day)
    conn = _connect()
    try:
        gone = conn.execute("DELETE FROM triage WHERE person = ? AND day = ? AND card_id = ?",
                            (person, day, str(card_id or ""))).rowcount
        conn.commit()
    finally:
        conn.close()
    return bool(gone)


def recent(person: str, today: date, days: int = 30) -> List[Dict[str, Any]]:
    """This person's triage from `days` ago up to today, newest first: what
    the brief reads to hide and down-rank."""
    person = _person(person)
    since = (today - timedelta(days=days)).isoformat()
    conn = _connect()
    try:
        rows = conn.execute("SELECT * FROM triage WHERE person = ? AND day >= ? AND day <= ? "
                            "ORDER BY day DESC, id DESC", (person, since, today.isoformat())).fetchall()
    finally:
        conn.close()
    return [_row(r) for r in rows]


def log(person: str) -> List[Dict[str, Any]]:
    """The feedback log: everything this person told Today, newest first."""
    person = _person(person)
    conn = _connect()
    try:
        rows = conn.execute("SELECT * FROM triage WHERE person = ? ORDER BY at DESC, id DESC LIMIT ?",
                            (person, LOG_LIMIT)).fetchall()
    finally:
        conn.close()
    return [_row(r) for r in rows]


def forget(person: str, row_id: Any) -> bool:
    """Delete one row of the log, only ever this person's."""
    person = _person(person)
    try:
        row_id = int(row_id)
    except (TypeError, ValueError):
        raise TodayError("that is not a row of the log")
    conn = _connect()
    try:
        gone = conn.execute("DELETE FROM triage WHERE id = ? AND person = ?", (row_id, person)).rowcount
        conn.commit()
    finally:
        conn.close()
    return bool(gone)


# ── The day: the mode tapped, the shutdown ───────────────────────────────────


def day_state(person: str, day: Any) -> Dict[str, Any]:
    person, day = _person(person), _day(day)
    conn = _connect()
    try:
        row = conn.execute("SELECT mode, shutdown_at FROM days WHERE person = ? AND day = ?",
                           (person, day)).fetchone()
    finally:
        conn.close()
    return {"mode": row["mode"] if row else None, "shutdown_at": row["shutdown_at"] if row else None}


def set_mode(person: str, day: Any, mode: Optional[str], modes: Iterable[str]) -> Dict[str, Any]:
    """The chip's tap, for the rest of `day`; None goes back to automatic."""
    person, day = _person(person), _day(day)
    if mode is not None and mode not in set(modes):
        raise TodayError("that is not a mode")
    conn = _connect()
    try:
        conn.execute("INSERT INTO days (person, day, mode) VALUES (?, ?, ?) "
                     "ON CONFLICT(person, day) DO UPDATE SET mode = excluded.mode", (person, day, mode))
        conn.commit()
    finally:
        conn.close()
    return day_state(person, day)


def set_shutdown(person: str, day: Any, done: bool) -> Dict[str, Any]:
    """The evening wrap-up finished, or reopened. Finishing it lets go of a mode
    tapped earlier: with "Day" tapped at noon, "Done for the day" changed nothing
    on the screen. A mode tapped after it still holds."""
    person, day = _person(person), _day(day)
    at = _now() if done else None
    conn = _connect()
    try:
        conn.execute("INSERT INTO days (person, day, shutdown_at) VALUES (?, ?, ?) "
                     "ON CONFLICT(person, day) DO UPDATE SET shutdown_at = excluded.shutdown_at" +
                     (", mode = NULL" if done else ""),
                     (person, day, at))
        conn.commit()
    finally:
        conn.close()
    return day_state(person, day)


def ever_shut_down(person: str, before: Any) -> bool:
    """Whether this person has ever finished a shutdown before `before`: a
    skipped one only becomes a card for someone who uses it."""
    person, before = _person(person), _day(before)
    conn = _connect()
    try:
        row = conn.execute("SELECT 1 FROM days WHERE person = ? AND day < ? AND shutdown_at IS NOT NULL LIMIT 1",
                           (person, before)).fetchone()
    finally:
        conn.close()
    return row is not None
