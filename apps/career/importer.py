"""One-time import of career history from a JSON file.

Why this exists rather than a seed file in the repository: the history is
personal, and the decision was that it lives in `career.db` and is edited in
the app — never in git. So the schema ships empty and the first boot looks for
a file on the persisted volume, imports it, and renames it out of the way.

The shape of the operation matters more than the parsing:

  * **Only into an empty database.** A partial import on top of existing rows
    would duplicate a career rather than restore one, and there is no key that
    would make it idempotent — two roles at the same company with the same
    title are a promotion, not a duplicate.
  * **All or nothing.** A file that fails halfway leaves a résumé missing four
    years, which reads as complete and is not. The whole import is one
    transaction.
  * **Renamed, not deleted.** After a successful import the file becomes
    `<name>.imported`, so a second boot does not re-run it and the operator can
    still see what was loaded. Deleting someone's only copy of their history to
    save a rename is not a trade worth making.

Validation is deliberately thin here. The schema already refuses an impossible
month, an unknown confidence level and an orphan role, and duplicating those
rules in Python is how the two drift apart. What this adds is the context
SQLite cannot give: *which* role, *which* achievement, and what the file said.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
from typing import Any, Dict, Iterable

log = logging.getLogger("career.importer")

SUPPORTED_VERSION = 1

# Every key a file may carry, by where it appears. The importer knew only the
# first migration's columns and dropped the rest without a word, so a file that
# held team sizes and talk dates imported "successfully" without them. A key
# not here is refused by name; a table column not here fails a test
# (`test_importer.TestNoColumnIsLeftBehind`). A key starting with "_" is a
# comment.
KEYS = {
    "file": ("version", "profile", "summaries", "roles", "talks", "education", "exclusions"),
    "profile": ("full_name", "email", "phone", "location", "linkedin"),
    "summaries": ("target_key", "body", "archived"),
    "roles": ("company", "title", "presented_as", "location", "started_on", "ended_on",
              "archived", "notes", "sort", "reported_to", "team_direct", "team_indirect",
              "technologies", "scope", "achievements"),
    "achievements": ("body", "confidence", "sensitivity", "as_of", "archived", "sort",
                     "origin", "targets"),
    "talks": ("title", "venue", "kind", "happened_on", "through", "times", "regions", "url",
              "archived", "sort", "transcript"),
    "education": ("institution", "credential", "location", "started_on", "ended_on", "notes", "sort"),
    "exclusions": ("phrase", "reason", "active"),
}
ORIGINS = ("imported", "typed", "answered", "accepted")


class ImportError_(RuntimeError):
    """A file that cannot be imported. Named with a trailing underscore so it
    does not shadow the builtin `ImportError`, which would be a genuinely
    confusing thing to raise from a module called `importer`."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ImportError_(message)


def _text(row: Dict[str, Any], key: str, where: str, required: bool = False) -> str:
    value = row.get(key)
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ImportError_("{}: {} must be text, got {}".format(where, key, type(value).__name__))
    if required and not value.strip():
        raise ImportError_("{}: {} is required".format(where, key))
    return value


def _known(row: Dict[str, Any], table: str, where: str) -> None:
    unknown = sorted(k for k in row if k not in KEYS[table] and not k.startswith("_"))
    _require(not unknown, "{}: unknown {} {} — this build reads {}".format(
        where, "key" if len(unknown) == 1 else "keys", ", ".join(unknown), ", ".join(KEYS[table])))


def _number(row: Dict[str, Any], key: str, where: str, default: int = 0) -> int:
    value = row.get(key)
    if value is None or value == "":
        return default
    if isinstance(value, float) or not str(value).lstrip("-").isdigit():
        raise ImportError_("{}: {} must be a whole number, got {!r}".format(where, key, value))
    return int(value)


def _insert(conn: sqlite3.Connection, table: str, row: Dict[str, Any]) -> int:
    """`table` and the column names are this module's own, never the file's."""
    cursor = conn.execute(
        "INSERT INTO {} ({}) VALUES ({})".format(table, ", ".join(row), ", ".join("?" for _ in row)),
        tuple(row.values()))
    return int(cursor.lastrowid or 0)


def _texts(row: Dict[str, Any], keys: Iterable[str], where: str) -> Dict[str, str]:
    return {key: _text(row, key, where) for key in keys}


def is_empty(conn: sqlite3.Connection) -> bool:
    """True when no history has been imported yet.

    Keyed on `roles` rather than on every table: `targets` is seeded by the
    migration and would make a fresh database look populated.
    """
    return conn.execute("SELECT COUNT(*) FROM roles").fetchone()[0] == 0


def import_payload(conn: sqlite3.Connection, data: Dict[str, Any]) -> Dict[str, int]:
    """Load a parsed payload into an empty database. Returns what was written.

    Raises rather than partially applying: the caller's transaction is rolled
    back by `import_from_file`, and every test here asserts the database is
    still empty afterwards.
    """
    _require(isinstance(data, dict), "the file must contain a JSON object")
    version = data.get("version")
    _require(
        version == SUPPORTED_VERSION,
        "unsupported version {!r} — this build imports version {}".format(version, SUPPORTED_VERSION),
    )
    _known(data, "file", "the file")
    _require(is_empty(conn), "career.db already has roles in it; refusing to import on top")

    known_targets = {row[0] for row in conn.execute("SELECT key FROM targets")}
    counts = {"roles": 0, "achievements": 0, "tags": 0, "talks": 0, "education": 0, "exclusions": 0, "summaries": 0}

    # ── profile ──────────────────────────────────────────────────────────────
    profile = data.get("profile") or {}
    _require(isinstance(profile, dict), "profile must be an object")
    _known(profile, "profile", "profile")
    # REPLACE, not INSERT. Emptiness is keyed on `roles`, so a database with no
    # history can still hold a profile row — someone opens the editor on a
    # fresh box, types their name, saves, and only then drops the import file
    # in. A plain INSERT collided on profile.id there, and because a broken
    # import is allowed to fail the boot, that ordinary sequence stopped the
    # container from starting.
    #
    # The import wins: it is the fuller record, and it only ever runs into a
    # database with no roles in it.
    conn.execute(
        "INSERT OR REPLACE INTO profile (id, full_name, email, phone, location, linkedin) "
        "VALUES (1, ?, ?, ?, ?, ?)",
        (
            _text(profile, "full_name", "profile", required=True),
            _text(profile, "email", "profile"),
            _text(profile, "phone", "profile"),
            _text(profile, "location", "profile"),
            _text(profile, "linkedin", "profile"),
        ),
    )

    # ── summaries ────────────────────────────────────────────────────────────
    for i, row in enumerate(data.get("summaries") or []):
        where = "summaries[{}]".format(i)
        _require(isinstance(row, dict), where + " must be an object")
        _known(row, "summaries", where)
        key = row.get("target_key")
        if key is not None:
            _require(
                key in known_targets,
                "{}: unknown target {!r} — known targets are {}".format(
                    where, key, ", ".join(sorted(known_targets))
                ),
            )
        conn.execute(
            "INSERT INTO summaries (target_key, body, archived) VALUES (?, ?, ?)",
            (key, _text(row, "body", where, required=True), 1 if row.get("archived") else 0),
        )
        counts["summaries"] += 1

    # ── roles and their achievements ─────────────────────────────────────────
    for i, role in enumerate(data.get("roles") or []):
        where = "roles[{}]".format(i)
        _require(isinstance(role, dict), where + " must be an object")
        company = _text(role, "company", where, required=True)
        where = "{} ({})".format(where, company)

        _known(role, "roles", where)
        role_id = _insert(conn, "roles", {
            "company": company,
            "title": _text(role, "title", where, required=True),
            "started_on": _text(role, "started_on", where, required=True),
            **_texts(role, ("presented_as", "location", "ended_on", "notes",
                            "reported_to", "technologies", "scope"), where),
            "team_direct": _number(role, "team_direct", where),
            "team_indirect": _number(role, "team_indirect", where),
            "archived": 1 if role.get("archived") else 0,
            "sort": _number(role, "sort", where),
        })
        counts["roles"] += 1

        for j, ach in enumerate(role.get("achievements") or []):
            spot = "{} achievement[{}]".format(where, j)
            _require(isinstance(ach, dict), spot + " must be an object")
            _known(ach, "achievements", spot)
            origin = ach.get("origin") or "imported"
            _require(origin in ORIGINS, "{}: unknown origin {!r} — known origins are {}".format(
                spot, origin, ", ".join(ORIGINS)))
            achievement_id = _insert(conn, "achievements", {
                "role_id": role_id,
                "body": _text(ach, "body", spot, required=True),
                "confidence": ach.get("confidence") or "documented",
                "sensitivity": ach.get("sensitivity") or "public",
                "as_of": _text(ach, "as_of", spot),
                "archived": 1 if ach.get("archived") else 0,
                "sort": _number(ach, "sort", spot, default=j),
                "origin": origin,
            })
            counts["achievements"] += 1

            targets = ach.get("targets") or {}
            _require(isinstance(targets, dict), spot + ": targets must be an object of key -> weight")
            for key, weight in targets.items():
                _require(
                    key in known_targets,
                    "{}: unknown target {!r} — known targets are {}".format(
                        spot, key, ", ".join(sorted(known_targets))
                    ),
                )
                conn.execute(
                    "INSERT INTO achievement_targets (achievement_id, target_key, weight) VALUES (?, ?, ?)",
                    (achievement_id, key, int(weight or 0)),
                )
                counts["tags"] += 1

    # ── talks, education, exclusions ─────────────────────────────────────────
    for i, row in enumerate(data.get("talks") or []):
        where = "talks[{}]".format(i)
        _require(isinstance(row, dict), where + " must be an object")
        _known(row, "talks", where)
        _insert(conn, "talks", {
            "title": _text(row, "title", where, required=True),
            "kind": row.get("kind") or "talk",
            **_texts(row, ("venue", "happened_on", "through", "url", "transcript"), where),
            "times": _number(row, "times", where, default=1),
            "regions": _number(row, "regions", where),
            "archived": 1 if row.get("archived") else 0,
            "sort": _number(row, "sort", where, default=i),
        })
        counts["talks"] += 1

    for i, row in enumerate(data.get("education") or []):
        where = "education[{}]".format(i)
        _require(isinstance(row, dict), where + " must be an object")
        _known(row, "education", where)
        _insert(conn, "education", {
            "institution": _text(row, "institution", where, required=True),
            **_texts(row, ("credential", "location", "started_on", "ended_on", "notes"), where),
            "sort": _number(row, "sort", where, default=i),
        })
        counts["education"] += 1

    for i, row in enumerate(data.get("exclusions") or []):
        where = "exclusions[{}]".format(i)
        _require(isinstance(row, dict), where + " must be an object")
        _known(row, "exclusions", where)
        _insert(conn, "exclusions", {
            "phrase": _text(row, "phrase", where, required=True),
            "reason": _text(row, "reason", where),
            "active": 0 if row.get("active") in (0, False) else 1,
        })
        counts["exclusions"] += 1

    return counts


def import_from_file(conn: sqlite3.Connection, path: str) -> Dict[str, Any]:
    """Import `path` if it exists and the database is empty.

    Returns a small report. Never raises for the ordinary cases — no file, or
    a database that already has history — because this runs at startup and
    neither is a reason to refuse to boot. A file that is present but *broken*
    does raise: it means someone intended an import that silently did not
    happen, and finding that out later is worse.
    """
    if not os.path.exists(path):
        return {"imported": False, "reason": "no import file at {}".format(path)}
    if not is_empty(conn):
        log.warning("career: %s is present but the database already has history — not importing", path)
        return {"imported": False, "reason": "database already has history"}

    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        raise ImportError_("cannot read {}: {}".format(path, exc)) from exc

    try:
        counts = import_payload(conn, data)
        conn.commit()
    except Exception:
        # One transaction: a file that fails halfway leaves a résumé missing
        # four years, which reads as complete and is not.
        conn.rollback()
        raise

    # Renamed rather than deleted — a second boot must not re-run it, and this
    # may be the only copy of the history that exists outside a PDF.
    done = path + ".imported"
    try:
        os.replace(path, done)
    except OSError as exc:
        # The rows are committed and correct; only the rename failed. Say so
        # loudly, because the next boot will find the file still there and
        # decline to import over the history it just created.
        log.error("career: imported %s but could not rename it to %s (%s)", path, done, exc)

    log.info("career: imported %s — %s", path, counts)
    return {"imported": True, "counts": counts, "renamed_to": done}
