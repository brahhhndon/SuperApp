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
"the app wins"; `replaced` lists what that overwrote, for a note.

A row the base knows and one side lacks reads as "deleted there". A restored
or empty app database, and a Notion database rebuilt under the same title,
look exactly the same (review 2026-12-23, 2.6), so two things stand between
that reading and a delete: the base remembers which data source it was agreed
with and forgets everything when that changes (`agreed_with`), and most of a
table going missing in one pass is a fault, not a person (`wholesale`), unless
new rows came in their place (`replan`).

A pass takes as long as its Notion calls do, and the app goes on being used. So
each row is read again right before it is merged, and committed before the next
call: an edit made meanwhile is merged like any other, not overwritten.

An App id is used once. `top_id` remembers the highest one a kind ever had, for
the tables whose own numbering would hand a deleted row's id to the next one.

Nothing here talks to Notion; callers do, and write the base only after both
sides hold the merged values.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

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


WHOLESALE_MIN = 3


def wholesale(missing: int, agreed: int) -> bool:
    """Whether `missing` of the `agreed` rows are too many to have been deleted
    by hand since the last pass (minutes ago): three or more, and over half.
    The caller then puts them back from the side that has them, with a note."""
    return missing >= WHOLESALE_MIN and missing * 2 > agreed


def replan(new: int, lost: int) -> bool:
    """Whether a wholesale loss in Notion is a person starting over: the same
    pass brings new rows, at least half as many as went. An emptied or restored
    database brings none, and one stray row does not decide for a whole table."""
    return new > 0 and new * 2 >= lost


def originals(rows: Iterable[Tuple[Any, str]]) -> Dict[Any, str]:
    """App id → the page that is that row, from `(App id, page id)` oldest first.
    Notion's Duplicate copies the App id, so a later page with the same one is a
    new row of its own, never an edit of the first."""
    out: Dict[Any, str] = {}
    for key, page in rows:
        if key not in (None, ""):
            out.setdefault(key, page)
    return out


def replaced(base: Optional[Dict[str, Any]], push: Dict[str, Any], notion: Dict[str, Any]) -> List[str]:
    """The fields of `push` that overwrite something Notion holds with no
    agreement to say the app's is newer: worth a note, since nobody chose it."""
    if base is not None:
        return []
    return [f for f in push if norm(notion.get(f)) not in (None, False)]


# Rows a person deleted in the app, by (section, kind), until a pass has taken them out of Notion too.
# Three or more at once would otherwise look like a lost table (`wholesale`) and come back. In memory: a
# restart in those seconds only means the rows are put back, with the note that says so.
_deleted: Dict[Tuple[str, str], set] = {}


def deleted(section: str, kind: str, *keys: Any) -> None:
    with _lock:
        _deleted.setdefault((section, kind), set()).update(str(k) for k in keys)


def undeleted(section: str, kind: str, *keys: Any) -> None:
    """These are in the app again, or their deletion has reached Notion."""
    with _lock:
        _deleted.get((section, kind), set()).difference_update(str(k) for k in keys)


def deletions(section: str, kind: str) -> set:
    """Read this BEFORE the app's rows, so a row missing from them was recorded first."""
    with _lock:
        return set(_deleted.get((section, kind), ()))


PUT_BACK = "_put_back"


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
        self._source: Optional[str] = None      # to be remembered by `save`
        self.rows: Dict[str, Dict[str, Any]] = {k: json.loads(f) for k, f in rows}
        self._dirty: Dict[str, Optional[Dict[str, Any]]] = {}

    def agreed_with(self, source: str) -> bool:
        """Say which Notion data source this pass reads. A different one from
        last time is a rebuilt database: what was agreed with the old one says
        nothing about it, so every row is forgotten and the pass is a first
        pass. True when that happened. Remembered by `save`."""
        kind = self.kind + "@source"
        with _lock:
            conn = _connect()
            try:
                row = conn.execute("SELECT fields FROM base WHERE section = ? AND kind = ? AND key = 'id'",
                                   (self.section, kind)).fetchone()
            finally:
                conn.close()
        known = json.loads(row[0]) if row else None
        if known == source:
            return False
        self._source = source
        if known is None:
            return False
        for key in self.keys():
            self.drop(key)
        return True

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

    def put_back(self, keys: Iterable[str]) -> None:
        """Remember, before the first write, that these rows are being put back. A pass that fails half
        way leaves fewer missing, too few to be `wholesale`, and the next one read the rest as deleted
        (review of round 2, 2026-12-23). Setting a row's fields clears its mark."""
        for key in keys:
            row = {**(self.rows.get(str(key)) or {}), PUT_BACK: True}
            if self.rows.get(str(key)) != row:
                self.rows[str(key)] = self._dirty[str(key)] = row
        self.save()

    def being_put_back(self) -> Set[str]:
        return {k for k, row in self.rows.items() if row.get(PUT_BACK)}

    def save(self) -> None:
        if not self._dirty and self._source is None:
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
                if self._source is not None:
                    conn.execute("INSERT OR REPLACE INTO base (section, kind, key, fields) VALUES (?,?,'id',?)",
                                 (self.section, self.kind + "@source", json.dumps(self._source)))
                conn.commit()
            finally:
                conn.close()
        self._dirty, self._source = {}, None


def known(section: str, kind: str) -> int:
    """How many rows of a kind were ever agreed: 0 on a true first run."""
    with _lock:
        conn = _connect()
        try:
            return conn.execute("SELECT COUNT(*) FROM base WHERE section = ? AND kind = ?",
                                (section, kind)).fetchone()[0]
        finally:
            conn.close()


def top_id(section: str, kind: str, *ids: Any) -> int:
    """The highest App id this kind ever had, raised to `ids` first. Never
    lowered: an id whose row and page are both long gone is still not free."""
    given = max([int(i) for i in ids if i], default=0)
    with _lock:
        conn = _connect()
        try:
            row = conn.execute("SELECT fields FROM base WHERE section = ? AND kind = ? AND key = 'top'",
                               (section, kind + "@ids")).fetchone()
            known_top = int(json.loads(row[0])) if row else 0
            if given > known_top:
                conn.execute("INSERT OR REPLACE INTO base (section, kind, key, fields) VALUES (?,?,'top',?)",
                             (section, kind + "@ids", json.dumps(given)))
                conn.commit()
            return max(given, known_top)
        finally:
            conn.close()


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
