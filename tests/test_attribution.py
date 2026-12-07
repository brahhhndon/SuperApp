"""Who added an entry and who last changed it (core/attribution.py; the owner,
2026-11-11), kept in a sidecar the Notion sync never rebuilds."""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from core import attribution as a

USER_ME = "11111111-1111-1111-1111-111111111111"
USER_HER = "22222222-2222-2222-2222-222222222222"
BOT = "99999999-9999-9999-9999-999999999999"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE restaurants (id INTEGER PRIMARY KEY, updated_at TEXT)")
    c.execute("CREATE TABLE planned_nights (id INTEGER PRIMARY KEY, created_at TEXT, updated_at TEXT)")
    c.execute("CREATE TABLE recipes (id TEXT PRIMARY KEY, created_at TEXT, updated_at TEXT)")
    c.execute("CREATE TABLE planned_meals (id TEXT PRIMARY KEY, created_at TEXT)")
    a.ensure(c)
    # "Before this began" and "after" are judged against started_at: pin it.
    c.execute("UPDATE attribution_meta SET value = '2026-11-11T12:00:00.000Z' WHERE key = 'started_at'")
    return c


def page(page_id="aaaaaaaa-0000-0000-0000-000000000001", created="2026-11-12T10:00:00.000Z",
         edited="2026-11-12T10:00:00.000Z", made_by=USER_ME, edited_by=USER_ME):
    return {"id": page_id, "created_time": created, "last_edited_time": edited,
            "created_by": {"object": "user", "id": made_by}, "last_edited_by": {"object": "user", "id": edited_by}}


@pytest.fixture(autouse=True)
def people(monkeypatch):
    monkeypatch.setenv("ATTRIBUTION_NOTION_USERS", "{}=me,{}=partner".format(USER_ME, USER_HER))
    monkeypatch.setenv("NOTION_BOT_USER_ID", BOT)


class TestWhoIsAsking:
    def test_every_request_is_the_owners_until_a_second_person_has_a_login(self):
        assert a.current_person() == "me"

    def test_a_request_can_run_as_the_partner_and_the_scope_ends(self):
        with a.as_person("partner"):
            assert a.current_person() == "partner"
            with a.as_person("me", "import"):
                assert (a.current_person(), a.current_via()) == ("me", "import")
            assert (a.current_person(), a.current_via()) == ("partner", "app")
        assert a.current_person() == "me"

    def test_a_person_it_does_not_know_is_the_owner(self):
        with a.as_person("someone"):
            assert a.current_person() == "me"


STRANGER = "33333333-3333-3333-3333-333333333333"


class TestWhoANotionUserIs:
    """The cases (the owner, 2026-11-12: her Notion id is required, so a human nobody mapped is neither person: it is
    stored with its id beside it and SHOWN as `unknown`, and mapping her id fixes the past)."""

    def test_a_mapped_user_is_their_person(self):
        assert (a.notion_person(USER_ME), a.notion_person(USER_HER)) == ("me", "partner")

    def test_an_unmapped_human_is_never_called_the_partner(self):
        assert a.notion_person(STRANGER) == "me"                    # stored as the placeholder, shown as unknown below

    def test_with_nobody_mapped_everyone_is_stored_as_the_placeholder_and_one_warning_says_why(self, monkeypatch, caplog):
        monkeypatch.setenv("ATTRIBUTION_NOTION_USERS", "")
        monkeypatch.setattr(a, "_warned", {})
        assert [a.notion_person(STRANGER), a.notion_person(USER_ME), a.notion_person(USER_HER)] == ["me"] * 3
        assert caplog.text.count("names no Notion user for the partner") == 1
        # Mapping only her still makes her hers, and a stranger is never hers.
        monkeypatch.setenv("ATTRIBUTION_NOTION_USERS", "{}=partner".format(USER_HER))
        assert (a.notion_person(STRANGER), a.notion_person(USER_HER)) == ("me", "partner")

    def test_an_unmapped_human_is_shown_as_unknown_and_mapping_her_fixes_the_past(self, conn, monkeypatch):
        a.observe(conn, "restaurant", 20, page(made_by=STRANGER, edited_by=STRANGER), BOT)
        row = a.get(conn, "restaurant", 20)
        assert row["added_notion_user"]                                # the id is kept beside the stored placeholder
        shown = a.report(conn, ["restaurant"], "20")["items"][0]
        assert (shown["added"]["person"], shown["last_edited"]["person"]) == ("unknown", "unknown")
        # The owner and a mapped partner are themselves; mapping the stranger later corrects what was recorded.
        monkeypatch.setenv("ATTRIBUTION_NOTION_USERS", "{}=me,{}=partner,{}=partner".format(USER_ME, USER_HER, STRANGER))
        shown = a.report(conn, ["restaurant"], "20")["items"][0]
        assert (shown["added"]["person"], shown["last_edited"]["person"]) == ("partner", "partner")

    def test_an_automation_is_never_unknown_nor_the_partner(self, conn, monkeypatch):
        monkeypatch.setenv("ATTRIBUTION_NOTION_BOTS", ASSISTANT)
        a.observe(conn, "restaurant", 21, page(made_by=ASSISTANT, edited_by=ASSISTANT), BOT)
        shown = a.report(conn, ["restaurant"], "21")["items"][0]
        assert (shown["added"]["person"], shown["last_edited"]["person"]) == ("me", "me")

    def test_a_page_with_no_user_is_the_owners(self):
        assert a.notion_person("") == "me" and a.notion_person(None) == "me"

    def test_an_unmapped_human_who_made_a_page_in_notion_is_recorded_as_a_notion_entry_with_their_id(self, conn):
        a.observe(conn, "restaurant", 10, page(made_by=STRANGER, edited_by=STRANGER), BOT)
        row = a.get(conn, "restaurant", 10)
        assert (row["added_via"], row["last_via"]) == ("notion", "notion")
        assert row["added_notion_user"] and row["last_notion_user"]

    def test_an_unmapped_user_before_the_owner_is_mapped_does_not_mislabel_his_own_edit(self, conn, monkeypatch):
        monkeypatch.setenv("ATTRIBUTION_NOTION_USERS", "")
        a.observe(conn, "restaurant", 12, page(made_by=USER_ME, edited_by=USER_ME), BOT)
        assert a.get(conn, "restaurant", 12)["added_person"] == "me"

    def test_the_setting_reads_a_colon_as_well_as_an_equals(self, monkeypatch):
        monkeypatch.setenv("ATTRIBUTION_NOTION_USERS", "{}:me, {}:partner".format(USER_ME, USER_HER))
        assert a.notion_people() == {USER_ME.replace("-", ""): "me", USER_HER.replace("-", ""): "partner"}


ASSISTANT = "44444444-4444-4444-4444-444444444444"


class TestOtherAutomatedWriters:
    """Notion's assistants and connectors are the owner's tools, not people (the owner, 2026-11-11)."""

    @pytest.fixture(autouse=True)
    def bots(self, monkeypatch):
        monkeypatch.setenv("ATTRIBUTION_NOTION_BOTS", ASSISTANT)

    def test_they_are_never_the_partner_and_neither_is_a_stranger(self):
        assert a.notion_person(ASSISTANT) == "me" and a.notion_person(STRANGER) == "me"

    def test_a_page_one_made_after_this_began_is_an_import_by_the_owner(self, conn):
        a.observe(conn, "recipe", "x1", page(made_by=ASSISTANT, edited_by=ASSISTANT), BOT)
        row = a.get(conn, "recipe", "x1")
        assert (row["added_person"], row["added_via"], row["last_person"]) == ("me", "import", "me")

    def test_an_edit_by_one_is_an_import_edit_the_owners_and_a_line_of_history(self, conn):
        a.added(conn, "recipe", "x2", person="partner", at="2026-11-12T09:00:00.000Z")
        a.observe(conn, "recipe", "x2", page(created="2026-11-12T09:00:00.000Z", edited="2026-11-12T09:00:00.000Z"), BOT)
        a.observe(conn, "recipe", "x2", page(created="2026-11-12T09:00:00.000Z", edited="2026-11-14T09:00:00.000Z",
                                             edited_by=ASSISTANT), BOT)
        row = a.get(conn, "recipe", "x2")
        assert (row["added_person"], row["last_person"], row["last_via"]) == ("partner", "me", "import")
        assert [e["via"] for e in a.report(conn, ["recipe"], "x2", history=True)["items"][0]["edits"]] == ["import"]

    def test_the_apps_own_integration_is_still_not_a_persons_edit(self, conn):
        a.added(conn, "recipe", "x3", person="partner", at="2026-11-12T09:00:00.000Z")
        a.observe(conn, "recipe", "x3", page(created="2026-11-12T09:00:00.000Z", edited="2026-11-12T09:00:00.000Z"), BOT)
        a.observe(conn, "recipe", "x3", page(created="2026-11-12T09:00:00.000Z", edited="2026-11-14T09:00:00.000Z",
                                             edited_by=BOT), BOT)
        assert a.get(conn, "recipe", "x3")["last_via"] == "app"


class TestAdding:
    def test_an_entry_made_in_the_app_is_the_requesters(self, conn):
        with a.as_person("partner"):
            a.added(conn, "restaurant", 7)
        row = a.get(conn, "restaurant", 7)
        assert (row["added_person"], row["added_via"]) == ("partner", "app")
        assert (row["last_person"], row["last_via"]) == ("partner", "app")
        assert row["added_at"].endswith("Z")

    def test_the_first_record_stands_and_a_retry_changes_nothing(self, conn):
        a.added(conn, "recipe", "r1", person="me")
        with a.as_person("partner"):
            a.added(conn, "recipe", "r1")
        assert a.get(conn, "recipe", "r1")["added_person"] == "me"

    def test_an_import_is_said_to_be_one(self, conn):
        with a.as_person("me", "import"):
            a.added(conn, "restaurant", 8)
        assert a.get(conn, "restaurant", 8)["added_via"] == "import"


class TestEditing:
    def test_who_last_changed_it_and_a_history_newest_first(self, conn):
        a.added(conn, "night", 1, person="me", at="2026-11-12T09:00:00.000Z")
        a.edited(conn, "night", 1, person="partner", at="2026-11-12T10:00:00.000Z")
        a.edited(conn, "night", 1, person="me", at="2026-11-12T11:00:00.000Z")
        row = a.get(conn, "night", 1)
        assert (row["added_person"], row["last_person"]) == ("me", "me")
        edits = a.report(conn, ["night"], "1", history=True)["items"][0]["edits"]
        assert [(e["person"], e["at"][11:13]) for e in edits] == [("me", "11"), ("partner", "10")]

    def test_an_entry_nobody_recorded_is_first_taken_as_the_owners(self, conn):
        a.edited(conn, "recipe", "gone-before", person="partner")
        row = a.get(conn, "recipe", "gone-before")
        assert (row["added_person"], row["added_via"], row["last_person"]) == ("me", "backfill", "partner")

    def test_the_history_is_bounded_to_the_newest(self, conn):
        start = datetime(2026, 11, 12, tzinfo=timezone.utc)
        for i in range(a.MAX_EDITS + 15):
            a.edited(conn, "recipe", "busy", person="me", at=a.stamp(start + timedelta(minutes=i)))
        count = conn.execute("SELECT COUNT(*) FROM entry_edits WHERE entry_id = 'busy'").fetchone()[0]
        assert count == a.MAX_EDITS
        oldest = conn.execute("SELECT MIN(at) FROM entry_edits WHERE entry_id = 'busy'").fetchone()[0]
        assert oldest == a.stamp(start + timedelta(minutes=15))

    def test_the_same_edit_twice_is_one_line(self, conn):
        for _ in range(2):
            a.edited(conn, "recipe", "x", person="me", via="app", at="2026-11-12T10:00:00.000Z")
        assert conn.execute("SELECT COUNT(*) FROM entry_edits WHERE entry_id = 'x'").fetchone()[0] == 1


class TestReadingNotion:
    def test_an_entry_from_before_this_began_is_the_owners_backfill_with_notions_times(self, conn):
        conn.execute("INSERT INTO restaurants (id) VALUES (5)")
        conn.execute(a.backfill_sql("restaurant", {"updated_at"}))
        a.observe(conn, "restaurant", 5, page(created="2026-10-01T10:00:00.000Z", edited="2026-11-01T08:30:00.000Z",
                                              made_by=USER_HER, edited_by=USER_ME), BOT)
        row = a.get(conn, "restaurant", 5)
        assert (row["added_person"], row["added_via"]) == ("me", "backfill")
        assert row["added_at"] == "2026-10-01T10:00:00.000Z" and row["last_at"] == "2026-11-01T08:30:00.000Z"
        assert row["page_id"] == "aaaaaaaa000000000000000000000001"
        # Nobody is blamed for Notion's own record of the snapshot: one backfill line, as the owner's.
        assert [(e["person"], e["via"]) for e in a.report(conn, ["restaurant"], "5", history=True)["items"][0]["edits"]] \
            == [("me", "backfill")]

    def test_a_page_a_person_made_in_notion_after_this_began_is_theirs(self, conn):
        a.observe(conn, "restaurant", 9, page(made_by=USER_HER, edited_by=USER_HER), BOT)
        row = a.get(conn, "restaurant", 9)
        assert (row["added_person"], row["added_via"], row["last_person"]) == ("partner", "notion", "partner")
        assert row["added_notion_user"] == USER_HER.replace("-", "")

    def test_a_page_the_integration_made_keeps_the_person_the_app_recorded(self, conn):
        # Made through the app: the request knew who, and Notion only says the integration did it.
        with a.as_person("partner"):
            a.added(conn, "restaurant", 11, at="2026-11-12T09:00:00.000Z")
        a.observe(conn, "restaurant", 11, page(created="2026-11-12T09:00:00.000Z", made_by=BOT, edited_by=BOT), BOT)
        assert a.get(conn, "restaurant", 11)["added_person"] == "partner"

    def test_a_page_the_integration_made_with_no_record_is_an_import_by_the_owner(self, conn):
        a.observe(conn, "recipe", "i1", page(made_by=BOT, edited_by=BOT), BOT)
        row = a.get(conn, "recipe", "i1")
        assert (row["added_person"], row["added_via"]) == ("me", "import")

    def test_a_later_edit_by_a_person_in_notion_is_a_notion_edit(self, conn):
        a.added(conn, "recipe", "r", person="me", at="2026-11-12T09:00:00.000Z")
        a.observe(conn, "recipe", "r", page(created="2026-11-12T09:00:00.000Z", edited="2026-11-12T09:00:00.000Z"), BOT)
        a.observe(conn, "recipe", "r", page(created="2026-11-12T09:00:00.000Z", edited="2026-11-13T09:00:00.000Z",
                                            edited_by=USER_HER), BOT)
        row = a.get(conn, "recipe", "r")
        assert (row["last_person"], row["last_via"], row["last_at"]) == ("partner", "notion", "2026-11-13T09:00:00.000Z")

    def test_the_apps_own_write_read_back_is_not_a_second_edit(self, conn):
        a.edited(conn, "recipe", "r", person="partner", via="app", at="2026-11-13T09:00:00.000Z")
        a.observe(conn, "recipe", "r", page(created="2026-11-12T09:00:00.000Z", edited="2026-11-13T09:01:00.000Z",
                                            edited_by=BOT), BOT)
        row = a.get(conn, "recipe", "r")
        assert (row["last_person"], row["last_via"]) == ("partner", "app")
        assert conn.execute("SELECT COUNT(*) FROM entry_edits WHERE entry_id = 'r'").fetchone()[0] == 1

    def test_an_automated_write_by_the_integration_is_nobodys_edit(self, conn):
        a.added(conn, "restaurant", 4, person="me", at="2026-11-12T09:00:00.000Z")
        a.observe(conn, "restaurant", 4, page(created="2026-11-12T09:00:00.000Z", edited="2026-11-12T09:00:00.000Z"), BOT)
        a.observe(conn, "restaurant", 4, page(created="2026-11-12T09:00:00.000Z", edited="2026-11-14T04:00:00.000Z",
                                              edited_by=BOT), BOT)
        row = a.get(conn, "restaurant", 4)
        assert (row["last_via"], row["last_at"]) == ("app", "2026-11-12T09:00:00.000Z")

    def test_reading_the_same_page_again_adds_nothing(self, conn):
        p = page(made_by=USER_HER, edited_by=USER_HER, edited="2026-11-13T09:00:00.000Z")
        a.observe(conn, "night", 3, p, BOT)
        before = conn.execute("SELECT COUNT(*) FROM entry_edits").fetchone()[0]
        a.observe(conn, "night", 3, p, BOT)
        a.observe(conn, "night", 3, p, BOT)
        assert conn.execute("SELECT COUNT(*) FROM entry_edits").fetchone()[0] == before


class TestTheTablesAreNotTheMirror:
    def test_a_resync_that_rewrites_the_entry_table_leaves_attribution_alone(self, conn):
        # The sections' sync rebuilds their entries; attribution lives beside them, keyed by the entry's id.
        with a.as_person("partner"):
            a.added(conn, "restaurant", 21)
            a.edited(conn, "restaurant", 21)
        conn.execute("DELETE FROM restaurants")
        conn.execute("INSERT INTO restaurants (id, updated_at) VALUES (21, 'resynced')")
        row = a.get(conn, "restaurant", 21)
        assert (row["added_person"], row["last_person"]) == ("partner", "partner")


class TestAnItemThatIsItsOwnName:
    def test_taking_an_item_off_forgets_it_and_putting_it_back_is_a_new_addition(self, conn):
        with a.as_person("partner"):
            a.added(conn, "pantry", "veg:limes")
        a.edited(conn, "pantry", "veg:limes", person="partner")
        a.forget(conn, "pantry", "veg:limes")
        assert a.get(conn, "pantry", "veg:limes") is None
        assert conn.execute("SELECT COUNT(*) FROM entry_edits WHERE entry_id = 'veg:limes'").fetchone()[0] == 0
        a.added(conn, "pantry", "veg:limes", person="me")
        assert a.get(conn, "pantry", "veg:limes")["added_person"] == "me"

    def test_a_one_time_step_runs_once(self, conn):
        assert [a.once(conn, "pantry_backfilled"), a.once(conn, "pantry_backfilled")] == [True, False]


class TestBackfill:
    def test_every_entry_already_there_is_the_owners_and_running_it_twice_changes_nothing(self, conn):
        conn.execute("INSERT INTO restaurants (id, updated_at) VALUES (1, '2026-10-01 09:00:00'), (2, NULL)")
        conn.execute("INSERT INTO planned_nights (id, created_at, updated_at) VALUES (4, '2026-10-02 10:00:00', '2026-10-03 11:00:00')")
        conn.execute("INSERT INTO recipes (id, created_at, updated_at) VALUES ('abc', '2026-10-05 12:00:00', '2026-10-06 13:00:00')")
        conn.execute("INSERT INTO planned_meals (id, created_at) VALUES ('m1', '2026-10-07 08:00:00')")
        for _ in range(2):
            for kind, table in a.TABLES.items():
                cols = {r[1] for r in conn.execute("PRAGMA table_info({})".format(table))}
                conn.execute(a.backfill_sql(kind, cols))
        report = a.report(conn)
        assert report["added_by"] == {"restaurant": {"me": 2}, "night": {"me": 1}, "recipe": {"me": 1}, "meal": {"me": 1}}
        item = next(i for i in report["items"] if i["kind"] == "recipe")
        assert (item["added"]["via"], item["added"]["at"], item["last_edited"]["at"]) == \
            ("backfill", "2026-10-05 12:00:00", "2026-10-06 13:00:00")

    def test_a_table_without_the_stamps_still_backfills(self, conn):
        conn.execute("CREATE TABLE old_style (id INTEGER PRIMARY KEY)")
        conn.execute("INSERT INTO old_style (id) VALUES (1)")
        a.TABLES["night"] = "old_style"
        try:
            conn.execute(a.backfill_sql("night", set()))
        finally:
            a.TABLES["night"] = "planned_nights"
        assert a.get(conn, "night", 1)["added_person"] == "me"

    def test_the_kitchen_migration_is_the_same_tables_as_core(self):
        sql = open(os.path.join(ROOT, "apps/kitchen/migrations/006_entry_attribution.sql")).read()
        for statement in a.DDL:
            assert statement in sql


class TestNeverBreaksAnything:
    def test_a_failure_to_note_is_logged_not_raised(self, caplog):
        class Broken:
            def connection(self):
                raise RuntimeError("database is locked")
        assert a.note(Broken(), a.added, "restaurant", 1) is False
        assert "could not record" in caplog.text

    def test_the_bot_is_learned_once_and_a_missing_one_is_not_a_guess(self, monkeypatch):
        monkeypatch.delenv("NOTION_BOT_USER_ID", raising=False)
        monkeypatch.setattr(a, "_bot", {})

        class Client:
            calls = 0

            def me(self):
                Client.calls += 1
                return {"id": BOT}
        assert a.bot_id(Client()) == BOT.replace("-", "") and a.bot_id(Client()) == BOT.replace("-", "")
        assert Client.calls == 1
        monkeypatch.setattr(a, "_bot", {})
        assert a.bot_id(None) == ""


class TestWhoIsAskingAtTheGate:
    """The seam wired to the access gate (2026-11-11): Jordan's requests are hers.

    Its own name: a second `TestWhoIsAsking` rebound the first and pytest never collected those three tests."""

    def test_the_gates_partner_is_the_partner(self):
        from core import access
        token = access.set_viewer(access.PARTNER)
        try:
            assert a.current_person() == "partner"
        finally:
            access.reset_viewer(token)

    @pytest.mark.parametrize("viewer", ["owner", "widget"])
    def test_everyone_else_is_the_owner(self, viewer):
        from core import access
        token = access.set_viewer(viewer)
        try:
            assert a.current_person() == "me"
        finally:
            access.reset_viewer(token)

    def test_outside_a_request_it_is_the_owner(self):
        assert a.current_person() == "me"

    def test_as_person_wins_over_the_gate(self):
        from core import access
        token = access.set_viewer(access.PARTNER)
        try:
            with a.as_person("me"):
                assert a.current_person() == "me"
        finally:
            access.reset_viewer(token)
        with a.as_person("partner"):
            assert a.current_person() == "partner"


# ── The pre-deploy review (2026-11-11): an unlisted automation is the owner's tool, not the partner ──

NEW_CONNECTOR = "55555555-5555-5555-5555-555555555555"
A_GUEST = "66666666-6666-6666-6666-666666666666"


class FakeNotionUsers:
    """Notion's `GET /users/{id}`: a person or a bot, and a count of how often it was asked."""

    def __init__(self, kinds, fail=False):
        self.kinds, self.fail, self.asked = kinds, fail, []

    def user(self, user_id):
        self.asked.append(user_id)
        if self.fail:
            raise RuntimeError("Notion is down")
        return {"object": "user", "id": user_id, "type": self.kinds[user_id], "name": "Someone"}


class TestAnUnlistedWriter:
    def test_a_connector_nobody_listed_is_the_owners_tool_and_never_the_partner(self, conn):
        users = FakeNotionUsers({NEW_CONNECTOR: "bot"})
        a.observe(conn, "restaurant", 40, page(made_by=NEW_CONNECTOR, edited_by=NEW_CONNECTOR), BOT, client=users)
        row = a.get(conn, "restaurant", 40)
        assert (row["added_person"], row["added_via"], row["last_person"]) == ("me", "import", "me")

    def test_an_edit_by_one_is_an_import_by_the_owner(self, conn):
        users = FakeNotionUsers({NEW_CONNECTOR: "bot"})
        a.observe(conn, "restaurant", 41, page(created="2026-11-12T10:00:00.000Z", edited="2026-11-12T10:00:00.000Z"), BOT, client=users)
        a.observe(conn, "restaurant", 41, page(edited="2026-11-12T11:00:00.000Z", edited_by=NEW_CONNECTOR), BOT, client=users)
        last = a.get(conn, "restaurant", 41)
        assert (last["last_person"], last["last_via"]) == ("me", "import")

    def test_a_person_nobody_mapped_is_unknown_not_the_partner(self, conn):
        users = FakeNotionUsers({A_GUEST: "person"})
        a.observe(conn, "restaurant", 42, page(made_by=A_GUEST, edited_by=A_GUEST), BOT, client=users)
        assert a.get(conn, "restaurant", 42)["added_person"] == "me"           # stored as the placeholder
        assert a.report(conn, ["restaurant"], "42")["items"][0]["added"]["person"] == "unknown"

    def test_an_unknown_id_is_asked_once_and_remembered_for_good(self, conn):
        users = FakeNotionUsers({NEW_CONNECTOR: "bot"})
        for entry in (50, 51, 52):
            a.observe(conn, "restaurant", entry, page(page_id="aaaaaaaa-0000-0000-0000-0000000000{}".format(entry),
                                                      made_by=NEW_CONNECTOR, edited_by=NEW_CONNECTOR), BOT, client=users)
        assert users.asked == [NEW_CONNECTOR]
        again = FakeNotionUsers({})                                   # a later process, a fresh client: the answer was kept
        a.observe(conn, "restaurant", 53, page(page_id="aaaaaaaa-0000-0000-0000-000000000053", made_by=NEW_CONNECTOR,
                                               edited_by=NEW_CONNECTOR), BOT, client=again)
        assert again.asked == []

    def test_a_mapped_user_is_never_asked_about(self, conn):
        users = FakeNotionUsers({})
        a.observe(conn, "restaurant", 54, page(made_by=USER_HER, edited_by=USER_HER), BOT, client=users)
        assert users.asked == [] and a.get(conn, "restaurant", 54)["added_person"] == "partner"

    def test_when_notion_cannot_say_it_is_the_owners_with_one_warning_and_is_not_asked_again(self, conn, caplog, monkeypatch):
        monkeypatch.setattr(a, "_unreachable", {})
        users = FakeNotionUsers({}, fail=True)
        for entry in (60, 61):
            a.observe(conn, "restaurant", entry, page(page_id="aaaaaaaa-0000-0000-0000-0000000000{}".format(entry),
                                                      made_by=A_GUEST, edited_by=A_GUEST), BOT, client=users)
            assert a.get(conn, "restaurant", entry)["added_person"] == "me"
        assert len(users.asked) == 1 and caplog.text.count("could not ask Notion who") == 1

    def test_the_integrations_own_page_is_never_the_partners_even_when_its_id_is_not_known(self, conn, monkeypatch):
        monkeypatch.delenv("NOTION_BOT_USER_ID", raising=False)
        monkeypatch.setattr(a, "_bot", {})
        users = FakeNotionUsers({NEW_CONNECTOR: "bot"})
        users.me = lambda: (_ for _ in ()).throw(RuntimeError("down"))     # and Notion cannot say who the integration is
        a.observe(conn, "restaurant", 70, page(made_by=NEW_CONNECTOR, edited_by=NEW_CONNECTOR), "", client=users)
        assert a.get(conn, "restaurant", 70)["added_person"] == "me"


class TestTheNotionCreatorIsKeptForEntriesFromBefore:
    def test_a_backfilled_entry_gets_its_creator_the_first_time_notion_is_read(self, conn):
        # A recipe backfilled from its own created_at has an added_at already, and so never got its Notion creator.
        conn.execute("INSERT INTO entry_attribution (kind, entry_id, added_person, added_via, added_at, last_person, "
                     "last_via, last_at) VALUES ('recipe', 'r1', 'me', 'backfill', '2026-01-01T00:00:00.000Z', 'me', "
                     "'backfill', '2026-01-01T00:00:00.000Z')")
        a.observe(conn, "recipe", "r1", page(created="2026-01-01T00:00:00.000Z", edited="2026-01-01T00:00:00.000Z",
                                             made_by=USER_ME, edited_by=USER_ME), BOT)
        assert a.get(conn, "recipe", "r1")["added_notion_user"] == USER_ME.replace("-", "")


class TestAFailedLookupIsNotForever:
    """review2 M3: one failed `GET /users/{id}` made the partner's entries the owner's, for good."""

    class Recovering(FakeNotionUsers):
        def __init__(self, kinds):
            super().__init__(kinds, fail=True)

    def clock(self, monkeypatch):
        now = {"t": 1000.0}
        monkeypatch.setattr(a.time, "monotonic", lambda: now["t"])
        return now

    def test_a_failed_lookup_is_asked_again_after_a_few_minutes_not_never(self, conn, monkeypatch):
        monkeypatch.setattr(a, "_unreachable", {})
        now = self.clock(monkeypatch)
        users = self.Recovering({A_GUEST: "person"})
        a.observe(conn, "restaurant", 80, page(page_id="aaaaaaaa-0000-0000-0000-000000000080", made_by=A_GUEST, edited_by=A_GUEST), BOT, client=users)
        assert len(users.asked) == 1
        now["t"] += 60                                           # within the back-off: not asked again
        a.observe(conn, "restaurant", 81, page(page_id="aaaaaaaa-0000-0000-0000-000000000081", made_by=A_GUEST, edited_by=A_GUEST), BOT, client=users)
        assert len(users.asked) == 1
        users.fail = False
        now["t"] += 600                                          # past it: Notion is asked again, and answers
        a.observe(conn, "restaurant", 82, page(page_id="aaaaaaaa-0000-0000-0000-000000000082", made_by=A_GUEST, edited_by=A_GUEST), BOT, client=users)
        assert len(users.asked) == 2
        assert a.report(conn, ["restaurant"], "82")["items"][0]["added"]["person"] == "unknown"   # a person nobody mapped

    def test_an_entry_read_during_the_failure_is_shown_for_what_it_is_once_notion_recovers(self, conn, monkeypatch):
        monkeypatch.setattr(a, "_unreachable", {})
        now = self.clock(monkeypatch)
        users = self.Recovering({A_GUEST: "person"})
        her = page(page_id="aaaaaaaa-0000-0000-0000-000000000083", made_by=A_GUEST, edited_by=A_GUEST)
        a.observe(conn, "restaurant", 83, her, BOT, client=users)
        row = a.get(conn, "restaurant", 83)
        assert (row["added_person"], row["last_person"]) == ("me", "me")        # the interim label, never a guess at her
        users.fail = False
        now["t"] += 600
        a.observe(conn, "restaurant", 83, her, BOT, client=users)               # the next sync reads the same page again
        shown = a.report(conn, ["restaurant"], "83")["items"][0]
        assert (shown["added"]["via"], shown["added"]["person"]) == ("notion", "unknown")   # a person nobody mapped
        # And when her id is mapped, the same entry is hers.
        monkeypatch.setenv("ATTRIBUTION_NOTION_USERS", "{}=me,{}=partner".format(USER_ME, A_GUEST))
        assert a.report(conn, ["restaurant"], "83")["items"][0]["added"]["person"] == "partner"

    def test_an_entry_the_owner_made_is_never_turned_into_hers_by_the_repair(self, conn, monkeypatch):
        monkeypatch.setattr(a, "_unreachable", {})
        now = self.clock(monkeypatch)
        users = FakeNotionUsers({})
        mine = page(page_id="aaaaaaaa-0000-0000-0000-000000000084", made_by=USER_ME, edited_by=USER_ME)
        a.observe(conn, "restaurant", 84, mine, BOT, client=users)
        now["t"] += 600
        a.observe(conn, "restaurant", 84, mine, BOT, client=users)
        row = a.get(conn, "restaurant", 84)
        assert (row["added_person"], row["last_person"]) == ("me", "me") and users.asked == []


class TestTheFirstSightOfAnEditedPage:
    """Neon review Nov 22 #30: on first sight the last edit was stored with the
    creator's person and via but the editor's Notion id, and the read side works the
    person out from the via and that id. A page she made that the integration then
    touched showed as last changed by the owner; a page an import made that a person
    nobody mapped then edited showed as the owner's import, not as unknown."""

    def _last(self, conn, kind, entry_id):
        return a.report(conn, [kind], str(entry_id))["items"][0]["last_edited"]

    def test_her_page_the_integration_touched_is_still_hers(self, conn):
        a.observe(conn, "restaurant", 40, page(made_by=USER_HER, edited_by=BOT), BOT)
        assert self._last(conn, "restaurant", 40)["person"] == "partner"

    def test_an_imported_page_a_stranger_edited_is_theirs_not_the_owners(self, conn, monkeypatch):
        a.observe(conn, "recipe", "i40", page(made_by=BOT, edited_by=STRANGER,
                                              edited="2026-11-13T10:00:00.000Z"), BOT)
        last = self._last(conn, "recipe", "i40")
        assert (last["person"], last["via"]) == ("unknown", "notion")
        # And mapping the id later fixes it, as it does for any edit.
        monkeypatch.setenv("ATTRIBUTION_NOTION_USERS", "{}=me,{}=partner".format(USER_ME, STRANGER))
        assert self._last(conn, "recipe", "i40")["person"] == "partner"

    def test_a_page_nobody_edited_since_it_was_made_is_unchanged(self, conn):
        a.observe(conn, "restaurant", 41, page(made_by=USER_HER, edited_by=USER_HER), BOT)
        last = self._last(conn, "restaurant", 41)
        assert (last["person"], last["via"]) == ("partner", "notion")
