"""Review 2026-11-20: the Kitchen findings."""

from __future__ import annotations

import pytest

from test_api import a_recipe, client, create  # noqa: F401 — the API fixture and a valid body

# ── #5: the cook log stored rating and timings as sent ───────────────────────


class TestTheCookLogChecksItsNumbers:
    @pytest.mark.parametrize("body, says", [
        ({"rating": "4"}, "rating must be a number"),
        ({"rating": 6}, "rating must be from 0 to 5"),
        ({"actualPrep": "ten"}, "actualPrep must be a number"),
        ({"actualCook": -5}, "actualCook must be a number"),
        ({"rating": True}, "rating must be a number"),
    ])
    def test_a_wrong_type_is_a_400_on_add_and_on_edit(self, client, body, says):
        rid = create(client)["id"]
        url = "/api/recipes/{}/cook-log".format(rid)
        added = client.post(url, json=body)
        assert added.status_code == 400 and says in added.text
        entry = client.post(url, json={"rating": 3}).json()
        edited = client.put("{}/{}".format(url, entry["id"]), json=body)
        assert edited.status_code == 400 and says in edited.text
        assert [e["rating"] for e in client.get(url).json()] == [3]

    def test_numbers_and_nulls_still_go_in(self, client):
        url = "/api/recipes/{}/cook-log".format(create(client)["id"])
        made = client.post(url, json={"rating": 4, "actualPrep": 10, "actualCook": 25.5})
        assert made.status_code == 201, made.text
        edited = client.put("{}/{}".format(url, made.json()["id"]), json={"rating": None, "actualPrep": None})
        assert edited.status_code == 200 and edited.json()["rating"] == 0


# ── #2 and #3: the Notion pass, against an app edit made while it runs ──────

import sqlite3  # noqa: E402

from sqlalchemy import text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from test_notion_sync import FakeNotion, recipe, run, session  # noqa: E402,F401
from test_notion_sync import a_recipe as a_row  # noqa: E402


class EditsDuringThePass(FakeNotion):
    """The partner's tap, committed through the app's own engine just after the pass has read the box."""

    def __init__(self, engine):
        super().__init__()
        self.engine, self.tap = engine, None

    def query(self, source, filter=None, archived=False):
        pages = list(super().query(source, filter))
        if self.tap and source == "ds-Recipes":
            with Session(self.engine) as other:
                other.execute(text(self.tap))
                other.commit()
            self.tap = None
        return iter(pages)


class TestAnAppEditDuringAPull:
    def test_her_status_survives_the_pull_and_reaches_notion(self, session):
        a_row(session)
        fake = EditsDuringThePass(session.get_bind())
        run(session, fake, ("recipes",))
        pid = fake.page_of("Recipes", "r1")
        fake.edit(pid, Notes="Triple the sauce.")                  # his Notion assistant
        fake.tap = "UPDATE recipes SET status = 'Idea' WHERE id = 'r1'"

        run(session, fake, ("recipes",))
        now = recipe(session)
        assert (now["notes"], now["status"]) == ("Triple the sauce.", "Idea")

        run(session, fake, ("recipes",))                            # the after-edit pass
        assert recipe(session)["status"] == "Idea"
        assert fake.props(pid)["Status"] == "Idea"


class LockWatch(FakeNotion):
    """Every Notion write asks whether another writer could have the database now, without waiting."""

    def __init__(self, path):
        super().__init__()
        self.path, self.blocked = path, []

    def _free(self, what):
        conn = sqlite3.connect(self.path, timeout=0)
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.rollback()
        except sqlite3.OperationalError:
            self.blocked.append(what)
        finally:
            conn.close()

    def update_page(self, page_id, properties=None, in_trash=None):
        self._free("update_page")
        return super().update_page(page_id, properties, in_trash)

    def replace_children(self, page_id, children):
        self._free("replace_children")
        return super().replace_children(page_id, children)

    def create_page(self, source, properties, children=None):
        self._free("create_page")
        return super().create_page(source, properties, children)


class TestNoWriteIsHeldAcrossNotionCalls:
    def test_a_pass_with_a_pull_an_import_and_a_push_leaves_the_database_free_at_each_call(self, session):
        a_row(session)
        a_row(session, id="r2", title="Salmon bowls")
        fake = LockWatch(session.get_bind().url.database)
        run(session, fake)
        fake.edit(fake.page_of("Recipes", "r1"), Notes="Triple the sauce.")          # a pull
        session.execute(text("UPDATE recipes SET notes = 'Lemon.' WHERE id = 'r2'"))  # a push and a new body
        session.commit()
        fake.add("Recipes", Title="Pancakes", Category="Breakfast", Status="Idea")    # an import
        fake.add("This Week", Name="Leftovers", Date="2026-10-26")                   # a meal import
        fake.add("Pantry", Item="Rice", Kind="Pantry")                                # added there, kept here
        from kitchen import repo
        repo.change_pantry(session, {"veg": ["Kale"], "protein": [], "pantry": []},
                           {"veg": [], "protein": [], "pantry": []})                   # added here, sent there
        session.commit()
        fake.blocked = []
        run(session, fake)
        assert fake.blocked == []
        assert recipe(session)["notes"] == "Triple the sauce."


# ── Second review, L3: the same field edited in the app during the pass ─────

from core.notion import NotionError  # noqa: E402
from kitchen import repo  # noqa: E402
from test_notion_sync import notes  # noqa: E402


class TestTheSameFieldEditedDuringAPull:
    def test_her_tap_is_not_overwritten_and_the_next_pass_raises_the_conflict(self, session):
        """Notion changed Status, then she set Status in the app after the pass
        had read the box: the pull wrote Notion's over hers and base called it
        agreed, so her tap was gone without a note (second review of 2026-11-20,
        L3). Now this pass leaves her value; the next settles it as a conflict,
        with its note."""
        a_row(session)
        fake = EditsDuringThePass(session.get_bind())
        run(session, fake, ("recipes",))
        pid = fake.page_of("Recipes", "r1")
        fake.edit(pid, Status="Made it", Notes="Triple the sauce.")     # his Notion assistant
        fake.tap = "UPDATE recipes SET status = 'Want to make' WHERE id = 'r1'"

        run(session, fake, ("recipes",))
        now = recipe(session)
        # The other field Notion changed still comes in; hers is kept.
        assert (now["notes"], now["status"]) == ("Triple the sauce.", "Want to make")
        assert not [k for k in notes() if k.endswith(":status")]

        run(session, fake, ("recipes",))
        raised = notes()["kitchen:recipe:r1:status"]
        assert raised["detail"] == "Kept Notion's (Made it). The app had: Want to make."


# ── Second review, L4: a restore whose body write fails ─────────────────────


class TestARestoreWhoseBodyWriteFails:
    def test_no_second_page_is_made_and_the_body_is_sent_next_pass(self, session):
        """The old page came back out of Notion's trash with the App id, the
        body write then failed, and the restore made a second page with the
        same App id, which the next pass imported as a second recipe (second
        review of 2026-11-20, L4)."""
        a_row(session)
        fake = FakeNotion()
        run(session, fake, ("recipes",))
        pid = fake.page_of("Recipes", "r1")
        repo.trash_recipe(session, "r1", "me")
        session.commit()
        run(session, fake, ("recipes",))
        assert repo.restore_recipe(session, "r1")
        session.commit()
        real = fake.replace_children
        failing = {"on": True}

        def replace_children(page_id, children):
            if failing["on"]:
                raise NotionError("502 Bad Gateway", 502)
            return real(page_id, children)

        fake.replace_children = replace_children
        created = len(fake.created)
        run(session, fake, ("recipes",))
        assert len(fake.created) == created
        assert [p for p in fake.pages["ds-Recipes"] if fake.props(p).get("App id") == "r1"] == [pid]

        failing["on"] = False
        before = len(fake.replaced)
        run(session, fake, ("recipes",))
        assert [p for p, _ in fake.replaced[before:]] == [pid]          # the body, sent this time
        assert [r["id"] for r in repo.list_recipes(session)] == ["r1"]
