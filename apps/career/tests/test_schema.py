"""Guards on the career schema.

A schema test earns its place when the constraint is the feature. Here it is:
this database exists so that nothing downstream can assert a fact it was not
given, and every check below is one of the ways that guarantee could quietly
stop holding.

The date tests are the ones to keep. `2021-13` matches a GLOB of digits
perfectly, sorts between December and the following January, and is never
noticed again — the same shape-not-range mistake that reached production in
`apps/city/city.py` and had to be fixed there too.
"""

import sqlite3

import pytest

from core import migrate

MIGRATIONS = __file__.rsplit("/tests/", 1)[0] + "/migrations"


@pytest.fixture
def db():
    conn = sqlite3.connect(":memory:")
    # Autocommit. `rejects` below probes writes that are supposed to fail, and
    # under Python's implicit transactions a rollback there would also undo the
    # fixture rows the probe depends on — which is exactly what it did on the
    # first run of this file. In autocommit a refused statement simply leaves
    # nothing behind.
    conn.isolation_level = None
    # Per-connection, always: SQLite silently ignores every REFERENCES clause
    # without it, so the cascades below become decoration.
    conn.execute("PRAGMA foreign_keys = ON")
    migrate.run(conn, MIGRATIONS)
    yield conn
    conn.close()


def rejects(db, sql, args=()):
    """True when the database refuses the write."""
    try:
        db.execute(sql, args)
    except sqlite3.IntegrityError:
        return True
    return False


class TestDatesAreCheckedForRangeNotJustShape:
    @pytest.mark.parametrize("value", ["2021-13", "2021-00", "2021-99"])
    def test_an_impossible_month_is_refused(self, db, value):
        assert rejects(
            db, "INSERT INTO roles (company,title,started_on) VALUES ('X','Y',?)", (value,)
        )

    @pytest.mark.parametrize("value", ["Jan 2021", "2021", "2021-1", "21-01", ""])
    def test_a_malformed_date_is_refused(self, db, value):
        assert rejects(
            db, "INSERT INTO roles (company,title,started_on) VALUES ('X','Y',?)", (value,)
        )

    @pytest.mark.parametrize("value", ["2021-01", "2021-12", "1999-06"])
    def test_a_real_month_is_accepted(self, db, value):
        db.execute("INSERT INTO roles (company,title,started_on) VALUES ('X','Y',?)", (value,))

    def test_a_role_cannot_end_before_it_starts(self, db):
        assert rejects(
            db,
            "INSERT INTO roles (company,title,started_on,ended_on) "
            "VALUES ('X','Y','2021-05','2019-01')",
        )

    def test_a_blank_end_date_means_current(self, db):
        db.execute(
            "INSERT INTO roles (company,title,started_on,ended_on) "
            "VALUES ('Northwind','Global Field Architect','2026-01','')"
        )

    def test_an_impossible_day_in_as_of_is_refused(self, db):
        db.execute("INSERT INTO roles (id,company,title,started_on) VALUES (1,'X','Y','2021-01')")
        assert rejects(
            db, "INSERT INTO achievements (role_id,body,as_of) VALUES (1,'x',?)", ("2026-01-32",)
        )
        assert rejects(
            db, "INSERT INTO achievements (role_id,body,as_of) VALUES (1,'x',?)", ("2026-13-01",)
        )
        db.execute("INSERT INTO achievements (role_id,body,as_of) VALUES (1,'x','2026-09-08')")


class TestTheVocabulariesAreClosed:
    """`confidence` and `sensitivity` gate whether a claim may lead a résumé
    or appear in a cover letter at all. A typo that produced a fourth value
    would pass every downstream `if` and land in the 'not restricted' branch."""

    @pytest.fixture(autouse=True)
    def _role(self, db):
        db.execute("INSERT INTO roles (id,company,title,started_on) VALUES (1,'X','Y','2021-01')")

    def test_confidence_is_one_of_three(self, db):
        assert rejects(db, "INSERT INTO achievements (role_id,body,confidence) VALUES (1,'x','vibes')")
        for value in ("documented", "remembered", "estimated"):
            db.execute(
                "INSERT INTO achievements (role_id,body,confidence) VALUES (1,'x',?)", (value,)
            )

    def test_sensitivity_is_one_of_two(self, db):
        assert rejects(db, "INSERT INTO achievements (role_id,body,sensitivity) VALUES (1,'x','secret')")

    def test_confidence_defaults_to_documented(self, db):
        """The permissive default is deliberate — most rows are documented —
        which is exactly why the import has to set it explicitly on the ones
        that are not."""
        db.execute("INSERT INTO achievements (id,role_id,body) VALUES (7,1,'x')")
        assert db.execute("SELECT confidence FROM achievements WHERE id=7").fetchone()[0] == "documented"

    def test_a_talk_kind_is_closed_too(self, db):
        assert rejects(db, "INSERT INTO talks (title,kind) VALUES ('t','tweet')")

    def test_regions_cannot_be_negative(self, db):
        assert rejects(db, "INSERT INTO talks (title,regions) VALUES ('t',-1)")


class TestThereIsExactlyOneOfWhatMustBeUnique:
    def test_a_second_profile_row_is_refused(self, db):
        db.execute("INSERT INTO profile (id,full_name) VALUES (1,'Alex Rivera')")
        assert rejects(db, "INSERT INTO profile (id,full_name) VALUES (2,'Someone Else')")

    def test_one_summary_per_target(self, db):
        db.execute("INSERT INTO summaries (target_key,body) VALUES ('field-cto','first')")
        assert rejects(db, "INSERT INTO summaries (target_key,body) VALUES ('field-cto','second')")

    def test_only_one_untargeted_default_summary(self, db):
        """SQLite treats every NULL as distinct, so a plain UNIQUE would allow
        any number of defaults and the renderer would pick one arbitrarily."""
        db.execute("INSERT INTO summaries (target_key,body) VALUES (NULL,'the default')")
        assert rejects(db, "INSERT INTO summaries (target_key,body) VALUES (NULL,'another default')")

    def test_an_exclusion_phrase_cannot_be_duplicated(self, db):
        db.execute("INSERT INTO exclusions (phrase) VALUES ('Property Management LLC')")
        assert rejects(db, "INSERT INTO exclusions (phrase) VALUES ('Property Management LLC')")


class TestReferencesHold:
    @pytest.fixture(autouse=True)
    def _role(self, db):
        db.execute("INSERT INTO roles (id,company,title,started_on) VALUES (1,'X','Y','2021-01')")
        db.execute("INSERT INTO achievements (id,role_id,body) VALUES (1,1,'did a thing')")

    def test_an_achievement_needs_a_real_role(self, db):
        assert rejects(db, "INSERT INTO achievements (role_id,body) VALUES (99,'orphan')")

    def test_a_tag_needs_a_real_target(self, db):
        assert rejects(db, "INSERT INTO achievement_targets (achievement_id,target_key) VALUES (1,'nope')")

    def test_deleting_a_role_takes_its_achievements_and_tags(self, db):
        db.execute("INSERT INTO achievement_targets (achievement_id,target_key) VALUES (1,'field-cto')")
        db.execute("DELETE FROM roles WHERE id=1")

        assert db.execute("SELECT COUNT(*) FROM achievements").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM achievement_targets").fetchone()[0] == 0

    def test_one_achievement_can_serve_several_targets(self, db):
        """The reason for the join table: the Salesforce OEM story is a product
        story to one reader and a partnership story to another."""
        db.execute("INSERT INTO achievement_targets (achievement_id,target_key,weight) VALUES (1,'field-cto',10)")
        db.execute("INSERT INTO achievement_targets (achievement_id,target_key,weight) VALUES (1,'alliances',5)")

        assert db.execute("SELECT COUNT(*) FROM achievement_targets WHERE achievement_id=1").fetchone()[0] == 2

    def test_the_same_pair_cannot_be_tagged_twice(self, db):
        db.execute("INSERT INTO achievement_targets (achievement_id,target_key) VALUES (1,'field-cto')")
        assert rejects(db, "INSERT INTO achievement_targets (achievement_id,target_key) VALUES (1,'field-cto')")


class TestWhatShipsOnAFreshBox:
    def test_the_five_target_lanes_are_seeded(self, db):
        """Structural, not personal. An empty `targets` table makes
        `achievement_targets` unusable, so these ship with the schema —
        unlike history, which is imported and never lives in this repo."""
        keys = {row[0] for row in db.execute("SELECT key FROM targets")}
        assert keys == {"field-cto", "alliances", "gtm", "solutions", "founder"}

    def test_no_personal_history_ships_with_the_schema(self, db):
        """The migration must not carry résumé content. If this ever fails,
        someone has put a real employer in a file that lives in git."""
        for table in ("profile", "roles", "achievements", "talks", "education", "exclusions", "summaries"):
            assert db.execute("SELECT COUNT(*) FROM {}".format(table)).fetchone()[0] == 0, table

    def test_the_migration_is_recorded_so_it_never_reruns(self, db):
        assert migrate.pending(db, MIGRATIONS) == []


class TestATalkCarriesWhatWasSaid:
    def test_the_column_exists_and_defaults_to_empty(self, db):
        db.execute("INSERT INTO talks (title) VALUES ('A keynote')")
        assert db.execute("SELECT transcript FROM talks").fetchone()[0] == ""

    def test_it_holds_an_hour_of_speaking(self, db):
        """Not a synthetic size: forty thousand characters is roughly an hour
        at speaking pace, which is what a keynote actually is."""
        db.execute("INSERT INTO talks (title, transcript) VALUES ('K', ?)", ("x" * 40000,))
        assert len(db.execute("SELECT transcript FROM talks").fetchone()[0]) == 40000

    def test_the_series_checks_from_005_survived_the_alter(self, db):
        """A plain ALTER rather than a rebuild — which is only safe if the
        constraints it inherits are still enforced afterwards."""
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO talks (title, times) VALUES ('K', 0)")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "INSERT INTO talks (title, happened_on, through) VALUES ('K', '2026', '2024')")


class TestASentDateIsRangeCheckedLikeEveryOtherDate:
    """001 set the rule and `documents.sent_at` was the one column that missed
    it — written before anything could set it. It takes input now."""

    @pytest.mark.parametrize("value", ["2026-13-01", "2026-00-01", "2026-01-32",
                                       "2026-01", "yesterday", "01/02/2026"])
    def test_a_date_that_is_not_one_is_refused(self, db, value):
        db.execute("INSERT INTO documents (id, content) VALUES (1, '{}')")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE documents SET sent_at = ? WHERE id = 1", (value,))

    def test_a_real_date_is_accepted_and_blank_means_not_sent(self, db):
        db.execute("INSERT INTO documents (id, content, sent_at) VALUES (1, '{}', '2026-09-08')")
        db.execute("INSERT INTO documents (id, content) VALUES (2, '{}')")
        assert db.execute("SELECT sent_at FROM documents ORDER BY id").fetchall() \
            == [("2026-09-08",), ("",)]

    def test_the_rebuild_kept_what_the_table_had(self, db):
        """A rebuild is the step where a column quietly goes missing."""
        columns = {row[1] for row in db.execute("PRAGMA table_info(documents)")}
        assert columns == {
            "id", "kind", "target_key", "company", "role_title", "job_text",
            "content", "provider", "verified", "problems", "sent_at", "created_at",
            # 011. Listed rather than ignored: this test exists to notice a
            # rebuild dropping a column, and a loose assertion would not.
            "template"}

    def test_the_index_survived_the_rebuild(self, db):
        """DROP TABLE takes its indexes with it, and a rebuild that forgets to
        recreate one turns the documents list into a scan that nobody notices
        until there are two hundred of them."""
        names = {row[1] for row in db.execute("PRAGMA index_list(documents)")}
        assert "documents_by_date" in names

    def test_the_kind_and_verified_checks_survived_too(self, db):
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO documents (content, kind) VALUES ('{}', 'postcard')")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO documents (content, verified) VALUES ('{}', 2)")

    def test_the_target_reference_survived(self, db):
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO documents (content, target_key) VALUES ('{}', 'nope')")


class TestAchievementIdsAreNotReused:
    """013 rebuilds the table the record is in, so what it held is checked row by row."""

    @pytest.fixture
    def rebuilt(self, tmp_path):
        import os
        import shutil
        before = tmp_path / "before"
        before.mkdir()
        for name in sorted(os.listdir(MIGRATIONS)):
            if name < "013":
                shutil.copy(os.path.join(MIGRATIONS, name), str(before / name))
        conn = sqlite3.connect(str(tmp_path / "career.db"))
        conn.execute("PRAGMA foreign_keys = ON")
        migrate.run(conn, str(before))
        conn.executescript("""
            INSERT INTO roles (id, company, title, started_on) VALUES (1, 'X', 'Y', '2021-01');
            INSERT INTO achievements (id, role_id, body, confidence, sensitivity, as_of, archived, sort, origin)
              VALUES (3, 1, 'One.', 'remembered', 'internal', '2021-05-06', 1, 4, 'typed'), (5, 1, 'Two.', 'documented', 'public', '', 0, 0, 'answered');
            INSERT INTO achievement_targets SELECT 3, key, 7 FROM targets LIMIT 1;
            INSERT INTO documents (id, content) VALUES (1, '{}');
            INSERT INTO document_achievements (document_id, achievement_id, position) VALUES (1, 9, 0);
            INSERT INTO notion_tombstones (table_name, app_id) VALUES ('achievements', 8), ('talks', 2), ('talks', 4);
            INSERT INTO notion_pending (table_name, row_id) VALUES ('talks', 4);
        """)
        rows = conn.execute("SELECT * FROM achievements ORDER BY id").fetchall()
        assert migrate.run(conn, MIGRATIONS)[0] == "013_ids_and_restores.sql"
        yield conn, rows
        conn.close()

    def test_every_row_its_tags_and_its_index_came_through(self, rebuilt):
        conn, rows = rebuilt
        assert conn.execute("SELECT * FROM achievements ORDER BY id").fetchall() == rows
        assert conn.execute("SELECT achievement_id, weight FROM achievement_targets").fetchall() == [(3, 7)]
        assert "achievements_by_role" in {row[1] for row in conn.execute("PRAGMA index_list(achievements)")}

    def test_the_next_id_is_above_every_one_ever_named(self, rebuilt):
        conn, _ = rebuilt
        assert conn.execute("INSERT INTO achievements (role_id, body) VALUES (1, 'Three.')").lastrowid == 10

    def test_the_checks_and_the_cascade_came_through(self, rebuilt):
        conn, _ = rebuilt
        for column, value in (("confidence", "sure"), ("sensitivity", "secret"), ("as_of", "2021-13-01"), ("archived", 2)):
            assert rejects(conn, "UPDATE achievements SET {} = ? WHERE id = 3".format(column), (value,))
        assert rejects(conn, "INSERT INTO achievements (role_id, body) VALUES (99, 'x')")
        conn.execute("DELETE FROM roles")
        assert conn.execute("SELECT COUNT(*) FROM achievement_targets").fetchone()[0] == 0

    def test_a_delete_that_had_reached_notion_is_marked_so(self, rebuilt):
        conn, _ = rebuilt
        assert conn.execute("SELECT table_name, app_id, trashed_at != '' FROM notion_tombstones ORDER BY 1, 2").fetchall() \
            == [("achievements", 8, 1), ("talks", 2, 1), ("talks", 4, 0)]
