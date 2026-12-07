"""Two cooks, one box (Nov 14 2026): a delete that can be undone, writes that
change only what they name, a pantry two phones can edit at once, and each
person's own rating, favorite and cooks.

Review items #6 (part), #23 and "two people, one field".
"""

from __future__ import annotations

import pytest
from sqlalchemy import text

from core import attribution
from core.notion import NotionError

from kitchen import repo
from kitchen.db import PlannedMeal, Recipe
from kitchen.routers import recipes as recipes_router
from test_api import a_recipe, client, create  # noqa: F401 — the API fixture and a valid body
from test_notion_sync import FakeNotion, a_recipe as a_row, recipe as load, run, session  # noqa: F401


def recipes_of(client):
    return {r["id"]: r for r in client.get("/api/recipes").json()}


def as_partner():
    return attribution.as_person("partner")


# ── Delete is reversible ─────────────────────────────────────────────────────


class TestDeleteGoesToTheTrash:
    @pytest.mark.sqlite_clock          # the trash's deleted_at is SQLite's; its purge cutoff is Python's
    def test_a_deleted_recipe_leaves_the_box_and_waits_in_the_trash(self, client):
        made = create(client, title="Adobo")
        assert client.delete("/api/recipes/{}".format(made["id"])).status_code == 204
        assert made["id"] not in recipes_of(client)
        trash = client.get("/api/recipes/trash").json()
        assert [(t["id"], t["title"]) for t in trash] == [(made["id"], "Adobo")]

    def test_restore_puts_back_everything_it_had(self, client):
        made = create(client, title="Adobo")
        rid = made["id"]
        client.post("/api/recipes/{}/cook-log".format(rid), json={"rating": 4, "notes": "great",
                                                                   "cookedOn": "2026-11-10"})
        with as_partner():
            client.patch("/api/recipes/{}".format(rid), json={"rating": 5, "fav": True})
        planned = client.post("/api/planned", json={"date": "2026-11-20", "recipeId": rid}).json()

        client.delete("/api/recipes/{}".format(rid))
        assert client.get("/api/planned", params={"start": "2026-11-20", "end": "2026-11-20"}).json()[0][
            "recipeId"] is None
        restored = client.post("/api/recipes/trash/{}/restore".format(rid))
        assert restored.status_code == 200, restored.text
        back = restored.json()
        assert (back["title"], back["equipment"], back["tools"], back["steps"]) == (
            made["title"], made["equipment"], made["tools"], made["steps"])
        assert [e["notes"] for e in client.get("/api/recipes/{}/cook-log".format(rid)).json()] == ["great"]
        assert back["otherRating"] == 5 and back["otherFav"] is True      # her marks came back too
        meal = client.get("/api/planned", params={"start": "2026-11-20", "end": "2026-11-20"}).json()[0]
        assert (meal["id"], meal["recipeId"]) == (planned["id"], rid)
        assert client.get("/api/recipes/trash").json() == []
        # Restored once: a second restore has nothing to restore.
        assert client.post("/api/recipes/trash/{}/restore".format(rid)).status_code == 404

    def test_the_trash_forgets_after_thirty_days(self, client):
        made = create(client)
        client.delete("/api/recipes/{}".format(made["id"]))
        from kitchen import deps
        with deps.engine().begin() as conn:
            conn.execute(text("UPDATE recipe_trash SET deleted_at = '2020-01-01 00:00:00'"))
        assert client.get("/api/recipes/trash").json() == []
        assert client.post("/api/recipes/trash/{}/restore".format(made["id"])).status_code == 404


class TestWhoMayDelete:
    @pytest.mark.sqlite_clock          # the trash's deleted_at is SQLite's; its purge cutoff is Python's
    def test_the_partner_may_delete_and_restore_what_she_added(self, client):
        with as_partner():
            hers = create(client, title="Hers")
            assert recipes_of(client)[hers["id"]]["canDelete"] is True
            assert client.delete("/api/recipes/{}".format(hers["id"])).status_code == 204
            assert [t["id"] for t in client.get("/api/recipes/trash").json()] == [hers["id"]]
            assert client.post("/api/recipes/trash/{}/restore".format(hers["id"])).status_code == 200

    def test_the_partner_may_not_delete_his(self, client):
        his = create(client, title="His")
        with as_partner():
            assert recipes_of(client)[his["id"]]["canDelete"] is False
            response = client.delete("/api/recipes/{}".format(his["id"]))
        assert response.status_code == 403
        assert his["id"] in recipes_of(client)

    @pytest.mark.sqlite_clock          # the trash's deleted_at is SQLite's; its purge cutoff is Python's
    def test_his_deleted_recipes_are_not_in_her_trash_and_she_cannot_restore_them(self, client):
        his = create(client, title="His")
        client.delete("/api/recipes/{}".format(his["id"]))
        with as_partner():
            assert client.get("/api/recipes/trash").json() == []
            assert client.post("/api/recipes/trash/{}/restore".format(his["id"])).status_code == 403
        assert client.post("/api/recipes/trash/{}/restore".format(his["id"])).status_code == 200

    def test_the_owner_may_delete_hers(self, client):
        with as_partner():
            hers = create(client, title="Hers")
        assert recipes_of(client)[hers["id"]]["canDelete"] is True
        assert client.delete("/api/recipes/{}".format(hers["id"])).status_code == 204


# ── Partial writes ───────────────────────────────────────────────────────────


def _change_underneath(rid, **columns):
    """What a Notion pull or the other phone does between this screen's load and its tap."""
    from kitchen import deps
    with deps.engine().begin() as conn:
        for column, value in columns.items():
            conn.execute(text("UPDATE recipes SET {} = :v WHERE id = :id".format(column)), {"v": value, "id": rid})


class TestPatchChangesOnlyWhatItNames:
    def test_a_heart_does_not_put_back_ingredients_changed_since_the_load(self, client):
        made = create(client)
        _change_underneath(made["id"], ingredients="3 lb chicken thighs\nsalt")
        saved = client.patch("/api/recipes/{}".format(made["id"]), json={"fav": True}).json()
        assert saved["fav"] is True and saved["ingredients"] == "3 lb chicken thighs\nsalt"

    @pytest.mark.parametrize("field,value", [("rating", 4), ("status", "Want to try")])
    def test_a_star_or_a_status_changes_only_itself(self, client, field, value):
        made = create(client)
        _change_underneath(made["id"], notes="Edited in Notion")
        saved = client.patch("/api/recipes/{}".format(made["id"]), json={field: value}).json()
        assert saved[field] == value and saved["notes"] == "Edited in Notion"

    def test_tools_alone_leave_the_equipment_and_timeline(self, client):
        made = create(client)
        saved = client.patch("/api/recipes/{}".format(made["id"]), json={"tools": ["whisk"]}).json()
        assert saved["tools"] == ["whisk"]
        assert saved["equipment"] == made["equipment"] and saved["steps"] == made["steps"]

    def test_a_field_changed_since_it_was_loaded_is_a_409_with_the_fresh_recipe(self, client):
        made = create(client)
        _change_underneath(made["id"], ingredients="changed in Notion")
        response = client.patch("/api/recipes/{}".format(made["id"]), json={
            "ingredients": "mine", "was": {"ingredients": made["ingredients"]}})
        assert response.status_code == 409
        body = response.json()
        assert body["fields"] == ["ingredients"] and body["recipe"]["ingredients"] == "changed in Notion"
        assert recipes_of(client)[made["id"]]["ingredients"] == "changed in Notion"

    def test_a_matching_was_writes(self, client):
        made = create(client)
        response = client.patch("/api/recipes/{}".format(made["id"]), json={
            "ingredients": "mine", "was": {"ingredients": made["ingredients"]}})
        assert response.status_code == 200 and response.json()["ingredients"] == "mine"

    @pytest.mark.parametrize("body", [{"id": "x"}, {"bogus": 1}, {}, {"title": " "}])
    def test_what_it_cannot_set_is_a_400(self, client, body):
        made = create(client)
        assert client.patch("/api/recipes/{}".format(made["id"]), json=body).status_code == 400

    def test_a_missing_recipe_is_a_404(self, client):
        assert client.patch("/api/recipes/nope", json={"fav": True}).status_code == 404

    # Review (Nov 15): a field of the wrong type was a 500 (steps "x", her
    # rating "five") or, worse, was stored as sent (servings "abc").
    BAD_TYPES = [
        {"servings": "abc"}, {"prepTime": "soon"}, {"cookTime": [5]}, {"passiveTime": {}},
        {"prepTime": True}, {"prepTime": -5}, {"rating": "five"}, {"rating": 9}, {"fav": "yes"},
        {"steps": "x"}, {"steps": [1]}, {"steps": [{"t": "soon", "l": "Sear"}]},
        {"steps": [{"t": 5, "l": ["Sear"]}]}, {"steps": [{"t": None, "l": "Rest"}]}, {"steps": [{"t": 5}]},
        {"tools": [1, None]}, {"tools": "whisk"},
        {"equipment": {"pan": 1}}, {"title": 5}, {"notes": ["a"]}, {"ingredients": 12},
    ]

    @pytest.mark.parametrize("body", BAD_TYPES)
    @pytest.mark.parametrize("person", ["owner", "partner"])
    def test_a_field_of_the_wrong_type_is_a_400_and_writes_nothing(self, client, body, person):
        from fastapi.testclient import TestClient
        made = create(client)
        before = recipes_of(client)[made["id"]]
        loose = TestClient(client.app, raise_server_exceptions=False)
        with attribution.as_person(person):
            response = loose.patch("/api/recipes/{}".format(made["id"]), json=body)
        assert response.status_code == 400, response.text
        assert recipes_of(client)[made["id"]] == before

    @pytest.mark.parametrize("body", BAD_TYPES)
    def test_a_create_or_replace_of_the_wrong_type_is_a_400_too(self, client, body):
        """BRIEF (Nov 15): PATCH checked types and POST/PUT did not."""
        from fastapi.testclient import TestClient
        loose = TestClient(client.app, raise_server_exceptions=False)
        before = recipes_of(client)
        assert loose.post("/api/recipes", json=a_recipe(**body)).status_code == 400
        assert recipes_of(client) == before
        made = create(client)
        before = recipes_of(client)[made["id"]]
        assert loose.put("/api/recipes/{}".format(made["id"]), json=a_recipe(**body)).status_code == 400
        assert recipes_of(client)[made["id"]] == before

    def test_a_whole_recipe_with_empty_lists_as_null_still_saves(self, client):
        assert client.post("/api/recipes", json=a_recipe(tools=None, equipment=None, steps=None)).status_code == 201

    @pytest.mark.parametrize("body", [
        {"servings": 4}, {"servings": None}, {"prepTime": 0}, {"cookTime": 12.5}, {"rating": 0},
        {"rating": None}, {"fav": False}, {"steps": [{"t": 10, "l": "Sear", "h": "hands-on"}]},
        {"steps": [{"t": 0, "l": "Rest", "h": None}]}, {"tools": []}, {"notes": None},
    ])
    def test_the_types_the_app_sends_still_save(self, client, body):
        made = create(client)
        assert client.patch("/api/recipes/{}".format(made["id"]), json=body).status_code == 200


# ── Each person's own rating and favorite ────────────────────────────────────


class TestEachPersonsOwnMarks:
    def test_her_rating_and_favorite_are_hers_and_his_stay_his(self, client):
        made = create(client, rating=3, fav=False)
        rid = made["id"]
        with as_partner():
            mine = client.patch("/api/recipes/{}".format(rid), json={"rating": 5, "fav": True}).json()
            assert (mine["rating"], mine["fav"], mine["otherRating"], mine["otherFav"]) == (5, True, 3, False)
        his = recipes_of(client)[rid]
        assert (his["rating"], his["fav"], his["otherRating"], his["otherFav"]) == (3, False, 5, True)

    def test_her_marks_never_touch_the_row_notion_reads(self, client):
        made = create(client, rating=3)
        with as_partner():
            client.patch("/api/recipes/{}".format(made["id"]), json={"rating": 1})
            client.put("/api/recipes/{}".format(made["id"]), json=a_recipe(rating=2, fav=True))
            create(client, title="Hers", rating=4, fav=True)
        from kitchen import deps
        with deps.engine().connect() as conn:
            rows = dict(conn.execute(text("SELECT title, rating || '/' || favorite FROM recipes")).all())
        assert rows == {"Chicken Thighs": "3/0", "Hers": "0/0"}
        with as_partner():
            seen = {r["title"]: (r["rating"], r["fav"]) for r in client.get("/api/recipes").json()}
        assert seen == {"Chicken Thighs": (2, True), "Hers": (4, True)}

    def test_her_star_alone_does_not_change_the_recipe(self, client):
        made = create(client)
        from kitchen import deps
        _change_underneath(made["id"], updated_at="2020-01-01 00:00:00")
        with as_partner():
            assert client.patch("/api/recipes/{}".format(made["id"]), json={"rating": 4}).json()["rating"] == 4
        with deps.engine().connect() as conn:
            assert conn.execute(text("SELECT updated_at FROM recipes")).scalar_one() == "2020-01-01 00:00:00"

    def test_the_cook_log_says_who_cooked_it(self, client):
        made = create(client)
        path = "/api/recipes/{}/cook-log".format(made["id"])
        mine = client.post(path, json={"rating": 3, "cookedOn": "2026-11-12"}).json()
        with as_partner():
            hers = client.post(path, json={"rating": 5, "cookedOn": "2026-11-13"}).json()
        assert (mine["cookedBy"], hers["cookedBy"]) == ("me", "partner")
        assert [(e["cookedBy"], e["cookedDay"]) for e in client.get(path).json()] == [
            ("partner", "2026-11-13"), ("me", "2026-11-12")]


    def test_the_partner_may_change_and_delete_only_the_cooks_she_logged(self, client):
        """Review (Nov 15): she could rewrite or delete his entries for good."""
        made = create(client)
        path = "/api/recipes/{}/cook-log".format(made["id"])
        mine = client.post(path, json={"rating": 3, "notes": "his", "cookedOn": "2026-11-12"}).json()
        with as_partner():
            hers = client.post(path, json={"rating": 5, "cookedOn": "2026-11-13"}).json()
            assert client.put("{}/{}".format(path, mine["id"]), json={"notes": "hers now"}).status_code == 403
            assert client.delete("{}/{}".format(path, mine["id"])).status_code == 403
            assert client.put("{}/{}".format(path, hers["id"]), json={"rating": 4}).status_code == 200
            assert client.delete("{}/{}".format(path, hers["id"])).status_code == 204
        left = client.get(path).json()
        assert [(e["id"], e["notes"]) for e in left] == [(mine["id"], "his")]
        # He may still correct either.
        assert client.put("{}/{}".format(path, mine["id"]), json={"notes": "fixed"}).status_code == 200


# ── The pantry, item by item ─────────────────────────────────────────────────


class TestThePantryTwoPhones:
    def test_one_adds_while_the_other_removes_and_both_land(self, client):
        client.put("/api/pantry", json={"veg": ["kale", "carrots"]})
        client.patch("/api/pantry", json={"add": {"veg": ["spinach"]}})        # her phone
        after = client.patch("/api/pantry", json={"remove": {"veg": ["kale"]}}).json()   # his
        assert after["veg"] == ["carrots", "spinach"]

    def test_adding_what_is_there_adds_nothing(self, client):
        client.put("/api/pantry", json={"veg": ["Kale"]})
        assert client.patch("/api/pantry", json={"add": {"veg": [" kale ", "Leeks  "]}}).json()["veg"] == [
            "Kale", "Leeks"]

    def test_a_put_from_an_old_list_is_a_409_with_the_list_as_it_is(self, client):
        etag = client.put("/api/pantry", json={"veg": ["kale"]}).headers["ETag"]
        client.patch("/api/pantry", json={"add": {"veg": ["spinach"]}})        # the other phone
        stale = client.put("/api/pantry", json={"veg": []}, headers={"If-Match": etag})
        assert stale.status_code == 409
        assert stale.json()["pantry"]["veg"] == ["kale", "spinach"]
        assert client.get("/api/pantry").json()["veg"] == ["kale", "spinach"]
        fresh = client.get("/api/pantry").headers["ETag"]
        assert client.put("/api/pantry", json={"veg": []}, headers={"If-Match": fresh}).status_code == 200

    @pytest.mark.parametrize("body", [{"add": {"fruit": ["x"]}}, {"remove": ["x"]}, {"add": {"veg": "x"}}])
    def test_a_bad_change_is_a_400(self, client, body):
        assert client.patch("/api/pantry", json=body).status_code == 400


# ── Notion ───────────────────────────────────────────────────────────────────


class TestNotion:
    def test_a_heart_sends_only_the_favorite_and_keeps_a_notion_edit(self, session):
        a_row(session, favorite=0)
        fake = FakeNotion()
        run(session, fake, ("recipes",))
        pid = fake.page_of("Recipes", "r1")
        fake.edit(pid, Ingredients="2 lb chicken thighs\n1 cup soy sauce")      # in Notion, unseen by the app
        recipes_router.patch_recipe("r1", {"fav": True}, session)
        session.commit()
        fake.updated.clear()
        run(session, fake, ("recipes",))
        sent = set().union(*[set(props) for page, props in fake.updated if page == pid])
        assert "Favorite" in sent and "Ingredients" not in sent
        assert fake.props(pid)["Favorite"] is True
        assert load(session)["ingredients"] == "2 lb chicken thighs\n1 cup soy sauce"

    def test_her_rating_never_reaches_notion(self, session):
        a_row(session, rating=3)
        fake = FakeNotion()
        run(session, fake, ("recipes",))
        with attribution.as_person("partner"):
            recipes_router.patch_recipe("r1", {"rating": 5}, session)
        session.commit()
        run(session, fake, ("recipes",))
        assert fake.props(fake.page_of("Recipes", "r1"))["Rating"] == 3

    def test_a_restore_takes_the_same_page_back_out_of_notions_trash(self, session):
        a_row(session)
        fake = FakeNotion()
        run(session, fake, ("recipes",))
        pid = fake.page_of("Recipes", "r1")
        repo.trash_recipe(session, "r1", "me")
        session.commit()
        assert run(session, fake, ("recipes",))["recipes"]["removed"] == 1 and fake.trashed == [pid]
        assert repo.restore_recipe(session, "r1")
        session.commit()
        created = len(fake.created)
        run(session, fake, ("recipes",))
        assert len(fake.created) == created and fake.untrashed == [pid]
        assert fake.page_of("Recipes", "r1") == pid
        assert repo.trashed_page(session, "r1") is None
        # Settled: the next pass changes nothing.
        assert run(session, fake, ("recipes",))["recipes"]["unchanged"] == 1

    def test_a_restore_whose_page_notion_has_emptied_makes_a_new_one(self, session):
        a_row(session)
        fake = FakeNotion()
        run(session, fake, ("recipes",))
        pid = fake.page_of("Recipes", "r1")
        repo.trash_recipe(session, "r1", "me")
        session.commit()
        run(session, fake, ("recipes",))
        fake.bin.clear()                        # emptied from Notion's trash
        real = fake.update_page

        def update_page(page_id, properties=None, in_trash=None):
            if page_id == pid:
                raise NotionError("the page {} is gone".format(pid), 404)
            return real(page_id, properties, in_trash)

        fake.update_page = update_page
        repo.restore_recipe(session, "r1")
        session.commit()
        assert run(session, fake, ("recipes",))["recipes"]["exported"] == 1
        assert fake.page_of("Recipes", "r1") != pid

    def test_a_restore_before_the_sync_ran_leaves_notion_as_it_was(self, session):
        a_row(session)
        fake = FakeNotion()
        run(session, fake, ("recipes",))
        repo.trash_recipe(session, "r1", "me")
        assert repo.restore_recipe(session, "r1")       # Undo, seconds later
        session.commit()
        result = run(session, fake, ("recipes",))["recipes"]
        assert (result["removed"], result["exported"], fake.trashed) == (0, 0, [])
        assert session.get(Recipe, "r1") is not None and repo.trashed_page(session, "r1") is None
        assert session.query(PlannedMeal).count() == 0
