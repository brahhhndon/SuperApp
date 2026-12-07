"""Two-way sync with Notion, decided field by field against the last agreement.

Date Night's Restaurants sync (2026-10-19) compares two sides: the app sends
its edits to Notion as they are made, and on the hourly pass Notion wins. That
holds while every app edit reaches Notion; when one does not, the next pass
quietly puts Notion's old value back. The Recipe Box and planned nights
(2026-10-25) remember a third thing instead — the **base**, each row's fields
as both sides last agreed — and decide every field on its own:

    Notion  App     → what happens
    = base  = base  nothing
    ≠ base  = base  Notion's edit comes to the app
    = base  ≠ base  the app's edit goes to Notion
    ≠ base  ≠ base  both edited it: equal → nothing; else Notion's is kept
                    (a person's field: Notion wins) and the app's is written
                    down in `core.sync_notes`, so it is not lost silently

A row with **no base** (the first pass after this shipped, or a row the base
lost) takes the app's values: the snapshot that came before was the app's,
written one way, so the app is what both last agreed on.

The base lives beside the schedules database (`notion-base.db`), keyed by
section, kind and the row's App id, as JSON. Losing it costs one pass of
"the app wins", never data.

Nothing here talks to Notion; callers do, and write the base only after both
sides hold the merged values.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from typing import Any, Dict, Iterable, List, Optional, Tuple

from core import schedules as coreschedules

_lock = threading.Lock()


def path() -> str:
    return os.path.join(os.path.dirname(coreschedules.db_path()) or ".", "notion-base.db")


def _connect() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(os.path.abspath(path())), exist_ok=True)
    conn = sqlite3.connect(path())
    conn.execute("CREATE TABLE IF NOT EXISTS base (section TEXT NOT NULL, kind TEXT NOT NULL, "
                 "key TEXT NOT NULL, fields TEXT NOT NULL, PRIMARY KEY (section, kind, key))")
    return conn


def norm(value: Any) -> Any:
    """Empty and missing are one value; text compares without its outer
    whitespace and with one kind of line ending. Notion hands an empty
    property back as '' and trims nothing, the app stores '' or NULL depending
    on which form wrote it — counting either as an edit would ping-pong."""
    if isinstance(value, str):
        value = value.replace("\r\n", "\n").strip()
        return value or None
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, (list, tuple)):
        return [norm(v) for v in value] or None
    return value


def same(a: Any, b: Any) -> bool:
    return norm(a) == norm(b)


class Base:
    """The last agreed fields of every row of one kind."""

    def __init__(self, section: str, kind: str):
        self.section, self.kind = section, kind
        with _lock:
            conn = _connect()
            try:
                rows = conn.execute("SELECT key, fields FROM base WHERE section = ? AND kind = ?",
                                    (section, kind)).fetchall()
            finally:
                conn.close()
        self.rows: Dict[str, Dict[str, Any]] = {k: json.loads(f) for k, f in rows}
        self._dirty: Dict[str, Optional[Dict[str, Any]]] = {}

    def get(self, key: str) -> Optional[Dict[str, Any]]:
        return self.rows.get(str(key))

    def set(self, key: str, fields: Dict[str, Any]) -> None:
        key = str(key)
        clean = {k: norm(v) for k, v in fields.items()}
        if self.rows.get(key) != clean:
            self.rows[key] = clean
            self._dirty[key] = clean

    def drop(self, key: str) -> None:
        key = str(key)
        if self.rows.pop(key, None) is not None:
            self._dirty[key] = None

    def keys(self) -> Iterable[str]:
        return list(self.rows)

    def save(self) -> None:
        if not self._dirty:
            return
        with _lock:
            conn = _connect()
            try:
                for key, fields in self._dirty.items():
                    if fields is None:
                        conn.execute("DELETE FROM base WHERE section = ? AND kind = ? AND key = ?",
                                     (self.section, self.kind, key))
                    else:
                        conn.execute("INSERT OR REPLACE INTO base (section, kind, key, fields) VALUES (?,?,?,?)",
                                     (self.section, self.kind, key, json.dumps(fields, sort_keys=True)))
                conn.commit()
            finally:
                conn.close()
        self._dirty = {}


def merge(base: Optional[Dict[str, Any]], app: Dict[str, Any], notion: Dict[str, Any],
          fields: Iterable[str]) -> Tuple[Dict[str, Any], Dict[str, Any], List[Tuple[str, Any, Any]]]:
    """`(to_app, to_notion, conflicts)` for one row, per the table above.

    `to_app` holds Notion's values the app should take, `to_notion` the app's
    values Notion should take, `conflicts` `(field, app's, Notion's)` for the
    fields both edited differently (Notion's is in `to_app`).
    """
    to_app: Dict[str, Any] = {}
    to_notion: Dict[str, Any] = {}
    conflicts: List[Tuple[str, Any, Any]] = []
    for f in fields:
        a, n = app.get(f), notion.get(f)
        if same(a, n):
            continue
        if base is None:
            to_notion[f] = a
            continue
        b = base.get(f)
        if same(n, b):
            to_notion[f] = a
        elif same(a, b):
            to_app[f] = n
        else:
            to_app[f] = n
            conflicts.append((f, a, n))
    return to_app, to_notion, conflicts
