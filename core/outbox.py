"""The app's edits on their way to Notion (phase 2.3; docs/ARCHITECTURE.md §2).

  1. **Mutate.** An edit lands in the mirror at once, so every screen shows
     it, and waits in the outbox for UNDO_SECONDS. The same `idem_key` sent
     twice is one edit: a phone that retries after a dropped reply does not
     edit twice.
  2. **Undo.** Before the push, the edit is canceled and the mirror goes
     back to Notion's values with any other unsent edits on top. After the
     push, the inverse is queued and sent at once: the old values, or the
     page taken back out of the trash.
  3. **Push.** For each due edit the page is re-read from Notion. A property
     Notion has changed since the edit was made (its `base_json`), to a value
     other than ours, is a conflict, settled by the rules below; everything
     else is sent as one field-level PATCH, and Notion's answer refreshes the
     mirror.

Conflict rules, as the architecture states them:

  * **Career → Notion wins.** Career records hold only what the owner
    confirmed in Notion; the app's edit to that property is dropped.
  * **Ephemeral fields → the app wins** (EPHEMERAL; shopping ticks, once Recipe
    Box reads from the mirror). None are mirrored yet.
  * **Anything else → Needs-you**: neither value is sent, both are kept in
    `conflicts`, and the owner picks (`resolve`).

A push that fails is tried again with growing waits, MAX_ATTEMPTS times in
all, then left `failed` with its error for the Needs-you list (2.7).
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import timedelta
from typing import Any, Dict, List, Optional, Tuple

from core import mirror
from core.notion import Client, NotionError, flatten, normalize_id, p_title, rich

log = logging.getLogger("core.outbox")

UNDO_SECONDS = 8
MAX_ATTEMPTS = 5
# (data source label prefix, property) pairs where the app's value wins a
# conflict. Empty until an ephemeral field is mirrored (Recipe Box's ticks).
EPHEMERAL: Tuple[Tuple[str, str], ...] = ()
TRASH = "in_trash"          # the patch key that trashes or restores a page
WRITABLE = ("title", "rich_text", "number", "select", "status", "multi_select", "date", "checkbox",
            "url", "email", "phone_number", "relation")


class MutationError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def property_value(kind: str, value: Any) -> Dict[str, Any]:
    """A flattened value (what `core.notion.value` produces) back into the
    shape a PATCH sends (developers.notion.com/reference/page-property-values)."""
    if kind == "title":
        return p_title(value if isinstance(value, str) else "")
    if kind == "rich_text":
        return {"rich_text": rich(value if isinstance(value, str) else "")}
    if kind == "number":
        return {"number": value if isinstance(value, (int, float)) and not isinstance(value, bool) else None}
    if kind in ("select", "status"):
        return {kind: {"name": value} if isinstance(value, str) and value.strip() else None}
    if kind == "multi_select":
        return {"multi_select": [{"name": v} for v in (value or []) if isinstance(v, str) and v]}
    if kind == "date":
        if not value or not isinstance(value, dict) or not value.get("start"):
            return {"date": None}
        return {"date": {k: value[k] for k in ("start", "end", "time_zone") if value.get(k)}}
    if kind == "checkbox":
        return {"checkbox": bool(value)}
    if kind in ("url", "email", "phone_number"):
        return {kind: value if isinstance(value, str) and value.strip() else None}
    if kind == "relation":
        return {"relation": [{"id": v} for v in (value or []) if isinstance(v, str) and v]}
    raise MutationError("properties of type {!r} cannot be edited from the app".format(kind))


def _label(conn, data_source: str) -> str:
    row = conn.execute("SELECT label FROM sync_cursors WHERE data_source = ?", (data_source,)).fetchone()
    return row["label"] if row else ""


def rule(label: str, prop: str) -> str:
    """'notion', 'app' or 'ask' for a conflict on this property."""
    if label.startswith("career /"):
        return "notion"
    if any(label.startswith(prefix) and prop == name for prefix, name in EPHEMERAL):
        return "app"
    return "ask"


# ── Mutate and undo ──────────────────────────────────────────────────────────

def _entry(row) -> Dict[str, Any]:
    return {"id": row["id"], "idem_key": row["idem_key"], "page_id": row["page_id"], "kind": row["kind"],
            "status": row["status"], "not_before": row["not_before"], "patch": json.loads(row["patch_json"]),
            "error": row["error"], "pushed_at": row["pushed_at"]}


def mutate(idem_key: str, page_id: str, patch: Dict[str, Any], base_seq: int = 0) -> Dict[str, Any]:
    """Apply an edit to the mirror now and queue it for Notion. Returns the
    outbox entry and the change number it made."""
    if not isinstance(idem_key, str) or not idem_key.strip() or len(idem_key) > 200:
        raise MutationError("an idempotency key is required")
    if not isinstance(patch, dict) or not patch:
        raise MutationError("nothing to change")
    page_id = normalize_id(page_id)
    with mirror._lock:
        conn = mirror.connect()
        try:
            with conn:
                again = conn.execute("SELECT * FROM outbox WHERE idem_key = ?", (idem_key,)).fetchone()
                if again:
                    return {"entry": _entry(again), "seq": None, "repeat": True}
                row = conn.execute("SELECT * FROM rows WHERE page_id = ?", (page_id,)).fetchone()
                if row is None:
                    raise MutationError("that page is not in the mirror", 404)
                if row["in_trash"] and patch.get(TRASH) is not False:
                    raise MutationError("that page is in Notion's trash", 409)
                types = mirror.schema(conn, row["data_source"])
                for name, value in patch.items():
                    if name == TRASH:
                        if not isinstance(value, bool):
                            raise MutationError("in_trash is true or false")
                        continue
                    if name not in types:
                        raise MutationError("{!r} is not a property of that database".format(name))
                    property_value(types[name], value)          # raises for an unsupported type
                shown = json.loads(row["props_json"])
                notion = json.loads(row["base_json"])
                before = {k: (bool(row["in_trash"]) if k == TRASH else shown.get(k)) for k in patch}
                base = {k: (bool(row["in_trash"]) if k == TRASH else notion.get(k)) for k in patch}
                entry_id = uuid.uuid4().hex
                created = mirror.iso(mirror.now())
                conn.execute(
                    "INSERT INTO outbox (id, idem_key, page_id, patch_json, base_seq, not_before, status, "
                    "before_json, base_json, kind, created_at) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?, 'edit', ?)",
                    (entry_id, idem_key, page_id, _json(patch), int(base_seq or 0),
                     mirror.iso(mirror.now() + timedelta(seconds=UNDO_SECONDS)), _json(before), _json(base), created))
                seq = _apply_trash(conn, page_id, patch) or mirror.show(conn, page_id)
                entry = conn.execute("SELECT * FROM outbox WHERE id = ?", (entry_id,)).fetchone()
                return {"entry": _entry(entry), "seq": seq, "repeat": False}
        finally:
            conn.close()


def _apply_trash(conn, page_id: str, patch: Dict[str, Any]) -> Optional[int]:
    """A delete or restore shows at once, like any edit."""
    if TRASH not in patch:
        return None
    trashed = 1 if patch[TRASH] else 0
    seq = mirror._log(conn, page_id, "trash" if trashed else "restore", "app")
    conn.execute("UPDATE rows SET in_trash = ?, seq = ? WHERE page_id = ?", (trashed, seq, page_id))
    mirror.show(conn, page_id)
    return seq


def undo(entry_id: str) -> Dict[str, Any]:
    """Cancel an edit that has not gone, or queue its inverse if it has."""
    with mirror._lock:
        conn = mirror.connect()
        try:
            with conn:
                row = conn.execute("SELECT * FROM outbox WHERE id = ?", (entry_id,)).fetchone()
                if row is None:
                    raise MutationError("no such edit", 404)
                if row["status"] == "pending":
                    conn.execute("UPDATE outbox SET status = 'cancelled' WHERE id = ?", (entry_id,))
                    patch = json.loads(row["patch_json"])
                    seq = None
                    if TRASH in patch:
                        before = json.loads(row["before_json"])
                        seq = _apply_trash(conn, row["page_id"], {TRASH: before.get(TRASH, False)})
                    seq = mirror.show(conn, row["page_id"]) or seq
                    return {"undone": "cancelled", "seq": seq}
                if row["status"] != "pushed":
                    raise MutationError("that edit is {} and cannot be undone".format(row["status"]), 409)
                inverse = json.loads(row["before_json"])
                # Only what was sent: a property a conflict rule left with
                # Notion's value (Career, or one waiting for the owner) was never
                # written, and "undoing" it would overwrite Notion.
                kept = {r["property"] for r in conn.execute(
                    "SELECT property FROM conflicts WHERE outbox_id = ? AND outcome != 'app'", (entry_id,))}
                inverse = {k: v for k, v in inverse.items() if k not in kept}
                if not inverse:
                    raise MutationError("nothing from that edit reached Notion, so there is nothing to undo", 409)
                page = conn.execute("SELECT base_json, in_trash FROM rows WHERE page_id = ?",
                                    (row["page_id"],)).fetchone()
                notion = json.loads(page["base_json"]) if page else {}
                base = {k: (bool(page["in_trash"]) if k == TRASH and page else notion.get(k)) for k in inverse}
                new_id = uuid.uuid4().hex
                conn.execute(
                    "INSERT INTO outbox (id, idem_key, page_id, patch_json, not_before, status, before_json, "
                    "base_json, kind, created_at) VALUES (?, ?, ?, ?, ?, 'pending', ?, ?, 'undo', ?)",
                    (new_id, "undo:" + entry_id, row["page_id"], _json(inverse), mirror.iso(mirror.now()),
                     row["patch_json"], _json(base), mirror.iso(mirror.now())))
                conn.execute("UPDATE outbox SET status = 'undone' WHERE id = ?", (entry_id,))
                seq = _apply_trash(conn, row["page_id"], inverse) or mirror.show(conn, row["page_id"])
                return {"undone": "reversed", "seq": seq, "entry": new_id}
        finally:
            conn.close()


# ── Pushing ──────────────────────────────────────────────────────────────────

def _backoff(attempts: int) -> timedelta:
    return timedelta(seconds=min(15 * (2 ** attempts), 30 * 60))


def _conflict(conn, row, data_source: str, prop: str, ours: Any, theirs: Any, outcome: str) -> None:
    conn.execute(
        "INSERT INTO conflicts (id, page_id, property, ours, theirs, at, resolved, data_source, outbox_id, outcome) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (uuid.uuid4().hex, row["page_id"], prop, _json(ours), _json(theirs), mirror.iso(mirror.now()),
         1 if outcome else 0, data_source, row["id"], outcome))


def push_due(client: Client, limit: int = 20) -> Dict[str, int]:
    """Send every edit whose Undo window has passed, oldest first."""
    conn = mirror.connect()
    try:
        due = conn.execute("SELECT id FROM outbox WHERE status = 'pending' AND not_before <= ? "
                           "ORDER BY created_at, rowid LIMIT ?", (mirror.iso(mirror.now()), limit)).fetchall()
    finally:
        conn.close()
    out = {"pushed": 0, "conflicts": 0, "retrying": 0, "failed": 0}
    for (entry_id,) in due:
        out[_push_one(client, entry_id)] += 1
    return out


def _push_one(client: Client, entry_id: str) -> str:
    conn = mirror.connect()
    try:
        row = conn.execute("SELECT * FROM outbox WHERE id = ? AND status = 'pending'", (entry_id,)).fetchone()
        page_row = conn.execute("SELECT data_source FROM rows WHERE page_id = ?", (row["page_id"],)).fetchone() \
            if row else None
    finally:
        conn.close()
    if row is None:
        return "pushed"                     # undone or sent while it waited
    if page_row is None:
        with mirror._lock:
            conn = mirror.connect()
            try:
                with conn:
                    conn.execute("UPDATE outbox SET status = 'failed', error = ? WHERE id = ?",
                                 ("the page is no longer in the mirror", row["id"]))
            finally:
                conn.close()
        return "failed"
    data_source = page_row["data_source"]
    patch = json.loads(row["patch_json"])
    base = json.loads(row["base_json"])
    try:
        # Re-read first: what Notion holds now decides what may be sent.
        current = client.page(row["page_id"])
        now_props = flatten(current)["props"]
        now_props[TRASH] = bool(current.get("in_trash"))
        with mirror._lock:
            conn = mirror.connect()
            try:
                label = _label(conn, data_source)
                types = mirror.schema(conn, data_source)
            finally:
                conn.close()
        send: Dict[str, Any] = {}
        settled: List[Tuple[str, Any, Any, str]] = []
        for prop, ours in patch.items():
            theirs = now_props.get(prop)
            if theirs != base.get(prop) and theirs != ours:
                verdict = rule(label, prop)
                settled.append((prop, ours, theirs, verdict))
                if verdict != "app":
                    continue
            send[prop] = ours
        answer = current
        gone = [k for k in send if k != TRASH and k not in types]
        if gone:
            # Renamed or deleted in Notion since the edit: it cannot be sent,
            # now or later. Failed at once, so it reaches Needs-you and does
            # not block the edits queued after it.
            return _fail(row, "{} is no longer a property of that database".format(", ".join(gone)))
        if send:
            properties = {k: property_value(types[k], v) for k, v in send.items() if k != TRASH}
            trash = send.get(TRASH)
            answer = client.update_page(row["page_id"], properties=properties or None, in_trash=trash)
    except (NotionError, MutationError) as exc:
        return _retry(row, exc)
    waiting = [s for s in settled if s[3] == "ask"]
    with mirror._lock:
        conn = mirror.connect()
        try:
            with conn:
                for prop, ours, theirs, verdict in settled:
                    _conflict(conn, row, data_source, prop, ours, theirs,
                              {"notion": "notion", "app": "app"}.get(verdict, ""))
                status = "conflict" if waiting and not send else "pushed"
                conn.execute("UPDATE outbox SET status = ?, pushed_at = ?, error = '' WHERE id = ?",
                             (status, mirror.iso(mirror.now()), row["id"]))
                # Notion's answer is the new truth; unsent edits stay on top.
                mirror.upsert(conn, data_source, answer, "app")
        finally:
            conn.close()
    if waiting:
        log.info("outbox: %d conflict(s) on %s left for the owner", len(waiting), row["page_id"])
    return "conflicts" if waiting else "pushed"


def _fail(row, reason: str) -> str:
    with mirror._lock:
        conn = mirror.connect()
        try:
            with conn:
                conn.execute("UPDATE outbox SET status = 'failed', error = ? WHERE id = ?", (reason[:500], row["id"]))
                mirror.show(conn, row["page_id"])
        finally:
            conn.close()
    log.warning("outbox: %s failed: %s", row["id"], reason)
    return "failed"


def _retry(row, exc: Exception) -> str:
    attempts = row["attempts"] + 1
    with mirror._lock:
        conn = mirror.connect()
        try:
            with conn:
                if attempts >= MAX_ATTEMPTS:
                    conn.execute("UPDATE outbox SET status = 'failed', attempts = ?, error = ? WHERE id = ?",
                                 (attempts, str(exc)[:500], row["id"]))
                    # The edit is not going: show Notion's values again.
                    mirror.show(conn, row["page_id"])
                    log.warning("outbox: gave up on %s after %d attempts: %s", row["id"], attempts, exc)
                    return "failed"
                conn.execute("UPDATE outbox SET attempts = ?, error = ?, not_before = ? WHERE id = ?",
                             (attempts, str(exc)[:500], mirror.iso(mirror.now() + _backoff(attempts)), row["id"]))
        finally:
            conn.close()
    return "retrying"


# ── Needs-you ────────────────────────────────────────────────────────────────

def open_conflicts() -> List[Dict[str, Any]]:
    conn = mirror.connect()
    try:
        rows = conn.execute("SELECT c.*, s.label FROM conflicts c LEFT JOIN sync_cursors s "
                            "ON s.data_source = c.data_source WHERE c.resolved = 0 ORDER BY c.at").fetchall()
    finally:
        conn.close()
    return [{"id": r["id"], "page_id": r["page_id"], "property": r["property"], "source": r["label"] or "",
             "ours": json.loads(r["ours"]), "theirs": json.loads(r["theirs"]), "at": r["at"]} for r in rows]


def resolve(conflict_id: str, keep: str) -> Dict[str, Any]:
    """The owner's choice on a conflict: 'theirs' keeps Notion's value; 'ours'
    queues the app's value again, against what Notion holds now."""
    if keep not in ("ours", "theirs"):
        raise MutationError("keep is 'ours' or 'theirs'")
    conn = mirror.connect()
    try:
        row = conn.execute("SELECT * FROM conflicts WHERE id = ? AND resolved = 0", (conflict_id,)).fetchone()
    finally:
        conn.close()
    if row is None:
        raise MutationError("no open conflict with that id", 404)
    result: Dict[str, Any] = {"kept": keep}
    if keep == "ours":
        result.update(mutate("resolve:" + conflict_id, row["page_id"], {row["property"]: json.loads(row["ours"])}))
    with mirror._lock:
        conn = mirror.connect()
        try:
            with conn:
                conn.execute("UPDATE conflicts SET resolved = 1, outcome = ? WHERE id = ?",
                             ("app" if keep == "ours" else "notion", conflict_id))
        finally:
            conn.close()
    return result


def retry(entry_id: str) -> Dict[str, Any]:
    """A failed edit, sent again now (Needs-you's Retry)."""
    with mirror._lock:
        conn = mirror.connect()
        try:
            with conn:
                row = conn.execute("SELECT * FROM outbox WHERE id = ? AND status = 'failed'", (entry_id,)).fetchone()
                if row is None:
                    raise MutationError("no failed edit with that id", 404)
                conn.execute("UPDATE outbox SET status = 'pending', attempts = 0, error = '', not_before = ? "
                             "WHERE id = ?", (mirror.iso(mirror.now()), entry_id))
                seq = mirror.show(conn, row["page_id"])
        finally:
            conn.close()
    return {"retrying": entry_id, "seq": seq}


def drop(entry_id: str) -> Dict[str, Any]:
    """A failed edit, given up on: Notion keeps its value (Needs-you's Drop it)."""
    with mirror._lock:
        conn = mirror.connect()
        try:
            with conn:
                changed = conn.execute("UPDATE outbox SET status = 'dropped' WHERE id = ? AND status = 'failed'",
                                       (entry_id,)).rowcount
        finally:
            conn.close()
    if not changed:
        raise MutationError("no failed edit with that id", 404)
    return {"dropped": entry_id}
