"""The List tab: one shopping list, built from the week, shared by two phones.

What is asserted is what each phone sees: amounts scaled by servings and
added up across meals, the pantry taken off, check marks that survive a
rebuild and both phones writing at once, a cleared line that stays cleared,
and an aisle correction that is remembered.
"""

from __future__ import annotations

import pytest

from core import attribution
from test_api import client, create  # noqa: F401 — the API fixture and a valid recipe body

MON, SUN = "2031-09-15", "2031-09-21"


def recipe(client, title, ingredients, servings=4):
    return create(client, title=title, ingredients=ingredients, servings=servings,
                  instructions="1. Cook it all in the large skillet.")


def plan(client, rid, date=MON, servings=None):
    body = {"date": date, "recipeId": rid}
    if servings is not None:
        body["servings"] = servings
    r = client.post("/api/planned", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def build(client, start=MON, end=SUN):
    r = client.post("/api/shopping/build", json={"start": start, "end": end})
    assert r.status_code == 200, r.text
    return r.json()


def by_name(listing):
    return {i["name"]: i for i in listing["items"]}


def texts(listing):
    return sorted(i["text"] for i in listing["items"])


class TestBuildingFromTheWeek:
    def test_a_list_never_built_says_so(self, client):
        got = client.get("/api/shopping").json()
        assert got["items"] == [] and got["window"] is None and got["stale"] is True

    def test_like_items_add_up_across_meals_and_say_which_meals(self, client):
        a = recipe(client, "Tacos", "1 lb ground beef\n1 onion\n2 cloves garlic")
        b = recipe(client, "Chili", "1 lb ground beef\n1 onion, diced\n3 cloves garlic, minced")
        plan(client, a["id"], MON)
        plan(client, b["id"], "2031-09-17")
        got = build(client)
        assert texts(got) == sorted(["2 lb ground beef", "2 onions", "5 cloves garlic"])
        assert by_name(got)["ground beef"]["forMeals"] == ["Tacos", "Chili"]
        assert got["window"] == {"start": MON, "end": SUN} and got["stale"] is False

    def test_servings_scale_the_meal(self, client):
        r = recipe(client, "Rice bowls", "2 cups rice\n1 lb chicken thighs", servings=4)
        plan(client, r["id"], servings=8)
        got = build(client)
        assert texts(got) == ["2 lb chicken thighs", "4 cups rice"]
        assert got["scaled"] == [{"title": "Rice bowls", "servings": 8, "makes": 4}]

    def test_a_meal_with_no_servings_is_cooked_as_written(self, client):
        r = recipe(client, "Rice bowls", "2 cups rice", servings=4)
        plan(client, r["id"])
        assert texts(build(client)) == ["2 cups rice"]

    def test_units_that_cannot_meet_are_listed_side_by_side(self, client):
        a = recipe(client, "Bread", "3 cups flour")
        b = recipe(client, "Cake", "200 g flour")
        plan(client, a["id"])
        plan(client, b["id"])
        assert texts(build(client)) == ["flour (3 cups + 200 g)"]

    def test_a_line_the_matcher_reads_as_noise_is_still_bought(self, client):
        """Review (Nov 15): cover_line answers None for "half-and-half" and
        "ground cloves" as it does for water, and the List dropped them."""
        plan(client, recipe(client, "Chai", "1 cup half-and-half\n1/2 tsp ground cloves\nwater, ice")["id"])
        names = set(by_name(build(client)))
        assert {"half-and-half", "ground cloves"} <= names
        assert "water" not in names and "ice" not in names

    def test_the_pantry_is_taken_off(self, client):
        r = recipe(client, "Pasta", "1 lb spaghetti\n2 tbsp olive oil\n1 cup parmesan")
        plan(client, r["id"])
        client.put("/api/pantry", json={"veg": [], "protein": [], "pantry": ["olive oil", "spaghetti"]})
        got = build(client)
        assert texts(got) == ["1 cup parmesan"]
        assert got["alreadyHave"] == 2

    def test_an_idea_without_a_recipe_is_named(self, client):
        client.post("/api/planned", json={"date": MON, "title": "Something with the chicken"})
        assert build(client)["withoutRecipe"] == ["Something with the chicken"]

    def test_items_are_grouped_by_aisle_in_store_order(self, client):
        r = recipe(client, "Dinner", "1 cup milk\n2 carrots\n1 lb salmon")
        plan(client, r["id"])
        assert [(i["aisle"], i["name"]) for i in build(client)["items"]] == [
            ("Produce", "carrots"), ("Meat & seafood", "salmon"), ("Dairy & eggs", "milk")]

    def test_a_window_must_be_real_dates_in_order(self, client):
        assert client.post("/api/shopping/build", json={"start": "2031-13-01", "end": SUN}).status_code == 400
        assert client.post("/api/shopping/build", json={"start": SUN, "end": MON}).status_code == 400
        assert client.post("/api/shopping/build", json={"start": "2031-01-01", "end": "2031-03-01"}).status_code == 400


class TestTheWeekChanging:
    def test_a_new_meal_makes_the_list_stale_until_built_again(self, client):
        a = recipe(client, "Tacos", "1 onion")
        plan(client, a["id"])
        build(client)
        b = recipe(client, "Soup", "1 onion")
        plan(client, b["id"], "2031-09-18")
        assert client.get("/api/shopping").json()["stale"] is True
        got = build(client)
        assert texts(got) == ["2 onions"] and got["stale"] is False

    def test_a_check_survives_a_rebuild_that_changed_nothing_about_it(self, client):
        a = recipe(client, "Tacos", "1 onion\n1 lb beef")
        plan(client, a["id"])
        onion = by_name(build(client))["onion"]
        client.patch("/api/shopping/items/{}".format(onion["id"]), json={"checked": True})
        b = recipe(client, "Burgers", "1 lb buns")
        plan(client, b["id"])
        again = by_name(build(client))["onion"]
        assert again["id"] == onion["id"] and again["checked"] is True

    def test_needing_more_of_a_checked_thing_unchecks_it(self, client):
        """You bought one onion; the week now needs two."""
        a = recipe(client, "Tacos", "1 onion")
        plan(client, a["id"])
        onion = by_name(build(client))["onion"]
        client.patch("/api/shopping/items/{}".format(onion["id"]), json={"checked": True})
        plan(client, recipe(client, "Soup", "1 onion")["id"])
        again = by_name(build(client))["onions"]
        assert again["id"] == onion["id"] and again["checked"] is False and again["amount"] == "2"

    def test_a_meal_taken_off_takes_its_lines_with_it(self, client):
        a = recipe(client, "Tacos", "1 onion")
        meal = plan(client, a["id"])
        build(client)
        client.delete("/api/planned/{}".format(meal["id"]))
        assert build(client)["items"] == []

    def test_changing_servings_on_the_week_changes_the_list(self, client):
        r = recipe(client, "Rice bowls", "2 cups rice", servings=4)
        meal = plan(client, r["id"])
        build(client)
        changed = client.patch("/api/planned/{}".format(meal["id"]), json={"servings": 2})
        assert changed.status_code == 200 and changed.json()["servings"] == 2
        assert client.get("/api/shopping").json()["stale"] is True
        assert texts(build(client)) == ["1 cup rice"]

    def test_another_week_replaces_the_planned_lines_but_not_typed_ones(self, client):
        a = recipe(client, "Tacos", "1 onion")
        plan(client, a["id"], MON)
        build(client)
        client.post("/api/shopping/items", json={"text": "paper towels"})
        got = client.post("/api/shopping/build", json={
            "start": "2031-09-22", "end": "2031-09-28", "replace": True}).json()
        assert texts(got) == ["paper towels"]
        assert got["window"] == {"start": "2031-09-22", "end": "2031-09-28"}

    def test_another_week_unchecks_and_uncovers_the_same_thing_in_the_same_amount(self, client):
        """Review (Nov 15): replacing the list for next week kept last week's
        checks and cleared lines on anything needed in the same amount, so the
        new list silently left out things still to buy."""
        plan(client, recipe(client, "Tacos", "1 onion\n1 lime")["id"], MON)
        items = by_name(build(client))
        client.patch("/api/shopping/items/{}".format(items["onion"]["id"]), json={"checked": True})
        client.post("/api/shopping/clear-checked", json={"ids": None})
        client.patch("/api/shopping/items/{}".format(items["lime"]["id"]), json={"checked": True})
        plan(client, recipe(client, "Soup", "1 onion\n1 lime")["id"], "2031-09-23")
        got = by_name(client.post("/api/shopping/build", json={
            "start": "2031-09-22", "end": "2031-09-28", "replace": True}).json())
        assert set(got) == {"onion", "lime"}
        assert got["onion"]["checked"] is False and got["lime"]["checked"] is False
        assert got["lime"]["checkedBy"] is None

    def test_another_week_without_replace_is_a_409_and_changes_nothing(self, client):
        """Review (Nov 15): one phone opening the List for next week rebuilt the
        shared list and wiped the checks the other phone was making in the shop.
        Only a build that says it replaces the list may change its week."""
        plan(client, recipe(client, "Tacos", "1 onion\n1 lime")["id"], MON)
        onion = by_name(build(client))["onion"]
        client.patch("/api/shopping/items/{}".format(onion["id"]), json={"checked": True})
        before = client.get("/api/shopping").json()
        r = client.post("/api/shopping/build", json={"start": "2031-09-22", "end": "2031-09-28"})
        assert r.status_code == 409
        assert r.json()["list"]["window"] == {"start": MON, "end": SUN}
        assert client.get("/api/shopping").json() == before

    def test_the_same_week_needs_no_replace(self, client):
        plan(client, recipe(client, "Tacos", "1 onion")["id"], MON)
        build(client)
        assert client.post("/api/shopping/build", json={"start": MON, "end": SUN}).status_code == 200

    def test_days_added_to_its_end_keep_the_checks_and_need_no_replace(self, client):
        """This week starts today, so the list moves on a day at a time."""
        plan(client, recipe(client, "Tacos", "1 onion\n1 lime")["id"], "2031-09-17")
        onion = by_name(build(client))["onion"]
        client.patch("/api/shopping/items/{}".format(onion["id"]), json={"checked": True})
        plan(client, recipe(client, "Burgers", "1 lb buns")["id"], "2031-09-23")
        for start in (MON, "2031-09-17"):
            r = client.post("/api/shopping/build", json={"start": start, "end": "2031-09-23"})
            assert r.status_code == 200
            got = by_name(r.json())
            assert set(got) == {"onion", "lime", "buns"}
            assert got["onion"]["checked"] is True and got["buns"]["checked"] is False
            assert r.json()["window"] == {"start": start, "end": "2031-09-23"}

    @pytest.mark.parametrize("cleared", [False, True])
    @pytest.mark.parametrize("line", ["1 onion", "cilantro"])
    def test_a_thing_bought_for_a_meal_that_is_over_is_wanted_again_by_an_added_day(self, client, line, cleared):
        """The total is the same, but it is another onion."""
        plan(client, recipe(client, "Tacos", line)["id"], MON)
        [item] = build(client)["items"]
        client.patch("/api/shopping/items/{}".format(item["id"]), json={"checked": True})
        if cleared:
            client.post("/api/shopping/clear-checked", json={"ids": None})
        plan(client, recipe(client, "Soup", line)["id"], "2031-09-23")
        [again] = client.post("/api/shopping/build", json={"start": "2031-09-17", "end": "2031-09-23"}).json()["items"]
        assert again["id"] == item["id"] and again["checked"] is False and again["forMeals"] == ["Soup"]

    def test_a_meal_that_is_over_takes_its_share_and_leaves_the_check(self, client):
        plan(client, recipe(client, "Tacos", "1 onion")["id"], MON)
        plan(client, recipe(client, "Soup", "1 onion")["id"], "2031-09-19")
        onions = by_name(build(client))["onions"]
        client.patch("/api/shopping/items/{}".format(onions["id"]), json={"checked": True})
        got = client.post("/api/shopping/build", json={"start": "2031-09-16", "end": "2031-09-22"}).json()
        assert texts(got) == ["1 onion"] and got["items"][0]["checked"] is True

    def test_days_added_before_it_carry_it_on_too(self, client):
        """Next week's list, opened from This week the day before it starts."""
        plan(client, recipe(client, "Tacos", "1 onion\n1 lime")["id"], MON)
        items = by_name(build(client))
        for name in ("onion", "lime"):
            client.patch("/api/shopping/items/{}".format(items[name]["id"]), json={"checked": True})
        plan(client, recipe(client, "Soup", "1 lime")["id"], "2031-09-14")
        r = client.post("/api/shopping/build", json={"start": "2031-09-14", "end": SUN})
        assert r.status_code == 200
        got = by_name(r.json())
        assert got["onion"]["checked"] is True and got["limes"]["checked"] is False

    @pytest.mark.parametrize("start,end", [(MON, "2031-09-20"), ("2031-09-14", "2031-09-20"), ("2031-09-08", "2031-09-14")])
    def test_a_list_that_would_lose_days_still_needs_replace(self, client, start, end):
        plan(client, recipe(client, "Tacos", "1 onion")["id"], MON)
        build(client)
        assert client.post("/api/shopping/build", json={"start": start, "end": end}).status_code == 409

    def test_a_check_survives_when_only_the_meal_wanting_it_changed(self, client):
        """Same amount, a different meal: what was bought is still bought."""
        tacos = plan(client, recipe(client, "Tacos", "1 onion")["id"], MON)
        onion = by_name(build(client))["onion"]
        client.patch("/api/shopping/items/{}".format(onion["id"]), json={"checked": True})
        client.delete("/api/planned/{}".format(tacos["id"]))
        plan(client, recipe(client, "Soup", "1 onion")["id"], "2031-09-17")
        again = by_name(build(client))["onion"]
        assert again["id"] == onion["id"] and again["checked"] is True and again["forMeals"] == ["Soup"]

    def test_a_cleared_line_stays_off_when_only_the_meal_wanting_it_changed(self, client):
        tacos = plan(client, recipe(client, "Tacos", "1 onion")["id"], MON)
        onion = by_name(build(client))["onion"]
        client.delete("/api/shopping/items/{}".format(onion["id"]))
        client.delete("/api/planned/{}".format(tacos["id"]))
        plan(client, recipe(client, "Soup", "1 onion")["id"], "2031-09-17")
        assert "onion" not in by_name(build(client))


class TestCheckingOffOnTwoPhones:
    def _one(self, client):
        plan(client, recipe(client, "Tacos", "1 onion\n1 lime")["id"])
        return by_name(build(client))

    def test_checking_is_kept_and_says_who(self, client):
        items = self._one(client)
        with attribution.as_person("partner"):
            got = client.patch("/api/shopping/items/{}".format(items["onion"]["id"]), json={"checked": True}).json()
        assert by_name(got)["onion"]["checked"] is True and by_name(got)["onion"]["checkedBy"] == "partner"
        assert by_name(client.get("/api/shopping").json())["onion"]["checked"] is True   # the other phone sees it

    def test_two_people_checking_the_same_thing_agree(self, client):
        items = self._one(client)
        url = "/api/shopping/items/{}".format(items["onion"]["id"])
        assert client.patch(url, json={"checked": True, "was": {"checked": False}}).status_code == 200
        assert client.patch(url, json={"checked": True, "was": {"checked": False}}).status_code == 200
        assert by_name(client.get("/api/shopping").json())["onion"]["checked"] is True

    def test_checked_items_sink_to_the_bottom_of_their_aisle(self, client):
        items = self._one(client)
        client.patch("/api/shopping/items/{}".format(items["lime"]["id"]), json={"checked": True})
        produce = [i["name"] for i in client.get("/api/shopping").json()["items"] if i["aisle"] == "Produce"]
        assert produce == ["onion", "lime"]

    def test_a_line_cleared_on_the_other_phone_is_a_404_with_the_list(self, client):
        items = self._one(client)
        url = "/api/shopping/items/{}".format(items["onion"]["id"])
        client.delete(url)
        r = client.patch(url, json={"checked": True})
        assert r.status_code == 404
        assert "onion" not in by_name(r.json()["list"])

    def test_clear_checked_takes_only_what_this_phone_saw_checked(self, client):
        items = self._one(client)
        for name in ("onion", "lime"):
            client.patch("/api/shopping/items/{}".format(items[name]["id"]), json={"checked": True})
        # This phone saw only the onion checked; the lime was checked on the other one after.
        got = client.post("/api/shopping/clear-checked", json={"ids": [items["onion"]["id"]]}).json()
        assert got["cleared"] == 1 and list(by_name(got)) == ["lime"]

    def test_a_cleared_planned_line_stays_cleared_when_built_again(self, client):
        items = self._one(client)
        client.patch("/api/shopping/items/{}".format(items["onion"]["id"]), json={"checked": True})
        client.post("/api/shopping/clear-checked", json={"ids": None})
        assert "onion" not in by_name(build(client))

    def test_a_cleared_line_comes_back_when_the_week_needs_more(self, client):
        items = self._one(client)
        client.delete("/api/shopping/items/{}".format(items["onion"]["id"]))
        plan(client, recipe(client, "Soup", "1 onion")["id"])
        assert by_name(build(client))["onions"]["checked"] is False


class TestUndo:
    def test_clear_checked_can_be_undone(self, client):
        plan(client, recipe(client, "Tacos", "1 onion")["id"])
        onion = by_name(build(client))["onion"]
        client.patch("/api/shopping/items/{}".format(onion["id"]), json={"checked": True})
        client.post("/api/shopping/clear-checked", json={"ids": [onion["id"]]})
        back = client.post("/api/shopping/restore", json={"ids": [onion["id"]]}).json()
        assert back["restored"] == 1 and by_name(back)["onion"]["checked"] is True

    def test_a_removed_typed_line_can_be_undone_until_the_next_build(self, client):
        item = client.post("/api/shopping/items", json={"text": "paper towels"}).json()["item"]
        client.delete("/api/shopping/items/{}".format(item["id"]))
        assert client.get("/api/shopping").json()["items"] == []
        assert texts(client.post("/api/shopping/restore", json={"ids": [item["id"]]}).json()) == ["paper towels"]
        client.delete("/api/shopping/items/{}".format(item["id"]))
        build(client)
        assert client.post("/api/shopping/restore", json={"ids": [item["id"]]}).json()["restored"] == 0

    def test_restore_needs_a_list(self, client):
        assert client.post("/api/shopping/restore", json={"ids": "x"}).status_code == 400


class TestTypedLines:
    def test_a_typed_line_is_kept_as_typed_and_given_an_aisle(self, client):
        got = client.post("/api/shopping/items", json={"text": "Paper towels"})
        assert got.status_code == 201
        item = got.json()["item"]
        assert (item["text"], item["aisle"], item["source"], item["addedBy"]) == (
            "Paper towels", "Household", "manual", "me")

    def test_the_same_thing_twice_is_one_line(self, client):
        client.post("/api/shopping/items", json={"text": "milk"})
        got = client.post("/api/shopping/items", json={"text": "Milk"}).json()
        assert texts(got) == ["milk"]

    def test_an_empty_line_is_refused(self, client):
        assert client.post("/api/shopping/items", json={"text": "  "}).status_code == 400

    def test_a_rename_that_raced_another_is_a_409(self, client):
        item = client.post("/api/shopping/items", json={"text": "milk"}).json()["item"]
        url = "/api/shopping/items/{}".format(item["id"])
        assert client.patch(url, json={"text": "oat milk", "was": {"text": "milk"}}).status_code == 200
        r = client.patch(url, json={"text": "2% milk", "was": {"text": "milk"}})
        assert r.status_code == 409 and r.json()["fields"] == ["text"] and r.json()["item"]["text"] == "oat milk"

    def test_a_planned_line_cannot_be_renamed(self, client):
        plan(client, recipe(client, "Tacos", "1 onion")["id"])
        onion = by_name(build(client))["onion"]
        assert client.patch("/api/shopping/items/{}".format(onion["id"]), json={"text": "shallot"}).status_code == 400

    def test_the_partner_can_add_and_it_says_so(self, client):
        with attribution.as_person("partner"):
            item = client.post("/api/shopping/items", json={"text": "limes"}).json()["item"]
        assert item["addedBy"] == "partner"

    def test_duplicate_manual_add_reports_created_false_and_preserves_item(self, client):
        first = client.post("/api/shopping/items", json={"text": "2 lemons"})
        assert first.status_code == 201 and first.json()["created"] is True
        second = client.post("/api/shopping/items", json={"text": "3 lemons"})
        assert second.status_code == 201 and second.json()["created"] is False
        assert second.json()["item"]["id"] == first.json()["item"]["id"]


class TestAisleCorrections:
    def test_a_move_is_remembered_the_next_time_the_item_appears(self, client):
        plan(client, recipe(client, "Tacos", "8 small tortillas")["id"])
        tortillas = by_name(build(client))["tortillas"]
        assert tortillas["aisle"] == "Bakery & bread"
        client.patch("/api/shopping/items/{}".format(tortillas["id"]), json={"aisle": "Other"})
        client.post("/api/shopping/build", json={"start": "2031-09-22", "end": "2031-09-28", "replace": True})
        plan(client, recipe(client, "Enchiladas", "10 tortillas")["id"], "2031-09-23")
        assert by_name(build(client, "2031-09-22", "2031-09-28"))["tortillas"]["aisle"] == "Other"
        typed = client.post("/api/shopping/items", json={"text": "tortillas"}).json()["item"]
        assert typed["aisle"] == "Other"

    def test_fields_of_the_wrong_type_are_a_400(self, client):
        item = client.post("/api/shopping/items", json={"text": "milk"}).json()["item"]
        url = "/api/shopping/items/{}".format(item["id"])
        for body in ({"checked": "yes"}, {"checked": [1]}, {"checked": None}, {"text": 5}, {"text": ["oat milk"]},
                     {"aisle": 5}):
            assert client.patch(url, json=body).status_code == 400, body
        got = by_name(client.get("/api/shopping").json())["milk"]
        assert (got["text"], got["checked"]) == ("milk", False)

    def test_an_aisle_must_be_one_of_the_list(self, client):
        item = client.post("/api/shopping/items", json={"text": "milk"}).json()["item"]
        assert client.patch("/api/shopping/items/{}".format(item["id"]), json={"aisle": "Aisle 9"}).status_code == 400

    def test_a_move_that_raced_another_is_a_409(self, client):
        item = client.post("/api/shopping/items", json={"text": "milk"}).json()["item"]
        url = "/api/shopping/items/{}".format(item["id"])
        client.patch(url, json={"aisle": "Drinks", "was": {"aisle": "Dairy & eggs"}})
        assert client.patch(url, json={"aisle": "Other", "was": {"aisle": "Dairy & eggs"}}).status_code == 409


class TestServingsOnTheWeek:
    def test_servings_are_set_when_planning(self, client):
        r = recipe(client, "Tacos", "1 onion")
        assert plan(client, r["id"], servings=6)["servings"] == 6

    def test_servings_must_be_a_sensible_whole_number(self, client):
        r = recipe(client, "Tacos", "1 onion")
        for bad in (0, -2, 2.5, 51, "lots", True):
            assert client.post("/api/planned", json={"date": MON, "recipeId": r["id"], "servings": bad}).status_code == 400
        meal = plan(client, r["id"])
        assert client.patch("/api/planned/{}".format(meal["id"]), json={"servings": 0}).status_code == 400
        assert client.patch("/api/planned/{}".format(meal["id"]), json={}).status_code == 400
        assert client.patch("/api/planned/nope", json={"servings": 2}).status_code == 404

    def test_servings_can_go_back_to_as_the_recipe_makes(self, client):
        meal = plan(client, recipe(client, "Tacos", "1 onion")["id"], servings=6)
        assert client.patch("/api/planned/{}".format(meal["id"]), json={"servings": None}).json()["servings"] is None


class TestReviewDec24:
    def add(self, client, words):
        return client.post("/api/shopping/items", json={"text": words}).json()

    def test_every_spice_on_one_line_is_on_the_list(self, client):
        r = recipe(client, "Ribs", "Rub:\n2 tsp smoked paprika, 1 tbsp fennel seed, 1 tsp cayenne\nSauce: 2 tbsp fish sauce")
        plan(client, r["id"])
        assert {i["name"] for i in build(client)["items"]} == {"smoked paprika", "fennel seed", "cayenne", "fish sauce"}
        older = client.get("/api/shopping-list", params={"start": MON, "end": SUN}).json()["items"]
        assert sorted(i["item"] for i in older) == [
            "1 tbsp fennel seed", "1 tsp cayenne", "2 tbsp fish sauce", "2 tsp smoked paprika"]

    def test_a_second_amount_is_added_not_dropped(self, client):
        self.add(client, "1 lemon")
        got = self.add(client, "4 lemons")
        assert got["created"] is False and [i["text"] for i in got["items"]] == ["5 lemons"]

    def test_the_same_words_twice_change_nothing(self, client):
        self.add(client, "4 lemons")
        assert [i["text"] for i in self.add(client, "4 lemons")["items"]] == ["4 lemons"]

    def test_an_amount_that_cannot_be_added_gets_its_own_line(self, client):
        self.add(client, "1 cup flour")
        got = self.add(client, "200 g flour")
        assert got["created"] is True and {i["text"] for i in got["items"]} == {"1 cup flour", "200 g flour"}

    def test_several_things_typed_at_once_are_not_taken_for_the_first(self, client):
        self.add(client, "milk")
        assert {i["text"] for i in self.add(client, "milk, eggs, bread")["items"]} == {"milk", "milk, eggs, bread"}
