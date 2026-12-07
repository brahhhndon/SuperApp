"""Who changed the shared sorting (review, Nov 13, §8.3: "Her edits to shared sorting aren't attributed").

The partner may create, change and stop shop rules, sort a purchase, look purchases over ("Mark all
looked over" and Accept, Claude's guesses among them) and change categories. One tap from her can
re-sort his history, so each of those changes is recorded with the person who made it, through
core/attribution.py (the same record Date Night and the Recipe Box keep), in Money's own database
(migration 038), and the screens that list changes say "by <her name>" beside hers.

Kinds, each an entry of core.attribution's tables:

    rule       a shop rule, by its id (made, changed or stopped)
    category   a category, by its id (made, renamed, its target or hidden switch changed)
    purchase   a purchase, by its id (its category or kind set by hand, or looked over)

The person is whoever made the request (`attribution.current_person`: `partner` for her, `me` for him
and for the app's own jobs). Nothing here is sent anywhere: it is read back only by Money's screens.
"""

from __future__ import annotations

import logging
import sqlite3
from typing import Any, Iterable, Optional, Set

from core import attribution

log = logging.getLogger("money.who")

KINDS = ("rule", "category", "purchase")


def noted(conn: sqlite3.Connection, kind: str, ids: Iterable[Any], person: Optional[str] = None) -> int:
    """Record that the asker (or `person`) changed these entries now. Never raises: a failure to
    attribute is logged and the change itself stands. Returns how many were recorded."""
    if kind not in KINDS:
        raise ValueError("no kind {}".format(kind))
    done = 0
    person = person if person in attribution.PEOPLE else attribution.current_person()
    at = attribution.stamp()
    try:
        for entry in ids:
            if entry is None or entry == "":
                continue
            attribution.edited(conn, kind, entry, person=person, via="app", at=at)
            done += 1
    except sqlite3.Error as exc:
        log.warning("money: could not record who changed %s: %s", kind, exc)
    return done


def by_partner(conn: sqlite3.Connection, kind: str, ids: Optional[Iterable[Any]] = None) -> Set[str]:
    """The entries of `kind` the partner changed last (of `ids`, when given)."""
    rows = conn.execute("SELECT entry_id FROM entry_attribution WHERE kind = ? AND last_person = 'partner'",
                        (kind,)).fetchall()
    found = {r[0] for r in rows}
    if ids is not None:
        found &= {str(i) for i in ids}
    return found


def count_by_partner(conn: sqlite3.Connection, kind: str) -> int:
    return conn.execute("SELECT COUNT(*) FROM entry_attribution WHERE kind = ? AND last_person = 'partner'",
                        (kind,)).fetchone()[0]
