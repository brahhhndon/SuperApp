"""Schema migrations and first-boot seeding.

A port of `scripts/migrate.js`, and the moment ownership of the schema changes
hands. Until now this file deliberately did not exist: the JavaScript runner
owned `recipes.db` while both implementations were live, because two runners
against one file — each with its own idea of what had been applied — is a way to
lose data rather than a redundancy.

The Express server is going, so Python takes over. **The contract is unchanged**:
the same `schema_migrations` table, the same filenames, the same directory. An
existing database has all four rows already and this runner will skip all four,
which is the property that makes the handover safe. Nothing is re-run.

The JavaScript runner also supported `.js` migration steps via
`server/migrate-helpers.js`. None were ever written, and Python cannot execute
one, so encountering a `.js` step raises rather than skipping it silently — a
skipped migration is a schema that quietly disagrees with the code.

**Each file is applied with foreign keys off, in one transaction, and checked
before it commits** — ported from `core/migrate.py`, which had the same bug and
paid for it. SQLite cannot add a CHECK constraint in place, so widening one
means rebuilding the table: create, copy, drop, rename. `DROP TABLE` with
foreign keys enforced runs the parent's delete rules first — so dropping the
old table cascades through everything that references it, and the rebuild
succeeds having quietly emptied another table. career lost its record of which
résumé asserted which claim that way. Nothing errored.

Kitchen had not spent that yet, and only because no migration here rebuilds a
table: `db.make_engine` sets `PRAGMA foreign_keys = ON` on every connection, and
`001_init.sql` and `005_add_planned_meals.sql` both hang children off recipes
ON DELETE CASCADE. The children were already there, waiting for the first
rebuild — a fact about the files, not about the runner.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import uuid
from typing import Any, Dict, List

from sqlalchemy import text
from sqlalchemy.orm import Session

from core import before_update

log = logging.getLogger("kitchen.migrate")

KITCHEN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Moved out of server/ when the Express server was retired. The names in
# schema_migrations are bare filenames, not paths, so relocating the files
# changes nothing already recorded — pytests/test_migrations.py asserts that.
MIGRATIONS_DIR = os.path.join(KITCHEN, "migrations")
SEED_PATH = os.path.join(KITCHEN, "seed", "recipes.json")

# Copied verbatim from scripts/migrate.js. These are what a brand-new box starts
# with, and the order is the order they appear in the pantry list.
DEFAULT_PANTRY: List[str] = [
    "olive oil", "neutral oil", "butter", "garlic", "onion", "lemon", "lime",
    "salt", "black pepper", "soy sauce", "rice vinegar", "honey", "flour", "sugar",
    "brown sugar", "eggs", "rice", "pasta", "chicken broth", "canned tomatoes",
    "sesame oil", "cumin", "paprika", "chili powder", "oregano", "cinnamon",
    "baking soda", "baking powder", "vanilla", "Greek yogurt", "parmesan",
]


class MigrationError(RuntimeError):
    """A step that cannot be applied. Loud rather than skipped."""


def _applied(session: Session) -> set:
    session.execute(
        text(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "  name TEXT PRIMARY KEY,"
            "  applied_at TEXT DEFAULT (datetime('now'))"
            ")"
        )
    )
    rows = session.execute(text("SELECT name FROM schema_migrations")).scalars()
    return set(rows)


def pending(session: Session) -> List[str]:
    """Migration files not yet recorded, in filename order."""
    if not os.path.isdir(MIGRATIONS_DIR):
        return []
    done = _applied(session)
    files = sorted(
        f for f in os.listdir(MIGRATIONS_DIR) if f.endswith(".sql") or f.endswith(".js")
    )
    return [f for f in files if f not in done]


def run_migrations(session: Session) -> List[str]:
    """Apply what's outstanding. Returns the names applied, usually none."""
    names = pending(session)
    if not names:
        return []

    # `PRAGMA foreign_keys` is a no-op inside a transaction, so the session's
    # has to be closed before any of this. Committing here also means the
    # rollback below can only ever discard a migration — never a caller's
    # uncommitted work.
    session.commit()
    # One raw connection for the whole run, taken after the commit so it is the
    # one the session currently holds. Both the pragma state and the
    # transaction below belong to a connection, not to the engine, and doing
    # half of this through the session would put them on different ones.
    connection = session.connection().connection
    before_update.copy(connection, names[0])

    applied: List[str] = []
    for name in names:
        if name.endswith(".js"):
            raise MigrationError(
                "{} is a JavaScript migration and cannot be applied from Python. "
                "Rewrite it as .sql, or as a Python step here.".format(name)
            )
        log.info("applying migration %s", name)
        with open(os.path.join(MIGRATIONS_DIR, name), encoding="utf-8") as handle:
            sql = handle.read()

        # Foreign keys OFF for the duration, and checked before committing.
        #
        # This is not caution, it is the documented way to rebuild a table in
        # SQLite, and skipping it destroyed data in this repo. Widening a CHECK
        # means CREATE new / INSERT SELECT / DROP old / RENAME — and `DROP TABLE`
        # with foreign keys on runs the parent's delete rules first. career's
        # `document_achievements` references `documents` ON DELETE CASCADE, so
        # rebuilding `documents` to add one constraint silently emptied the
        # table recording which résumé asserted which claim. Nothing errored.
        # The migration reported success.
        #
        # kitchen has the same exposure and has simply not spent it yet: no
        # migration here rebuilds a table, but `make_engine` sets
        # `PRAGMA foreign_keys = ON`, and 001 and 005 hang children off recipes
        # ON DELETE CASCADE. The first rebuild would have taken them.
        enforcing = bool(connection.execute("PRAGMA foreign_keys").fetchone()[0])
        if enforcing:
            connection.commit()
            connection.execute("PRAGMA foreign_keys = OFF")

        try:
            # executescript rather than a single exec: these files hold several
            # statements, and the DBAPI will only run the first of a
            # multi-statement string — silently, leaving the rest of the
            # migration unapplied.
            #
            # `BEGIN` inside the script, because `executescript` commits any
            # open transaction before it runs — a transaction started out here
            # would be gone by the first statement. Without it each statement
            # commits as it goes, and a rebuild that fails after its DROP has
            # taken the table with it: the next boot finds a database that can
            # never migrate, because the CREATE at the top of the file collides
            # with the leftover `_new` table.
            connection.executescript("BEGIN;\n" + sql)

            # The integrity that was not being enforced during the script,
            # checked by hand while the transaction can still be rolled back.
            broken = connection.execute("PRAGMA foreign_key_check").fetchall()
            if broken:
                raise sqlite3.IntegrityError(
                    "left {} orphaned row(s): {}".format(len(broken), broken[:3]))

            # In the same transaction as the migration it records. A ledger row
            # that outlives a rolled-back migration is worse than no row: the
            # next boot skips the step and the schema disagrees with the code
            # for good.
            connection.execute(
                "INSERT INTO schema_migrations (name) VALUES (?)", (name,))
            connection.commit()
        except sqlite3.Error as exc:
            # Naming the file is the whole value of this wrapper: a bare
            # sqlite3 error says "no such column" without saying which of five
            # files was being applied when it said so.
            connection.rollback()
            raise MigrationError("{} failed: {}".format(name, exc)) from exc
        finally:
            # Only back on where it was on. Turning it on where it was off
            # would change what every later cascade in this process means.
            if enforcing:
                connection.execute("PRAGMA foreign_keys = ON")

        applied.append(name)

    return applied


# ── Seeding ──────────────────────────────────────────────────────────────────


def _count(session: Session, table: str) -> int:
    return session.execute(text("SELECT COUNT(*) FROM {}".format(table))).scalar_one()


def seed_recipes_if_empty(session: Session) -> int:
    """Load `seed/recipes.json` into a box that has none.

    Only when empty. A partial box is somebody's actual data, and topping it up
    from the seed would duplicate whatever they already had.
    """
    if _count(session, "recipes") > 0:
        return 0
    if not os.path.exists(SEED_PATH):
        log.warning("no seed/recipes.json — starting with an empty recipe box")
        return 0

    with open(SEED_PATH, encoding="utf-8") as handle:
        recipes: List[Dict[str, Any]] = json.load(handle)

    from kitchen.db import Recipe, recipe_equipment, recipe_steps, recipe_tools

    columns = {c.name for c in Recipe.__table__.columns}
    for row in recipes:
        fields = {k: v for k, v in row.items() if k in columns}
        fields["favorite"] = 1 if row.get("favorite") else 0
        session.add(Recipe(**fields))
    session.flush()

    for row in recipes:
        rid = row["id"]
        for item in row.get("equipment") or []:
            session.execute(recipe_equipment.insert().values(recipe_id=rid, item=item))
        for index, item in enumerate(row.get("tools") or []):
            session.execute(
                recipe_tools.insert().values(recipe_id=rid, item=item, sort=index)
            )
        for step in row.get("steps") or []:
            session.execute(
                recipe_steps.insert().values(
                    recipe_id=rid,
                    t_minus=step["t_minus"],
                    label=step["label"],
                    kind=step.get("kind") or "",
                )
            )
    session.commit()
    log.info("seeded %s recipes", len(recipes))
    return len(recipes)


def seed_pantry_if_empty(session: Session) -> int:
    if _count(session, "pantry") > 0:
        return 0

    from kitchen.db import PantryItem

    for item in DEFAULT_PANTRY:
        session.add(PantryItem(id=str(uuid.uuid4()), kind="pantry", item=item))
    session.commit()
    log.info("seeded %s default pantry staples", len(DEFAULT_PANTRY))
    return len(DEFAULT_PANTRY)


def migrate_and_seed(session: Session) -> Dict[str, Any]:
    """What startup calls. Safe on an existing database: everything here is
    conditional on being empty or outstanding."""
    applied = run_migrations(session)
    return {
        "applied": applied,
        "recipes_seeded": seed_recipes_if_empty(session),
        "pantry_seeded": seed_pantry_if_empty(session),
    }
