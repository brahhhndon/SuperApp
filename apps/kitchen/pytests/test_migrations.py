"""Migrations run, and the files they run are where the code looks.

There was no coverage for any of this. The gap matters more than it looks,
because `pending()` opens with `if not os.path.isdir(MIGRATIONS_DIR): return []`
— a missing directory produces no migrations and no error. On an existing
database that is invisible, since all four steps are already recorded. It only
surfaces on a database fresh enough to need them, which in practice means a
restore or a new deployment: the worst moment to find out.

Written before moving the directory out of the retired Express server tree, so
the move had something checking it rather than a rebuild on the server.
"""

from __future__ import annotations

import os

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from kitchen import db as _db
from kitchen import migrate


EXPECTED = [
    "001_init.sql",
    "002_fix_crammed_ingredient_headers.sql",
    "003_add_audit_columns.sql",
    "004_add_recipe_audits_table.sql",
    "005_add_planned_meals.sql",
    "006_entry_attribution.sql",
    "007_trash_marks_cooked_by.sql",
    "008_shopping_list.sql",
    "009_recipe_image_url.sql",
    "010_recipe_photo_removed.sql",
]


class TestTheFilesAreWhereTheCodeLooks:
    def test_the_directory_exists(self):
        assert os.path.isdir(migrate.MIGRATIONS_DIR), (
            "MIGRATIONS_DIR does not exist: %s — pending() would return [] and "
            "a fresh database would get no schema at all, silently"
            % migrate.MIGRATIONS_DIR
        )

    def test_every_expected_migration_is_present(self):
        found = sorted(
            f for f in os.listdir(migrate.MIGRATIONS_DIR)
            if f.endswith(".sql") or f.endswith(".js")
        )
        assert found == EXPECTED, (
            "migration set changed. Adding one is fine — update EXPECTED. "
            "Losing one is not: names are the primary key in schema_migrations, "
            "so a renamed or moved file re-runs against live data."
        )

    def test_the_image_ships_the_same_directory(self):
        # The Dockerfile copies migrations to a path derived from this one. If
        # they drift, tests pass locally and the container migrates nothing.
        import pathlib
        root = pathlib.Path(__file__).resolve().parents[3]
        dockerfile = (root / "Dockerfile").read_text(encoding="utf-8")
        relative = os.path.relpath(migrate.MIGRATIONS_DIR, root)
        assert relative.rstrip("/") + "/" in dockerfile, (
            "Dockerfile does not copy %s — the image would start with an empty "
            "migrations directory" % relative
        )


class TestAFreshDatabaseGetsItsSchema:
    @pytest.fixture
    def session(self, tmp_path):
        engine = create_engine("sqlite:///%s" % (tmp_path / "fresh.db"))
        maker = sessionmaker(bind=engine)
        with maker() as session:
            yield session
        engine.dispose()

    def test_all_migrations_apply_to_an_empty_database(self, session):
        applied = migrate.run_migrations(session)
        assert applied == EXPECTED, (
            "a fresh database did not receive every migration: %s" % applied)

    def test_the_result_passes_verify_schema(self, session, tmp_path):
        migrate.run_migrations(session)
        session.commit()
        # The same check main.py runs at startup. If migrating produced the
        # wrong shape this is what fires in production, so it is what should
        # fire here.
        _db.verify_schema(session.get_bind())

    def test_running_twice_applies_nothing_the_second_time(self, session):
        migrate.run_migrations(session)
        session.commit()
        assert migrate.run_migrations(session) == [], (
            "migrations re-applied — names are not being recorded, and every "
            "restart would replay DDL against live data")

    def test_names_are_recorded_as_bare_filenames(self, session):
        # Not paths. This is what makes the directory safe to move: the record
        # is the filename, so relocating the files changes nothing.
        migrate.run_migrations(session)
        session.commit()
        recorded = set(
            session.execute(text("SELECT name FROM schema_migrations")).scalars())
        assert recorded == set(EXPECTED)
        assert not any(os.sep in name for name in recorded)


class TestADatabaseThatAlreadyHasDataInIt:
    """The production case, which the tests above do not cover.

    Every test in this file until now started from an empty file. The database
    on the server is not empty: it holds 61 recipes, four migrations already
    recorded, and a `-wal` — and a migration that works on a fresh file can
    still lose rows or fail outright on one with data in it.

    A migration is also the one thing in a deploy that cannot be rolled back by
    redeploying, so this is the check worth having before a pull rather than
    after one.
    """

    @pytest.fixture
    def aged(self, tmp_path):
        """A database at migration 004, with recipes in it — the shape the
        server's file was in before this pull."""
        engine = create_engine("sqlite:///%s" % (tmp_path / "aged.db"))
        maker = sessionmaker(bind=engine)
        with maker() as session:
            # Migrate fully, then undo the newest one. That is exactly the
            # inverse of what it did, so the result is the state the server's
            # file is genuinely in — rather than a reconstruction that could
            # drift from `run_migrations` if the runner ever changes.
            migrate.run_migrations(session)
            # The newest five: 010 adds recipes.photo_removed, 009 adds recipes.image_url,
            # 008 adds three tables, 007 two tables and a column, 006 only tables.
            for table in ("shopping_items", "shopping_aisles", "shopping_state",
                          "recipe_trash", "recipe_marks", "entry_edits", "entry_attribution",
                          "attribution_meta"):
                session.execute(text("DROP TABLE " + table))
            session.execute(text("ALTER TABLE cook_log DROP COLUMN cooked_by"))
            session.execute(text("ALTER TABLE recipes DROP COLUMN photo_removed"))
            session.execute(text("ALTER TABLE recipes DROP COLUMN image_url"))
            for name in EXPECTED[-5:]:
                session.execute(
                    text("DELETE FROM schema_migrations WHERE name = :n"), {"n": name})
            session.commit()
            assert migrate.pending(session) == EXPECTED[-5:], (
                "the fixture did not reproduce a pre-migration database")

            from kitchen import repo
            from kitchen.shape import recipe_to_row

            for i in range(5):
                rid = repo.new_id()
                body = {
                    "title": "Recipe %d" % i, "cat": "Dinner",
                    "status": "In rotation", "cuisine": "Italian",
                    "ingredients": "flour\nwater", "instructions": "Mix.",
                    "equipment": ["Oven"], "tools": ["spoon"],
                    "steps": [{"t": 30, "l": "Prep", "h": "prep"}],
                }
                row = recipe_to_row(rid, body)
                row.pop("image_url", None)
                session.execute(
                    text(
                        "INSERT INTO recipes (id, title, category, status, cuisine, protein, "
                        "prep_time, cook_time, passive_time, passive_why, servings, difficulty, "
                        "rating, favorite, url, notes, swaps, time_saver, ingredients, instructions) "
                        "VALUES (:id, :title, :category, :status, :cuisine, :protein, "
                        ":prep_time, :cook_time, :passive_time, :passive_why, :servings, :difficulty, "
                        ":rating, :favorite, :url, :notes, :swaps, :time_saver, :ingredients, :instructions)"
                    ),
                    row,
                )
                session.flush()
                repo.write_children(session, rid, body)
                session.execute(text(
                    "INSERT INTO cook_log (id, recipe_id, cooked_on, rating) VALUES (:i, :r, '2026-11-01', 4)"),
                    {"i": repo.new_id(), "r": rid})
            session.commit()
            yield session
        engine.dispose()

    def test_it_is_copied_before_anything_is_applied(self, aged, tmp_path, monkeypatch):
        """core/before_update.py: undoing a deploy needs the data as it was."""
        monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backups"))
        migrate.run_migrations(aged)
        (copy,) = (tmp_path / "backups" / "before-update").iterdir()
        assert copy.name == "aged.{}.db".format(EXPECTED[-5].removesuffix(".sql"))
        with sessionmaker(bind=create_engine("sqlite:///%s" % copy))() as session:
            assert session.execute(text("SELECT COUNT(*) FROM recipes")).scalar() == 5
            assert migrate.pending(session) == EXPECTED[-5:]

    def test_only_the_new_migration_runs(self, aged):
        applied = migrate.run_migrations(aged)
        assert applied == EXPECTED[-5:], (
            "an existing database should receive only what it has not seen; "
            "it got %s" % applied)

    def test_every_recipe_survives(self, aged):
        from kitchen import repo

        before = dict(aged.execute(text("SELECT id, title FROM recipes")).all())
        assert len(before) == 5, "the fixture did not seed what it claims to"
        migrate.run_migrations(aged)
        aged.commit()
        after = {r["id"]: r["title"] for r in repo.list_recipes(aged)}
        assert after == before

    def test_the_children_survive_too(self, aged):
        """Equipment, tools and steps live in Core tables with no primary key.
        They are the rows most likely to be lost by a table rebuild."""
        from kitchen import repo

        ids = list(aged.execute(text("SELECT id FROM recipes")).scalars())
        before = {
            rid: (
                list(aged.execute(
                    text("SELECT item FROM recipe_equipment WHERE recipe_id = :r"), {"r": rid}
                ).scalars()),
                list(aged.execute(
                    text("SELECT item FROM recipe_tools WHERE recipe_id = :r ORDER BY sort"), {"r": rid}
                ).scalars()),
                [
                    {"t": r[0], "l": r[1], "h": r[2] or ""}
                    for r in aged.execute(
                        text("SELECT t_minus, label, kind FROM recipe_steps WHERE recipe_id = :r ORDER BY t_minus DESC"),
                        {"r": rid},
                    ).all()
                ],
            )
            for rid in ids
        }
        migrate.run_migrations(aged)
        aged.commit()
        after = {
            r["id"]: (r["equipment"], r["tools"], r["steps"])
            for r in repo.list_recipes(aged)
        }
        assert after == before

    def test_the_new_tables_are_usable_afterwards_and_every_recipe_is_the_owners(self, aged):
        from core import attribution
        from kitchen import repo

        migrate.run_migrations(aged)
        aged.commit()
        recipe_id = repo.list_recipes(aged)[0]["id"]
        repo.add_planned(aged, {"date": "2031-09-15", "recipeId": recipe_id})
        aged.commit()
        assert len(repo.list_planned(aged, "2031-09-15", "2031-09-15")) == 1
        # The recipes that were already there are the owner's, from before this was kept.
        items = attribution.report(aged.connection().connection, ["recipe"])["items"]
        assert len(items) == 5
        assert {(i["added"]["person"], i["added"]["via"]) for i in items} == {("me", "backfill")}

    def test_every_cook_already_logged_is_the_owners(self, aged):
        """007 adds who cooked it; every entry before it is his."""
        migrate.run_migrations(aged)
        aged.commit()
        who = set(aged.execute(text("SELECT cooked_by FROM cook_log")).scalars())
        assert who == {"me"}
        assert aged.execute(text("SELECT COUNT(*) FROM cook_log")).scalar_one() == 5

    def test_the_result_passes_the_startup_check(self, aged):
        migrate.run_migrations(aged)
        aged.commit()
        _db.verify_schema(aged.get_bind())

    def test_a_second_start_applies_nothing(self, aged):
        migrate.run_migrations(aged)
        aged.commit()
        assert migrate.run_migrations(aged) == []


def write(directory, name, sql):
    (directory / name).write_text(sql, encoding="utf-8")


class TestARebuildDoesNotCascadeThroughItsChildren:
    """The bug this class exists for, and in career it destroyed data.

    SQLite cannot add a CHECK constraint in place, so widening one means
    rebuilding the table: create, copy, drop, rename. `DROP TABLE` with foreign
    keys enforced runs the parent's delete rules *first* — so dropping the old
    table cascades through everything that references it. career's
    `document_achievements` references `documents` ON DELETE CASCADE, and
    rebuilding `documents` to add one date check silently emptied the record of
    which résumé asserted which claim. Nothing errored; the migration reported
    success.

    Kitchen has the same runner and the same exposure: `make_engine` sets
    `PRAGMA foreign_keys = ON` on every connection, and `001_init.sql` and
    `005_add_planned_meals.sql` both hang children off recipes ON DELETE
    CASCADE. It has not bitten yet only because no kitchen migration has
    needed a rebuild — which is a fact about the files, not about the runner.
    """

    @pytest.fixture
    def steps(self, tmp_path, monkeypatch):
        directory = tmp_path / "migrations"
        directory.mkdir()
        monkeypatch.setattr(migrate, "MIGRATIONS_DIR", str(directory))
        return directory

    @pytest.fixture
    def session(self, tmp_path):
        """The app's own engine, not a bare one: the pragma that makes this
        dangerous is set in `make_engine`, so a fixture that skips it would
        test a connection the server never has."""
        engine = _db.make_engine(str(tmp_path / "enforced.db"))
        maker = sessionmaker(bind=engine)
        with maker() as session:
            yield session
        engine.dispose()

    def _parent_and_child(self, session):
        session.execute(text(
            "CREATE TABLE parent (id INTEGER PRIMARY KEY, note TEXT NOT NULL DEFAULT '')"))
        session.execute(text(
            "CREATE TABLE child ("
            "  parent_id INTEGER NOT NULL REFERENCES parent(id) ON DELETE CASCADE,"
            "  tag TEXT NOT NULL)"))
        session.execute(text("INSERT INTO parent (id, note) VALUES (1, 'kept')"))
        session.execute(text("INSERT INTO child VALUES (1, 'also kept')"))
        session.commit()
        assert session.execute(text("PRAGMA foreign_keys")).scalar() == 1, (
            "make_engine no longer enforces foreign keys — this whole class is "
            "testing a hazard that would no longer exist")

    REBUILD = """
        CREATE TABLE parent_new (
          id INTEGER PRIMARY KEY,
          note TEXT NOT NULL DEFAULT '' CHECK (note <> 'forbidden')
        );
        INSERT INTO parent_new (id, note) SELECT id, note FROM parent;
        DROP TABLE parent;
        ALTER TABLE parent_new RENAME TO parent;
    """

    def test_the_children_survive(self, session, steps):
        self._parent_and_child(session)
        write(steps, "001_rebuild.sql", self.REBUILD)

        migrate.run_migrations(session)

        assert session.execute(text("SELECT COUNT(*) FROM parent")).scalar() == 1
        assert session.execute(text("SELECT COUNT(*) FROM child")).scalar() == 1

    def test_the_new_constraint_is_actually_there(self, session, steps):
        """Turning enforcement off for the rebuild must not turn off the point
        of the rebuild."""
        self._parent_and_child(session)
        write(steps, "001_rebuild.sql", self.REBUILD)
        migrate.run_migrations(session)

        with pytest.raises(IntegrityError):
            session.execute(text("INSERT INTO parent (id, note) VALUES (2, 'forbidden')"))
        session.rollback()

    def test_enforcement_is_back_on_afterwards(self, session, steps):
        """A runner that leaves foreign keys off is worse than the bug it
        fixed: every cascade in the schema silently stops happening, for the
        life of the connection — and kitchen's connections are long-lived."""
        self._parent_and_child(session)
        write(steps, "001_rebuild.sql", self.REBUILD)
        migrate.run_migrations(session)

        assert session.execute(text("PRAGMA foreign_keys")).scalar() == 1
        session.execute(text("DELETE FROM parent WHERE id = 1"))
        assert session.execute(text("SELECT COUNT(*) FROM child")).scalar() == 0

    def test_it_leaves_enforcement_alone_where_it_was_already_off(self, tmp_path, steps):
        """Every other test in this file builds its engine with a bare
        `create_engine`, which does not enable them. Turning them *on* as a
        side effect of migrating would change what those migrations mean."""
        engine = create_engine("sqlite:///%s" % (tmp_path / "unenforced.db"))
        maker = sessionmaker(bind=engine)
        with maker() as session:
            assert session.execute(text("PRAGMA foreign_keys")).scalar() == 0
            write(steps, "001_a.sql", "CREATE TABLE a (id INTEGER PRIMARY KEY);")
            migrate.run_migrations(session)
            assert session.execute(text("PRAGMA foreign_keys")).scalar() == 0
        engine.dispose()

    def test_a_rebuild_that_orphans_a_row_is_refused(self, session, steps):
        """Enforcement is off during the script, so the check has to happen by
        hand — while the transaction can still be rolled back. A migration that
        drops a parent row out from under its children must not commit."""
        self._parent_and_child(session)
        write(steps, "001_bad.sql", """
            CREATE TABLE parent_new (id INTEGER PRIMARY KEY, note TEXT NOT NULL DEFAULT '');
            INSERT INTO parent_new (id, note) SELECT id, note FROM parent WHERE id <> 1;
            DROP TABLE parent;
            ALTER TABLE parent_new RENAME TO parent;
        """)

        with pytest.raises(migrate.MigrationError, match="orphan"):
            migrate.run_migrations(session)

        assert session.execute(text("SELECT COUNT(*) FROM parent")).scalar() == 1
        assert session.execute(text("SELECT COUNT(*) FROM child")).scalar() == 1
        assert session.execute(text("PRAGMA foreign_keys")).scalar() == 1


class TestAFailedMigrationLeavesNothingHalfDone:
    """`executescript` commits as it goes unless the script opens a transaction
    itself. A rebuild that failed after its DROP took the table with it, and
    the next boot found a half-migrated database that would never migrate: the
    CREATE at the top of the file collides with the leftover `_new` table."""

    @pytest.fixture
    def steps(self, tmp_path, monkeypatch):
        directory = tmp_path / "migrations"
        directory.mkdir()
        monkeypatch.setattr(migrate, "MIGRATIONS_DIR", str(directory))
        return directory

    @pytest.fixture
    def session(self, tmp_path):
        engine = _db.make_engine(str(tmp_path / "halfway.db"))
        maker = sessionmaker(bind=engine)
        with maker() as session:
            yield session
        engine.dispose()

    def test_a_failure_after_a_drop_does_not_lose_the_table(self, session, steps):
        session.execute(text("CREATE TABLE thing (id INTEGER PRIMARY KEY, body TEXT)"))
        session.execute(text("INSERT INTO thing VALUES (1, 'irreplaceable')"))
        session.commit()

        write(steps, "001_half.sql", """
            CREATE TABLE thing_new (id INTEGER PRIMARY KEY, body TEXT NOT NULL);
            INSERT INTO thing_new SELECT id, body FROM thing;
            DROP TABLE thing;
            ALTER TABLE thing_new RENAME TO thing;
            SELECT this_column_does_not_exist FROM thing;
        """)

        with pytest.raises(migrate.MigrationError):
            migrate.run_migrations(session)

        assert session.execute(text("SELECT body FROM thing")).scalar() == "irreplaceable"

    def test_a_failed_migration_is_not_recorded_as_applied(self, session, steps):
        write(steps, "001_bad.sql", "CREATE TABLE ok (id INTEGER); SELECT nope;")

        with pytest.raises(migrate.MigrationError):
            migrate.run_migrations(session)

        # Not "applied and broken": it has to be retried on the next boot, and
        # the half of it that did run must not be sitting there to collide with
        # the retry.
        assert migrate.pending(session) == ["001_bad.sql"]
        assert session.execute(text(
            "SELECT COUNT(*) FROM sqlite_master WHERE name = 'ok'")).scalar() == 0
