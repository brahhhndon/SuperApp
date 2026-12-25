"""Numbered `.sql` schema migrations, on a plain sqlite3 connection.

Lifted from `apps/kitchen/kitchen/migrate.py`, which had the right shape but
was welded to kitchen: a module-level `MIGRATIONS_DIR`, a SQLAlchemy `Session`,
and seeding in the same file as the runner. Career needs the same mechanism
against a different directory, and copying it would have made three migration
mechanisms in one repo — dining's numbered Python steps, kitchen's `.sql` files,
and a third that started as a duplicate and drifted.

**The contract is deliberately identical to kitchen's**: the same
`schema_migrations` table with the same two columns, bare filenames as keys,
filename order as apply order. That is what will let kitchen move onto this
runner later without re-applying anything it has already recorded — every row
it has matches what this would have written.

Two things it does not do, both on purpose:

  * **No seeding.** Kitchen's runner also loads `seed/recipes.json`, which is
    why it needs to know about kitchen's models. Seeding is per-app and belongs
    beside the app's own data; a migration runner that imports models can only
    ever serve one app.
  * **No downgrades.** There is no `.down.sql` and no rollback. On a single-box
    deployment with a nightly backup, restoring the file is both simpler and
    more honest than trusting a reverse migration nobody has run.

Each file is applied with `executescript`, not `execute`: these files hold
several statements, and the DBAPI runs only the first of a multi-statement
string — silently, leaving the rest of the migration unapplied. That failure is
invisible until something reads a column that was never created.

**Each file is applied with foreign keys off, in one transaction, and checked
before it commits.** SQLite cannot add a CHECK constraint in place, so widening
one means rebuilding the table: create, copy, drop, rename. `DROP TABLE` with
foreign keys enforced runs the parent's delete rules first — so dropping the
old table cascades through everything that references it, and the rebuild
succeeds having quietly emptied another table. This runner did that once, to
career's record of which résumé asserted which claim. Nothing errored.
"""

from __future__ import annotations

import logging
import os
import sqlite3
from typing import List

from core import before_update

log = logging.getLogger("core.migrate")


class MigrationError(RuntimeError):
    """A step that cannot be applied. Loud rather than skipped — a skipped
    migration is a schema that quietly disagrees with the code."""


def _ensure_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        "  name TEXT PRIMARY KEY,"
        "  applied_at TEXT DEFAULT (datetime('now'))"
        ")"
    )


def applied(conn: sqlite3.Connection) -> set:
    """Names already recorded. Creates the ledger if this is a fresh file."""
    _ensure_table(conn)
    return {row[0] for row in conn.execute("SELECT name FROM schema_migrations")}


def pending(conn: sqlite3.Connection, migrations_dir: str) -> List[str]:
    """Migration files not yet recorded, in filename order.

    Filename order is why every file is numbered: `10_` sorting before `9_`
    is the classic way a migration set applies out of order, so the
    convention here is a zero-padded three-digit prefix and
    `test_numbering_survives_a_tenth_migration` holds the line.
    """
    if not os.path.isdir(migrations_dir):
        return []
    done = applied(conn)
    files = sorted(f for f in os.listdir(migrations_dir) if f.endswith(".sql"))
    return [f for f in files if f not in done]


def run(conn: sqlite3.Connection, migrations_dir: str, copy_first: bool = True) -> List[str]:
    """Apply what is outstanding. Returns the names applied, usually none.

    Safe to call on every boot, which is the point: startup does not need to
    know whether this database is new, current, or three versions behind.

    A database with something in it is copied first (core/before_update.py),
    unless `copy_first` is False.
    """
    names = pending(conn, migrations_dir)
    if not names:
        return []
    if copy_first:
        before_update.copy(conn, names[0])

    done: List[str] = []
    for name in names:
        path = os.path.join(migrations_dir, name)
        log.info("applying migration %s", name)
        try:
            with open(path, encoding="utf-8") as handle:
                sql = handle.read()
        except OSError as exc:
            raise MigrationError("cannot read {}: {}".format(name, exc)) from exc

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
        # `PRAGMA foreign_keys` is a no-op inside a transaction, so it has to be
        # set with none open — hence the commit first. The integrity that is not
        # being enforced during the rebuild is checked by hand afterwards,
        # while the transaction can still be rolled back.
        enforcing = bool(conn.execute("PRAGMA foreign_keys").fetchone()[0])
        if enforcing:
            conn.commit()
            conn.execute("PRAGMA foreign_keys = OFF")

        try:
            # `BEGIN` inside the script, because `executescript` commits any
            # open transaction before it runs — a transaction started out here
            # would be gone by the first statement. Without it each statement
            # commits as it goes, and a rebuild that fails after its DROP has
            # taken the table with it.
            conn.executescript("BEGIN;\n" + sql)

            broken = conn.execute("PRAGMA foreign_key_check").fetchall()
            if broken:
                raise sqlite3.IntegrityError(
                    "left {} orphaned row(s): {}".format(
                        len(broken), broken[:3]))

            conn.execute("INSERT INTO schema_migrations (name) VALUES (?)", (name,))
            conn.commit()
        except sqlite3.Error as exc:
            # Naming the file is the whole value of this wrapper: a bare
            # sqlite3 error says "no such column" without saying which of
            # eleven files was being applied when it said so.
            conn.rollback()
            raise MigrationError("{} failed: {}".format(name, exc)) from exc
        finally:
            if enforcing:
                conn.execute("PRAGMA foreign_keys = ON")

        done.append(name)

    return done
