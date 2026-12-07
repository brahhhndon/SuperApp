"""Each section's color, and Money's three owner-share colors, the same on every device (Display › Section colors).

The choice is one of the curated swatches in web/src/shared/swatches.js; a
swatch the palette never built would paint nothing, so anything else is
dropped. A section left on its own color is stored as absence.

One small table next to the others in the data directory. Nothing else reads
or writes it, and losing it costs a re-pick, so it is not in the backups (as
timers.db and capture.db are not).

**Each person has a profile of their own** (2026-11-11: the owner's partner signs
in, and what she hides, arranges or colors is hers and never moves his). The
table is keyed by (person, key), `me` or `partner`, and every read and write
below takes the person the gate resolved for the request. A person that is
neither is refused rather than read as `me`: a typo must not become a way to
read or overwrite his.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from typing import Dict

from core import schedules as coreschedules

# The same list as web/src/shared/swatches.js, which the image does not ship
# (only the built web/dist). tests/test_accents.py fails if the two differ.
SWATCH_IDS = ("rose", "red", "coral", "amber", "lime", "leaf", "green", "teal", "sky", "blue", "indigo", "violet")
DEFAULTS = {"dining": "rose", "kitchen": "violet", "city": "coral", "career": "blue", "trip": "leaf",
            "money": "teal"}

# Money's owner shares (Who paid, Who saved, a category's split bars): the colors of
# "mine", "the partner's" and "joint", chosen by each person for their own screen
# and kept in the same per-person row as the section colors (2026-11-11). By PERSON,
# not by viewer: `share-me` is the owner's accounts and `share-partner` hers on both
# screens, as the default colors always were, and each person's pick paints only their
# own. A share on its own color (the default) is stored as absence. The choices are the
# swatches plus `gray`, the neutral's own accent; web/src/shared/shareColors.js lists the
# same, and tests/test_accents.py fails if the two differ.
SHARES = ("share-me", "share-partner", "share-both")
SHARE_GRAY = "gray"
SHARE_CHOICES = SWATCH_IDS + (SHARE_GRAY,)

ME = "me"
PARTNER = "partner"
PEOPLE = (ME, PARTNER)

_lock = threading.Lock()


def person_of(person: object) -> str:
    """A person as the table keeps them; anything but `me` or `partner` is refused."""
    if person not in PEOPLE:
        raise ValueError("unknown person: {!r}".format(person))
    return str(person)


def path() -> str:
    return os.path.join(os.path.dirname(coreschedules.db_path()) or ".", "prefs.db")


_TABLE = ("CREATE TABLE IF NOT EXISTS prefs (person TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, "
          "PRIMARY KEY (person, key))")


def _connect() -> sqlite3.Connection:
    """The table, made as it now is, or brought to it from before there were
    people (one row per key): every existing row becomes `me`, value for value,
    so nothing he set moves or changes."""
    os.makedirs(os.path.dirname(os.path.abspath(path())), exist_ok=True)
    conn = sqlite3.connect(path(), timeout=5)
    columns = [row[1] for row in conn.execute("PRAGMA table_info(prefs)")]
    if not columns:
        conn.execute(_TABLE)
    elif "person" not in columns:
        try:
            conn.execute("BEGIN IMMEDIATE")        # two requests starting together migrate once
            if "person" not in [row[1] for row in conn.execute("PRAGMA table_info(prefs)")]:
                conn.execute("ALTER TABLE prefs RENAME TO prefs_before_people")
                conn.execute(_TABLE)
                conn.execute("INSERT INTO prefs (person, key, value) SELECT 'me', key, value FROM prefs_before_people")
                conn.execute("DROP TABLE prefs_before_people")
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            conn.close()
            raise
    return conn


def clean(value: object) -> Dict[str, str]:
    """Known sections and known swatches only, and no section's own color; and the
    three shares' colors, from the swatches and gray, no two the same (the first in
    SHARES' order keeps it: two shares of one color could not be told apart)."""
    if not isinstance(value, dict):
        return {}
    out = {s: v for s, v in value.items()
           if s in DEFAULTS and v in SWATCH_IDS and v != DEFAULTS[s]}
    taken = set()
    for share in SHARES:
        choice = value.get(share)
        if choice in SHARE_CHOICES and choice not in taken:
            out[share] = choice
            taken.add(choice)
    return out


def get(person: str = ME) -> Dict[str, str]:
    person = person_of(person)
    if not os.path.isfile(path()):
        return {}
    conn = _connect()
    try:
        row = conn.execute("SELECT value FROM prefs WHERE person = ? AND key = 'accents'", (person,)).fetchone()
    finally:
        conn.close()
    try:
        return clean(json.loads(row[0])) if row else {}
    except ValueError:
        return {}


def put(value: object, person: str = ME) -> Dict[str, str]:
    """Replace the whole set, for this person. Anything unknown is dropped, not
    refused, so an older page that knows fewer swatches can still save what it
    does know."""
    person = person_of(person)
    if not isinstance(value, dict):
        raise ValueError("accents must be an object of section to swatch")
    accents = clean(value)
    with _lock:
        conn = _connect()
        try:
            conn.execute("INSERT INTO prefs (person, key, value) VALUES (?, 'accents', ?) "
                         "ON CONFLICT(person, key) DO UPDATE SET value = excluded.value",
                         (person, json.dumps(accents)))
            conn.commit()
        finally:
            conn.close()
    return accents
