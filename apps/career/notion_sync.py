"""The career record, with Notion as the record.

`career.db` was the one database that could not be rebuilt from anything, and
it still is the app's working copy. Since 2026-10-19 it also mirrors five
databases under *Career* on the SuperApp page — **Roles, Achievements, Talks,
Education, Exclusions** — and those are the source, on the trip's rule: an edit
made in the app goes to Notion first (`after_change`, hooked into every write
in `repo.py`), and the hourly sync brings Notion's rows back. Edit a role's
scope on the phone in Notion, and the next résumé the app renders carries it.

Why Notion for this, when the app has an editor: the record is the kind of
thing that gets a sentence added on a train, and Notion is open on the phone
already. What stays out of Notion: the transcripts (an hour of speaking is
sixty thousand characters), the import review queue, the targets and tags, the
coach's questions — the tailoring machinery, which is the app's.

Every field in these five tables is a person's, so **Notion wins** on every
one. `App id` is the app's key; a row without one was added in Notion and is
created here with the id written back. A relation from an achievement to its
role is translated through the Roles rows' App ids, both ways.

Dates: the schema keeps `YYYY-MM` for roles and education; Notion wants a
full date, so the first of the month goes out and the month comes back. A
value Notion holds that the schema's CHECKs refuse (a month of 13, an end
before a start) is reported in the run's result and left as it was here —
the row is wrong in Notion, and saying so beats guessing.

Nothing personal is in this file: it moves rows, it does not contain any.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from typing import Any, Callable, Dict, List, Optional, Tuple

from core import notion_hub
from core.notion import NotionError, flatten, p_checkbox, p_date, p_number, p_relation, p_select, p_text, p_title, p_url

from apps.career import db, repo

log = logging.getLogger("career.notion")

SECTION = "career"
TITLES = {"roles": "Roles", "achievements": "Achievements", "talks": "Talks",
          "education": "Education", "exclusions": "Exclusions"}
ORDER = ("roles", "achievements", "talks", "education", "exclusions")

inline = False                   # tests: write in the same call
_suspended = threading.local()   # a pull must not write back what it just read


class SyncIncomplete(RuntimeError):
    """Rows Notion holds that the schema refused. Said, not swallowed."""


# ── Rows → properties ────────────────────────────────────────────────────────

def _month_out(value: Optional[str]) -> Optional[str]:
    value = (value or "").strip()
    return value + "-01" if len(value) == 7 else (value or None)


def _month_in(flat_value: Any) -> str:
    return notion_hub.date_start(flat_value)[:7]


def role_props(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "Title": p_title(row.get("title")),
        "Company": p_text(row.get("company")),
        "Presented as": p_text(row.get("presented_as")),
        "Location": p_text(row.get("location")),
        "Started": p_date(_month_out(row.get("started_on"))),
        "Ended": p_date(_month_out(row.get("ended_on"))),
        "Reported to": p_text(row.get("reported_to")),
        "Team direct": p_number(row.get("team_direct")),
        "Team indirect": p_number(row.get("team_indirect")),
        "Technologies": p_text(row.get("technologies")),
        "Scope": p_text(row.get("scope")),
        "Notes": p_text(row.get("notes")),
        "Archived": p_checkbox(row.get("archived")),
        "Sort": p_number(row.get("sort")),
        "App id": p_number(row.get("id")),
    }


def achievement_props(row: Dict[str, Any], role_page: Optional[str]) -> Dict[str, Any]:
    return {
        "Achievement": p_title(row.get("body")),
        "Role": p_relation([role_page] if role_page else []),
        "Confidence": p_select(row.get("confidence")),
        "Sensitivity": p_select(row.get("sensitivity")),
        "As of": p_text(row.get("as_of")),
        "Archived": p_checkbox(row.get("archived")),
        "Sort": p_number(row.get("sort")),
        "App id": p_number(row.get("id")),
    }


def talk_props(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "Title": p_title(row.get("title")),
        "Venue": p_text(row.get("venue")),
        "Kind": p_select(row.get("kind")),
        "Happened": p_text(row.get("happened_on")),
        "Through": p_text(row.get("through")),
        "Times": p_number(row.get("times")),
        "Regions": p_number(row.get("regions")),
        "Link": p_url(row.get("url")),
        "Archived": p_checkbox(row.get("archived")),
        "Sort": p_number(row.get("sort")),
        "App id": p_number(row.get("id")),
    }


def education_props(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "Institution": p_title(row.get("institution")),
        "Credential": p_text(row.get("credential")),
        "Location": p_text(row.get("location")),
        "Started": p_date(_month_out(row.get("started_on"))),
        "Ended": p_date(_month_out(row.get("ended_on"))),
        "Notes": p_text(row.get("notes")),
        "Sort": p_number(row.get("sort")),
        "App id": p_number(row.get("id")),
    }


def exclusion_props(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "Phrase": p_title(row.get("phrase")),
        "Reason": p_text(row.get("reason")),
        "Active": p_checkbox(row.get("active")),
        "App id": p_number(row.get("id")),
    }


# ── Properties → rows ────────────────────────────────────────────────────────

def _num(value: Any, default: Optional[int] = None) -> Optional[int]:
    if value in (None, ""):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def role_local(p: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "title": (p.get("Title") or "").strip(), "company": (p.get("Company") or "").strip(),
        "presented_as": p.get("Presented as") or "", "location": p.get("Location") or "",
        "started_on": _month_in(p.get("Started")), "ended_on": _month_in(p.get("Ended")),
        "reported_to": p.get("Reported to") or "", "team_direct": _num(p.get("Team direct"), 0),
        "team_indirect": _num(p.get("Team indirect"), 0), "technologies": p.get("Technologies") or "",
        "scope": p.get("Scope") or "", "notes": p.get("Notes") or "",
        "archived": bool(p.get("Archived")), "sort": _num(p.get("Sort"), 0),
    }


def achievement_local(p: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "body": (p.get("Achievement") or "").strip(), "confidence": p.get("Confidence") or "documented",
        "sensitivity": p.get("Sensitivity") or "public", "as_of": (p.get("As of") or "").strip(),
        "archived": bool(p.get("Archived")), "sort": _num(p.get("Sort"), 0),
    }


def talk_local(p: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "title": (p.get("Title") or "").strip(), "venue": p.get("Venue") or "", "kind": p.get("Kind") or "talk",
        "happened_on": (p.get("Happened") or "").strip(), "through": (p.get("Through") or "").strip(),
        "times": _num(p.get("Times"), 1), "regions": _num(p.get("Regions"), 0), "url": p.get("Link") or "",
        "archived": bool(p.get("Archived")), "sort": _num(p.get("Sort"), 0),
    }


def education_local(p: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "institution": (p.get("Institution") or "").strip(), "credential": p.get("Credential") or "",
        "location": p.get("Location") or "", "started_on": _month_in(p.get("Started")),
        "ended_on": _month_in(p.get("Ended")), "notes": p.get("Notes") or "", "sort": _num(p.get("Sort"), 0),
    }


def exclusion_local(p: Dict[str, Any]) -> Dict[str, Any]:
    return {"phrase": (p.get("Phrase") or "").strip(), "reason": p.get("Reason") or "", "active": bool(p.get("Active"))}


TABLES: Dict[str, Dict[str, Any]] = {
    "roles": {"fields": repo.ROLE_FIELDS, "local": role_local, "title": "title"},
    "achievements": {"fields": repo.ACHIEVEMENT_FIELDS, "local": achievement_local, "title": "body"},
    "talks": {"fields": repo.TALK_FIELDS, "local": talk_local, "title": "title"},
    "education": {"fields": repo.EDUCATION_FIELDS, "local": education_local, "title": "institution"},
    "exclusions": {"fields": repo.EXCLUSION_FIELDS, "local": exclusion_local, "title": "phrase"},
}


# ── The sync ─────────────────────────────────────────────────────────────────

def _rows(conn: sqlite3.Connection, table: str) -> List[Dict[str, Any]]:
    return [dict(r) for r in conn.execute("SELECT * FROM {} ORDER BY id".format(table))]


def _differs(row: Dict[str, Any], values: Dict[str, Any], fields: Tuple[str, ...]) -> bool:
    cleaned = repo._clean(fields, values)
    return any(row.get(k) != v for k, v in cleaned.items())


def _props_for(table: str, row: Dict[str, Any], role_pages: Dict[int, str]) -> Dict[str, Any]:
    if table == "roles":
        return role_props(row)
    if table == "achievements":
        return achievement_props(row, role_pages.get(row.get("role_id")))
    if table == "talks":
        return talk_props(row)
    if table == "education":
        return education_props(row)
    return exclusion_props(row)


def sync(hub: notion_hub.Hub) -> Dict[str, Any]:
    """One pass over the five tables. Notion wins; counts and refusals back."""
    counts = {"pulled": 0, "imported": 0, "exported": 0, "refused": [], "trashed": 0, "deleted": 0}
    role_pages: Dict[int, str] = {}        # local role id → Notion page id
    role_of_page: Dict[str, int] = {}      # Notion page id → local role id
    # Edits made here go first; one Notion refused stays queued and its record
    # is left alone below, so Notion's older copy cannot overwrite it.
    drain(hub)
    _suspended.on = True
    try:
        for table in ORDER:
            spec = TABLES[table]
            fields: Tuple[str, ...] = spec["fields"]

            def run(client, source, table=table, spec=spec, fields=fields):
                flats = [flatten(page) for page in client.query(source)]
                conn = db.connect()
                try:
                    local_rows = {r["id"]: r for r in _rows(conn, table)}
                    tombs = {r[0] for r in conn.execute(
                        "SELECT app_id FROM notion_tombstones WHERE table_name = ?", (table,))}
                    base = {r[0] for r in conn.execute(
                        "SELECT app_id FROM notion_seen WHERE table_name = ?", (table,))}
                finally:
                    conn.close()
                seen = set()
                for flat in flats:
                    p = flat["props"]
                    app_id = _num(p.get("App id"))
                    values = spec["local"](p)
                    if not values[spec["title"]]:
                        # An empty row someone pressed Enter on, unless it is a record here whose title
                        # was cleared: that one is still in Notion, so it is not one deleted there (a
                        # role took its achievements with it). Kept as it is here, and said.
                        if app_id in local_rows:
                            seen.add(app_id)
                            if table == "roles":
                                role_pages[app_id] = flat["id"]
                                role_of_page[notion_hub.normalize_id(flat["id"])] = app_id
                            counts["refused"].append("{}: {!r} has no {} in Notion; kept as it is here".format(
                                TITLES[table], str(local_rows[app_id][spec["title"]])[:60], spec["title"]))
                        continue
                    role_id = None
                    if table == "achievements":
                        related = p.get("Role") or []
                        role_id = role_of_page.get(notion_hub.normalize_id(related[0])) if related else None
                    row = local_rows.get(app_id) if app_id is not None else None
                    if row is None and app_id is not None and app_id in tombs:
                        # Deleted here; its trash write never landed. Not new.
                        client.update_page(flat["id"], in_trash=True)
                        counts["trashed"] += 1
                        continue
                    try:
                        if row is None:
                            if table == "achievements":
                                if role_id is None:
                                    counts["refused"].append("{}: {!r} names no role the app knows".format(
                                        TITLES[table], values["body"][:60]))
                                    continue
                                new_id = repo.add_achievement(role_id, values)
                            else:
                                new_id = repo._insert(table, fields, values)
                            client.update_page(flat["id"], {"App id": p_number(new_id)})
                            seen.add(new_id)
                            counts["imported"] += 1
                            if table == "roles":
                                role_pages[new_id] = flat["id"]
                                role_of_page[notion_hub.normalize_id(flat["id"])] = new_id
                            continue
                        seen.add(row["id"])
                        if table == "roles":
                            role_pages[row["id"]] = flat["id"]
                            role_of_page[notion_hub.normalize_id(flat["id"])] = row["id"]
                        if _is_pending(table, row["id"]):
                            continue             # edited here and not yet sent: the app's copy is newer
                        changed = _differs(row, values, fields)
                        if table == "achievements" and role_id is not None and role_id != row["role_id"]:
                            conn = db.connect()
                            try:
                                conn.execute("UPDATE achievements SET role_id = ? WHERE id = ?", (role_id, row["id"]))
                                conn.commit()
                            finally:
                                conn.close()
                            changed = True
                        if changed:
                            repo._update(table, fields, row["id"], values)
                            counts["pulled"] += 1
                    except sqlite3.IntegrityError as exc:
                        counts["refused"].append("{}: {!r} — {}".format(
                            TITLES[table], values[spec["title"]][:60], exc))
                waiting = {rid for _, rid, _ in _pending(table)}
                gone_in_notion = []
                for row in local_rows.values():
                    if row["id"] in seen or row["id"] in waiting:
                        continue
                    if row["id"] in base:
                        gone_in_notion.append(row["id"])   # had a page last pass, has none now
                        continue
                    page = client.create_page(source, _props_for(table, row, role_pages))
                    counts["exported"] += 1
                    seen.add(row["id"])
                    if table == "roles" and page.get("id"):
                        role_pages[row["id"]] = page["id"]
                        role_of_page[notion_hub.normalize_id(page["id"])] = row["id"]
                keep_base = False
                if len(gone_in_notion) > max(2, len(local_rows) // 2):
                    # Most of a table vanishing at once is a moved or emptied
                    # database, not a person deleting rows; never wipe the
                    # record on that. Said, and left for the owner.
                    counts["refused"].append(
                        "{}: {} of {} rows are missing from Notion; nothing was deleted here".format(
                            TITLES[table], len(gone_in_notion), len(local_rows)))
                    keep_base = True
                else:
                    for row_id in gone_in_notion:
                        _delete_here(table, row_id)
                        counts["deleted"] += 1
                conn = db.connect()
                try:
                    if not keep_base:
                        conn.execute("DELETE FROM notion_seen WHERE table_name = ?", (table,))
                        conn.executemany("INSERT OR IGNORE INTO notion_seen (table_name, app_id) VALUES (?, ?)",
                                         [(table, rid) for rid in seen])
                    conn.commit()
                finally:
                    conn.close()

            hub.with_source(SECTION, TITLES[table], run)
    finally:
        _suspended.on = False
    return counts


def _delete_here(table: str, row_id: int) -> None:
    """A record deleted in Notion goes here too (no write-back: a pull is on).
    A role's achievements go with it, in Notion as well, as when it is deleted
    in the app."""
    conn = db.connect()
    try:
        if table == "roles":
            conn.executemany(
                "INSERT OR IGNORE INTO notion_tombstones (table_name, app_id) VALUES ('achievements', ?)",
                [(r[0],) for r in conn.execute("SELECT id FROM achievements WHERE role_id = ?", (row_id,))])
            conn.commit()
    finally:
        conn.close()
    try:
        repo._delete(table, row_id)
    except repo.NotFound:
        pass


def describe(counts: Dict[str, Any]) -> str:
    line = "Career ↔ Notion: {} pulled, {} new from Notion, {} exported".format(
        counts["pulled"], counts["imported"], counts["exported"])
    if counts.get("deleted"):
        line += ", {} deleted in Notion".format(counts["deleted"])
    if counts.get("trashed"):
        line += ", {} deleted here taken out of Notion".format(counts["trashed"])
    if counts["refused"]:
        line += "; {} refused: {}".format(len(counts["refused"]), "; ".join(counts["refused"][:5]))
    return line


def run_sync_job() -> str:
    """The scheduled half. Raises on a Notion failure or a refused row."""
    if not notion_hub.configured():
        return "Notion is not set up (NOTION_TOKEN, NOTION_SUPERAPP_PAGE), so there is nothing to sync with"
    with notion_hub.Hub() as hub:
        counts = sync(hub)
    message = describe(counts)
    log.info("career: %s", message)
    if counts["refused"]:
        raise SyncIncomplete(message)
    return message


# ── Write-back from the app's own edits ──────────────────────────────────────
#
# Every write here is queued in `notion_pending` (one row per record) and sent
# by one worker, which reads the record as it is at send time: two quick edits
# can no longer land in Notion in the wrong order, and a write that fails stays
# queued. The pull sends the queue first and leaves alone any record still in
# it, so "Notion wins" never takes an older copy over an edit made here
# (review, Nov 15 2026).

PENDING_NOTE = "career:notion-pending"
_drain_lock = threading.Lock()
_wake = threading.Event()
_worker: Optional[threading.Thread] = None
_worker_lock = threading.Lock()


def _find_page(client, source: str, app_id: int) -> Optional[str]:
    rows = list(client.query(source, filter={"property": "App id", "number": {"equals": app_id}}))
    return rows[0]["id"] if rows else None


def _send(hub: notion_hub.Hub, table: str, app_id: int, row: Optional[Dict[str, Any]]) -> None:
    """`row` None means the row was deleted here. Raises NotionError."""
    role_pages: Dict[int, str] = {}
    if row is not None and table == "achievements" and row.get("role_id") is not None:
        role_page = hub.with_source(SECTION, TITLES["roles"],
                                    lambda c, s: _find_page(c, s, row["role_id"]))
        if role_page:
            role_pages[row["role_id"]] = role_page

    page = hub.with_source(SECTION, TITLES[table], lambda c, s: _find_page(c, s, app_id))
    if row is None:
        if page:
            hub.client.update_page(page, in_trash=True)
            if table == "roles":
                _cascade(hub, page)
        return
    props = _props_for(table, row, role_pages)
    if page:
        hub.client.update_page(page, props)
    else:
        hub.with_source(SECTION, TITLES[table], lambda c, s: c.create_page(s, props))


def _cascade(hub: notion_hub.Hub, role_page: str) -> None:
    """The schema cascades a role's achievements; so does this."""
    gone = notion_hub.normalize_id(role_page)

    def run(client, source):
        for page in client.query(source):
            related = flatten(page)["props"].get("Role") or []
            if any(notion_hub.normalize_id(r) == gone for r in related):
                client.update_page(page["id"], in_trash=True)
    hub.with_source(SECTION, TITLES["achievements"], run)


def _queue(table: str, row_id: int, deleted: bool) -> None:
    conn = db.connect()
    try:
        conn.execute("INSERT INTO notion_pending (table_name, row_id) VALUES (?, ?) "
                     "ON CONFLICT(table_name, row_id) DO UPDATE SET gen = gen + 1, failed = ''",
                     (table, int(row_id)))
        if deleted:
            conn.execute("INSERT OR REPLACE INTO notion_tombstones (table_name, app_id) VALUES (?, ?)",
                         (table, int(row_id)))
            if table == "roles":
                # The schema's cascade took the role's achievements with it:
                # every one Notion had a page for and this database no longer has.
                conn.execute(
                    "INSERT OR IGNORE INTO notion_tombstones (table_name, app_id) "
                    "SELECT 'achievements', s.app_id FROM notion_seen s WHERE s.table_name = 'achievements' "
                    "AND NOT EXISTS (SELECT 1 FROM achievements a WHERE a.id = s.app_id)")
        else:
            # SQLite may reuse a deleted id; the new record is not the dead one.
            conn.execute("DELETE FROM notion_tombstones WHERE table_name = ? AND app_id = ?",
                         (table, int(row_id)))
        conn.commit()
    finally:
        conn.close()


def _pending(table: Optional[str] = None) -> List[Tuple[str, int, int]]:
    conn = db.connect()
    try:
        sql = "SELECT table_name, row_id, gen FROM notion_pending"
        args: Tuple[Any, ...] = ()
        if table:
            sql += " WHERE table_name = ?"
            args = (table,)
        return [(r[0], r[1], r[2]) for r in conn.execute(sql + " ORDER BY queued_at, rowid", args)]
    finally:
        conn.close()


def _is_pending(table: str, row_id: int) -> bool:
    return any(rid == row_id for _, rid, _ in _pending(table))


def _current(table: str, row_id: int) -> Optional[Dict[str, Any]]:
    conn = db.connect()
    try:
        found = conn.execute("SELECT * FROM {} WHERE id = ?".format(table), (row_id,)).fetchone()
        return dict(found) if found else None
    finally:
        conn.close()


def drain(hub: Optional[notion_hub.Hub] = None) -> int:
    """Send every queued write, each as the record is now. Returns how many
    are still waiting (a write Notion refused stays queued and is tried again
    at the next pass). Raises a Needs-you note while any wait."""
    with _drain_lock:
        own = hub is None
        if own:
            hub = notion_hub.Hub()
        failed: Dict[Tuple[str, int], int] = {}
        conn = db.connect()
        try:
            noted = conn.execute("SELECT 1 FROM notion_pending WHERE failed != '' LIMIT 1").fetchone() is not None
        finally:
            conn.close()
        try:
            while True:
                todo = [(t, rid, gen) for t, rid, gen in _pending() if failed.get((t, rid)) != gen]
                if not todo:
                    break
                for table, row_id, gen in todo:
                    try:
                        _send(hub, table, row_id, _current(table, row_id))
                    except NotionError as exc:
                        failed[(table, row_id)] = gen
                        log.warning("career: could not write %s %s to Notion; kept to try again: %s",
                                    table, row_id, exc)
                        conn = db.connect()
                        try:
                            conn.execute("UPDATE notion_pending SET failed = ? WHERE table_name = ? AND row_id = ?",
                                         (str(exc)[:300], table, row_id))
                            conn.commit()
                        finally:
                            conn.close()
                        continue
                    conn = db.connect()
                    try:
                        # Only the edit that was sent: a newer one stays queued.
                        conn.execute("DELETE FROM notion_pending WHERE table_name = ? AND row_id = ? AND gen = ?",
                                     (table, row_id, gen))
                        conn.commit()
                    finally:
                        conn.close()
        finally:
            if own:
                hub.close()
        waiting = len(_pending())
    if failed or noted:
        _note(waiting if failed else 0)
    return waiting


def _note(waiting: int) -> None:
    try:
        from core import sync_notes
        if waiting:
            sync_notes.note(
                PENDING_NOTE, "career", "Career edits have not reached Notion",
                "{} {} waiting. The app keeps {} and tries again at the next hourly sync; "
                "Notion's copy will not overwrite {} until then.".format(
                    waiting, "edit is" if waiting == 1 else "edits are",
                    "it" if waiting == 1 else "them", "it" if waiting == 1 else "them"),
                href="/career", level="fyi")
        else:
            sync_notes.clear(PENDING_NOTE)
    except Exception:                               # noqa: BLE001 - a note must never fail a write
        log.exception("career: could not update the Notion-pending note")


def _run_worker() -> None:
    while True:
        _wake.wait()
        _wake.clear()
        try:
            drain()
        except Exception:                           # noqa: BLE001 - the worker must outlive one bad pass
            log.exception("career: Notion write-back failed")


def _start_worker() -> None:
    global _worker
    with _worker_lock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_run_worker, name="notion-career", daemon=True)
            _worker.start()
    _wake.set()


def after_change(table: str, row_id: int, deleted: bool = False) -> None:
    """Called by `repo` after every write. Never raises; off during a pull."""
    if table not in TABLES or not notion_hub.configured() or getattr(_suspended, "on", False):
        return
    try:
        _queue(table, row_id, deleted)
    except Exception:                               # noqa: BLE001
        log.exception("career: could not queue %s %s for Notion", table, row_id)
        return
    if inline:
        drain()
        return
    _start_worker()


def install() -> None:
    """Hook the write-back into `repo`. Called from `db.boot()`. Edits still
    queued from before a restart are sent now rather than at the next pass."""
    repo.after_write = after_change
    try:
        if notion_hub.configured() and not inline and _pending():
            _start_worker()
    except Exception:                               # noqa: BLE001 - boot must not fail on this
        log.exception("career: could not check the Notion queue at boot")


def enabled() -> bool:
    import os

    raw = (os.environ.get("CAREER_NOTION_SYNC_ENABLED") or "").strip().lower()
    return raw in ("1", "true", "yes", "on") if raw else True
