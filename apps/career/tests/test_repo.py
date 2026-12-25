"""Guards on the career repo layer.

Two classes here earn their place. `TestOnlyWhitelistedFieldsAreWritten` is the
security-shaped one — every write is built from a fixed tuple of column names,
so a request body naming `id` changes nothing. `TestProfileIsNotNPlusOne` is the
performance-shaped one, and exists because kitchen's `list_recipes` was 241
queries for 40 recipes by exactly the mechanism this forbids.
"""

import sqlite3

import pytest

from apps.career import db as career_db
from apps.career import repo


@pytest.fixture
def store(tmp_path, monkeypatch):
    """A real file rather than :memory:, because repo opens a fresh connection
    per call and an in-memory database would be a different one each time."""
    path = tmp_path / "career.db"
    monkeypatch.setattr(career_db, "DB_PATH", str(path))
    monkeypatch.setattr(career_db, "IMPORT_PATH", str(tmp_path / "absent.json"))
    monkeypatch.setattr(career_db, "_booted", False)
    career_db.boot()
    return path


@pytest.fixture
def seeded(store):
    repo.save_profile({"full_name": "Alex Rivera", "location": "Brooklyn, NY"})
    role = repo.add_role({"company": "Northwind", "title": "Global Field Architect", "started_on": "2026-01"})
    ach = repo.add_achievement(role, {"body": "Owns the alliance portfolio."})
    repo.set_targets(ach, {"field-cto": 10, "alliances": 8})
    return {"role": role, "achievement": ach}


class TestReadingBack:
    def test_the_profile_stitches_roles_achievements_and_tags(self, seeded):
        data = repo.profile()

        assert data["profile"]["full_name"] == "Alex Rivera"
        assert len(data["roles"]) == 1
        achievement = data["roles"][0]["achievements"][0]
        assert achievement["body"] == "Owns the alliance portfolio."
        assert achievement["targets"] == {"field-cto": 10, "alliances": 8}

    def test_the_five_target_lanes_are_offered(self, store):
        keys = {t["key"] for t in repo.profile()["targets"]}
        assert keys == {"field-cto", "alliances", "gtm", "solutions", "founder"}

    def test_an_empty_database_reads_without_raising(self, store):
        """The state of every fresh box before an import. The editor has to be
        able to render it, so `profile` must be None rather than an error."""
        data = repo.profile()
        assert data["profile"] is None
        assert data["roles"] == []

    def test_stats_counts_what_the_guards_turn_on(self, seeded):
        repo.add_achievement(
            seeded["role"], {"body": "Team of 15.", "confidence": "remembered"}
        )
        repo.add_achievement(
            seeded["role"], {"body": "25% of pipeline.", "as_of": "2026-09-08"}
        )

        stats = repo.stats()
        assert stats["roles"] == 1
        assert stats["achievements"] == 3
        assert stats["unverified"] == 1
        assert stats["dated"] == 1


class TestProfileIsNotNPlusOne:
    """Kitchen's list_recipes was 241 queries for 40 recipes because it looped
    over parents asking for each one's children. The property that forbids that
    is not a query budget — it is that the cost does not move with the row
    count, so this measures both and compares them."""

    def count_selects(self, monkeypatch):
        counted = {"n": 0}
        real_connect = career_db.connect

        def counting_connect():
            # `sqlite3.Connection` is a C type and cannot be monkeypatched, so
            # the count comes from the driver's own trace hook instead.
            conn = real_connect()
            conn.set_trace_callback(
                lambda sql: counted.__setitem__("n", counted["n"] + 1)
                if sql.lstrip().upper().startswith("SELECT") else None
            )
            return conn

        monkeypatch.setattr(career_db, "connect", counting_connect)
        repo.profile()
        # Re-patch to the original rather than `monkeypatch.undo()`, which
        # would also revert the fixture's DB_PATH and point the next call at a
        # database that has no schema.
        monkeypatch.setattr(career_db, "connect", real_connect)
        return counted["n"]

    def add(self, roles, achievements_each):
        for i in range(roles):
            role = repo.add_role(
                {"company": "C{}".format(i), "title": "T", "started_on": "2020-01"}
            )
            for j in range(achievements_each):
                repo.add_achievement(role, {"body": "a{}-{}".format(i, j)})

    def test_ten_roles_cost_the_same_as_one(self, store, monkeypatch):
        self.add(1, 1)
        small = self.count_selects(monkeypatch)

        self.add(9, 5)
        large = self.count_selects(monkeypatch)

        data = repo.profile()
        assert len(data["roles"]) == 10
        assert sum(len(r["achievements"]) for r in data["roles"]) == 46
        assert large == small, (
            "profile() went from {} selects to {} when the data grew — "
            "it is querying per row".format(small, large)
        )

    def test_the_cost_is_one_select_per_table(self, store, monkeypatch):
        """Nine tables read, nine selects. Pinned so that adding a tenth table
        to `profile()` is a deliberate act rather than a drift."""
        self.add(3, 3)
        assert self.count_selects(monkeypatch) == 9


class TestOnlyWhitelistedFieldsAreWritten:
    def test_an_unknown_field_is_ignored_not_stored(self, seeded):
        repo.edit_role(seeded["role"], {"title": "Field CTO", "salary": "lots"})

        role = repo.profile()["roles"][0]
        assert role["title"] == "Field CTO"
        assert "salary" not in role

    def test_id_cannot_be_reassigned_through_an_update(self, seeded):
        """A body naming `id` would otherwise move the row out from under every
        foreign key pointing at it."""
        repo.edit_role(seeded["role"], {"id": 999, "company": "Northwind Inc."})

        roles = repo.profile()["roles"]
        assert [r["id"] for r in roles] == [seeded["role"]]
        assert roles[0]["company"] == "Northwind Inc."

    def test_booleans_from_json_reach_sqlite_as_integers(self, seeded):
        """`CHECK (archived IN (0,1))` refuses a Python bool's text form, so an
        un-coerced `true` is a 500 on a perfectly ordinary edit."""
        repo.edit_role(seeded["role"], {"archived": True})
        assert repo.profile()["roles"][0]["archived"] == 1

        repo.edit_role(seeded["role"], {"archived": False})
        assert repo.profile()["roles"][0]["archived"] == 0


class TestTagsAreReplacedNotMerged:
    def test_setting_targets_drops_the_ones_left_out(self, seeded):
        """Merge semantics would make un-ticking a target impossible without a
        second verb the editor does not have."""
        repo.set_targets(seeded["achievement"], {"gtm": 4})

        achievement = repo.profile()["roles"][0]["achievements"][0]
        assert achievement["targets"] == {"gtm": 4}

    def test_an_unknown_target_is_refused_and_changes_nothing(self, seeded):
        with pytest.raises(ValueError, match="cto-of-vibes"):
            repo.set_targets(seeded["achievement"], {"cto-of-vibes": 1})

        achievement = repo.profile()["roles"][0]["achievements"][0]
        assert achievement["targets"] == {"field-cto": 10, "alliances": 8}

    def test_clearing_every_target_is_allowed(self, seeded):
        repo.set_targets(seeded["achievement"], {})
        assert repo.profile()["roles"][0]["achievements"][0]["targets"] == {}


class TestSummaries:
    def test_a_default_and_a_targeted_one_coexist(self, store):
        repo.set_summary(None, "The default opening.")
        repo.set_summary("field-cto", "The Field CTO opening.")

        bodies = {s["target_key"]: s["body"] for s in repo.profile()["summaries"]}
        assert bodies[None] == "The default opening."
        assert bodies["field-cto"] == "The Field CTO opening."

    def test_saving_twice_updates_rather_than_duplicating(self, store):
        """The schema's unique index would raise on a second insert, so this is
        also a guard that the upsert branch is reached at all."""
        repo.set_summary("gtm", "First draft.")
        repo.set_summary("gtm", "Second draft.")

        summaries = repo.profile()["summaries"]
        assert len(summaries) == 1
        assert summaries[0]["body"] == "Second draft."

    def test_an_empty_body_deletes_rather_than_storing_blank(self, store):
        """The renderer asks "is there a summary for this target". A row
        containing "" answers yes and then prints nothing."""
        repo.set_summary("gtm", "Something.")
        repo.set_summary("gtm", "   ")

        assert repo.profile()["summaries"] == []


class TestDeletes:
    def test_deleting_a_role_takes_its_achievements(self, seeded):
        repo.drop_role(seeded["role"])

        data = repo.profile()
        assert data["roles"] == []
        assert repo.stats()["achievements"] == 0

    def test_deleting_something_absent_is_a_lookup_error(self, store):
        """So the route can answer 404 instead of 500."""
        with pytest.raises(repo.NotFound):
            repo.drop_role(4242)

    def test_editing_something_absent_is_a_lookup_error(self, store):
        with pytest.raises(repo.NotFound):
            repo.edit_role(4242, {"company": "Nowhere"})

    def test_adding_an_achievement_to_a_missing_role_is_a_lookup_error(self, store):
        with pytest.raises(repo.NotFound):
            repo.add_achievement(4242, {"body": "orphan"})


class TestBootIsIdempotent:
    def test_booting_twice_does_not_reapply_migrations(self, store):
        first = career_db.boot()
        assert first.get("already") is True

    def test_the_schema_is_present_after_boot(self, store):
        conn = career_db.connect()
        try:
            tables = {
                row[0] for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
        finally:
            conn.close()
        assert {"roles", "achievements", "targets", "exclusions"} <= tables

    def test_foreign_keys_are_on_for_every_connection(self, store):
        """Per-connection and off by default — without it every cascade in the
        schema is decoration and nothing says so."""
        conn = career_db.connect()
        try:
            assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        finally:
            conn.close()


class TestRoleDetail:
    """The parts of a role that never reach a bullet.

    Until these were fields the coverage model guessed at all of them by
    running keyword patterns over prose, and a team of nine recorded as the
    number nine was never going to match a detector looking for "engineers".
    """

    def test_the_new_fields_round_trip(self, seeded):
        repo.edit_role(seeded["role"], {
            "reported_to": "CRO", "team_direct": 2, "team_indirect": 9,
            "technologies": "Globex, Salesforce", "scope": "APAC, $4M budget",
        })
        role = repo.profile()["roles"][0]

        assert role["reported_to"] == "CRO"
        assert role["team_direct"] == 2 and role["team_indirect"] == 9
        assert role["technologies"] == "Globex, Salesforce"
        assert role["scope"] == "APAC, $4M budget"

    def test_a_team_size_arrives_as_a_number(self, seeded):
        """It comes off an <input type=number> as a string, and the column is
        an INTEGER. Without coercion "2" sorts and compares as text."""
        repo.edit_role(seeded["role"], {"team_direct": "2", "team_indirect": ""})
        role = repo.profile()["roles"][0]

        assert role["team_direct"] == 2
        assert role["team_indirect"] == 0

    def test_existing_roles_default_rather_than_null(self, seeded):
        """A role imported before this migration has to read as "nothing
        recorded", not as None — every consumer would need a guard."""
        role = repo.profile()["roles"][0]
        assert role["reported_to"] == ""
        assert role["team_direct"] == 0

    def test_a_role_can_finally_be_corrected(self, seeded):
        """The editor could show every achievement under a role and not the
        company name above them, which was an odd thing to have shipped."""
        repo.edit_role(seeded["role"], {"company": "Northwind Inc.", "ended_on": "2026-03"})
        role = repo.profile()["roles"][0]

        assert role["company"] == "Northwind Inc."
        assert role["ended_on"] == "2026-03"


class TestANoteCanBecomeMoreThanOneBullet:
    def test_both_promotions_are_recorded(self, seeded):
        """`promoted_to` used to be replaced. One note legitimately becomes two
        bullets, and overwriting lost the link to the first — which is the
        whole reason a note is kept rather than deleted."""
        note = repo.add_note({"body": "Two things happened here.", "role_id": seeded["role"]})
        first = repo.promote_note(note, seeded["role"], "The first thing.")
        second = repo.promote_note(note, seeded["role"], "The second thing.")

        stored = next(n for n in repo.list_notes(include_promoted=True) if n["id"] == note)
        assert stored["promoted_to"] == "achievements:{},achievements:{}".format(first, second)

    def test_a_promoted_note_leaves_the_unshaped_list(self, seeded):
        note = repo.add_note({"body": "Something.", "role_id": seeded["role"]})
        assert any(n["id"] == note for n in repo.list_notes())

        repo.promote_note(note, seeded["role"], "A bullet.")
        assert not any(n["id"] == note for n in repo.list_notes())


class TestQuestionsReconcileWithTheRecord:
    """A question is a persisted view of a gap, and the gap is the truth.

    Both of these were found by probing, not by a test. Fix a bullet and the
    question about it is answered by the record; delete the bullet and it is
    about nothing. Neither closed anything, so the question stayed open quoting
    text that no longer existed and holding one of the five slots the screen
    shows — forever.
    """

    def key(self, question):
        return (question["gap"], question["role_id"],
                question["achievement_id"], question["target_key"])

    def test_a_question_whose_gap_is_gone_is_resolved(self, seeded):
        repo.record_questions([{
            "gap_key": "no_outcome", "question": "What happened?",
            "role_id": seeded["role"], "achievement_id": seeded["achievement"],
            "target_key": None, "severity": 40,
        }])
        assert repo.open_question_count() == 1

        # The record now raises a different gap entirely.
        assert repo.resolve_stale_questions([("some_other_gap", None, None, None)]) == 1
        assert repo.open_question_count() == 0

    def test_a_question_still_raised_is_left_alone(self, seeded):
        repo.record_questions([{
            "gap_key": "no_outcome", "question": "What happened?",
            "role_id": seeded["role"], "achievement_id": seeded["achievement"],
            "target_key": None, "severity": 40,
        }])
        live = [("no_outcome", seeded["role"], seeded["achievement"], None)]

        assert repo.resolve_stale_questions(live) == 0
        assert repo.open_question_count() == 1

    def test_resolved_is_not_answered(self, seeded):
        """Recording "you fixed this" as "you answered this" would be writing
        down something untrue about how the record got better."""
        repo.record_questions([{
            "gap_key": "no_outcome", "question": "What happened?",
            "role_id": seeded["role"], "achievement_id": seeded["achievement"],
            "target_key": None, "severity": 40,
        }])
        repo.resolve_stale_questions([])

        assert [q["status"] for q in repo.list_questions()] == ["resolved"]

    def test_a_dismissal_is_not_touched(self, seeded):
        """Only open questions are reconciled. A dismissal is a decision, and
        re-opening it as `resolved` would lose that."""
        repo.record_questions([{
            "gap_key": "no_outcome", "question": "What happened?",
            "role_id": seeded["role"], "achievement_id": seeded["achievement"],
            "target_key": None, "severity": 40,
        }])
        question = repo.list_questions("open")[0]
        repo.close_question(question["id"], "dismissed")

        repo.resolve_stale_questions([])
        assert [q["status"] for q in repo.list_questions()] == ["dismissed"]

    def test_nulls_match_the_way_the_index_matches_them(self, seeded):
        """The stored row has NULL where a gap has None, and the unique index
        already collapses those to -1 and ''. Comparing them any other way
        would resolve every question about a target or a talk on sight."""
        repo.record_questions([{
            "gap_key": "target_no_summary", "question": "Write one?",
            "role_id": None, "achievement_id": None,
            "target_key": "field-cto", "severity": 50,
        }])
        live = [("target_no_summary", None, None, "field-cto")]

        assert repo.resolve_stale_questions(live) == 0
        assert repo.open_question_count() == 1


class TestATranscriptIsKeptButNotCarriedEverywhere:
    """The whole point of storing a transcript is being able to re-read it. The
    whole point of keeping it out of `profile()` is that `profile()` is re-read
    after every edit anywhere in the app — accepting one note re-reads the
    record. An hour of speaking is tens of thousands of characters, and thirty
    of those on a phone is the difference between an app and a download."""

    def test_the_list_carries_a_length_and_not_the_words(self, store):
        talk = repo.add_talk({"title": "Unstoppable Business", "transcript": "x" * 40000})

        row = repo.profile()["talks"][0]
        assert row["id"] == talk
        assert row["transcript_chars"] == 40000
        assert "transcript" not in row

    def test_the_words_are_there_when_asked_for(self, store):
        talk = repo.add_talk({"title": "Keynote", "transcript": "What I actually said."})
        assert repo.talk_transcript(talk) == "What I actually said."

    def test_a_talk_with_no_transcript_reads_as_zero_not_as_missing(self, store):
        """`transcript_chars` has to exist on every row — the editor branches on
        it, and `undefined` would render "NaN characters"."""
        repo.add_talk({"title": "A panel"})
        assert repo.profile()["talks"][0]["transcript_chars"] == 0
        assert repo.talk_transcript(repo.profile()["talks"][0]["id"]) == ""

    def test_asking_for_one_that_is_not_there_is_a_404_not_an_empty_string(self, store):
        """The difference between "this talk has no transcript" and "this talk
        does not exist" is the difference between a blank box and a lie."""
        with pytest.raises(repo.NotFound):
            repo.talk_transcript(9999)

    def test_a_save_that_omits_the_transcript_does_not_erase_it(self, store):
        """The editor opens on a row from `profile()`, which has no transcript
        in it. If an omitted field meant "blank", opening a talk to fix a typo
        in its title would silently destroy the hour of speech behind it."""
        talk = repo.add_talk({"title": "Keynote", "transcript": "Every word of it."})

        repo.edit_talk(talk, {"title": "Executive Keynote"})

        assert repo.talk_transcript(talk) == "Every word of it."
        assert repo.profile()["talks"][0]["title"] == "Executive Keynote"

    def test_it_can_be_cleared_deliberately(self, store):
        talk = repo.add_talk({"title": "Keynote", "transcript": "A bad paste."})
        repo.edit_talk(talk, {"transcript": ""})
        assert repo.talk_transcript(talk) == ""


class TestReordering:
    """A move is a new order, sent whole. The alternative — "move this one up"
    — asks the server to reconstruct a list the client is already looking at,
    which goes wrong the moment the two disagree."""

    def _three(self):
        role = repo.add_role({"company": "Northwind", "title": "CTO", "started_on": "2026-01"})
        return role, [repo.add_achievement(role, {"body": b}) for b in ("first", "second", "third")]

    def test_positions_are_assigned_from_zero_rather_than_swapped(self, store):
        """The import left `sort` at whatever index each row happened to have,
        and several rows share a value. Swapping two equal numbers moves
        nothing, so the stored order is rewritten to match the shown one."""
        role, ids = self._three()
        repo.reorder_achievements(role, [ids[2], ids[0], ids[1]])

        bodies = [a["body"] for a in repo.profile()["roles"][0]["achievements"]]
        assert bodies == ["third", "first", "second"]

    def test_it_survives_rows_that_all_started_at_the_same_sort(self, store):
        role, ids = self._three()
        conn = career_db.connect()
        conn.execute("UPDATE achievements SET sort = 0")
        conn.commit()
        conn.close()

        repo.reorder_achievements(role, list(reversed(ids)))
        assert [a["body"] for a in repo.profile()["roles"][0]["achievements"]] \
            == ["third", "second", "first"]

    def test_a_row_from_another_role_is_refused(self, store):
        """A stale editor holding ids from a role you have since left open must
        not be able to renumber a different one."""
        role, ids = self._three()
        other = repo.add_role({"company": "Contoso", "title": "ESA", "started_on": "2019-05"})
        stranger = repo.add_achievement(other, {"body": "elsewhere"})

        with pytest.raises(repo.NotFound):
            repo.reorder_achievements(role, [ids[0], stranger])

    def test_a_refused_reorder_changes_nothing(self, store):
        """It raises before the first UPDATE rather than partway through — a
        half-applied order is worse than the one it replaced."""
        role, ids = self._three()
        before = [a["body"] for a in repo.profile()["roles"][0]["achievements"]]

        with pytest.raises(repo.NotFound):
            repo.reorder_achievements(role, [ids[2], 9999])

        assert [a["body"] for a in repo.profile()["roles"][0]["achievements"]] == before

    def test_talk_order_is_the_order_a_resume_lists_them_in(self, store):
        """Unlike achievements. `profile()` reads talks by sort and the
        renderer prints them as given, so this one reaches paper."""
        ids = [repo.add_talk({"title": t}) for t in ("A", "B", "C")]
        repo.reorder_talks([ids[1], ids[2], ids[0]])
        assert [t["title"] for t in repo.profile()["talks"]] == ["B", "C", "A"]

    def test_an_empty_list_is_a_no_op_not_a_wipe(self, store):
        ids = [repo.add_talk({"title": t}) for t in ("A", "B")]
        assert repo.reorder_talks([]) == 0
        assert len(repo.profile()["talks"]) == len(ids)

    def test_archived_rows_still_sort_after_the_live_ones(self, store):
        """`ORDER BY archived, sort` — an archived talk given position 0 must
        not jump the list."""
        live = repo.add_talk({"title": "Live"})
        dead = repo.add_talk({"title": "Archived", "archived": 1})
        repo.reorder_talks([dead, live])
        assert [t["title"] for t in repo.profile()["talks"]] == ["Live", "Archived"]


class TestAnIdIsNeverGivenOutTwice:
    """Delete the newest achievement, add one elsewhere: it took the dead one's
    id, and everything that remembers a bare id pointed at it (Dec 24)."""

    def test_a_saved_resume_does_not_come_to_cite_a_later_claim(self, seeded):
        old = seeded["achievement"]
        document = repo.save_document({"bullets": [{"achievement_id": old, "text": "Owns it."}]}, {}, [])
        repo.drop_achievement(old)
        new = repo.add_achievement(seeded["role"], {"body": "Something else."})
        assert new != old
        assert repo.documents_citing(new) == [] and [d["id"] for d in repo.documents_citing(old)] == [document]


class TestReplacingWhatAComparisonMatched:
    def _claim(self, seeded):
        run = repo.save_comparison("2019", "x", [{
            "text": "Owns it, 35%.", "verdict": "conflict", "matched_id": seeded["achievement"],
            "matched_body": "Owns the alliance portfolio.", "score": 80}])
        return repo.read_import(run)["claims"][0]["id"]

    def test_a_claim_edited_since_is_not_overwritten(self, seeded):
        claim = self._claim(seeded)
        repo.edit_achievement(seeded["achievement"], {"body": "Owns the alliance portfolio, 40% up."})
        with pytest.raises(ValueError, match="changed since the comparison"):
            repo.accept_comparison(claim, "Owns it, 35%.", replace_id=seeded["achievement"])
        assert repo.profile()["roles"][0]["achievements"][0]["body"] == "Owns the alliance portfolio, 40% up."
        assert repo.stats()["to_review"] == 1

    def test_one_that_still_says_it_is_replaced(self, seeded):
        repo.accept_comparison(self._claim(seeded), "Owns it, 35%.", replace_id=seeded["achievement"])
        assert repo.profile()["roles"][0]["achievements"][0]["body"] == "Owns it, 35%."
