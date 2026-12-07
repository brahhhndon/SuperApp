"""Planning a week, and the shopping list that follows from it.

The cook log has always been retrospective — it records a meal after it
happened — so dining could plan a night out and kitchen could only remember a
night in. There was nothing for "Tuesday is the braise".

The list is the reason the plan is worth keeping. The pantry already knew what
was on hand and `matcher.py` already decided whether an ingredient line was
covered by it; that machinery existed and was only ever used to decorate a
suggestion card. Pointed at a week of planned meals it answers the question the
app is for.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from kitchen import db as _db
from kitchen import deps


@pytest.fixture
def client(tmp_path, monkeypatch):
    for name in ("CF_TEAM_DOMAIN", "CF_ACCESS_AUD", "CF_ACCESS_ALLOWED_EMAILS",
                 "ALLOWED_ACCESS_EMAILS", "TRUSTED_NETWORKS", "TRUSTED_CIDRS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SEED_ON_STARTUP", "false")
    deps.configure(str(tmp_path / "recipes.db"))
    from kitchen.main import app

    with TestClient(app, client=("127.0.0.1", 51234)) as c:
        yield c


def a_recipe(client, title="Braised Short Ribs", ingredients="short ribs\ncarrots\nsalt"):
    return client.post("/api/recipes", json={
        "title": title, "cat": "Dinner", "status": "In rotation",
        "cuisine": "Other", "ingredients": ingredients,
        "instructions": "Cook it.",
    }).json()


def set_pantry(client, **kinds):
    return client.put("/api/pantry", json={
        "veg": kinds.get("veg", []),
        "protein": kinds.get("protein", []),
        "pantry": kinds.get("pantry", []),
    })


class TestPlanningAMeal:
    def test_a_recipe_can_be_put_on_a_date(self, client):
        recipe = a_recipe(client)
        r = client.post("/api/planned", json={"date": "2031-09-15", "recipeId": recipe["id"]})
        assert r.status_code == 201
        assert r.json()["date"] == "2031-09-15"

    def test_the_recipe_title_comes_back_without_being_sent(self, client):
        """A planned row that only carries an id still has to render."""
        recipe = a_recipe(client, title="Short Ribs")
        client.post("/api/planned", json={"date": "2031-09-15", "recipeId": recipe["id"]})
        assert client.get("/api/planned", params={"start": "2031-09-15"}).json()[0]["title"] == "Short Ribs"

    def test_an_idea_with_no_recipe_can_be_planned(self, client):
        """Half of planning a week is "something with the chicken" before a
        recipe has been picked. Demanding an id at that moment is what makes a
        meal planner go unused."""
        r = client.post("/api/planned", json={
            "date": "2031-09-16", "title": "Something with the chicken"})
        assert r.status_code == 201
        assert r.json()["recipeId"] is None

    def test_a_row_with_neither_is_refused(self, client):
        r = client.post("/api/planned", json={"date": "2031-09-16"})
        assert r.status_code == 400

    def test_an_unknown_recipe_is_a_404(self, client):
        r = client.post("/api/planned", json={"date": "2031-09-16", "recipeId": "nope"})
        assert r.status_code == 404

    @pytest.mark.parametrize("bad", ["2031-13-45", "tomorrow", "", "2031-9-1"])
    def test_a_date_is_checked_for_range_not_only_shape(self, client, bad):
        """"2031-13-45" matches a four-two-two regex and is not a day. That
        exact value has caused three separate faults in this repo."""
        r = client.post("/api/planned", json={"date": bad, "title": "x"})
        assert r.status_code == 400, bad

    def test_it_can_be_removed(self, client):
        recipe = a_recipe(client)
        planned = client.post("/api/planned", json={
            "date": "2031-09-15", "recipeId": recipe["id"]}).json()
        assert client.delete(f"/api/planned/{planned['id']}").status_code == 204
        assert client.get("/api/planned", params={"start": "2031-09-15"}).json() == []

    def test_removing_something_absent_is_a_404(self, client):
        assert client.delete("/api/planned/nope").status_code == 404


class TestReadingAWindow:
    def test_it_defaults_to_a_week(self, client):
        client.post("/api/planned", json={"date": "2031-09-15", "title": "In"})
        client.post("/api/planned", json={"date": "2031-09-30", "title": "Out"})
        titles = [m["title"] for m in
                  client.get("/api/planned", params={"start": "2031-09-15"}).json()]
        assert titles == ["In"]

    def test_the_window_is_inclusive_at_both_ends(self, client):
        for day in ("2031-09-15", "2031-09-18"):
            client.post("/api/planned", json={"date": day, "title": day})
        rows = client.get("/api/planned",
                          params={"start": "2031-09-15", "end": "2031-09-18"}).json()
        assert len(rows) == 2

    def test_it_reads_in_date_order(self, client):
        for day in ("2031-09-17", "2031-09-15", "2031-09-16"):
            client.post("/api/planned", json={"date": day, "title": day})
        rows = client.get("/api/planned",
                          params={"start": "2031-09-15", "end": "2031-09-20"}).json()
        assert [r["date"] for r in rows] == ["2031-09-15", "2031-09-16", "2031-09-17"]

    def test_an_end_before_the_start_is_refused(self, client):
        r = client.get("/api/planned", params={"start": "2031-09-18", "end": "2031-09-15"})
        assert r.status_code == 400

    def test_an_enormous_window_is_clamped_rather_than_refused(self, client):
        """Someone typing a year into a URL should get a long answer, not an
        error and not the whole table."""
        r = client.get("/api/planned", params={"start": "2031-01-01", "end": "2041-01-01"})
        assert r.status_code == 200


class TestTheShoppingList:
    def test_it_lists_what_the_pantry_does_not_have(self, client):
        set_pantry(client, protein=["short ribs"], pantry=["salt"])
        recipe = a_recipe(client, ingredients="short ribs\ncarrots\nsalt")
        client.post("/api/planned", json={"date": "2031-09-15", "recipeId": recipe["id"]})

        out = client.get("/api/shopping-list",
                         params={"start": "2031-09-15", "end": "2031-09-15"}).json()
        items = [i["item"] for i in out["items"]]
        assert "carrots" in items
        assert "short ribs" not in items
        assert "salt" not in items

    def test_it_says_which_meals_wanted_each_thing(self, client):
        """What you actually need standing in a shop is not "2 carrots", it is
        "carrots — for the ribs and the soup"."""
        set_pantry(client)
        a = a_recipe(client, title="Ribs", ingredients="carrots")
        b = a_recipe(client, title="Soup", ingredients="carrots")
        client.post("/api/planned", json={"date": "2031-09-15", "recipeId": a["id"]})
        client.post("/api/planned", json={"date": "2031-09-16", "recipeId": b["id"]})

        out = client.get("/api/shopping-list",
                         params={"start": "2031-09-15", "end": "2031-09-16"}).json()
        entry = next(i for i in out["items"] if i["item"] == "carrots")
        assert sorted(entry["forMeals"]) == ["Ribs", "Soup"]

    def test_the_same_ingredient_appears_once(self, client):
        set_pantry(client)
        a = a_recipe(client, title="Ribs", ingredients="carrots")
        b = a_recipe(client, title="Soup", ingredients="Carrots")
        client.post("/api/planned", json={"date": "2031-09-15", "recipeId": a["id"]})
        client.post("/api/planned", json={"date": "2031-09-15", "recipeId": b["id"]})
        out = client.get("/api/shopping-list",
                         params={"start": "2031-09-15", "end": "2031-09-15"}).json()
        assert len([i for i in out["items"] if i["item"].lower() == "carrots"]) == 1

    def test_a_section_heading_is_not_a_thing_to_buy(self, client):
        set_pantry(client)
        recipe = a_recipe(client, ingredients="Dough:\nflour\nFilling:\napples")
        client.post("/api/planned", json={"date": "2031-09-15", "recipeId": recipe["id"]})
        items = [i["item"] for i in client.get("/api/shopping-list", params={
            "start": "2031-09-15", "end": "2031-09-15"}).json()["items"]]
        assert "Dough:" not in items
        assert "Filling:" not in items
        assert "flour" in items and "apples" in items

    def test_water_is_never_on_the_list(self, client):
        set_pantry(client)
        recipe = a_recipe(client, ingredients="water\nflour")
        client.post("/api/planned", json={"date": "2031-09-15", "recipeId": recipe["id"]})
        items = [i["item"] for i in client.get("/api/shopping-list", params={
            "start": "2031-09-15", "end": "2031-09-15"}).json()["items"]]
        assert items == ["flour"]

    def test_a_line_the_matcher_reads_as_noise_is_still_listed(self, client):
        """Review (Nov 15): "half-and-half" and "ground cloves" were dropped as
        if they were water."""
        set_pantry(client)
        recipe = a_recipe(client, ingredients="1 cup half-and-half\n1/2 tsp ground cloves\n2 cups water")
        client.post("/api/planned", json={"date": "2031-09-15", "recipeId": recipe["id"]})
        items = [i["item"] for i in client.get("/api/shopping-list", params={
            "start": "2031-09-15", "end": "2031-09-15"}).json()["items"]]
        assert sorted(items) == ["1 cup half-and-half", "1/2 tsp ground cloves"]

    def test_an_idea_with_no_recipe_is_named_rather_than_ignored(self, client):
        """It has no ingredients to read. Leaving it silently out of the list is
        how you get to the shop without the thing you actually planned."""
        set_pantry(client)
        client.post("/api/planned", json={"date": "2031-09-15",
                                          "title": "Something with the chicken"})
        out = client.get("/api/shopping-list",
                         params={"start": "2031-09-15", "end": "2031-09-15"}).json()
        assert out["withoutRecipe"] == ["Something with the chicken"]

    def test_an_empty_week_is_an_empty_list_not_an_error(self, client):
        out = client.get("/api/shopping-list",
                         params={"start": "2031-09-15", "end": "2031-09-21"}).json()
        assert out["items"] == []
        assert out["meals"] == 0

    def test_it_counts_what_you_already_have(self, client):
        set_pantry(client, protein=["short ribs"])
        recipe = a_recipe(client, ingredients="short ribs\ncarrots")
        client.post("/api/planned", json={"date": "2031-09-15", "recipeId": recipe["id"]})
        out = client.get("/api/shopping-list",
                         params={"start": "2031-09-15", "end": "2031-09-15"}).json()
        assert out["alreadyHave"] == 1

    def test_a_deleted_recipe_does_not_break_the_list(self, client):
        """`ON DELETE SET NULL` keeps the night; the row becomes a note. The
        list has to cope with a planned meal whose recipe is gone."""
        recipe = a_recipe(client)
        client.post("/api/planned", json={"date": "2031-09-15",
                                          "recipeId": recipe["id"], "title": "Ribs"})
        client.delete(f"/api/recipes/{recipe['id']}")
        out = client.get("/api/shopping-list",
                         params={"start": "2031-09-15", "end": "2031-09-15"})
        assert out.status_code == 200
