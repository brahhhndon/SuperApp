"""Reads and writes against career.db.

Two things worth knowing before reading further.

**`profile()` is one query per table, not one per row.** Kitchen's
`list_recipes` was 241 queries for 40 recipes before it was fixed, because it
looped over parents and asked for each one's children. The shape here is the
fixed shape from the start: six flat selects, then stitched in Python. There
are only ever a few dozen rows, so this is about not building the habit rather
than about speed.

**Writes take a whitelist of columns.** Every update below is built from a
fixed tuple of field names, not from whatever keys the request body happened to
carry. A request that names `id`, or `archived` on a table where the caller has
no business setting it, changes nothing rather than being trusted.
"""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, Iterable, List, Optional

from apps.career import db

# What a client may set, per table. Anything else in a request body is ignored.
PROFILE_FIELDS = ("full_name", "email", "phone", "location", "linkedin")
ROLE_FIELDS = ("company", "title", "presented_as", "location", "started_on",
               "ended_on", "archived", "notes", "sort",
               "reported_to", "team_direct", "team_indirect", "technologies", "scope")
ACHIEVEMENT_FIELDS = ("body", "confidence", "sensitivity", "as_of", "archived", "sort")
TALK_FIELDS = ("title", "venue", "kind", "happened_on", "through", "times",
               "regions", "url", "archived", "sort", "transcript")
EDUCATION_FIELDS = ("institution", "credential", "location", "started_on",
                    "ended_on", "notes", "sort")
EXCLUSION_FIELDS = ("phrase", "reason", "active")
DOCUMENT_FIELDS = ("company", "role_title", "sent_at", "template")
NOTE_FIELDS = ("body", "role_id")


class NotFound(LookupError):
    """No row with that id. A 404, not a 500."""


class MarkedSent(Exception):
    """A document that went out is the record of what was said: a 409, never deleted."""


def after_write(table: str, row_id: int, deleted: bool = False) -> None:
    """Called after every insert, update and delete below, with the table and
    the row. A no-op until `apps.career.notion_sync.install()` replaces it at
    boot: that is how an edit made here reaches Notion first. Kept as a module
    attribute rather than an import so this file knows nothing about Notion."""


def _rows(conn: sqlite3.Connection, sql: str, args=()) -> List[Dict[str, Any]]:
    return [dict(row) for row in conn.execute(sql, args)]


def _talks_without_bodies(talks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Talks with their transcripts replaced by a length.

    `profile()` is re-fetched after every edit anywhere in the app — accepting
    one note re-reads the whole record. An hour of speaking is thirty to sixty
    thousand characters, so thirty talks with transcripts is a megabyte and a
    half on a payload that already moves on a phone. The list view has no use
    for the text; it wants to know whether there is one.

    `transcript_chars` rather than a bare boolean because "8,000 characters" and
    "60 characters" are different states, and one of them is a paste that went
    wrong.

    The text is not gone — `talk_transcript()` reads it, one row, when a person
    opens that row.
    """
    out = []
    for talk in talks:
        body = talk.pop("transcript", "") or ""
        talk["transcript_chars"] = len(body)
        out.append(talk)
    return out


def _clean(fields, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Only the named fields, only if present. Booleans arrive from JSON as
    `true`/`false` and have to reach SQLite as 1/0 — the schema's
    `CHECK (archived IN (0,1))` refuses a Python bool's text form."""
    out = {}
    for name in fields:
        if name not in payload:
            continue
        value = payload[name]
        if name in ("archived", "active"):
            value = 1 if value else 0
        elif name == "times":
            # Its own branch because the zero default is wrong here: the schema
            # requires at least one appearance, so an emptied field means "a
            # one-off" rather than "none", and `int("" or 0)` would make
            # clearing the box a 400 about a CHECK constraint.
            try:
                value = max(1, int(value or 1))
            except (TypeError, ValueError):
                value = 1
        elif name in ("sort", "regions", "weight", "team_direct", "team_indirect"):
            value = int(value or 0)
        elif value is None:
            value = ""
        out[name] = value
    return out


# ── read ─────────────────────────────────────────────────────────────────────


def profile() -> Dict[str, Any]:
    """Everything the editor needs, in six queries."""
    conn = db.connect()
    try:
        identity = conn.execute("SELECT * FROM profile WHERE id = 1").fetchone()
        roles = _rows(conn, "SELECT * FROM roles ORDER BY sort, started_on DESC")
        achievements = _rows(
            conn, "SELECT * FROM achievements ORDER BY role_id, sort, id"
        )
        tags = _rows(conn, "SELECT * FROM achievement_targets")

        by_achievement: Dict[int, Dict[str, int]] = {}
        for tag in tags:
            by_achievement.setdefault(tag["achievement_id"], {})[tag["target_key"]] = tag["weight"]

        by_role: Dict[int, List[Dict[str, Any]]] = {}
        for row in achievements:
            row["targets"] = by_achievement.get(row["id"], {})
            by_role.setdefault(row["role_id"], []).append(row)

        for role in roles:
            role["achievements"] = by_role.get(role["id"], [])

        return {
            "profile": dict(identity) if identity else None,
            "targets": _rows(conn, "SELECT * FROM targets ORDER BY sort"),
            "summaries": _rows(conn, "SELECT * FROM summaries ORDER BY target_key IS NOT NULL, target_key"),
            "roles": roles,
            "talks": _talks_without_bodies(
            _rows(conn, "SELECT * FROM talks ORDER BY archived, sort, happened_on DESC")),
            "education": _rows(conn, "SELECT * FROM education ORDER BY sort"),
            "exclusions": _rows(conn, "SELECT * FROM exclusions ORDER BY phrase"),
        }
    finally:
        conn.close()


def stats() -> Dict[str, int]:
    """Small counts for the section header, and a number healthz can use."""
    conn = db.connect()
    try:
        one = lambda sql: conn.execute(sql).fetchone()[0]  # noqa: E731
        return {
            "roles": one("SELECT COUNT(*) FROM roles WHERE archived = 0"),
            "archived_roles": one("SELECT COUNT(*) FROM roles WHERE archived = 1"),
            "achievements": one("SELECT COUNT(*) FROM achievements WHERE archived = 0"),
            # The two counts the anti-hallucination design turns on: claims that
            # may not lead, and claims carrying a date that can go stale.
            #
            # Both filter archived, like `achievements` above. Without that the
            # header could read "30 achievements, 4 unverified" while only three
            # of the four are among the thirty — a number that does not add up
            # is worse than no number.
            "unverified": one(
                "SELECT COUNT(*) FROM achievements "
                "WHERE archived = 0 AND confidence != 'documented'"),
            "dated": one(
                "SELECT COUNT(*) FROM achievements WHERE archived = 0 AND as_of != ''"),
            "talks": one("SELECT COUNT(*) FROM talks WHERE archived = 0"),
            "exclusions": one("SELECT COUNT(*) FROM exclusions WHERE active = 1"),
            # A review queue nobody can see from the front page is a review
            # queue nobody finishes. This is the only number here that is a
            # backlog rather than a description of the record.
            "to_review": one(
                "SELECT COUNT(*) FROM import_claims WHERE status = 'pending'"),
        }
    finally:
        conn.close()


# ── write ────────────────────────────────────────────────────────────────────


def save_profile(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Upsert the single identity row."""
    fields = _clean(PROFILE_FIELDS, payload)
    conn = db.connect()
    try:
        exists = conn.execute("SELECT 1 FROM profile WHERE id = 1").fetchone()
        if exists and fields:
            assignments = ", ".join("{} = ?".format(name) for name in fields)
            conn.execute(
                "UPDATE profile SET {}, updated_at = datetime('now') WHERE id = 1".format(assignments),
                tuple(fields.values()),
            )
        elif not exists:
            fields.setdefault("full_name", "")
            names = ", ".join(fields)
            holes = ", ".join("?" for _ in fields)
            conn.execute(
                "INSERT INTO profile (id, {}) VALUES (1, {})".format(names, holes),
                tuple(fields.values()),
            )
        conn.commit()
        row = conn.execute("SELECT * FROM profile WHERE id = 1").fetchone()
        return dict(row) if row else {}
    finally:
        conn.close()


def _insert(table: str, fields, payload: Dict[str, Any]) -> int:
    values = _clean(fields, payload)
    if not values:
        raise ValueError("nothing to insert")
    conn = db.connect()
    try:
        names = ", ".join(values)
        holes = ", ".join("?" for _ in values)
        cursor = conn.execute(
            "INSERT INTO {} ({}) VALUES ({})".format(table, names, holes),
            tuple(values.values()),
        )
        conn.commit()
    finally:
        conn.close()
    after_write(table, cursor.lastrowid)
    return cursor.lastrowid


def _update(table: str, fields, row_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
    values = _clean(fields, payload)
    conn = db.connect()
    try:
        if not conn.execute("SELECT 1 FROM {} WHERE id = ?".format(table), (row_id,)).fetchone():
            raise NotFound("{} {} does not exist".format(table, row_id))
        if values:
            assignments = ", ".join("{} = ?".format(name) for name in values)
            cursor = conn.execute(
                "UPDATE {} SET {} WHERE id = ?".format(table, assignments),
                tuple(values.values()) + (row_id,),
            )
            conn.commit()
            if cursor.rowcount == 0:      # removed since the look above, on another device
                raise NotFound("{} {} does not exist".format(table, row_id))
        row = dict(conn.execute("SELECT * FROM {} WHERE id = ?".format(table), (row_id,)).fetchone())
    finally:
        conn.close()
    if values:
        after_write(table, row_id)
    return row


def _delete(table: str, row_id: int) -> None:
    conn = db.connect()
    try:
        cursor = conn.execute("DELETE FROM {} WHERE id = ?".format(table), (row_id,))
        conn.commit()
        if cursor.rowcount == 0:
            raise NotFound("{} {} does not exist".format(table, row_id))
    finally:
        conn.close()
    after_write(table, row_id, deleted=True)


def add_role(payload):    return _insert("roles", ROLE_FIELDS, payload)
def edit_role(i, p):      return _update("roles", ROLE_FIELDS, i, p)
def drop_role(i):         return _delete("roles", i)

def edit_achievement(i, p): return _update("achievements", ACHIEVEMENT_FIELDS, i, p)
def drop_achievement(i):    return _delete("achievements", i)

def add_talk(payload):    return _insert("talks", TALK_FIELDS, payload)
def edit_talk(i, p):      return _update("talks", TALK_FIELDS, i, p)
def drop_talk(i):         return _delete("talks", i)

def add_education(p):     return _insert("education", EDUCATION_FIELDS, p)
def edit_education(i, p): return _update("education", EDUCATION_FIELDS, i, p)
def drop_education(i):    return _delete("education", i)

def add_exclusion(p):     return _insert("exclusions", EXCLUSION_FIELDS, p)
def edit_exclusion(i, p): return _update("exclusions", EXCLUSION_FIELDS, i, p)
def drop_exclusion(i):    return _delete("exclusions", i)


def add_achievement(role_id: int, payload: Dict[str, Any]) -> int:
    """An achievement always belongs to a role, so the parent is a path
    segment rather than a body field a client could get wrong."""
    values = _clean(ACHIEVEMENT_FIELDS, payload)
    values["role_id"] = role_id
    conn = db.connect()
    try:
        if not conn.execute("SELECT 1 FROM roles WHERE id = ?", (role_id,)).fetchone():
            raise NotFound("role {} does not exist".format(role_id))
        names = ", ".join(values)
        holes = ", ".join("?" for _ in values)
        cursor = conn.execute(
            "INSERT INTO achievements ({}) VALUES ({})".format(names, holes),
            tuple(values.values()),
        )
        conn.commit()
    finally:
        conn.close()
    after_write("achievements", cursor.lastrowid)
    return cursor.lastrowid


def set_targets(achievement_id: int, targets: Dict[str, int]) -> Dict[str, int]:
    """Replace an achievement's tags wholesale.

    Replace rather than merge: the editor sends the full set it is showing, and
    a merge would make un-ticking a target impossible without a second verb.
    """
    conn = db.connect()
    try:
        if not conn.execute("SELECT 1 FROM achievements WHERE id = ?", (achievement_id,)).fetchone():
            raise NotFound("achievement {} does not exist".format(achievement_id))
        known = {row[0] for row in conn.execute("SELECT key FROM targets")}
        unknown = sorted(set(targets) - known)
        if unknown:
            raise ValueError("unknown target(s): {}".format(", ".join(unknown)))

        conn.execute("DELETE FROM achievement_targets WHERE achievement_id = ?", (achievement_id,))
        for key, weight in targets.items():
            conn.execute(
                "INSERT INTO achievement_targets (achievement_id, target_key, weight) VALUES (?, ?, ?)",
                (achievement_id, key, int(weight or 0)),
            )
        conn.commit()
        return dict(
            conn.execute(
                "SELECT target_key, weight FROM achievement_targets WHERE achievement_id = ?",
                (achievement_id,),
            )
        )
    finally:
        conn.close()


def set_summary(target_key: Optional[str], body: str) -> Dict[str, Any]:
    """One summary per target, plus one untargeted default.

    An empty body deletes rather than storing a blank: the renderer's question
    is "is there a summary for this target", and a row containing "" answers
    yes and then prints nothing.
    """
    conn = db.connect()
    try:
        if target_key is not None:
            known = {row[0] for row in conn.execute("SELECT key FROM targets")}
            if target_key not in known:
                raise ValueError("unknown target: {}".format(target_key))

        where = "target_key IS NULL" if target_key is None else "target_key = ?"
        args = () if target_key is None else (target_key,)

        if not (body or "").strip():
            conn.execute("DELETE FROM summaries WHERE " + where, args)
            conn.commit()
            return {}

        existing = conn.execute("SELECT id FROM summaries WHERE " + where, args).fetchone()
        if existing:
            conn.execute("UPDATE summaries SET body = ? WHERE id = ?", (body, existing["id"]))
        else:
            conn.execute(
                "INSERT INTO summaries (target_key, body) VALUES (?, ?)", (target_key, body)
            )
        conn.commit()
        return dict(conn.execute("SELECT * FROM summaries WHERE " + where, args).fetchone())
    finally:
        conn.close()


# ── documents ────────────────────────────────────────────────────────────────


def save_document(document: Dict[str, Any], meta: Dict[str, Any], problems: List[Any]) -> int:
    """Store a generated document exactly as it was verified.

    `content` is the assembled JSON rather than a set of references, because
    re-rendering from today's rows would quietly change what you believe you
    sent. A document is a record of a claim made on a date.

    Stored even when it failed verification. Seeing why is more useful than
    losing it, and `verified` says which it was.
    """
    import json

    conn = db.connect()
    try:
        cursor = conn.execute(
            "INSERT INTO documents (kind, target_key, company, role_title, job_text, "
            "content, provider, verified, problems, template) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                document.get("kind") or "resume",
                document.get("target") or None,
                (meta.get("company") or "")[:200],
                (meta.get("role_title") or "")[:200],
                (meta.get("job_text") or "")[:20000],
                json.dumps(document),
                meta.get("provider") or "",
                0 if problems else 1,
                json.dumps(problems),
                meta.get("template") or "classic",
            ),
        )
        document_id = cursor.lastrowid
        for position, bullet in enumerate(document.get("bullets") or []):
            achievement_id = bullet.get("achievement_id")
            if achievement_id is None:
                continue
            conn.execute(
                "INSERT OR IGNORE INTO document_achievements "
                "(document_id, achievement_id, position) VALUES (?, ?, ?)",
                (document_id, int(achievement_id), position),
            )
        conn.commit()
        return document_id
    finally:
        conn.close()


def list_documents(limit: int = 50) -> List[Dict[str, Any]]:
    """Recent documents, without their content — a list view does not need it
    and the job text alone can be twenty thousand characters."""
    conn = db.connect()
    try:
        return _rows(
            conn,
            "SELECT id, kind, target_key, company, role_title, provider, verified, "
            "sent_at, template, created_at "
            "FROM documents ORDER BY created_at DESC, id DESC LIMIT ?",
            (int(limit),),
        )
    finally:
        conn.close()


def read_document(document_id: int) -> Dict[str, Any]:
    import json

    conn = db.connect()
    try:
        row = conn.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()
        if row is None:
            raise NotFound("document {} does not exist".format(document_id))
        out = dict(row)
        out["content"] = json.loads(out["content"] or "{}")
        out["problems"] = json.loads(out["problems"] or "[]")
        return out
    finally:
        conn.close()


def documents_citing(achievement_id: int) -> List[Dict[str, Any]]:
    """Which already-generated documents asserted this claim.

    The question this exists for: you correct a figure, and want to know which
    of the résumés you have already sent said the old number. That is why
    `document_achievements` carries a bare id with no foreign key — the record
    has to survive the row being edited or deleted.
    """
    conn = db.connect()
    try:
        return _rows(
            conn,
            "SELECT d.id, d.company, d.role_title, d.created_at, d.sent_at "
            "FROM documents d JOIN document_achievements da ON da.document_id = d.id "
            "WHERE da.achievement_id = ? ORDER BY d.created_at DESC",
            (int(achievement_id),),
        )
    finally:
        conn.close()


def edit_document(i, p):  return _update("documents", DOCUMENT_FIELDS, i, p)


def drop_document(document_id: int) -> None:
    """Delete one that never went out. The date is part of the delete itself, not a look
    before it: the screen asking may hold a list from before another device marked it sent."""
    conn = db.connect()
    try:
        cursor = conn.execute(
            "DELETE FROM documents WHERE id = ? AND COALESCE(sent_at, '') = ''", (document_id,))
        conn.commit()
        if cursor.rowcount == 0:
            if conn.execute("SELECT 1 FROM documents WHERE id = ?", (document_id,)).fetchone():
                raise MarkedSent("This résumé is marked sent, so it can’t be removed: it is the record of what went out.")
            raise NotFound("documents {} does not exist".format(document_id))
    finally:
        conn.close()
    after_write("documents", document_id, deleted=True)


# ── notes and questions ──────────────────────────────────────────────────────


def add_note(payload: Dict[str, Any], words_from: str = "") -> int:
    """Capture something before it is worth shaping.

    Deliberately permissive: a capture box that demands a company, a date and
    an evidence level is a capture box nobody uses.

    `words_from` is the caller's to say, never the payload's: "document" for a
    sentence the model wrote out of one.
    """
    values = _clean(NOTE_FIELDS, payload)
    if not (values.get("body") or "").strip():
        raise ValueError("a note needs something in it")
    conn = db.connect()
    try:
        cursor = conn.execute(
            "INSERT INTO notes (body, role_id, question_id, words_from) VALUES (?, ?, ?, ?)",
            (values["body"].strip(), values.get("role_id") or None,
             payload.get("question_id") or None, words_from),
        )
        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()


def list_notes(include_promoted: bool = False) -> List[Dict[str, Any]]:
    conn = db.connect()
    try:
        sql = "SELECT * FROM notes"
        if not include_promoted:
            sql += " WHERE promoted_to = ''"
        return _rows(conn, sql + " ORDER BY created_at DESC, id DESC")
    finally:
        conn.close()


def drop_note(i):
    return _delete("notes", i)


def promote_note(note_id: int, role_id: int, body: str, origin: str = "accepted",
                 payload: Optional[Dict[str, Any]] = None) -> int:
    """Turn a note into an achievement, stored exactly as given.

    `body` is what the caller shows the user and what gets written — the same
    string, not a regeneration. That is the whole of "accepted as written", and
    it is why this takes text rather than re-running the writer.

    The note is marked rather than deleted: the original wording survives
    whatever it became, which is the difference between a note and a draft.
    """
    if not (body or "").strip():
        raise ValueError("an achievement needs something in it")

    conn = db.connect()
    try:
        if not conn.execute("SELECT 1 FROM roles WHERE id = ?", (role_id,)).fetchone():
            raise NotFound("role {} does not exist".format(role_id))
        if not conn.execute("SELECT 1 FROM notes WHERE id = ?", (note_id,)).fetchone():
            raise NotFound("note {} does not exist".format(note_id))

        extra = _clean(ACHIEVEMENT_FIELDS, payload or {})
        extra.pop("body", None)
        # A note is something somebody remembered, whoever worded the sentence.
        # Left out, the schema's default said "documented", which is the word
        # that lets a claim lead a résumé.
        extra.setdefault("confidence", "remembered")
        columns = ["role_id", "body", "origin"] + list(extra)
        cursor = conn.execute(
            "INSERT INTO achievements ({}) VALUES ({})".format(
                ", ".join(columns), ", ".join("?" for _ in columns)),
            tuple([role_id, body.strip(), origin] + list(extra.values())),
        )
        achievement_id = cursor.lastrowid
        # Appended, not replaced. One note can legitimately become two
        # bullets, and overwriting loses the link to the first — which is the
        # whole reason the note is kept rather than deleted.
        previous = conn.execute(
            "SELECT promoted_to FROM notes WHERE id = ?", (note_id,)).fetchone()[0]
        marker = "achievements:{}".format(achievement_id)
        conn.execute(
            "UPDATE notes SET promoted_to = ? WHERE id = ?",
            (",".join(filter(None, [previous, marker])), note_id))
        conn.commit()
    finally:
        conn.close()
    after_write("achievements", achievement_id)
    return achievement_id


def list_questions(status: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = db.connect()
    try:
        if status:
            return _rows(conn, "SELECT * FROM questions WHERE status = ? "
                               "ORDER BY created_at DESC, id DESC", (status,))
        return _rows(conn, "SELECT * FROM questions ORDER BY created_at DESC, id DESC")
    finally:
        conn.close()


def record_questions(gaps: List[Dict[str, Any]], limit: int = 5) -> List[Dict[str, Any]]:
    """Persist gaps as open questions, skipping any already open or dismissed.

    `INSERT OR IGNORE` leans on the partial unique index rather than checking
    first: two tabs open on the coach screen would otherwise race, and the
    index is the only thing that can settle it.
    """
    conn = db.connect()
    try:
        for gap in gaps:
            conn.execute(
                "INSERT OR IGNORE INTO questions "
                "(gap, body, role_id, achievement_id, target_key, severity) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                # `gap_key`, not `code`: one code covers nine facets, and the
                # unique index would collapse them into one question per role.
                (gap.get("gap_key") or gap["code"], gap["question"], gap.get("role_id"),
                 gap.get("achievement_id"), gap.get("target_key"),
                 int(gap.get("severity") or 0)),
            )
        conn.commit()
        # By rank, and only as many as were asked for. Returning every open
        # question meant the list grew by five on every visit — five became
        # twenty-five in five page loads — and "three things worth ten minutes"
        # became a backlog.
        return _rows(conn, "SELECT * FROM questions WHERE status = 'open' "
                           "ORDER BY severity DESC, created_at DESC, id DESC LIMIT ?",
                     (int(limit),))
    finally:
        conn.close()


def close_question(question_id: int, status: str) -> Dict[str, Any]:
    if status not in ("answered", "dismissed", "resolved"):
        raise ValueError(
            "a question is answered, dismissed or resolved, not {!r}".format(status))
    conn = db.connect()
    try:
        cursor = conn.execute(
            "UPDATE questions SET status = ?, closed_at = datetime('now') WHERE id = ?",
            (status, question_id))
        conn.commit()
        if cursor.rowcount == 0:
            raise NotFound("question {} does not exist".format(question_id))
        return dict(conn.execute("SELECT * FROM questions WHERE id = ?", (question_id,)).fetchone())
    finally:
        conn.close()


def open_question_count() -> int:
    """How many are already waiting.

    Generation tops the pool up to a target rather than adding a fresh batch
    each time. Adding is what made five visits produce twenty-five questions;
    topping up keeps the number of things being asked at the number a person
    will actually look at.
    """
    conn = db.connect()
    try:
        return conn.execute(
            "SELECT COUNT(*) FROM questions WHERE status = 'open'").fetchone()[0]
    finally:
        conn.close()


def resolve_stale_questions(live: Iterable[tuple]) -> int:
    """Close open questions the record no longer raises.

    A question is a persisted view of a gap, and the gap is the truth. Edit a
    bullet to say what changed and "what happened because of it?" is answered
    by the record; delete the bullet and the question is about nothing. Neither
    closed anything, so the question stayed open quoting text that no longer
    existed and holding one of the five slots the screen shows — forever.

    `live` is the keys `find` currently produces. Anything open and not in it
    has been overtaken by events.
    """
    wanted = {
        (str(g), r if r is not None else -1,
         a if a is not None else -1, t if t is not None else "")
        for g, r, a, t in live
    }
    conn = db.connect()
    try:
        rows = _rows(conn, "SELECT id, gap, role_id, achievement_id, target_key "
                           "FROM questions WHERE status = 'open'")
        stale = [
            row["id"] for row in rows
            if (row["gap"],
                row["role_id"] if row["role_id"] is not None else -1,
                row["achievement_id"] if row["achievement_id"] is not None else -1,
                row["target_key"] or "") not in wanted
        ]
        for question_id in stale:
            conn.execute(
                "UPDATE questions SET status = 'resolved', closed_at = datetime('now') "
                "WHERE id = ?", (question_id,))
        conn.commit()
        return len(stale)
    finally:
        conn.close()


# ── Ordering ─────────────────────────────────────────────────────────────────


def _reorder(table: str, ids: List[int], where: str = "", args: tuple = ()) -> int:
    """Assign 0..n-1 to the given rows, in the order given.

    One call rather than a PUT per row. Moving one bullet in a list of five
    renumbers all five, and five requests for one drag is both slow and a
    half-applied order away from nonsense if the third fails.

    Renumbering from zero rather than swapping two values on purpose: the
    import left `sort` at whatever index each row happened to have, several
    rows share a value, and swapping two equal numbers moves nothing. Assigning
    positions makes the stored order match the shown order exactly, whatever it
    was before.

    `table` is never taken from a request — the two callers below pass a
    literal, and there is no third.
    """
    if not ids:
        return 0
    conn = db.connect()
    try:
        live = {
            row[0]: row[1] for row in conn.execute(
                "SELECT id, sort FROM {}{}".format(table, (" WHERE " + where) if where else ""), args)
        }
        unknown = [i for i in ids if int(i) not in live]
        if unknown:
            raise NotFound("{} do not belong here: {}".format(table, unknown))

        for position, row_id in enumerate(ids):
            conn.execute(
                "UPDATE {} SET sort = ? WHERE id = ?".format(table), (position, int(row_id)))
        conn.commit()
    finally:
        conn.close()
    # Notion keeps the order too: unsent, the next sync put its old one back.
    for position, row_id in enumerate(ids):
        if live[int(row_id)] != position:
            after_write(table, int(row_id))
    return len(ids)


def reorder_achievements(role_id: int, ids: List[int]) -> int:
    """Order the claims under one role. Ids must all belong to it — otherwise
    a stale editor could renumber someone else's role."""
    return _reorder("achievements", ids, "role_id = ?", (int(role_id),))


def reorder_talks(ids: List[int]) -> int:
    """Order the speaking list, which is the order it appears on a résumé:
    `profile()` reads talks by sort and the renderer prints them as given."""
    return _reorder("talks", ids)


def talk_transcript(talk_id: int) -> str:
    """One transcript, read on demand.

    Its own function rather than a field on `profile()` — see
    `_talks_without_bodies` for why the list view does not carry these.
    """
    conn = db.connect()
    try:
        row = conn.execute(
            "SELECT transcript FROM talks WHERE id = ?", (int(talk_id),)).fetchone()
        if row is None:
            raise NotFound("no talk {}".format(talk_id))
        return row[0] or ""
    finally:
        conn.close()


# ── comparing an old document against the record ─────────────────────────────


def save_comparison(label: str, body: str, rows: List[Dict[str, Any]]) -> int:
    """Store a run and every comparison in it, in one transaction.

    All or nothing: a half-written review is one where the missing rows look
    like rows the comparison did not find, which is the one thing this must
    never say wrongly.
    """
    conn = db.connect()
    try:
        cursor = conn.execute(
            "INSERT INTO imports (label, body) VALUES (?, ?)",
            ((label or "").strip(), body or ""))
        import_id = cursor.lastrowid
        for position, row in enumerate(rows):
            conn.execute(
                "INSERT INTO import_claims "
                "(import_id, text, verdict, matched_id, matched_body, score, sort) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (import_id, row["text"], row["verdict"], row.get("matched_id"),
                 row.get("matched_body") or "", int(row.get("score") or 0), position))
        conn.commit()
        return import_id
    finally:
        conn.close()


def list_imports() -> List[Dict[str, Any]]:
    """Every run, with how much of each is still to review.

    The counts are the point of the list — "2019 résumé, 9 of 24 left" is what
    tells you where to pick up. Computed in one grouped query rather than a
    count per row, which is the N+1 this repo's profile() was written to avoid.
    """
    conn = db.connect()
    try:
        return _rows(conn, """
            SELECT i.id, i.label, i.created_at,
                   COUNT(c.id) AS claims,
                   SUM(c.status = 'pending')   AS pending,
                   SUM(c.status = 'accepted')  AS accepted,
                   SUM(c.verdict = 'conflict' AND c.status = 'pending') AS conflicts
            FROM imports i LEFT JOIN import_claims c ON c.import_id = i.id
            GROUP BY i.id ORDER BY i.created_at DESC, i.id DESC
        """)
    finally:
        conn.close()


def read_import(import_id: int, status: str = "") -> Dict[str, Any]:
    """One run and its comparisons, most interesting first."""
    conn = db.connect()
    try:
        row = conn.execute("SELECT * FROM imports WHERE id = ?", (int(import_id),)).fetchone()
        if row is None:
            raise NotFound("no comparison {}".format(import_id))
        sql = ("SELECT * FROM import_claims WHERE import_id = ? "
               "{} ORDER BY sort, id")
        args: tuple = (int(import_id),)
        if status:
            sql = sql.format("AND status = ?")
            args = args + (status,)
        else:
            sql = sql.format("")
        out = dict(row)
        out["claims"] = _rows(conn, sql, args)
        return out
    finally:
        conn.close()


def set_claim_status(claim_id: int, status: str) -> Dict[str, Any]:
    """Mark one comparison reviewed. Never touches `text` — what the paper said
    is not editable, only what you decided about it.

    `promoted_to` stays through a reopen: the claim it wrote is still in the
    record, and forgetting that made accepting again add it a second time."""
    if status not in ("pending", "accepted", "dismissed"):
        raise ValueError("unknown status: {}".format(status))
    conn = db.connect()
    try:
        cursor = conn.execute(
            "UPDATE import_claims SET status = ? WHERE id = ?", (status, int(claim_id)))
        if cursor.rowcount == 0:
            raise NotFound("no comparison row {}".format(claim_id))
        conn.commit()
        kept = conn.execute("SELECT promoted_to FROM import_claims WHERE id = ?", (int(claim_id),)).fetchone()
        return {"id": claim_id, "status": status, "promoted_to": kept[0]}
    finally:
        conn.close()


def accept_comparison(claim_id: int, body: str,
                      role_id: Optional[int] = None,
                      replace_id: Optional[int] = None) -> Dict[str, Any]:
    """Take one comparison into the record, as written.

    Two ways in, because there are two kinds of thing to accept:

      * **`role_id`** — the line said something the record does not. It becomes
        a new claim under that role.
      * **`replace_id`** — the line said the same thing with a different figure,
        and the older document is the one that is right. It overwrites the body
        of the claim it matched, as long as that claim still says what the
        comparison showed: one edited, or replaced, since is not overwritten.

    A row accepted once and reopened already has its claim. Accepting it again
    may correct that claim (`replace_id`), and adds a second only once the
    first has been removed from the record.

    `body` is what the caller showed you, written unchanged. The comparison's
    own `text` is never edited: what the paper said is a fact about the paper.

    One transaction, so a claim can never be written without the review row
    being marked — which would leave it pending and offer to add it again.
    """
    body = (body or "").strip()
    if not body:
        raise ValueError("a claim needs something in it")
    if bool(role_id) == bool(replace_id):
        raise ValueError("accept into a role, or over an existing claim — not both")

    conn = db.connect()
    try:
        claim = conn.execute(
            "SELECT matched_id, matched_body, promoted_to FROM import_claims WHERE id = ?",
            (int(claim_id),)).fetchone()
        if claim is None:
            raise NotFound("no comparison row {}".format(claim_id))
        made = claim["promoted_to"].partition(":")[2]
        made_id = int(made) if made.isdigit() else None
        if role_id and made_id and conn.execute(
                "SELECT 1 FROM achievements WHERE id = ?", (made_id,)).fetchone():
            raise ValueError("this line is already in your record — update that claim, or remove it first")

        if replace_id:
            current = conn.execute("SELECT body FROM achievements WHERE id = ?", (int(replace_id),)).fetchone()
            if current is None:
                raise NotFound("achievement {} does not exist".format(replace_id))
            if made_id != int(replace_id) and claim["matched_id"] == int(replace_id) and claim["matched_body"].strip() != current["body"].strip():
                raise ValueError("the claim this matched has changed since the comparison, so nothing was replaced. "
                                 "Compare the document again to see what it says now")
            conn.execute("UPDATE achievements SET body = ? WHERE id = ?", (body, int(replace_id)))
            achievement_id = int(replace_id)
        else:
            if not conn.execute(
                    "SELECT 1 FROM roles WHERE id = ?", (int(role_id),)).fetchone():
                raise NotFound("role {} does not exist".format(role_id))
            cursor = conn.execute(
                "INSERT INTO achievements (role_id, body, origin) VALUES (?, ?, 'imported')",
                (int(role_id), body))
            achievement_id = cursor.lastrowid

        conn.execute(
            "UPDATE import_claims SET status = 'accepted', promoted_to = ? WHERE id = ?",
            ("achievements:{}".format(achievement_id), int(claim_id)))
        conn.commit()
    finally:
        conn.close()
    after_write("achievements", achievement_id)
    return {"id": claim_id, "achievement_id": achievement_id, "status": "accepted"}


def drop_import(import_id: int) -> None:
    _delete("imports", import_id)
