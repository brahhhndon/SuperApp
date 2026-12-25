"""Who added each recipe, and who last changed it (the owner, 2026-11-11), kept
beside the recipes and never shown in the app yet."""

from __future__ import annotations

import os
import sqlite3

import pytest

from core import attribution, notion_hub

from kitchen import notion_sync
from test_api import a_recipe, client  # noqa: F401 — the API fixture and a valid body
from test_notion_sync import FakeNotion, run, session  # noqa: F401 — the fake Notion and its session

HER = "22222222-2222-2222-2222-222222222222"
HIM = "11111111-1111-1111-1111-111111111111"
BOT = "99999999-9999-9999-9999-999999999999"
MIGRATIONS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "migrations")


@pytest.fixture(autouse=True)
def who(monkeypatch):
    monkeypatch.setenv("ATTRIBUTION_NOTION_USERS", "{}=me,{}=partner".format(HIM, HER))
    monkeypatch.setenv("NOTION_BOT_USER_ID", BOT)


def entry(client, recipe_id, history=False):
    items = client.get("/api/added-by", params={"id": recipe_id, "history": history}).json()["items"]
    return items[0] if items else None


class TestMadeInTheApp:
    def test_a_recipe_the_owner_adds_is_his_via_the_app(self, client):
        made = client.post("/api/recipes", json=a_recipe(title="Owner's")).json()
        item = entry(client, made["id"])
        assert (item["added"]["person"], item["added"]["via"]) == ("me", "app")

    def test_a_recipe_the_partner_adds_and_the_owner_changes(self, client):
        with attribution.as_person("partner"):
            made = client.post("/api/recipes", json=a_recipe(title="Hers")).json()
        assert entry(client, made["id"])["added"]["person"] == "partner"
        client.put("/api/recipes/{}".format(made["id"]), json=a_recipe(title="Hers, edited"))
        item = entry(client, made["id"], history=True)
        assert (item["added"]["person"], item["last_edited"]["person"]) == ("partner", "me")
        assert item["edits"][0]["person"] == "me"

    def test_only_the_owner_reads_it(self, client):
        with attribution.as_person("partner"):
            assert client.get("/api/added-by").status_code == 403
        assert client.get("/api/added-by").status_code == 200

    def test_nothing_in_a_recipe_the_web_reads_says_who_added_it(self, client):
        made = client.post("/api/recipes", json=a_recipe(title="Quiet")).json()
        # (`added` is a recipe's own creation time, older than this.)
        assert not {"added_by", "added_person", "last_edited", "attribution", "last_edited_by"} & set(made)


class TestTheMigration:
    def test_every_recipe_already_there_is_the_owners_backfill(self, tmp_path):
        conn = sqlite3.connect(str(tmp_path / "old.db"))
        conn.executescript(open(os.path.join(MIGRATIONS, "001_init.sql")).read())
        conn.executescript(open(os.path.join(MIGRATIONS, "005_add_planned_meals.sql")).read())
        conn.execute("INSERT INTO recipes (id, title, category, status, created_at, updated_at) "
                     "VALUES ('old1', 'Old', 'Dinner', 'In rotation', '2026-10-01 10:00:00', '2026-10-02 11:00:00')")
        conn.execute("INSERT INTO planned_meals (id, date, title, created_at) "
                     "VALUES ('meal1', '2026-10-09', 'Tacos', '2026-10-08 18:00:00')")
        for _ in range(2):                              # idempotent
            conn.executescript(open(os.path.join(MIGRATIONS, "006_entry_attribution.sql")).read())
        item = attribution.report(conn, ["recipe"])["items"][0]
        assert (item["id"], item["added"]["person"], item["added"]["via"]) == ("old1", "me", "backfill")
        assert (item["added"]["at"], item["last_edited"]["at"]) == ("2026-10-01 10:00:00", "2026-10-02 11:00:00")
        meal = attribution.report(conn, ["meal"])["items"][0]
        assert (meal["id"], meal["added"]["person"], meal["added"]["via"], meal["added"]["at"]) == \
            ("meal1", "me", "backfill", "2026-10-08 18:00:00")
        assert attribution.started_at(conn).endswith("Z")


class MeetsPeople(FakeNotion):
    """A fake Notion whose pages say who made them and when."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.meta = {}

    def query(self, source, filter=None, archived=False):
        for page in super().query(source, filter):
            page.update(self.meta.get(page["id"], {}))
            yield page

    def create_page(self, source, properties, children=None):
        page = super().create_page(source, properties, children)
        page.update({"created_time": "2099-01-01T00:00:00.000Z", "last_edited_time": "2099-01-01T00:00:00.000Z",
                     "created_by": {"id": BOT}, "last_edited_by": {"id": BOT}})
        return page


def by(user, created, edited=None, edited_by=None):
    return {"created_time": created, "last_edited_time": edited or created,
            "created_by": {"id": user}, "last_edited_by": {"id": edited_by or user}}


def attributed(session, kind="recipe"):
    return {r["id"]: r for r in attribution.report(session.connection().connection, [kind])["items"]}


class TestReadFromNotion:
    def test_a_recipe_the_partner_adds_in_notion_is_hers_via_notion(self, session):
        fake = MeetsPeople()
        pid = fake.add("Recipes", Title="Her Pasta")
        fake.meta[pid] = by(HER, "2099-02-01T10:00:00.000Z")
        run(session, fake, ("recipes",))
        recipe_id = next(r for r, i in attributed(session).items() if i["added"]["via"] == "notion")
        item = attributed(session)[recipe_id]
        assert (item["added"]["person"], item["last_edited"]["person"]) == ("partner", "partner")

    def test_a_recipe_that_was_in_notion_before_is_the_owners_backfill(self, session):
        fake = MeetsPeople()
        pid = fake.add("Recipes", Title="Old Soup")
        fake.meta[pid] = by(HER, "2020-01-01T10:00:00.000Z", "2026-10-01T10:00:00.000Z")
        run(session, fake, ("recipes",))
        item = next(iter(attributed(session).values()))
        assert (item["added"]["person"], item["added"]["via"]) == ("me", "backfill")

    def test_an_edit_the_partner_makes_in_notion_is_the_last_edit(self, session):
        from test_notion_sync import a_recipe as local_recipe
        local_recipe(session, id="mine")
        attribution.note(session, attribution.added, "recipe", "mine", person="me", at="2020-01-01T00:00:00.000Z",
                         commit=True)
        fake = MeetsPeople()
        run(session, fake, ("recipes",))
        pid = fake.page_of("Recipes", "mine")
        fake.meta[pid] = by(HER, "2020-01-01T00:00:00.000Z", "2099-03-01T09:00:00.000Z")
        fake.edit(pid, Notes="Her note")
        run(session, fake, ("recipes",))
        item = attributed(session)["mine"]
        assert (item["added"]["person"], item["last_edited"]["person"], item["last_edited"]["via"]) == \
            ("me", "partner", "notion")

    def test_attribution_survives_resyncs_that_rewrite_the_recipes(self, session):
        from test_notion_sync import a_recipe as local_recipe
        local_recipe(session, id="hers")
        attribution.note(session, attribution.added, "recipe", "hers", person="partner", commit=True)
        fake = MeetsPeople()
        for _ in range(3):
            run(session, fake, ("recipes",))
        item = attributed(session)["hers"]
        assert (item["added"]["person"], item["added"]["via"]) == ("partner", "app")


# ── The week plan and the pantry ─────────────────────────────────────────────

def report(client, kind):
    return {i["id"]: i for i in client.get("/api/added-by", params={"kind": kind}).json()["items"]}


class TestTheWeekPlan:
    def test_a_meal_planned_in_the_app_is_the_requesters(self, client):
        with attribution.as_person("partner"):
            meal = client.post("/api/planned", json={"date": "2031-09-15", "title": "Tacos"}).json()
        mine = client.post("/api/planned", json={"date": "2031-09-16", "title": "Soup"}).json()
        items = report(client, "meal")
        assert (items[meal["id"]]["added"]["person"], items[meal["id"]]["added"]["via"]) == ("partner", "app")
        assert items[mine["id"]]["added"]["person"] == "me"

    def test_a_meal_the_partner_adds_in_notion_is_hers_and_survives_resyncs(self, session):
        fake = MeetsPeople()
        pid = fake.add("This Week", Name="Her dinner", Date="2099-02-02")
        fake.meta[pid] = by(HER, "2099-02-01T10:00:00.000Z")
        for _ in range(3):
            run(session, fake, ("week",))
        item = next(iter(attributed(session, "meal").values()))
        assert (item["added"]["person"], item["added"]["via"], item["last_edited"]["person"]) == ("partner", "notion", "partner")

    def test_the_owners_own_edit_in_notion_is_not_read_as_hers(self, session):
        fake = MeetsPeople()
        pid = fake.add("This Week", Name="His dinner", Date="2099-02-03")
        fake.meta[pid] = by(HIM, "2099-02-01T10:00:00.000Z")
        run(session, fake, ("week",))
        item = next(iter(attributed(session, "meal").values()))
        assert (item["added"]["person"], item["last_edited"]["person"]) == ("me", "me")


class TestThePantry:
    def test_an_item_the_partner_puts_on_the_list_is_hers_and_taken_off_is_forgotten(self, client):
        with attribution.as_person("partner"):
            client.put("/api/pantry", json={"veg": ["Limes", "Kale"]})
        items = report(client, "pantry")
        assert items["veg:limes"]["added"]["person"] == "partner" and "veg:kale" in items
        # The next save keeps Limes, drops Kale and adds Leeks as the owner.
        client.put("/api/pantry", json={"veg": ["Limes", "Leeks"]})
        items = report(client, "pantry")
        assert (items["veg:limes"]["added"]["person"], items["veg:leeks"]["added"]["person"]) == ("partner", "me")
        assert "veg:kale" not in items
        # Kale comes back later, put there by the owner: a new addition, his.
        client.put("/api/pantry", json={"veg": ["Limes", "Leeks", "Kale"]})
        assert report(client, "pantry")["veg:kale"]["added"]["person"] == "me"

    def test_saving_one_kind_leaves_the_others_alone(self, client):
        with attribution.as_person("partner"):
            client.put("/api/pantry", json={"protein": ["Tofu"]})
        client.put("/api/pantry", json={"veg": ["Peas"]})
        assert report(client, "pantry")["protein:tofu"]["added"]["person"] == "partner"

    def test_an_item_the_partner_adds_in_notion_is_hers(self, session):
        fake = MeetsPeople()
        pid = fake.add("Pantry", Item="Limes", Kind="Veg")
        fake.meta[pid] = by(HER, "2099-02-01T10:00:00.000Z")
        run(session, fake, ("pantry",))
        item = attributed(session, "pantry")["veg:limes"]
        assert (item["added"]["person"], item["added"]["via"]) == ("partner", "notion")

    def test_an_item_taken_off_in_notion_is_forgotten(self, session):
        fake = MeetsPeople()
        pid = fake.add("Pantry", Item="Limes", Kind="Veg")
        fake.meta[pid] = by(HER, "2099-02-01T10:00:00.000Z")
        run(session, fake, ("pantry",))
        assert "veg:limes" in attributed(session, "pantry")
        fake.pages["ds-Pantry"].pop(pid)
        run(session, fake, ("pantry",))
        assert "veg:limes" not in attributed(session, "pantry")

    def test_every_item_already_there_is_the_owners_once(self, session):
        from kitchen import repo
        repo.replace_pantry(session, {"veg": ["Carrots"], "pantry": ["Rice"]})
        session.commit()
        notion_sync.attribution_backfill(session)
        items = attributed(session, "pantry")
        assert {(k, i["added"]["person"], i["added"]["via"]) for k, i in items.items()} == {
            ("veg:carrots", "me", "backfill"), ("pantry:rice", "me", "backfill")}
        # Once: an item that arrives later and was never attributed is not swept in as the owner's.
        repo.replace_pantry(session, {"veg": ["Carrots", "Beets"]})
        session.commit()
        notion_sync.attribution_backfill(session)
        assert "veg:beets" not in attributed(session, "pantry")
