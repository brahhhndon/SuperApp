"""The Recipe Box and Notion both ways, through a fake Notion.

The fake keeps a schema per database, as Notion does: a query hands back every
property the database has, empty or not, and nothing it does not. The tests say
what an edit on either side becomes, that an edit on both is kept and said, and
that an unchanged box costs no writes.
"""

from __future__ import annotations

import os
from datetime import date

import pytest
import superapp_fake_notion
from sqlalchemy import insert, select, text
from sqlalchemy.orm import Session

from core import notion_hub, sync_notes, two_way
from core.notion import NotionError

from kitchen import deps, notion_sync, repo
from kitchen.db import Base, CookLogEntry, PlannedMeal, Recipe, recipe_steps, recipe_tools

TODAY = date(2026, 10, 25)

RECIPE_SCHEMA = {
    "Title": "title", "Category": "select", "Status": "select", "Cuisine": "rich_text", "Protein": "rich_text",
    "Prep (min)": "number", "Cook (min)": "number", "Passive (min)": "number", "Passive why": "rich_text",
    "Servings": "number", "Difficulty": "select", "Rating": "number", "Favorite": "checkbox", "Source": "url",
    "Notes": "rich_text", "Swaps": "rich_text", "Time saver": "rich_text", "Ingredients": "rich_text",
    "Instructions": "rich_text", "Equipment": "rich_text", "Last cooked": "date", "Times cooked": "number",
    "Check": "rich_text", "Audited": "date", "Audit OK": "checkbox", "Audit notes": "rich_text",
    "Updated": "date", "App id": "rich_text",
}
# What the one-way snapshot's database had before 2026-10-25.
OLD_RECIPE_SCHEMA = {k: v for k, v in RECIPE_SCHEMA.items()
                     if k not in ("Passive why", "Notes", "Swaps", "Time saver", "Ingredients", "Instructions",
                                  "Check", "Audited", "Audit OK", "Audit notes")}
WEEK_SCHEMA = {"Name": "title", "Date": "date", "Recipe": "relation", "Note": "rich_text", "Servings": "number",
               "App id": "rich_text"}
PANTRY_SCHEMA = {"Item": "title", "Kind": "select", "App id": "rich_text"}



class FakeNotion(superapp_fake_notion.FakeNotion):
    def __init__(self, recipes=RECIPE_SCHEMA):
        super().__init__({"ds-Recipes": dict(recipes), "ds-This Week": WEEK_SCHEMA, "ds-Pantry": PANTRY_SCHEMA})


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
    engine = deps.configure(str(tmp_path / "recipes.db"))
    Base.metadata.create_all(engine)
    monkeypatch.setattr(notion_hub.Hub, "source", lambda self, section, title: "ds-" + title)
    with Session(engine) as s:
        yield s


def a_recipe(session, **over):
    fields = dict(id="r1", title="Chicken adobo", category="Dinner", status="In rotation", cuisine="Filipino",
                  protein="Chicken", prep_time=15, cook_time=45, passive_time=60, servings=4, difficulty="Easy",
                  rating=5, favorite=1, url="https://example.test/adobo", notes="Double the sauce.",
                  ingredients="Sauce:\n1/2 cup soy sauce\n1/2 cup vinegar\n\n2 lb chicken thighs",
                  instructions="1. Marinate the chicken in a bowl.\n"
                               "2) Simmer in a Dutch oven until the chicken reaches 165°F.",
                  updated_at="2026-10-18 03:00:00")
    fields.update(over)
    session.add(Recipe(**fields))
    session.flush()
    session.execute(insert(recipe_tools).values(recipe_id=fields["id"], item="Dutch oven", sort=0))
    session.execute(insert(recipe_steps).values(recipe_id=fields["id"], t_minus=45, label="Start simmering",
                                                kind="hands-on"))
    session.commit()


def run(session, fake, kinds=("recipes", "week", "pantry")):
    return notion_sync.sync(session, notion_hub.Hub(fake), kinds, today=TODAY)


def recipe(session, rid="r1"):
    session.expire_all()
    return repo.load_full(session, rid)


def notes():
    return {n["key"]: n for n in sync_notes.open_notes()}


class TestTheFirstPass:
    def test_every_recipe_goes_to_notion_with_its_page(self, session):
        a_recipe(session)
        fake = FakeNotion()
        result = run(session, fake, ("recipes",))
        assert result["recipes"]["exported"] == 1
        pid = fake.page_of("Recipes", "r1")
        props = fake.props(pid)
        assert props["Title"] == "Chicken adobo" and props["Difficulty"] == "Easy"
        assert props["Ingredients"].startswith("Sauce:\n1/2 cup soy sauce")
        assert props["Notes"] == "Double the sauce." and props["Favorite"] is True
        assert 'unused in the steps: "1/2 cup vinegar"' in props["Check"]     # the validator's own words
        assert props["Updated"]["start"] == "2026-10-18T03:00:00.000+00:00"
        children = fake.created[0][3]
        kinds = [(c["type"], c[c["type"]]["rich_text"][0]["text"]["content"]) for c in children]
        assert ("heading_3", "Sauce") in kinds
        assert ("numbered_list_item", "Marinate the chicken in a bowl.") in kinds
        assert ("bulleted_list_item", "T−45 min · Start simmering (hands-on)") in kinds

    def test_the_snapshot_rows_already_there_take_the_app_values_without_a_new_body(self, session):
        """The one-way snapshot's rows have no base: the app is what both last
        agreed on, and an up-to-date body is not rewritten (a body is one
        request per old block)."""
        a_recipe(session)
        fake = FakeNotion()
        pid = fake.add("Recipes", Title="Chicken adobo", Category="Dinner", Status="In rotation",
                       App_id="r1", Updated="2026-10-18T03:00:00Z", Rating=3)
        result = run(session, fake, ("recipes",))
        assert result["recipes"]["exported"] == 0
        assert fake.props(pid)["Rating"] == 5                  # the app's, not the stale row's
        assert fake.props(pid)["Ingredients"].startswith("Sauce:")
        assert recipe(session)["rating"] == 5
        assert fake.replaced == []

    def test_a_database_without_the_new_properties_is_not_read_as_empty(self, session):
        """Before the properties are added, a missing Ingredients is not an
        empty one, and nothing is sent that Notion would refuse."""
        a_recipe(session)
        fake = FakeNotion(recipes=OLD_RECIPE_SCHEMA)
        fake.add("Recipes", Title="Chicken adobo", Category="Dinner", Status="In rotation", App_id="r1",
                 Updated="2026-10-18T03:00:00Z")
        run(session, fake, ("recipes",))
        run(session, fake, ("recipes",))
        assert recipe(session)["ingredients"].startswith("Sauce:")


class TestRecipesBothWays:
    def setup_box(self, session, **over):
        a_recipe(session, **over)
        fake = FakeNotion()
        run(session, fake, ("recipes",))
        return fake, fake.page_of("Recipes", "r1")

    def test_an_unchanged_box_costs_no_writes(self, session):
        """With seconds in the stamp, which Notion drops: the live box's
        recipes were all saved at 19:56:01 and every one looked changed."""
        fake, _ = self.setup_box(session, updated_at="2026-08-03 19:56:01")
        before = (len(fake.created), len(fake.updated), len(fake.replaced))
        result = run(session, fake, ("recipes",))
        assert result["recipes"]["unchanged"] == 1
        assert (len(fake.created), len(fake.updated), len(fake.replaced)) == before

    def test_an_edit_in_notion_comes_to_the_app(self, session):
        fake, pid = self.setup_box(session)
        fake.edit(pid, Notes="Triple the sauce.", Rating=4, Ingredients="2 lb chicken thighs\n1/2 cup soy sauce")
        result = run(session, fake, ("recipes",))
        assert result["recipes"]["pulled"] == 1
        r = recipe(session)
        assert (r["notes"], r["rating"]) == ("Triple the sauce.", 4)
        assert r["ingredients"] == "2 lb chicken thighs\n1/2 cup soy sauce"
        assert len(fake.replaced) == 1                         # the body follows the new ingredients
        assert run(session, fake, ("recipes",))["recipes"]["unchanged"] == 1

    def test_an_edit_in_the_app_goes_to_notion(self, session):
        fake, pid = self.setup_box(session)
        session.execute(text("UPDATE recipes SET title = 'Adobo, the good one', updated_at = '2026-10-19 01:00:00'"))
        session.commit()
        result = run(session, fake, ("recipes",))
        assert result["recipes"]["pushed"] == 1
        assert fake.props(pid)["Title"] == "Adobo, the good one"
        assert fake.props(pid)["Updated"]["start"] == "2026-10-19T01:00:00.000+00:00"

    def test_an_edit_on_both_keeps_notions_and_says_what_the_app_had(self, session):
        fake, pid = self.setup_box(session)
        fake.edit(pid, Notes="Notion's note.")
        session.execute(text("UPDATE recipes SET notes = 'The app''s note.'"))
        session.commit()
        run(session, fake, ("recipes",))
        assert recipe(session)["notes"] == "Notion's note."
        note = notes()["kitchen:recipe:r1:notes"]
        assert note["level"] == "today" and "The app's note." in note["detail"]

    def test_a_different_field_on_each_side_is_not_a_conflict(self, session):
        fake, pid = self.setup_box(session)
        fake.edit(pid, Rating=3)
        session.execute(text("UPDATE recipes SET cuisine = 'Filipino-ish'"))
        session.commit()
        run(session, fake, ("recipes",))
        assert recipe(session)["rating"] == 3
        assert fake.props(pid)["Cuisine"] == "Filipino-ish"
        assert notes() == {}

    def test_emptying_a_required_field_in_notion_is_not_taken(self, session):
        fake, pid = self.setup_box(session)
        fake.edit(pid, Category=None)
        run(session, fake, ("recipes",))
        assert recipe(session)["cat"] == "Dinner"
        assert fake.props(pid)["Category"] == "Dinner"

    def test_the_cook_log_rides_along(self, session):
        fake, pid = self.setup_box(session)
        session.add(CookLogEntry(id="c1", recipe_id="r1", cooked_on="2026-10-12 19:00:00", rating=5))
        session.commit()
        run(session, fake, ("recipes",))
        assert fake.props(pid)["Times cooked"] == 1
        assert fake.props(pid)["Last cooked"]["start"] == "2026-10-12"

    def test_last_cooked_is_the_local_day(self, session, monkeypatch):
        """#22: an old UTC stamp of 01:30 on the 13th was 9:30pm on the 12th."""
        monkeypatch.setenv("TZ", "America/New_York")
        fake, pid = self.setup_box(session)
        session.add(CookLogEntry(id="c1", recipe_id="r1", cooked_on="2026-10-11 19:00:00"))
        session.add(CookLogEntry(id="c2", recipe_id="r1", cooked_on="2026-10-13 01:30:00"))
        session.commit()
        run(session, fake, ("recipes",))
        assert fake.props(pid)["Times cooked"] == 2
        assert fake.props(pid)["Last cooked"]["start"] == "2026-10-12"


class TestRecipesAddedAndDeleted:
    def test_a_recipe_added_in_notion_is_created_here_with_its_id_written_back(self, session):
        fake = FakeNotion()
        pid = fake.add("Recipes", Title="Salmon bowls", Ingredients="1 lb salmon\n1 cup dry rice",
                       Instructions="Cook the rice in a saucepan.\nRoast the salmon on a sheet pan to 125°F.")
        result = run(session, fake, ("recipes",))
        assert result["recipes"]["imported"] == 1
        app_id = fake.props(pid)["App id"]
        r = recipe(session, app_id)
        assert (r["title"], r["cat"], r["status"]) == ("Salmon bowls", "Dinner", "Idea")
        assert fake.props(pid)["Category"] == "Dinner"
        assert run(session, fake, ("recipes",))["recipes"]["imported"] == 0

    def test_a_recipe_from_notion_that_fails_the_validator_is_kept_and_raised(self, session):
        fake = FakeNotion()
        pid = fake.add("Recipes", Title="Quick chicken", Category="Dinner", Status="Want to try", Protein="Chicken",
                       Ingredients="1 lb chicken breast", Instructions="Cook the chicken in a skillet.")
        run(session, fake, ("recipes",))
        app_id = fake.props(pid)["App id"]
        assert recipe(session, app_id)["instructions"] == "Cook the chicken in a skillet."   # never fixed
        assert "165°F" in fake.props(pid)["Check"]
        note = notes()["kitchen:check:" + app_id]
        assert "Quick chicken" in note["title"] and note["href"] == "/kitchen?open=" + app_id
        # Fixed in Notion: the note goes.
        fake.edit(pid, Instructions="Cook the chicken in a skillet to 165°F.")
        run(session, fake, ("recipes",))
        assert "kitchen:check:" + app_id not in notes()

    def test_a_recipe_deleted_in_the_app_goes_to_notions_trash(self, session):
        a_recipe(session)
        fake = FakeNotion()
        run(session, fake, ("recipes",))
        pid = fake.page_of("Recipes", "r1")
        repo.trash_recipe(session, "r1", "me")
        session.commit()
        result = run(session, fake, ("recipes",))
        assert result["recipes"]["removed"] == 1 and fake.trashed == [pid]
        assert repo.load_full(session, "r1") is None

    def test_a_recipe_deleted_in_notion_stays_and_is_raised(self, session):
        a_recipe(session)
        session.add(CookLogEntry(id="c1", recipe_id="r1", cooked_on="2026-10-12 19:00:00"))
        session.commit()
        fake = FakeNotion()
        run(session, fake, ("recipes",))
        fake.pages["ds-Recipes"].clear()
        result = run(session, fake, ("recipes",))
        assert result["recipes"]["exported"] == 0             # not put back as if new
        assert recipe(session) is not None
        assert "kitchen:gone:r1" in notes()


class TestThisWeek:
    def test_a_planned_meal_goes_to_notion_with_the_recipe_related(self, session):
        a_recipe(session)
        repo.add_planned(session, {"date": "2026-10-27", "recipeId": "r1"})
        session.commit()
        fake = FakeNotion()
        result = run(session, fake, ("week",))
        assert result["week"]["exported"] == 1
        pid = next(iter(fake.pages["ds-This Week"]))
        props = fake.props(pid)
        assert props["Name"] == "Chicken adobo" and props["Date"]["start"] == "2026-10-27"
        assert props["Recipe"] == [fake.page_of("Recipes", "r1")]

    def test_a_meal_added_and_moved_in_notion(self, session):
        a_recipe(session)
        fake = FakeNotion()
        run(session, fake, ("week",))
        recipe_page = fake.page_of("Recipes", "r1")
        idea = fake.add("This Week", Name="Something with the chicken", Date="2026-10-28")
        linked = fake.add("This Week", Name="Chicken adobo", Date="2026-10-29", Recipe=[recipe_page])
        assert run(session, fake, ("week",))["week"]["imported"] == 2
        meals = {m.date: m for m in session.scalars(select(PlannedMeal))}
        assert meals["2026-10-28"].title == "Something with the chicken" and meals["2026-10-28"].recipe_id is None
        assert meals["2026-10-29"].recipe_id == "r1" and meals["2026-10-29"].title is None
        fake.edit(idea, Date="2026-10-30")
        run(session, fake, ("week",))
        session.expire_all()
        assert {m.date for m in session.scalars(select(PlannedMeal))} == {"2026-10-29", "2026-10-30"}
        fake.update_page(linked, in_trash=True)
        assert run(session, fake, ("week",))["week"]["removed"] == 1
        session.expire_all()
        assert [m.date for m in session.scalars(select(PlannedMeal))] == ["2026-10-30"]

    def test_a_duplicated_row_in_notion_is_a_second_meal(self, session):
        """Review (Nov 15): Duplicate copies App id, and both pages were merged
        into one meal that moved between the two days on every pass."""
        repo.add_planned(session, {"date": "2026-10-27", "title": "Tacos"})
        session.commit()
        fake = FakeNotion()
        run(session, fake, ("week",))
        first = next(iter(fake.pages["ds-This Week"]))
        key = fake.props(first)["App id"]
        copy = fake.add("This Week", Name="Tacos", Date="2026-10-29", App_id=key)
        assert run(session, fake, ("week",))["week"]["imported"] == 1
        run(session, fake, ("week",))
        session.expire_all()
        assert sorted(m.date for m in session.scalars(select(PlannedMeal))) == ["2026-10-27", "2026-10-29"]
        assert fake.props(copy)["App id"] != key

    def test_a_meal_deleted_in_the_app_leaves_notion(self, session):
        meal = repo.add_planned(session, {"date": "2026-10-27", "title": "Tacos"})
        session.commit()
        fake = FakeNotion()
        run(session, fake, ("week",))
        session.execute(text("DELETE FROM planned_meals"))
        session.commit()
        assert run(session, fake, ("week",))["week"]["removed"] == 1
        assert fake.pages["ds-This Week"] == {}
        assert meal["id"]

    def test_meals_from_before_last_week_are_left_alone(self, session):
        repo.add_planned(session, {"date": "2026-10-01", "title": "Old tacos"})
        session.commit()
        fake = FakeNotion()
        old = fake.add("This Week", Name="Old soup", Date="2026-10-02")
        result = run(session, fake, ("week",))
        assert (result["week"]["exported"], result["week"]["imported"]) == (0, 0)
        assert fake.props(old).get("App id") is None


class TestPantry:
    def test_the_first_pass_sends_the_pantry(self, session):
        repo.replace_pantry(session, {"veg": ["carrots"], "protein": ["chicken thighs"], "pantry": ["olive oil"]})
        session.commit()
        fake = FakeNotion()
        run(session, fake, ("pantry",))
        got = {(fake.props(p)["Kind"], fake.props(p)["Item"]) for p in fake.pages["ds-Pantry"]}
        assert got == {("Veg", "carrots"), ("Protein", "chicken thighs"), ("Pantry", "olive oil")}

    def test_added_or_removed_on_either_side(self, session):
        repo.replace_pantry(session, {"veg": ["carrots", "kale"], "protein": [], "pantry": ["olive oil"]})
        session.commit()
        fake = FakeNotion()
        run(session, fake, ("pantry",))
        kale = next(p for p in fake.pages["ds-Pantry"] if fake.props(p)["Item"] == "kale")
        fake.update_page(kale, in_trash=True)                 # used up, ticked off in Notion
        fake.add("Pantry", Item="Shallots", Kind="Veg")       # bought, added in Notion
        repo.replace_pantry(session, {"pantry": ["olive oil", "honey"]})   # added in the app
        session.commit()
        run(session, fake, ("pantry",))
        session.expire_all()
        assert repo.read_pantry(session) == {"veg": ["carrots", "Shallots"], "protein": [],
                                             "pantry": ["olive oil", "honey"]}
        assert {fake.props(p)["Item"] for p in fake.pages["ds-Pantry"]} == {"carrots", "Shallots", "olive oil",
                                                                             "honey"}
        before = (len(fake.created), len(fake.updated), len(fake.trashed))
        run(session, fake, ("pantry",))
        assert (len(fake.created), len(fake.updated), len(fake.trashed)) == before

    def test_an_item_added_here_during_the_pass_is_kept(self, session):
        """Review (Nov 15): the pass rewrote the whole pantry from a read taken
        before its Notion calls, so spinach added meanwhile was lost."""
        repo.replace_pantry(session, {"veg": ["carrots"], "protein": [], "pantry": []})
        session.commit()
        fake = FakeNotion()
        run(session, fake, ("pantry",))
        fake.add("Pantry", Item="Shallots", Kind="Veg")       # a Notion-side change this pass
        real_query = fake.query

        def query(source, **kw):
            with Session(session.get_bind()) as other:        # the other phone, mid-pass
                repo.change_pantry(other, {"veg": ["spinach"]}, {})
                other.commit()
            return real_query(source, **kw)
        fake.query = query
        run(session, fake, ("pantry",))
        session.expire_all()
        assert sorted(repo.read_pantry(session)["veg"]) == ["Shallots", "carrots", "spinach"]

    def test_the_same_item_twice_in_notion_is_one(self, session):
        fake = FakeNotion()
        fake.add("Pantry", Item="garlic", Kind="Pantry")
        fake.add("Pantry", Item="Garlic ", Kind="Pantry")
        run(session, fake, ("pantry",))
        assert repo.read_pantry(session)["pantry"] == ["garlic"]
        assert len(fake.pages["ds-Pantry"]) == 1


class TestALostDatabaseIsNotADeletion:
    """Review 2026-12-23, 2.6 and 2.24: a restored or empty recipes.db, or a Notion database rebuilt under the
    same title, read as "deleted there" and the pass deleted the other side to match."""

    def test_a_recipe_the_app_lost_comes_back_from_notion(self, session):
        a_recipe(session)
        fake = FakeNotion()
        run(session, fake, ("recipes",))
        pid = fake.page_of("Recipes", "r1")
        repo.delete_recipe(session, "r1")               # last night's recipes.db: no row, and none in the trash
        session.commit()
        result = run(session, fake, ("recipes",))["recipes"]
        assert fake.trashed == [] and (result["removed"], result["imported"]) == (0, 1)
        assert recipe(session)["title"] == "Chicken adobo"       # under its own id
        assert fake.props(pid)["App id"] == "r1"
        assert "Chicken adobo" in notes()["kitchen:putback:recipes:app"]["detail"]
        again = run(session, fake, ("recipes",))["recipes"]
        assert (again["unchanged"], again["imported"], again["exported"]) == (1, 0, 0)

    def test_a_recipes_database_rebuilt_in_notion_is_filled_again(self, session, monkeypatch):
        a_recipe(session)
        fake = FakeNotion()
        run(session, fake, ("recipes",))
        fake.schemas["ds-new"], fake.pages["ds-new"] = RECIPE_SCHEMA, {}
        monkeypatch.setattr(notion_hub.Hub, "source", lambda self, section, title: "ds-new")
        assert run(session, fake, ("recipes",))["recipes"]["exported"] == 1
        assert len(fake.pages["ds-new"]) == 1 and "kitchen:gone:r1" not in notes()

    @staticmethod
    def _meals(session, n=4):
        for i in range(n):
            repo.add_planned(session, {"date": "2026-10-{}".format(26 + i), "title": "Dinner {}".format(i)})
        session.commit()

    def test_a_week_rebuilt_in_notion_is_filled_again(self, session, monkeypatch):
        self._meals(session, 2)                         # any number: the new data source says so
        fake = FakeNotion()
        run(session, fake, ("week",))
        fake.schemas["ds-new"], fake.pages["ds-new"] = WEEK_SCHEMA, {}
        monkeypatch.setattr(notion_hub.Hub, "source",
                            lambda self, section, title: "ds-new" if title == "This Week" else "ds-" + title)
        assert run(session, fake, ("week",))["week"]["removed"] == 0
        assert len(session.scalars(select(PlannedMeal)).all()) == 2 and len(fake.pages["ds-new"]) == 2

    def test_a_week_emptied_in_notion_is_put_back_and_said(self, session):
        self._meals(session)
        fake = FakeNotion()
        run(session, fake, ("week",))
        fake.pages["ds-This Week"].clear()
        assert run(session, fake, ("week",))["week"]["removed"] == 0
        assert len(session.scalars(select(PlannedMeal)).all()) == 4 and len(fake.pages["ds-This Week"]) == 4
        assert "4 planned meals" in notes()["kitchen:putback:week:notion"]["title"]

    def test_a_week_the_app_lost_comes_back_under_the_same_ids(self, session):
        self._meals(session)
        ids = sorted(session.scalars(select(PlannedMeal.id)))
        fake = FakeNotion()
        run(session, fake, ("week",))
        session.execute(text("DELETE FROM planned_meals"))
        session.commit()
        run(session, fake, ("week",))
        assert fake.trashed == [] and sorted(session.scalars(select(PlannedMeal.id))) == ids
        assert "kitchen:putback:week:app" in notes()

    @pytest.mark.parametrize("kind,side", [("week", "app"), ("week", "notion"), ("pantry", "app"), ("pantry", "notion")])
    def test_a_put_back_that_fails_half_way_goes_on_next_time(self, session, monkeypatch, kind, side):
        """What was left is too little to look like a lost table; it is remembered instead (review, 2026-12-23)."""
        fake, source = FakeNotion(), "ds-This Week" if kind == "week" else "ds-Pantry"
        if kind == "week":
            self._meals(session)
        else:
            repo.replace_pantry(session, {"veg": ["Leeks", "Kale", "Chard", "Fennel"]})
        run(session, fake)
        if side == "notion":
            fake.pages[source].clear()
        elif kind == "week":
            session.query(PlannedMeal).delete()
        else:
            repo.replace_pantry(session, {"veg": []})
        session.commit()
        name = "create_page" if side == "notion" else "update_page"
        real, calls = getattr(fake, name), []

        def third_fails(*args, **kw):
            calls.append(1)
            if len(calls) == 3:
                raise NotionError("503")
            return real(*args, **kw)

        monkeypatch.setattr(fake, name, third_fails)
        try:
            run(session, fake)
        except NotionError:
            session.rollback()
        run(session, fake)
        here = session.query(PlannedMeal).count() if kind == "week" else len(repo.read_pantry(session)["veg"])
        assert (here, len(fake.pages[source])) == (4, 4)

    def test_meals_taken_off_by_hand_stay_off_however_many(self, session):
        from kitchen.routers import planner

        fake = FakeNotion()
        self._meals(session)
        run(session, fake)
        for row in session.query(PlannedMeal).limit(3).all():
            planner.remove_planned(row.id, session)
        session.commit()
        assert run(session, fake)["week"]["removed"] == 3
        assert session.query(PlannedMeal).count() == len(fake.pages["ds-This Week"]) == 1

    def test_pantry_items_taken_off_by_hand_stay_off_however_many(self, session):
        fake = FakeNotion()
        repo.replace_pantry(session, {"veg": ["Leeks", "Kale", "Chard", "Fennel"]})
        run(session, fake)
        before = notion_sync.pantry_keys(session)
        repo.change_pantry(session, {}, {"veg": ["Leeks", "Kale", "Chard"]})
        notion_sync.attribute_pantry(session, before, notion_sync.pantry_keys(session))
        session.commit()
        run(session, fake)
        assert repo.read_pantry(session)["veg"] == ["Fennel"] and len(fake.pages["ds-Pantry"]) == 1

    def test_two_of_four_meals_deleted_in_notion_is_a_deletion(self, session):
        self._meals(session)
        fake = FakeNotion()
        run(session, fake, ("week",))
        for pid in list(fake.pages["ds-This Week"])[:2]:
            fake.pages["ds-This Week"].pop(pid)
        assert run(session, fake, ("week",))["week"]["removed"] == 2
        assert len(session.scalars(select(PlannedMeal)).all()) == 2

    @pytest.mark.parametrize("side", ("app", "notion"))
    def test_a_pantry_emptied_on_one_side_is_put_back(self, session, side):
        repo.change_pantry(session, {"veg": ["Leeks", "Kale", "Fennel"]}, {})
        session.commit()
        fake = FakeNotion()
        run(session, fake, ("pantry",))
        if side == "app":
            session.execute(text("DELETE FROM pantry"))
            session.commit()
        else:
            fake.pages["ds-Pantry"].clear()
        run(session, fake, ("pantry",))
        assert sorted(repo.read_pantry(session)["veg"]) == ["Fennel", "Kale", "Leeks"]
        assert len(fake.pages["ds-Pantry"]) == 3 and fake.trashed == []
        assert "kitchen:putback:pantry:" + side in notes()

    @pytest.mark.parametrize("title,kind", (("Recipes", "recipes"), ("This Week", "week"), ("Pantry", "pantry")))
    def test_a_missing_app_id_column_stops_the_pass(self, session, title, kind):
        a_recipe(session)
        repo.add_planned(session, {"date": "2026-10-27", "title": "Tacos"})
        repo.change_pantry(session, {"veg": ["Leeks"]}, {})
        session.commit()
        fake = FakeNotion()
        run(session, fake)
        fake.schemas["ds-" + title] = {k: v for k, v in fake.schemas["ds-" + title].items() if k != "App id"}
        with pytest.raises(NotionError, match="no 'App id' column"):
            run(session, fake, (kind,))
        assert len(repo.list_recipes(session)) == 1

    def test_what_the_app_overwrites_with_no_base_is_said(self, session):
        a_recipe(session)
        fake = FakeNotion()
        run(session, fake, ("recipes",))
        fake.edit(fake.page_of("Recipes", "r1"), Notes="Newer, from Notion")
        os.remove(two_way.path())
        run(session, fake, ("recipes",))
        assert "Newer, from Notion" in notes()["kitchen:recipe:r1:replaced"]["detail"]

    def test_an_empty_box_that_synced_before_is_not_seeded(self, tmp_path, monkeypatch):
        from fastapi.testclient import TestClient
        from kitchen.main import app
        monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))
        monkeypatch.setenv("SEED_ON_STARTUP", "true")
        base = two_way.Base("kitchen", "recipes")
        base.set("r1", {"title": "Adobo"})
        base.save()
        engine = deps.configure(str(tmp_path / "fresh.db"))
        with TestClient(app):
            with Session(engine) as s:
                assert repo.list_recipes(s) == []


class TestTheJob:
    def test_without_a_token_it_says_so_and_does_not_fail(self, monkeypatch):
        monkeypatch.delenv("NOTION_TOKEN", raising=False)
        assert "NOTION_TOKEN" in notion_sync.run_sync_job()

    def test_an_edit_without_a_token_starts_nothing(self, monkeypatch):
        monkeypatch.delenv("NOTION_TOKEN", raising=False)
        notion_sync.after_change("recipes")
        assert notion_sync._pending == {}

    def test_the_switch(self, monkeypatch):
        monkeypatch.delenv("KITCHEN_NOTION_SNAPSHOT_ENABLED", raising=False)
        assert notion_sync.enabled() is True
        monkeypatch.setenv("KITCHEN_NOTION_SNAPSHOT_ENABLED", "false")
        assert notion_sync.enabled() is False

    def test_describe(self):
        text_ = notion_sync.describe({"pantry": {"added_here": 1, "removed_here": 0, "added_there": 2,
                                                 "removed_there": 0}})
        assert text_ == "Pantry: 1 added here, 0 removed here, 2 added there, 0 removed there"


class TestEditsOnBothSides:
    """Review of 2026-12-24, 2.3, 2.5 and 3.7."""

    WEEK = [("2026-10-{}".format(26 + i), "Dinner {}".format(i)) for i in range(4)]

    def plan_week(self, session, fake):
        for day, title in self.WEEK:
            repo.add_planned(session, {"date": day, "title": title})
        session.commit()
        run(session, fake, ("week",))

    def titles(self, session):
        return sorted(session.scalars(select(PlannedMeal.title)))

    def test_a_week_planned_anew_in_notion_replaces_the_old_one(self, session):
        fake = FakeNotion()
        self.plan_week(session, fake)
        fake.pages["ds-This Week"].clear()
        for day, title in self.WEEK[:3]:
            fake.add("This Week", Name="New " + title, Date=day)
        result = run(session, fake, ("week",))["week"]
        assert (result["removed"], result["imported"], result["exported"]) == (4, 3, 0)
        assert self.titles(session) == ["New Dinner 0", "New Dinner 1", "New Dinner 2"] and notes() == {}

    def test_one_new_meal_does_not_empty_the_week(self, session):
        fake = FakeNotion()
        self.plan_week(session, fake)
        fake.pages["ds-This Week"].clear()
        fake.add("This Week", Name="Stray", Date="2026-10-30")
        assert run(session, fake, ("week",))["week"]["removed"] == 0
        assert len(self.titles(session)) == 5 and "kitchen:putback:week:notion" in notes()

    def test_a_pantry_listed_anew_in_notion_replaces_the_old_one(self, session):
        fake = FakeNotion()
        repo.replace_pantry(session, {"veg": ["Leeks", "Kale", "Chard", "Fennel"]})
        session.commit()
        run(session, fake, ("pantry",))
        fake.pages["ds-Pantry"].clear()
        for item in ("Carrots", "Peas"):
            fake.add("Pantry", Item=item, Kind="Veg")
        run(session, fake, ("pantry",))
        assert repo.read_pantry(session)["veg"] == ["Carrots", "Peas"] and len(fake.pages["ds-Pantry"]) == 2

    def test_a_recipe_deleted_in_notion_stays_on_the_week(self, session):
        a_recipe(session)
        repo.add_planned(session, {"date": "2026-10-26", "recipeId": "r1"})
        session.commit()
        fake = FakeNotion()
        run(session, fake)
        fake.update_page(fake.page_of("Recipes", "r1"), in_trash=True)
        (meal,) = fake.pages["ds-This Week"]
        fake.edit(meal, Recipe=[], Note="Double it")         # Notion drops the link with the page
        run(session, fake)
        session.expire_all()
        row = session.scalars(select(PlannedMeal)).one()
        assert (row.recipe_id, row.note) == ("r1", "Double it") and "kitchen:gone:r1" in notes()

    def test_a_link_taken_off_in_notion_by_hand_is_taken_off_here(self, session):
        a_recipe(session)
        repo.add_planned(session, {"date": "2026-10-26", "recipeId": "r1"})
        session.commit()
        fake = FakeNotion()
        run(session, fake)
        (meal,) = fake.pages["ds-This Week"]
        fake.edit(meal, Recipe=[], Name="Takeout")
        run(session, fake)
        session.expire_all()
        row = session.scalars(select(PlannedMeal)).one()
        assert (row.recipe_id, row.title) == (None, "Takeout")

    @staticmethod
    def _during(fake, monkeypatch, name, change, source=None):
        """`change` happens in the app right after Notion answers the first `name`."""
        real, done = getattr(fake, name), []

        def call(*args, **kw):
            out = real(*args, **kw)
            out = list(out) if name == "query" else out
            if not done and (source is None or args[0] == source):
                done.append(1)
                with Session(deps.ensure_configured()) as other:
                    change(other)
                    other.commit()
            return out

        monkeypatch.setattr(fake, name, call)

    def test_a_meal_changed_while_the_pass_runs_is_kept(self, session, monkeypatch):
        fake = FakeNotion()
        self.plan_week(session, fake)
        key = session.scalars(select(PlannedMeal.id).where(PlannedMeal.title == "Dinner 0")).one()
        page = fake.page_of("This Week", key)
        fake.edit(page, Servings=6)
        self._during(fake, monkeypatch, "query",
                     lambda s: setattr(s.get(PlannedMeal, key), "note", "Typed meanwhile"), "ds-This Week")
        run(session, fake, ("week",))
        session.expire_all()
        row = session.get(PlannedMeal, key)
        assert (row.note, row.servings) == ("Typed meanwhile", 6) and fake.props(page)["Note"] == "Typed meanwhile"

    def test_undo_while_notion_is_being_told_of_the_delete(self, session, monkeypatch):
        a_recipe(session)
        fake = FakeNotion()
        run(session, fake, ("recipes",))
        pid = fake.page_of("Recipes", "r1")
        repo.trash_recipe(session, "r1", "me")
        session.commit()
        self._during(fake, monkeypatch, "update_page", lambda s: repo.restore_recipe(s, "r1"))
        run(session, fake, ("recipes",))
        assert list(fake.pages["ds-Recipes"]) == [pid] and recipe(session)["title"] == "Chicken adobo"
        again = run(session, fake, ("recipes",))["recipes"]
        assert (again["unchanged"], again["imported"], again["exported"]) == (1, 0, 0) and notes() == {}

    def test_undo_after_the_pass_read_the_box_is_not_a_lost_recipe(self, session, monkeypatch):
        a_recipe(session)
        fake = FakeNotion()
        run(session, fake, ("recipes",))
        repo.trash_recipe(session, "r1", "me")
        session.commit()
        self._during(fake, monkeypatch, "query", lambda s: repo.restore_recipe(s, "r1"), "ds-Recipes")
        run(session, fake, ("recipes",))
        again = run(session, fake, ("recipes",))["recipes"]
        assert fake.trashed == [] and again["unchanged"] == 1 and notes() == {}

    def test_a_recipe_deleted_while_the_pass_runs_goes_from_notion_next(self, session, monkeypatch):
        a_recipe(session)
        fake = FakeNotion()
        run(session, fake, ("recipes",))
        pid = fake.page_of("Recipes", "r1")
        fake.edit(pid, Notes="Changed there")
        self._during(fake, monkeypatch, "query", lambda s: repo.trash_recipe(s, "r1", "me"), "ds-Recipes")
        run(session, fake, ("recipes",))
        assert fake.trashed == []
        assert run(session, fake, ("recipes",))["recipes"]["removed"] == 1 and fake.trashed == [pid]

    @pytest.mark.parametrize("status,pages", ((503, 1), (404, 2)))
    def test_a_restored_recipe_gets_a_second_page_only_when_the_first_is_gone(self, session, monkeypatch, status, pages):
        a_recipe(session)
        fake = FakeNotion()
        run(session, fake, ("recipes",))
        pid = fake.page_of("Recipes", "r1")
        repo.trash_recipe(session, "r1", "me")
        session.commit()
        run(session, fake, ("recipes",))
        repo.restore_recipe(session, "r1")
        session.commit()

        def refuses(*args, **kw):
            raise NotionError("no", status)

        with monkeypatch.context() as m:
            m.setattr(fake, "update_page", refuses)
            if status == 503:
                with pytest.raises(NotionError):
                    run(session, fake, ("recipes",))
                session.rollback()
            else:
                run(session, fake, ("recipes",))
        run(session, fake, ("recipes",))
        assert len(fake.created) == pages and len(fake.pages["ds-Recipes"]) == 1
        assert (pid in fake.pages["ds-Recipes"]) is (pages == 1)

    def test_a_duplicated_recipe_leaves_the_original_its_id(self, session):
        a_recipe(session)
        fake = FakeNotion()
        run(session, fake, ("recipes",))
        pid = fake.page_of("Recipes", "r1")
        fake.edit(fake.duplicate(pid), Title="Chicken adobo, spicy")
        assert run(session, fake, ("recipes",))["recipes"]["imported"] == 1
        assert recipe(session)["title"] == "Chicken adobo" and fake.props(pid)["App id"] == "r1"
        assert len(session.scalars(select(Recipe)).all()) == 2

    def test_archived_pages_are_left_alone(self, session):
        a_recipe(session)
        repo.replace_pantry(session, {"veg": ["Leeks"]})
        repo.add_planned(session, {"date": "2026-10-26", "recipeId": "r1"})
        session.commit()
        fake = FakeNotion()
        run(session, fake)
        fake.archived = {pid for pages in fake.pages.values() for pid in pages}
        fake.updated.clear()
        run(session, fake)
        session.expire_all()
        assert (fake.updated, fake.trashed, len(fake.created), notes()) == ([], [], 3, {})
        assert session.scalars(select(PlannedMeal)).one().recipe_id == "r1"
        assert repo.read_pantry(session)["veg"] == ["Leeks"]
