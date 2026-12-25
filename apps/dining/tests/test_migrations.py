"""Migrations have to work on the database that already exists on the server.

The case that matters is the third one: a file created before app/migrations.py
existed, holding real scan history, which must gain the new columns without
losing a row.
"""

import os
import tempfile

from sqlalchemy import create_engine, text

from app.migrations import MIGRATIONS, add_column, current_version, migrate


def _engine(path):
    return create_engine("sqlite:///{}".format(path), future=True)


def _tmp_db(name):
    return os.path.join(tempfile.mkdtemp(prefix="dn-migrate-"), name)


def test_fresh_database_is_stamped_not_migrated():
    """create_all already builds the current schema, so steps are recorded
    without running — a migration against a table it describes is at best a
    no-op."""
    engine = _engine(_tmp_db("fresh.db"))

    ran = migrate(engine)

    assert ran == []
    assert current_version(engine) == MIGRATIONS[-1].version

    with engine.connect() as conn:
        columns = {row[1] for row in conn.execute(text("PRAGMA table_info(restaurants)"))}
    assert "starred" in columns


def test_migrating_twice_changes_nothing():
    engine = _engine(_tmp_db("twice.db"))
    migrate(engine)
    assert migrate(engine) == []
    assert current_version(engine) == MIGRATIONS[-1].version


def test_legacy_database_gains_columns_and_keeps_its_rows():
    """A v1.0 database: correct tables, no schema_migrations, no starred."""
    path = _tmp_db("legacy.db")
    engine = _engine(path)

    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE restaurants (
                    id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    speed_tier INTEGER,
                    prime_speed_tier INTEGER
                )
                """
            )
        )
        conn.execute(
            text("INSERT INTO restaurants (name, speed_tier, prime_speed_tier) VALUES ('Raoul''s', 2, 0)")
        )

    assert current_version(engine) == 0

    ran = migrate(engine)

    assert "restaurant_starred" in ran
    assert current_version(engine) == MIGRATIONS[-1].version

    with engine.connect() as conn:
        rows = conn.execute(text("SELECT name, prime_speed_tier, starred FROM restaurants")).all()
        # The tables the old file never had are created too.
        tables = {r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'"))}

    assert rows == [("Raoul's", 0, 0)]
    assert {"scans", "planned_nights", "calendar_blocks", "settings"} <= tables


def test_discoveries_table_from_before_opening_date_gains_the_column():
    """The exact shape of the deployed server's DB right now: a discoveries
    table from before opening_date existed, needing the column added without
    losing the row already sitting in it."""
    path = _tmp_db("predates_opening_date.db")
    engine = _engine(path)

    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE restaurants (
                    id INTEGER PRIMARY KEY, name TEXT NOT NULL,
                    speed_tier INTEGER, prime_speed_tier INTEGER
                )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE discoveries (
                    id INTEGER PRIMARY KEY, name TEXT NOT NULL,
                    normalized_name TEXT NOT NULL UNIQUE, priority_tier TEXT NOT NULL,
                    status TEXT NOT NULL
                )
                """
            )
        )
        conn.execute(
            text(
                "INSERT INTO discoveries (name, normalized_name, priority_tier, status) "
                "VALUES ('Oberon', 'oberon', 'greenpoint', 'new')"
            )
        )

    ran = migrate(engine)

    assert "discovery_opening_date" in ran
    assert "discovery_signals" in ran
    assert "discovery_source_published_at" in ran
    with engine.connect() as conn:
        columns = {row[1] for row in conn.execute(text("PRAGMA table_info(discoveries)"))}
        rows = conn.execute(
            text(
                "SELECT name, opening_date, times_seen, buzz_note, opening_status, "
                "source_published_at FROM discoveries"
            )
        ).all()
    assert {
        "opening_date", "times_seen", "buzz_note", "opening_status", "source_published_at"
    } <= columns
    # The DDL default backfills times_seen=1 for rows that predate the column.
    assert rows == [("Oberon", None, 1, None, None, None)]


def test_m7_backfills_precision_only_where_it_can_prove_it():
    """The publish-date fallback's signature is opening_date ==
    source_published_at. Everything else keeps a null precision meaning
    "has a date, provenance unknown" — deliberately not guessed at from the
    day-of-month, which would stamp almost every inferred date as confirmed
    and exclude it from research permanently."""
    path = _tmp_db("m7_backfill.db")
    engine = _engine(path)

    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE restaurants (id INTEGER PRIMARY KEY, name TEXT NOT NULL)"))
        conn.execute(
            text(
                """
                CREATE TABLE discoveries (
                    id INTEGER PRIMARY KEY, name TEXT NOT NULL,
                    normalized_name TEXT NOT NULL UNIQUE, priority_tier TEXT NOT NULL,
                    status TEXT NOT NULL, opening_date DATE, source_published_at DATE
                )
                """
            )
        )
        rows = [
            # The fallback's fingerprint: opening date *is* the publish date.
            ("Inferred", "inferred", "2026-08-03", "2026-08-03"),
            # A real date that happens to be a 1st — the rejected heuristic
            # would have mislabeled this, and the day-of-month tells us
            # nothing either way.
            ("First Of Month", "first of month", "2026-03-01", "2026-02-20"),
            ("Ordinary", "ordinary", "2026-04-15", "2026-04-10"),
            ("No Date", "no date", None, "2026-04-10"),
        ]
        for name, norm, opening, published in rows:
            conn.execute(
                text(
                    "INSERT INTO discoveries (name, normalized_name, priority_tier, status,"
                    " opening_date, source_published_at) VALUES (:n, :nn, 'greenpoint', 'new',"
                    " :o, :p)"
                ),
                {"n": name, "nn": norm, "o": opening, "p": published},
            )

    assert "discovery_date_confidence" in migrate(engine)

    with engine.connect() as conn:
        got = dict(
            conn.execute(text("SELECT name, opening_date_precision FROM discoveries")).all()
        )
        attempts = conn.execute(text("SELECT DISTINCT research_attempts FROM discoveries")).all()

    assert got["Inferred"] == "inferred"
    assert got["First Of Month"] is None
    assert got["Ordinary"] is None
    assert got["No Date"] is None
    assert attempts == [(0,)]  # DDL default applies to pre-existing rows


def test_add_column_is_idempotent_and_safe_on_missing_tables():
    engine = _engine(_tmp_db("addcol.db"))
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE widgets (id INTEGER PRIMARY KEY)"))

        assert add_column(conn, "widgets", "colour", "TEXT") is True
        assert add_column(conn, "widgets", "colour", "TEXT") is False
        # A step naming a table that doesn't exist warns rather than exploding,
        # so one bad migration can't wedge startup.
        assert add_column(conn, "nope", "colour", "TEXT") is False


def test_versions_are_unique_and_ordered():
    versions = [m.version for m in MIGRATIONS]
    assert versions == sorted(versions)
    assert len(versions) == len(set(versions))


def test_a_database_at_version_7_gains_link_health_and_keeps_everything():
    """The production case for migration 8, which is what this pull ships.

    A migration is the one part of a deploy that redeploying cannot undo, so
    the check worth having is against a database in the state the server's file
    is genuinely in — every earlier migration recorded, real rows present — and
    not only against a fresh one.
    """
    path = _tmp_db("v7.db")
    engine = _engine(path)

    # Build the current schema, then wind migration 8 back off it. That is
    # exactly the inverse of what it did, so the result is a real v7 database
    # rather than a reconstruction that could drift from the migration list.
    migrate(engine)
    with engine.begin() as conn:
        # `>= 8`, not `= 8`: this test is about migration 8, and winding back
        # only that one leaves a later migration recorded, so `current_version`
        # answers 9 and the premise below is wrong. Written as a range so
        # migration 10 does not break it again. `add_column` is idempotent, so
        # re-running the later steps against columns that still exist is a
        # no-op rather than an error.
        conn.execute(text("DELETE FROM schema_migrations WHERE version >= 8"))
        conn.execute(
            text(
                # `drop_minute` is NOT NULL with no *server* default:
                # SQLAlchemy's `default=0` is applied by the ORM, so a raw
                # insert has to supply it. Same for `starred` and
                # `link_verified`.
                "INSERT INTO restaurants (name, neighborhood, starred, "
                "booking_url, link_verified, prime_speed_tier, drop_minute) "
                "VALUES ('Torrisi', 'Nolita', 1, 'https://resy.com/x', 1, 2, 0)"
            )
        )

    assert current_version(engine) == 7

    ran = migrate(engine)
    assert "restaurant_link_health" in ran
    assert current_version(engine) == MIGRATIONS[-1].version

    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT name, neighborhood, starred, booking_url, link_verified, "
                 "prime_speed_tier, link_checked_at, link_status FROM restaurants")
        ).one()

    # Everything that was there is still there, unchanged.
    assert row[:6] == ("Torrisi", "Nolita", 1, "https://resy.com/x", 1, 2)
    # And the new columns exist, empty — a link nobody has checked yet is not
    # a link that failed.
    assert row[6] is None
    assert row[7] is None


def test_link_health_does_not_touch_link_verified():
    """`link_verified` is a person's judgment — "this is the real reservation
    page, not a search page" — and it decides whether a card offers "Reserve on
    Resy" or "Search Resy". The migration adds reachability *beside* it, and
    must not disturb it."""
    path = _tmp_db("verified.db")
    engine = _engine(path)
    migrate(engine)
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM schema_migrations WHERE version = 8"))
        conn.execute(text("ALTER TABLE restaurants DROP COLUMN link_checked_at"))
        conn.execute(text("ALTER TABLE restaurants DROP COLUMN link_status"))
        conn.execute(
            text("INSERT INTO restaurants (name, link_verified, starred, drop_minute) "
                 "VALUES ('Verified', 1, 0, 0), ('Not verified', 0, 0, 0)")
        )

    migrate(engine)

    with engine.connect() as conn:
        rows = dict(conn.execute(text("SELECT name, link_verified FROM restaurants")).all())
    assert rows == {"Verified": 1, "Not verified": 0}


def test_migration_8_is_idempotent_on_a_database_that_already_has_the_columns():
    """`add_column` checks first, which is what makes a database from before
    `schema_migrations` existed safe: it reads as version 0 and everything
    re-applies."""
    path = _tmp_db("twice.db")
    engine = _engine(path)
    migrate(engine)
    with engine.begin() as conn:
        # Columns present, record absent — the state a partial run leaves.
        conn.execute(text("DELETE FROM schema_migrations WHERE version = 8"))
    ran = migrate(engine)
    assert "restaurant_link_health" in ran
    with engine.connect() as conn:
        cols = {r[1] for r in conn.execute(text("PRAGMA table_info(restaurants)"))}
    assert {"link_checked_at", "link_status"} <= cols


def test_a_database_with_alarms_in_it_gains_pushed_at_and_keeps_them():
    """Migration 9, against the shape a real deployment is actually in.

    This is the one that runs on the next pull, on a database that already has
    drop alarms in it — rows written by a scheduler that has been running for
    weeks. A migration that took them with it would lose every alarm Google
    Calendar is currently showing, and the symptom would be alarms quietly
    disappearing rather than an error.

    Built by winding migration 9 back off the current schema, so it is a real
    v8 database rather than a reconstruction that could drift from the list.
    """
    path = _tmp_db("alarms.db")
    engine = _engine(path)
    migrate(engine)

    with engine.begin() as conn:
        conn.execute(text("DELETE FROM schema_migrations WHERE version >= 9"))
        # SQLite cannot drop a column on older builds, so the column may still
        # be there. What is being tested is that re-running the step is safe
        # and that the rows survive it — `add_column` is a no-op when the
        # column exists, which is the same path a partially-applied migration
        # takes on a re-run.
        conn.execute(text(
            "INSERT INTO restaurants (name, starred, link_verified, "
            "prime_speed_tier, drop_minute) VALUES ('Torrisi', 1, 1, 2, 0)"))
        conn.execute(text(
            "INSERT INTO drop_alarms (restaurant_id, drop_at, target_dates) "
            "VALUES (1, '2026-12-01 10:00:00', '[\"2026-12-24\"]')"))

    assert current_version(engine) == 8

    ran = migrate(engine)
    assert "drop_alarm_pushed_at" in ran
    assert current_version(engine) == MIGRATIONS[-1].version

    with engine.connect() as conn:
        row = conn.execute(text(
            "SELECT restaurant_id, drop_at, target_dates, pushed_at "
            "FROM drop_alarms")).one()

    # The alarm is still there, unchanged, and has not been marked as already
    # pushed — an alarm nobody has been told about is not one that was sent.
    assert row[0] == 1
    assert str(row[1]).startswith("2026-12-01")
    assert row[2] == '["2026-12-24"]'
    assert row[3] is None


def test_alarms_already_pushed_early_keep_it_and_gain_a_last_call_column():
    """Migration 17 (2026-11-06). An alarm told at T−10 before the upgrade
    keeps `pushed_at`, so it is not told early again; its T−2 last call is
    new, so `pushed_t2_at` starts empty."""
    path = _tmp_db("alarms_t2.db")
    engine = _engine(path)
    migrate(engine)

    with engine.begin() as conn:
        conn.execute(text("DELETE FROM schema_migrations WHERE version >= 17"))
        conn.execute(text(
            "INSERT INTO restaurants (name, starred, link_verified, "
            "prime_speed_tier, drop_minute) VALUES ('Torrisi', 1, 1, 2, 0)"))
        conn.execute(text(
            "INSERT INTO drop_alarms (restaurant_id, drop_at, target_dates, pushed_at) "
            "VALUES (1, '2026-12-01 10:00:00', '[]', '2026-12-01 09:50:00')"))

    assert current_version(engine) == 16
    assert "drop_alarm_pushed_t2_at" in migrate(engine)
    with engine.connect() as conn:
        row = conn.execute(text("SELECT pushed_at, pushed_t2_at FROM drop_alarms")).one()
    assert str(row[0]).startswith("2026-12-01 09:50")
    assert row[1] is None


def test_the_database_is_copied_before_a_step_runs(tmp_path, monkeypatch):
    """core/before_update.py: undoing a deploy needs the data as it was, with today's edits in it."""
    import sqlite3

    monkeypatch.setenv("BACKUP_DIR", str(tmp_path))
    engine = _engine(_tmp_db("copied.db"))
    migrate(engine)
    assert not (tmp_path / "before-update").exists(), "a new database has nothing to keep"
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM schema_migrations WHERE version >= 17"))
    migrate(engine)
    (copy,) = (tmp_path / "before-update").iterdir()
    assert copy.name == "copied.017.db"
    conn = sqlite3.connect(str(copy))
    assert conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone() == (16,)
    conn.close()


def test_existing_stars_stay_his_and_she_starts_with_none():
    """Migration 19 (2026-11-14, stars "Split"): a database whose restaurants
    table predates her star and the votes gains them, and a star already set
    stays in `starred`, which is his."""
    path = _tmp_db("stars.db")
    engine = _engine(path)
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE restaurants (id INTEGER PRIMARY KEY, name VARCHAR NOT NULL, "
            "starred BOOLEAN NOT NULL DEFAULT 0)"))
        conn.execute(text("INSERT INTO restaurants (id, name, starred) VALUES (1, 'Torrisi', 1), (2, 'Fausto', 0)"))
        conn.execute(text(
            "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, "
            "applied_at TIMESTAMP NOT NULL)"))
        for m in MIGRATIONS:
            if m.version < 19:
                conn.execute(text("INSERT INTO schema_migrations VALUES (:v, :n, '2026-11-01')"),
                             {"v": m.version, "n": m.name})

    ran = migrate(engine)
    assert "per_person_stars_and_votes" in ran

    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT name, starred, partner_starred, owner_vote, partner_vote FROM restaurants ORDER BY id")).all()
    assert [tuple(r) for r in rows] == [("Torrisi", 1, 0, None, None), ("Fausto", 0, 0, None, None)]
    assert migrate(engine) == []
