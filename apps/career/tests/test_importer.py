"""Guards on the one-time history import.

The two properties worth holding are that a broken file leaves *nothing*
behind, and that a successful import cannot run twice. Both fail quietly if
they fail at all: a half-imported career reads as a complete one, and a
double import turns every role into a pair.
"""

import json
import os
import sqlite3

import pytest

from core import migrate
from apps.career import importer

MIGRATIONS = __file__.rsplit("/tests/", 1)[0] + "/migrations"


@pytest.fixture
def db():
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    migrate.run(conn, MIGRATIONS)
    yield conn
    conn.close()


def payload(**overrides):
    """A minimal but complete file, shaped like the real one."""
    base = {
        "version": 1,
        "profile": {"full_name": "Alex Rivera", "location": "Brooklyn, NY"},
        "summaries": [
            {"target_key": None, "body": "The default opening."},
            {"target_key": "field-cto", "body": "The Field CTO opening."},
        ],
        "roles": [
            {
                "company": "Northwind",
                "title": "Global Field Architect, Strategic Alliances",
                "location": "New York, NY",
                "started_on": "2026-01",
                "ended_on": "",
                "sort": 1,
                "achievements": [
                    {
                        "body": "Owns go-to-market strategy across the alliance portfolio.",
                        "confidence": "documented",
                        "targets": {"field-cto": 10, "alliances": 8},
                    },
                    {
                        "body": "Primary technology influencer for 25% of company pipeline.",
                        "confidence": "remembered",
                        "as_of": "2026-09-08",
                        "targets": {"field-cto": 9},
                    },
                ],
            },
            {
                "company": "Swift Creek Property Management",
                "title": "Property Manager",
                "started_on": "2005-08",
                "ended_on": "2012-09",
                "archived": True,
                "sort": 90,
                "achievements": [],
            },
        ],
        "talks": [{"title": "Unstoppable Business", "kind": "keynote", "happened_on": "2026", "regions": 1}],
        "education": [{"institution": "UNC Chapel Hill", "credential": "B.S. Information Science"}],
        "exclusions": [{"phrase": "Property Management LLC", "reason": "never on a résumé"}],
    }
    base.update(overrides)
    return base


class TestASuccessfulImport:
    def test_everything_lands(self, db):
        counts = importer.import_payload(db, payload())

        assert counts == {
            "roles": 2, "achievements": 2, "tags": 3,
            "talks": 1, "education": 1, "exclusions": 1, "summaries": 2,
        }
        assert db.execute("SELECT full_name FROM profile").fetchone()[0] == "Alex Rivera"

    def test_confidence_and_as_of_survive(self, db):
        """The whole reason the columns exist. If the import flattened these,
        a remembered figure would be indistinguishable from a documented one
        and the tailor's guard would have nothing to read."""
        importer.import_payload(db, payload())

        row = db.execute(
            "SELECT confidence, as_of FROM achievements WHERE body LIKE '%pipeline%'"
        ).fetchone()
        assert row == ("remembered", "2026-09-08")

    def test_an_archived_role_stays_archived(self, db):
        importer.import_payload(db, payload())

        archived = db.execute("SELECT company FROM roles WHERE archived = 1").fetchall()
        assert [r[0] for r in archived] == ["Swift Creek Property Management"]

    def test_target_weights_are_kept(self, db):
        importer.import_payload(db, payload())

        rows = dict(db.execute(
            "SELECT target_key, weight FROM achievement_targets t "
            "JOIN achievements a ON a.id = t.achievement_id WHERE a.body LIKE '%go-to-market%'"
        ))
        assert rows == {"field-cto": 10, "alliances": 8}

    def test_the_untargeted_summary_is_the_default(self, db):
        importer.import_payload(db, payload())

        assert db.execute("SELECT body FROM summaries WHERE target_key IS NULL").fetchone()[0] \
            == "The default opening."


class TestABrokenFileLeavesNothing:
    """Each of these is a file someone would plausibly hand-edit into
    existence. What matters is not the error message but that the database is
    untouched afterwards — a half-imported career reads as a complete one."""

    def assert_nothing_landed(self, db):
        for table in ("profile", "roles", "achievements", "achievement_targets", "talks"):
            assert db.execute("SELECT COUNT(*) FROM {}".format(table)).fetchone()[0] == 0, table

    def test_an_unknown_target_is_named(self, db):
        broken = payload()
        broken["roles"][0]["achievements"][0]["targets"] = {"cto-of-vibes": 5}

        with pytest.raises(importer.ImportError_, match="cto-of-vibes"):
            importer.import_payload(db, broken)

    def test_a_bad_date_is_refused_by_the_schema(self, db):
        broken = payload()
        broken["roles"][0]["started_on"] = "2026-13"

        with pytest.raises(sqlite3.IntegrityError):
            importer.import_payload(db, broken)

    def test_an_unknown_confidence_is_refused_by_the_schema(self, db):
        """Validation is not duplicated in Python — the schema is the single
        place these rules live, so the import cannot drift from it."""
        broken = payload()
        broken["roles"][0]["achievements"][0]["confidence"] = "vibes"

        with pytest.raises(sqlite3.IntegrityError):
            importer.import_payload(db, broken)

    def test_a_role_without_a_company_names_its_position(self, db):
        broken = payload()
        del broken["roles"][1]["company"]

        with pytest.raises(importer.ImportError_, match=r"roles\[1\]"):
            importer.import_payload(db, broken)

    def test_a_wrong_version_is_refused(self, db):
        with pytest.raises(importer.ImportError_, match="unsupported version"):
            importer.import_payload(db, payload(version=2))
        self.assert_nothing_landed(db)

    def test_a_missing_version_is_refused(self, db):
        broken = payload()
        del broken["version"]

        with pytest.raises(importer.ImportError_, match="unsupported version"):
            importer.import_payload(db, broken)


class TestImportingOntoAHandEditedProfile:
    """The ordinary sequence that broke the boot.

    Emptiness is keyed on `roles` — it has to be, since `targets` ships with
    the migration. But `profile` is a single row someone can create just by
    opening the editor and saving their name, and a plain INSERT collided with
    it. Because a broken import is deliberately allowed to fail startup, that
    turned "typed my name before importing" into a container that would not
    start.
    """

    def test_a_profile_saved_before_the_import_does_not_break_it(self, db):
        db.execute("INSERT INTO profile (id, full_name) VALUES (1, 'Typed By Hand')")
        db.commit()
        assert importer.is_empty(db)

        counts = importer.import_payload(db, payload())
        assert counts["roles"] == 2

    def test_the_imported_profile_wins(self, db):
        """It only ever runs into a database with no roles, and it is the
        fuller record — so overwriting a hand-typed name is correct, not a
        loss."""
        db.execute("INSERT INTO profile (id, full_name, email) VALUES (1, 'Old Name', 'old@x')")
        db.commit()

        importer.import_payload(db, payload())

        row = db.execute("SELECT full_name, location FROM profile WHERE id = 1").fetchone()
        assert row == ("Alex Rivera", "Brooklyn, NY")

    def test_there_is_still_exactly_one_profile_row(self, db):
        db.execute("INSERT INTO profile (id, full_name) VALUES (1, 'Typed By Hand')")
        db.commit()
        importer.import_payload(db, payload())

        assert db.execute("SELECT COUNT(*) FROM profile").fetchone()[0] == 1


class TestItCannotRunTwice:
    def test_importing_onto_existing_history_is_refused(self, db):
        importer.import_payload(db, payload())

        with pytest.raises(importer.ImportError_, match="refusing to import on top"):
            importer.import_payload(db, payload())

        assert db.execute("SELECT COUNT(*) FROM roles").fetchone()[0] == 2

    def test_a_seeded_but_unimported_database_still_counts_as_empty(self, db):
        """`targets` ships with the migration. Keying emptiness on it instead
        of on `roles` would make every fresh box refuse its own import."""
        assert db.execute("SELECT COUNT(*) FROM targets").fetchone()[0] == 5
        assert importer.is_empty(db)


class TestTheFileOnDisk:
    def test_a_successful_import_renames_the_file(self, db, tmp_path):
        path = tmp_path / "career-import.json"
        path.write_text(json.dumps(payload()), encoding="utf-8")

        report = importer.import_from_file(db, str(path))

        assert report["imported"] is True
        assert not path.exists()
        assert os.path.exists(str(path) + ".imported")

    def test_a_second_boot_does_not_reimport(self, db, tmp_path):
        path = tmp_path / "career-import.json"
        path.write_text(json.dumps(payload()), encoding="utf-8")
        importer.import_from_file(db, str(path))

        again = importer.import_from_file(db, str(path))
        assert again["imported"] is False
        assert db.execute("SELECT COUNT(*) FROM roles").fetchone()[0] == 2

    def test_no_file_is_not_an_error(self, db, tmp_path):
        """The ordinary state of every box that is not doing a first import.
        Startup must not care."""
        report = importer.import_from_file(db, str(tmp_path / "nothing.json"))
        assert report["imported"] is False

    def test_a_file_present_but_broken_does_raise(self, db, tmp_path):
        """The opposite call: someone intended an import, and it silently not
        happening is worse than a container that refuses to start."""
        path = tmp_path / "career-import.json"
        path.write_text("{ not json", encoding="utf-8")

        with pytest.raises(importer.ImportError_):
            importer.import_from_file(db, str(path))

    def test_a_broken_file_is_not_renamed_away(self, db, tmp_path):
        """So the fix is to edit the file that is still sitting there, rather
        than to work out what `.imported` used to be called."""
        path = tmp_path / "career-import.json"
        broken = payload()
        broken["roles"][0]["started_on"] = "2026-13"
        path.write_text(json.dumps(broken), encoding="utf-8")

        with pytest.raises(sqlite3.IntegrityError):
            importer.import_from_file(db, str(path))

        assert path.exists()
        assert db.execute("SELECT COUNT(*) FROM roles").fetchone()[0] == 0

    def test_a_partial_failure_rolls_the_whole_thing_back(self, db, tmp_path):
        """The second role is fine and the third is not. Without one
        transaction the import would leave a career with a hole in it."""
        path = tmp_path / "career-import.json"
        broken = payload()
        broken["roles"].append({
            "company": "Metro Systems",
            "title": "Senior Account Manager",
            "started_on": "not-a-date",
        })
        path.write_text(json.dumps(broken), encoding="utf-8")

        with pytest.raises(sqlite3.IntegrityError):
            importer.import_from_file(db, str(path))

        assert db.execute("SELECT COUNT(*) FROM roles").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM profile").fetchone()[0] == 0


class TestNoColumnIsLeftBehind:
    # Set by the database or by where the row sits in the file.
    ITS_OWN = {"id", "role_id", "created_at", "updated_at"}

    @pytest.mark.parametrize("table", [t for t in importer.KEYS if t != "file"])
    def test_every_column_can_be_imported(self, db, table):
        """The importer knew the first migration's columns and dropped the
        rest without a word. A new column has to be added there, or here."""
        columns = {row[1] for row in db.execute("PRAGMA table_info({})".format(table))}
        nested = {"achievements": {"targets"}, "roles": {"achievements"}}.get(table, set())
        assert columns - self.ITS_OWN == set(importer.KEYS[table]) - nested

    def test_the_newer_columns_land(self, db):
        role = {"company": "Contoso", "title": "Architect", "started_on": "2015-05", "reported_to": "The CRO",
                "team_direct": 4, "team_indirect": 9, "technologies": "SQL", "scope": "EMEA",
                "achievements": [{"body": "Built it.", "origin": "typed"}]}
        talk = {"title": "World Tour", "happened_on": "2022", "through": "2024", "times": 15,
                "transcript": "Hello."}
        importer.import_payload(db, payload(
            roles=[role], talks=[talk],
            exclusions=[{"phrase": "Old Co", "active": False}],
            summaries=[{"target_key": None, "body": "Old.", "archived": True}]))
        db.row_factory = sqlite3.Row
        got = dict(db.execute("SELECT * FROM roles").fetchone())
        assert {k: got[k] for k in role if k != "achievements"} == {k: v for k, v in role.items() if k != "achievements"}
        got = dict(db.execute("SELECT * FROM talks").fetchone())
        assert {k: got[k] for k in talk} == talk
        assert db.execute("SELECT origin FROM achievements").fetchone()[0] == "typed"
        assert db.execute("SELECT active FROM exclusions").fetchone()[0] == 0
        assert db.execute("SELECT archived FROM summaries").fetchone()[0] == 1

    def test_a_key_it_does_not_know_is_named(self, db):
        with pytest.raises(importer.ImportError_, match=r"talks\[0\]: unknown key heppened_on"):
            importer.import_payload(db, payload(talks=[{"title": "A talk", "heppened_on": "2024"}]))

    def test_a_comment_is_not_a_key(self, db):
        importer.import_payload(db, payload(_about="exported by hand"))

    def test_a_number_that_is_not_one_says_where(self, db):
        with pytest.raises(importer.ImportError_, match=r"talks\[0\]: times must be a whole number"):
            importer.import_payload(db, payload(talks=[{"title": "A talk", "times": "many"}]))
