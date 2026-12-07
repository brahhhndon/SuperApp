"""Guards on the shared migration runner.

The two that matter are `test_a_multi_statement_file_applies_every_statement`
and `test_numbering_survives_a_tenth_migration`. Both are failures that leave a
database looking fine — the first applies only the opening statement of a file,
the second applies files in the wrong order — and neither raises at the moment
it goes wrong.
"""

import os
import sqlite3

import pytest

from core import migrate


@pytest.fixture
def conn():
    connection = sqlite3.connect(":memory:")
    yield connection
    connection.close()


@pytest.fixture
def steps(tmp_path):
    directory = tmp_path / "migrations"
    directory.mkdir()
    return directory


def write(directory, name, sql):
    (directory / name).write_text(sql, encoding="utf-8")


class TestApplying:
    def test_a_fresh_database_applies_everything_in_order(self, conn, steps):
        write(steps, "001_a.sql", "CREATE TABLE a (id INTEGER PRIMARY KEY);")
        write(steps, "002_b.sql", "CREATE TABLE b (id INTEGER PRIMARY KEY);")

        assert migrate.run(conn, str(steps)) == ["001_a.sql", "002_b.sql"]
        names = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert {"a", "b"} <= names

    def test_a_second_run_applies_nothing(self, conn, steps):
        write(steps, "001_a.sql", "CREATE TABLE a (id INTEGER PRIMARY KEY);")
        migrate.run(conn, str(steps))

        # Not merely "returns []" — a re-applied CREATE TABLE would raise, so
        # the empty list and the absence of an exception are the same claim.
        assert migrate.run(conn, str(steps)) == []

    def test_a_multi_statement_file_applies_every_statement(self, conn, steps):
        """`execute` runs only the first statement of a multi-statement string,
        silently. The rest of the migration is simply never applied, and the
        damage shows up much later as a missing column."""
        write(
            steps,
            "001_three.sql",
            "CREATE TABLE a (id INTEGER PRIMARY KEY);\n"
            "CREATE TABLE b (id INTEGER PRIMARY KEY);\n"
            "CREATE TABLE c (id INTEGER PRIMARY KEY);\n",
        )
        migrate.run(conn, str(steps))

        names = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert {"a", "b", "c"} <= names

    def test_numbering_survives_a_tenth_migration(self, conn, steps):
        """Filename order is apply order, so `10_` sorting before `9_` would
        apply a later migration first. Zero-padding is the convention; this is
        what holds it."""
        for i in range(1, 12):
            write(
                steps,
                "{:03d}_step.sql".format(i),
                "CREATE TABLE t{} (id INTEGER PRIMARY KEY);".format(i),
            )

        order = migrate.run(conn, str(steps))
        assert order == ["{:03d}_step.sql".format(i) for i in range(1, 12)]
        assert order[-1] == "011_step.sql"

    def test_only_sql_files_are_considered(self, conn, steps):
        write(steps, "001_a.sql", "CREATE TABLE a (id INTEGER PRIMARY KEY);")
        write(steps, "README.md", "not a migration")
        write(steps, "002_b.sql.bak", "CREATE TABLE nope (id INTEGER);")

        assert migrate.run(conn, str(steps)) == ["001_a.sql"]

    def test_a_missing_directory_is_not_an_error(self, conn, tmp_path):
        """A section with no migrations yet must not stop the process booting."""
        assert migrate.run(conn, str(tmp_path / "nothing-here")) == []


class TestFailing:
    def test_a_broken_step_names_the_file(self, conn, steps):
        write(steps, "001_ok.sql", "CREATE TABLE a (id INTEGER PRIMARY KEY);")
        write(steps, "002_bad.sql", "CREATE TABLE b (id INTEGER PRIMARY KEY;")

        with pytest.raises(migrate.MigrationError, match="002_bad.sql"):
            migrate.run(conn, str(steps))

    def test_a_broken_step_is_not_recorded_as_applied(self, conn, steps):
        """Otherwise the fix — correcting the file and rebooting — silently
        skips it, and the schema disagrees with the code forever."""
        write(steps, "001_ok.sql", "CREATE TABLE a (id INTEGER PRIMARY KEY);")
        write(steps, "002_bad.sql", "CREATE TABLE b (id INTEGER PRIMARY KEY;")

        with pytest.raises(migrate.MigrationError):
            migrate.run(conn, str(steps))

        assert migrate.applied(conn) == {"001_ok.sql"}
        assert migrate.pending(conn, str(steps)) == ["002_bad.sql"]

    def test_a_step_before_the_broken_one_survives(self, conn, steps):
        """Each file commits on its own. A later failure must not undo an
        earlier success, or a half-fixed schema becomes unreachable."""
        write(steps, "001_ok.sql", "CREATE TABLE a (id INTEGER PRIMARY KEY);")
        write(steps, "002_bad.sql", "SELECT * FROM a_table_that_does_not_exist;")

        with pytest.raises(migrate.MigrationError):
            migrate.run(conn, str(steps))

        assert conn.execute("SELECT COUNT(*) FROM a").fetchone()[0] == 0


class TestTheKitchenContract:
    """Kitchen has its own copy of this runner against a live database with
    rows already in `schema_migrations`. When it moves onto this one, nothing
    it has recorded may be re-applied — so the ledger has to be identical."""

    def test_the_ledger_table_matches_kitchens(self, conn, steps):
        write(steps, "001_a.sql", "CREATE TABLE a (id INTEGER PRIMARY KEY);")
        migrate.run(conn, str(steps))

        columns = {
            row[1] for row in conn.execute("PRAGMA table_info(schema_migrations)")
        }
        assert columns == {"name", "applied_at"}

    def test_rows_written_by_kitchens_runner_are_honored(self, conn, steps):
        """The handover property: a database migrated by kitchen's runner must
        look fully migrated to this one. Keys are bare filenames, not paths —
        so relocating the files changes nothing already recorded."""
        conn.execute(
            "CREATE TABLE schema_migrations ("
            "  name TEXT PRIMARY KEY,"
            "  applied_at TEXT DEFAULT (datetime('now'))"
            ")"
        )
        conn.execute("INSERT INTO schema_migrations (name) VALUES ('001_init.sql')")
        conn.commit()

        write(steps, "001_init.sql", "CREATE TABLE would_collide (id INTEGER);")
        write(steps, "002_next.sql", "CREATE TABLE fresh (id INTEGER PRIMARY KEY);")

        # 001 is skipped: re-running it would raise on the CREATE.
        assert migrate.run(conn, str(steps)) == ["002_next.sql"]


class TestTheRealCareerMigrations:
    """Not a fixture — the files actually shipped. A migration that does not
    parse is a container that will not boot, and finding that out on the box
    is the expensive way."""

    def test_every_shipped_migration_applies_to_an_empty_database(self, conn):
        directory = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "apps", "career", "migrations",
        )
        if not os.path.isdir(directory):
            pytest.skip("career migrations not present yet")

        names = migrate.run(conn, directory)
        assert names, "career ships migrations but none were applied"
        assert migrate.pending(conn, directory) == []


class TestARebuildDoesNotCascadeThroughItsChildren:
    """The bug this class exists for, and it destroyed data.

    SQLite cannot add a CHECK constraint in place, so widening one means
    rebuilding the table: create, copy, drop, rename. `DROP TABLE` with foreign
    keys enforced runs the parent's delete rules *first* — so dropping the old
    table cascades through everything that references it. career's
    `document_achievements` references `documents` ON DELETE CASCADE, and
    rebuilding `documents` to add one date check silently emptied the record of
    which résumé asserted which claim.

    Nothing errored. The migration reported success. The only reason it was
    caught is that someone ran the upgrade against a database with rows in it
    before shipping it.
    """

    def _parent_and_child(self, conn):
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript("""
            CREATE TABLE parent (id INTEGER PRIMARY KEY, note TEXT NOT NULL DEFAULT '');
            CREATE TABLE child (
              parent_id INTEGER NOT NULL REFERENCES parent(id) ON DELETE CASCADE,
              tag TEXT NOT NULL
            );
            INSERT INTO parent (id, note) VALUES (1, 'kept');
            INSERT INTO child VALUES (1, 'also kept');
        """)
        conn.commit()

    REBUILD = """
        CREATE TABLE parent_new (
          id INTEGER PRIMARY KEY,
          note TEXT NOT NULL DEFAULT '' CHECK (note <> 'forbidden')
        );
        INSERT INTO parent_new (id, note) SELECT id, note FROM parent;
        DROP TABLE parent;
        ALTER TABLE parent_new RENAME TO parent;
    """

    def test_the_children_survive(self, conn, steps):
        self._parent_and_child(conn)
        write(steps, "001_rebuild.sql", self.REBUILD)

        migrate.run(conn, str(steps))

        assert conn.execute("SELECT COUNT(*) FROM parent").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM child").fetchone()[0] == 1

    def test_the_new_constraint_is_actually_there(self, conn, steps):
        """Turning enforcement off for the rebuild must not turn off the point
        of the rebuild."""
        self._parent_and_child(conn)
        write(steps, "001_rebuild.sql", self.REBUILD)
        migrate.run(conn, str(steps))

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO parent (id, note) VALUES (2, 'forbidden')")

    def test_enforcement_is_back_on_afterwards(self, conn, steps):
        """A runner that leaves foreign keys off is worse than the bug it
        fixed: every cascade in the schema silently stops happening, for the
        life of the process."""
        self._parent_and_child(conn)
        write(steps, "001_rebuild.sql", self.REBUILD)
        migrate.run(conn, str(steps))

        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        conn.execute("DELETE FROM parent WHERE id = 1")
        assert conn.execute("SELECT COUNT(*) FROM child").fetchone()[0] == 0

    def test_it_leaves_enforcement_alone_where_it_was_already_off(self, conn, steps):
        """kitchen's connection does not enable them. Turning them *on* as a
        side effect of migrating would change that app's behavior."""
        conn.execute("PRAGMA foreign_keys = OFF")
        write(steps, "001_a.sql", "CREATE TABLE a (id INTEGER PRIMARY KEY);")
        migrate.run(conn, str(steps))
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 0

    def test_a_rebuild_that_orphans_a_row_is_refused(self, conn, steps):
        """Enforcement is off during the script, so the check has to happen by
        hand — while the transaction can still be rolled back. A migration that
        drops a parent row out from under its children must not commit."""
        self._parent_and_child(conn)
        write(steps, "001_bad.sql", """
            CREATE TABLE parent_new (id INTEGER PRIMARY KEY, note TEXT NOT NULL DEFAULT '');
            INSERT INTO parent_new (id, note) SELECT id, note FROM parent WHERE id <> 1;
            DROP TABLE parent;
            ALTER TABLE parent_new RENAME TO parent;
        """)

        with pytest.raises(migrate.MigrationError, match="orphan"):
            migrate.run(conn, str(steps))

        assert conn.execute("SELECT COUNT(*) FROM parent").fetchone()[0] == 1
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1


class TestAFailedMigrationLeavesNothingHalfDone:
    """`executescript` commits as it goes unless the script opens a transaction
    itself. A rebuild that failed after its DROP took the table with it, and
    the next boot found a half-migrated database that would never migrate: the
    CREATE at the top of the file collides with the leftover table."""

    def test_a_failure_after_a_drop_does_not_lose_the_table(self, conn, steps):
        conn.executescript(
            "CREATE TABLE thing (id INTEGER PRIMARY KEY, body TEXT);"
            "INSERT INTO thing VALUES (1, 'irreplaceable');")
        conn.commit()

        write(steps, "001_half.sql", """
            CREATE TABLE thing_new (id INTEGER PRIMARY KEY, body TEXT NOT NULL);
            INSERT INTO thing_new SELECT id, body FROM thing;
            DROP TABLE thing;
            ALTER TABLE thing_new RENAME TO thing;
            SELECT this_column_does_not_exist FROM thing;
        """)

        with pytest.raises(migrate.MigrationError):
            migrate.run(conn, str(steps))

        assert conn.execute("SELECT body FROM thing").fetchone()[0] == "irreplaceable"

    def test_a_failed_migration_is_not_recorded_as_applied(self, conn, steps):
        write(steps, "001_bad.sql", "CREATE TABLE ok (id INTEGER); SELECT nope;")
        with pytest.raises(migrate.MigrationError):
            migrate.run(conn, str(steps))

        # Not "applied and broken": it has to be retried on the next boot.
        assert migrate.pending(conn, str(steps)) == ["001_bad.sql"]
        assert conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE name = 'ok'").fetchone()[0] == 0


class TestTheCareerUpgradeFromAPopulatedBox:
    """Not an empty database — the one on the shelf, with rows in it. Every
    migration in this repo has been tested against a fresh schema, which is
    the state no real box is ever in."""

    def test_a_document_keeps_the_claims_it_cited(self, tmp_path):
        import shutil

        source = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "apps", "career", "migrations")
        before = tmp_path / "before"
        after = tmp_path / "after"
        before.mkdir()
        after.mkdir()
        for name in sorted(os.listdir(source)):
            shutil.copy(os.path.join(source, name),
                        str(before if name < "009" else after))
            shutil.copy(os.path.join(source, name), str(after))

        connection = sqlite3.connect(str(tmp_path / "career.db"))
        connection.execute("PRAGMA foreign_keys = ON")
        migrate.run(connection, str(before))

        connection.executescript("""
            INSERT INTO roles (company, title, started_on)
              VALUES ('Northwind', 'Field CTO', '2026-01');
            INSERT INTO achievements (role_id, body)
              VALUES (1, 'Owns the alliance portfolio.');
            INSERT INTO documents (id, company, content, verified)
              VALUES (1, 'Acme', '{}', 1);
            INSERT INTO document_achievements VALUES (1, 1, 0);
            INSERT INTO talks (title, transcript) VALUES ('Keynote', 'every word of it');
        """)
        connection.commit()

        migrate.run(connection, str(after))

        assert connection.execute(
            "SELECT COUNT(*) FROM document_achievements").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 1
        assert connection.execute(
            "SELECT transcript FROM talks").fetchone()[0] == "every word of it"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        connection.close()
