"""A copy of every Notion row the app reads, kept current (phase 2.2).

docs/ARCHITECTURE.md §2. Notion is where the owner edits; this SQLite file is
what the app will read from (2.3 onwards), so a screen never waits on Notion
and still opens with no network. Three ways a change arrives, all through the
one paced client (`core.notion`):

  * **Sweep** — read a data source whole. The first sync of a source, and
    nightly after that. The only way a row deleted in Notion is noticed, since
    Notion's query leaves trashed pages out.
  * **Poll** — every five minutes, ask each source for rows edited on or after
    the newest edit already seen, less a minute: Notion's `last_edited_time`
    is rounded to the minute, so two edits in the same minute look alike.
  * **Hint** — a webhook named a page (`core.notion_webhook`). Fetch it, and
    upsert it if it belongs to a source the mirror keeps. Hints are delivered
    at most once and out of order, which is why the poll stays.

Every insert, edit or trashing that actually changes a row takes the next
number from the `changes` log and stamps it on the row. A device that last
saw change N asks for the rows past N (`since`). A read that changes nothing
takes no number, so a sweep of 876 unchanged places is silent.

Which sources: `core.mirror_sources`. Nothing here writes to Notion.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional

from core import migrate
from core.notion import Client, NotionError, flatten, normalize_id

log = logging.getLogger("core.mirror")

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(os.path.dirname(HERE), "data", "mirror.db")
MIGRATIONS_DIR = os.path.join(HERE, "mirror_migrations")
# Notion's last_edited_time has minute precision: ask again from a minute back.
OVERLAP = timedelta(minutes=1)
HINT_ATTEMPTS = 5
MAX_SINCE = 2000

_lock = threading.Lock()
_migrated: set = set()


def path() -> str:
    return os.environ.get("MIRROR_DB_PATH") or DEFAULT_DB_PATH


def connect() -> sqlite3.Connection:
    """The mirror database, migrated. Shared with `core.vitals`."""
    target = path()
    os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
    # Once per file per process: the event stream connects every second per
    # open device. A file that was deleted or replaced is migrated again.
    fresh = not os.path.exists(target)
    conn = sqlite3.connect(target, timeout=5)
    conn.row_factory = sqlite3.Row
    if fresh or target not in _migrated:
        migrate.run(conn, MIGRATIONS_DIR, copy_first=False)    # in no backup (shared_stores.EXCUSED)
        _migrated.add(target)
    return conn


def now() -> datetime:
    return datetime.now(timezone.utc)


def iso(when: datetime) -> str:
    """UTC to the millisecond, Notion's own shape. The milliseconds matter:
    /api/sync's `now` sets the app's clock offset (useNow), and a countdown
    to a 9:00:00 drop was up to a second out when they were always .000."""
    utc = when.astimezone(timezone.utc)
    return utc.strftime("%Y-%m-%dT%H:%M:%S.") + "{:03d}Z".format(utc.microsecond // 1000)


def _parse(stamp: str) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None


def source_of(page: Dict[str, Any]) -> str:
    """The data source a page belongs to, from its `parent` (API 2025-09-03+)."""
    parent = page.get("parent") or {}
    return normalize_id(parent.get("data_source_id") or "")


# ── Writing rows ─────────────────────────────────────────────────────────────

def _log(conn: sqlite3.Connection, page_id: str, op: str, how: str) -> int:
    return conn.execute("INSERT INTO changes (page_id, op, source, at) VALUES (?, ?, ?, ?)",
                        (page_id, op, how, iso(now()))).lastrowid


def pending_patches(conn: sqlite3.Connection, page_id: str) -> List[Dict[str, Any]]:
    """Edits made in the app and not yet sent to Notion, oldest first."""
    return [json.loads(r["patch_json"]) for r in conn.execute(
        "SELECT patch_json FROM outbox WHERE page_id = ? AND status = 'pending' ORDER BY created_at, rowid",
        (page_id,))]


def overlay(conn: sqlite3.Connection, page_id: str, notion_props: Dict[str, Any]) -> Dict[str, Any]:
    """What the app shows: Notion's values with its own unsent edits on top.
    A poll that lands during the Undo window must not put the old value back."""
    shown = dict(notion_props)
    for patch in pending_patches(conn, page_id):
        shown.update(patch)
    return shown


def upsert(conn: sqlite3.Connection, data_source: str, page: Dict[str, Any], how: str) -> Optional[int]:
    """Keep one page. Returns the change's seq, or None when nothing changed.

    "Changed" is judged on what the app reads — the flattened properties, the
    trash flag and the edit time — so re-reading an unchanged page costs no
    change number and wakes no device. `base_json` is Notion's own values;
    `props_json` adds the app's unsent edits (`overlay`).
    """
    page_id = normalize_id(page.get("id") or "")
    if not page_id:
        return None
    notion_props = flatten(page)["props"]
    base = json.dumps(notion_props, sort_keys=True, ensure_ascii=False)
    props = json.dumps(overlay(conn, page_id, notion_props), sort_keys=True, ensure_ascii=False)
    edited = page.get("last_edited_time") or ""
    trashed = 1 if (page.get("in_trash") or page.get("archived")) else 0
    old = conn.execute("SELECT props_json, notion_last_edited, in_trash FROM rows WHERE page_id = ?",
                       (page_id,)).fetchone()
    if old and old["props_json"] == props and old["in_trash"] == trashed and old["notion_last_edited"] == edited:
        return None
    op = "trash" if trashed else ("restore" if old and old["in_trash"] else "upsert")
    seq = _log(conn, page_id, op, how)
    # base_json follows Notion: it is what the outbox (2.3) compares a pending
    # edit against, so it is always "what Notion last said".
    conn.execute(
        "INSERT INTO rows (page_id, data_source, props_json, notion_last_edited, base_json, seq, in_trash) "
        "VALUES (?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(page_id) DO UPDATE SET data_source = excluded.data_source, props_json = excluded.props_json, "
        "notion_last_edited = excluded.notion_last_edited, base_json = excluded.base_json, seq = excluded.seq, "
        "in_trash = excluded.in_trash",
        (page_id, data_source, props, edited, base, seq, trashed))
    return seq


def show(conn: sqlite3.Connection, page_id: str, how: str = "app") -> Optional[int]:
    """Recompute what the app shows for a page from Notion's values and the
    unsent edits, after an edit is queued or undone. A new change number
    only when the result differs."""
    row = conn.execute("SELECT props_json, base_json FROM rows WHERE page_id = ?", (page_id,)).fetchone()
    if row is None:
        return None
    props = json.dumps(overlay(conn, page_id, json.loads(row["base_json"])), sort_keys=True, ensure_ascii=False)
    if props == row["props_json"]:
        return None
    seq = _log(conn, page_id, "upsert", how)
    conn.execute("UPDATE rows SET props_json = ?, seq = ? WHERE page_id = ?", (props, seq, page_id))
    return seq


def save_schema(conn: sqlite3.Connection, data_source: str, schema: Dict[str, Any]) -> None:
    """Property name -> type, from a data source object, for building PATCHes."""
    types = {name: (prop or {}).get("type") for name, prop in (schema.get("properties") or {}).items()}
    conn.execute("INSERT INTO source_schemas (data_source, schema_json, fetched_at) VALUES (?, ?, ?) "
                 "ON CONFLICT(data_source) DO UPDATE SET schema_json = excluded.schema_json, "
                 "fetched_at = excluded.fetched_at",
                 (data_source, json.dumps(types, sort_keys=True), iso(now())))


def schema(conn: sqlite3.Connection, data_source: str) -> Dict[str, str]:
    row = conn.execute("SELECT schema_json FROM source_schemas WHERE data_source = ?", (data_source,)).fetchone()
    return json.loads(row["schema_json"]) if row else {}


def mark_trashed(conn: sqlite3.Connection, page_ids: Iterable[str], how: str) -> int:
    """Rows Notion no longer returns: kept, flagged, given a change number, so
    a device removes them too."""
    count = 0
    for page_id in page_ids:
        seq = _log(conn, page_id, "trash", how)
        conn.execute("UPDATE rows SET in_trash = 1, seq = ? WHERE page_id = ?", (seq, page_id))
        count += 1
    return count


def _cursor(conn: sqlite3.Connection, data_source: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM sync_cursors WHERE data_source = ?", (data_source,)).fetchone()
    if row is None:
        conn.execute("INSERT INTO sync_cursors (data_source) VALUES (?)", (data_source,))
        row = conn.execute("SELECT * FROM sync_cursors WHERE data_source = ?", (data_source,)).fetchone()
    return row


def _advance(conn: sqlite3.Connection, data_source: str, edits: List[str], **fields: str) -> None:
    current = _cursor(conn, data_source)["last_edited_cursor"]
    newest = max([e for e in edits if e] + ([current] if current else []), default="")
    sets = {"last_edited_cursor": newest, "error": "", **{k: v for k, v in fields.items() if v}}
    conn.execute("UPDATE sync_cursors SET {} WHERE data_source = ?".format(
        ", ".join("{} = ?".format(k) for k in sets)), (*sets.values(), data_source))


# ── Reading from Notion ──────────────────────────────────────────────────────

def sweep(client: Client, data_source: str, label: str = "") -> Dict[str, int]:
    """Read a source whole: every live row upserted, every kept row Notion no
    longer returns marked trashed."""
    data_source = normalize_id(data_source)
    pages = list(client.query(data_source))
    seen = {normalize_id(p.get("id") or "") for p in pages}
    # The property types, for turning the app's edits into PATCHes (2.3).
    # One request a source a night; a failure costs the types, not the sweep.
    try:
        source_object = client.data_source(data_source)
    except (AttributeError, NotionError) as exc:
        log.info("mirror: could not read the property types of %s: %s", data_source, exc)
        source_object = None
    with _lock:
        conn = connect()
        try:
            with conn:
                if source_object:
                    save_schema(conn, data_source, source_object)
                changed = sum(1 for p in pages if upsert(conn, data_source, p, "sweep") is not None)
                gone = [r["page_id"] for r in conn.execute(
                    "SELECT page_id FROM rows WHERE data_source = ? AND in_trash = 0", (data_source,))
                    if r["page_id"] not in seen]
                trashed = mark_trashed(conn, gone, "sweep")
                _cursor(conn, data_source)
                _advance(conn, data_source, [p.get("last_edited_time") or "" for p in pages],
                         swept_at=iso(now()), polled_at=iso(now()), label=label)
        finally:
            conn.close()
    return {"read": len(pages), "changed": changed, "trashed": trashed}


def poll(client: Client, data_source: str, label: str = "") -> Dict[str, int]:
    """Rows edited since the newest edit already kept. A source never swept is
    swept instead: there is nothing to be "since" yet."""
    data_source = normalize_id(data_source)
    conn = connect()
    try:
        row = conn.execute("SELECT last_edited_cursor, swept_at, label FROM sync_cursors WHERE data_source = ?",
                           (data_source,)).fetchone()
    finally:
        conn.close()
    after = _parse(row["last_edited_cursor"]) if row and row["swept_at"] else None
    if after is None:
        return {"swept": 1, **sweep(client, data_source, label)}
    since = iso(after - OVERLAP)
    pages = list(client.query(data_source, filter={
        "timestamp": "last_edited_time", "last_edited_time": {"on_or_after": since}}))
    with _lock:
        conn = connect()
        try:
            with conn:
                changed = sum(1 for p in pages if upsert(conn, data_source, p, "poll") is not None)
                _advance(conn, data_source, [p.get("last_edited_time") or "" for p in pages],
                         polled_at=iso(now()), label=label)
        finally:
            conn.close()
    return {"read": len(pages), "changed": changed}


def note_error(data_source: str, message: str) -> None:
    conn = connect()
    try:
        with conn:
            _cursor(conn, normalize_id(data_source))
            conn.execute("UPDATE sync_cursors SET error = ? WHERE data_source = ?",
                         (message[:500], normalize_id(data_source)))
    finally:
        conn.close()


# ── Webhook hints ────────────────────────────────────────────────────────────

def add_hints(page_ids: Iterable[str]) -> int:
    """What the webhook does, and all it does: remember page ids to fetch."""
    ids = [normalize_id(p) for p in page_ids if normalize_id(p)]
    if not ids:
        return 0
    conn = connect()
    try:
        with conn:
            conn.executemany("INSERT INTO hints (page_id, received_at) VALUES (?, ?) "
                             "ON CONFLICT(page_id) DO UPDATE SET received_at = excluded.received_at, attempts = 0",
                             [(i, iso(now())) for i in ids])
    finally:
        conn.close()
    return len(ids)


def drain_hints(client: Client, kept: Callable[[str], bool], limit: int = 50) -> Dict[str, int]:
    """Fetch each hinted page and keep it if its source is one the mirror
    keeps. A page that cannot be read is tried again later, up to
    HINT_ATTEMPTS times; one Notion says is gone is marked trashed."""
    conn = connect()
    try:
        hints = conn.execute("SELECT page_id, attempts FROM hints ORDER BY received_at LIMIT ?",
                             (limit,)).fetchall()
    finally:
        conn.close()
    out = {"fetched": 0, "changed": 0, "ignored": 0, "failed": 0}
    for hint in hints:
        page_id = hint["page_id"]
        try:
            page = client.page(page_id)
        except NotionError as exc:
            with _lock:
                conn = connect()
                try:
                    with conn:
                        if exc.status in (403, 404):
                            known = conn.execute("SELECT 1 FROM rows WHERE page_id = ? AND in_trash = 0",
                                                 (page_id,)).fetchone()
                            if known:
                                mark_trashed(conn, [page_id], "hook")
                            conn.execute("DELETE FROM hints WHERE page_id = ?", (page_id,))
                        elif hint["attempts"] + 1 >= HINT_ATTEMPTS:
                            conn.execute("DELETE FROM hints WHERE page_id = ?", (page_id,))
                        else:
                            conn.execute("UPDATE hints SET attempts = attempts + 1 WHERE page_id = ?", (page_id,))
                finally:
                    conn.close()
            out["failed"] += 1
            continue
        out["fetched"] += 1
        source = source_of(page)
        with _lock:
            conn = connect()
            try:
                with conn:
                    if source and kept(source):
                        if upsert(conn, source, page, "hook") is not None:
                            out["changed"] += 1
                    else:
                        out["ignored"] += 1
                    conn.execute("DELETE FROM hints WHERE page_id = ?", (page_id,))
            finally:
                conn.close()
    return out


# ── Reading the mirror ───────────────────────────────────────────────────────

# What the owner's partner may read of the mirror is decided in `core.mirror_partner`,
# deny by default: a source only when its label is named there, a property only when it
# is listed for that source, a private trip's rows never, a surprise night as "Busy"
# (security review, 2026-11-14; it replaced PARTNER_SECTIONS and PARTNER_HIDDEN_PROPS,
# which let through every property of every row in four sections but three).


def _labels(conn: sqlite3.Connection) -> Dict[str, str]:
    return {r["data_source"]: r["label"] or "" for r in conn.execute("SELECT data_source, label FROM sync_cursors")}


def _partner_catch_up(conn: sqlite3.Connection, labels: Dict[str, str], ctx: Any) -> None:
    """Stamp `partner_seq` on each row changed since the last look whose view, as she
    may see it, changed. Commits run one at a time in seq order, so every change past
    the mark is seen exactly once."""
    from core import mirror_partner

    mark = conn.execute("SELECT value FROM partner_marks WHERE key = 'checked'").fetchone()
    mark = mark[0] if mark else 0
    rows = conn.execute("SELECT page_id, data_source, props_json, seq, in_trash, partner_hash FROM rows "
                        "WHERE seq > ? ORDER BY seq", (mark,)).fetchall()
    if not rows:
        return
    for r in rows:
        seen = mirror_partner.digest(labels.get(r["data_source"], ""), r["data_source"], r["props_json"],
                                     bool(r["in_trash"]), ctx)
        if seen != r["partner_hash"]:
            conn.execute("UPDATE rows SET partner_hash = ?, partner_seq = ? WHERE page_id = ?",
                         (seen, r["seq"], r["page_id"]))
    conn.execute("INSERT INTO partner_marks (key, value) VALUES ('checked', ?) "
                 "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (rows[-1]["seq"],))


def _partner_scope(conn: sqlite3.Connection, ctx: Any) -> Dict[str, str]:
    """{data_source: label} of every source that is hers now."""
    from core import mirror_partner

    labels = _labels(conn)
    _partner_catch_up(conn, labels, ctx)
    return {ds: label for ds, label in labels.items() if mirror_partner.allowed(label, ds, ctx) is not None}


def _in(column: str, values: List[str]) -> str:
    return " AND {} IN ({})".format(column, ",".join("?" * len(values))) if values else " AND 0"


def latest(partner: bool = False) -> int:
    """The newest change number the reader may know of: for the partner, the newest
    change to what she may see, so her event stream says nothing of his edits."""
    if not partner:
        conn = connect()
        try:
            return conn.execute("SELECT COALESCE(MAX(seq), 0) FROM changes").fetchone()[0]
        finally:
            conn.close()
    from core import mirror_partner

    ctx = mirror_partner.context()
    with _lock:
        conn = connect()
        try:
            with conn:
                mine = list(_partner_scope(conn, ctx))
                return conn.execute("SELECT COALESCE(MAX(partner_seq), 0) FROM rows WHERE 1" + _in("data_source", mine),
                                    mine).fetchone()[0]
        finally:
            conn.close()


def _partner_since(seq: int, limit: int) -> Dict[str, Any]:
    from core import mirror_partner

    ctx = mirror_partner.context()
    with _lock:
        conn = connect()
        try:
            with conn:
                mine = _partner_scope(conn, ctx)
                ids = list(mine)
                rows = conn.execute(
                    "SELECT page_id, data_source, props_json, partner_seq, in_trash FROM rows WHERE partner_seq > ?"
                    + _in("data_source", ids) + " ORDER BY partner_seq LIMIT ?",
                    [int(seq)] + ids + [int(limit) + 1]).fetchall()
                newest = conn.execute("SELECT COALESCE(MAX(partner_seq), 0) FROM rows WHERE 1" + _in("data_source", ids),
                                      ids).fetchone()[0]
        finally:
            conn.close()
    more = len(rows) > limit
    rows = rows[:limit]
    out = []
    for r in rows:
        shown = None if r["in_trash"] else mirror_partner.view(mine[r["data_source"]], r["data_source"],
                                                               json.loads(r["props_json"]), ctx)
        # A row that is not hers to read (a night the app does not know) goes as a
        # tombstone, so a device that held it lets it go.
        out.append({"page_id": r["page_id"], "data_source": r["data_source"], "seq": r["partner_seq"],
                    "deleted": shown is None, "props": shown})
    return {
        "rows": out,
        # Everything she may see is in hand when there is no more: caught up to her newest.
        "next": newest if not more else (rows[-1]["partner_seq"] if rows else int(seq)),
        "latest": newest,
        "more": more,
        "scope": mirror_partner.scope(mine.items(), ctx),
        "now": iso(now()),
    }


def since(seq: int, limit: int = MAX_SINCE, partner: bool = False) -> Dict[str, Any]:
    """Rows changed after `seq`, oldest change first, with the seq to ask
    from next. Trashed rows come as tombstones. With `partner`, her read
    (`core.mirror_partner`): her sources, her properties, numbered by when what
    she may see changed, and a `scope` her device starts again on when it moves."""
    if partner:
        return _partner_since(seq, limit)
    conn = connect()
    try:
        rows = conn.execute(
            "SELECT page_id, data_source, props_json, seq, in_trash FROM rows WHERE seq > ? ORDER BY seq LIMIT ?",
            (int(seq), int(limit) + 1)).fetchall()
        newest = conn.execute("SELECT COALESCE(MAX(seq), 0) FROM changes").fetchone()[0]
    finally:
        conn.close()
    more = len(rows) > limit
    rows = rows[:limit]
    return {
        "rows": [{"page_id": r["page_id"], "data_source": r["data_source"], "seq": r["seq"],
                  "deleted": bool(r["in_trash"]),
                  "props": None if r["in_trash"] else json.loads(r["props_json"])} for r in rows],
        "next": rows[-1]["seq"] if rows else int(seq),
        "latest": newest,
        "more": more,
        "scope": None,
        # The server's clock, which 2.4's useNow() corrects the phone's by.
        "now": iso(now()),
    }


def status() -> List[Dict[str, Any]]:
    """Each source: rows kept, when last swept and polled, any error."""
    conn = connect()
    try:
        cursors = conn.execute("SELECT * FROM sync_cursors ORDER BY label").fetchall()
        counts = {r["data_source"]: r["n"] for r in conn.execute(
            "SELECT data_source, COUNT(*) AS n FROM rows WHERE in_trash = 0 GROUP BY data_source")}
    finally:
        conn.close()
    return [{"data_source": c["data_source"], "label": c["label"], "rows": counts.get(c["data_source"], 0),
             "swept_at": c["swept_at"], "polled_at": c["polled_at"], "newest_edit": c["last_edited_cursor"],
             "error": c["error"]} for c in cursors]
