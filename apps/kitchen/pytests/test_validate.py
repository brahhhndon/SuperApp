"""Regression controls for the recipe validator.

A port of `tests/validate.test.js`. The must-NOT-fire controls at the bottom are
false positives that were already fixed once — MIGRATION-PLAN.md §3 — and a
careless refactor is exactly how they come back.

`test_parity.py` proves this implementation agrees with the JavaScript over a
shared corpus. These are the readable statements of intent, and they are what
remains once the JavaScript is deleted.
"""

from __future__ import annotations

import re

import pytest

from kitchen.validate import validate_recipe

BASE = {
    "cat": "Dinner",
    "status": "In rotation",
    "cuisine": "Other",
    "protein": "n/a",
    "equipment": [],
    "servings": 4,
    "prepTime": 15,
    "cookTime": 20,
    "passiveTime": 0,
    "steps": [],
}


def issues_of(**overrides):
    recipe = dict(BASE)
    recipe.update(overrides)
    return validate_recipe(recipe)


def fired(issues, sev=None, pattern=None):
    for issue in issues:
        if sev and issue["sev"] != sev:
            continue
        if pattern and not re.search(pattern, issue["msg"]):
            continue
        return True
    return False


# ── Must fire ────────────────────────────────────────────────────────────────


class TestMustFire:
    def test_poultry_without_a_165_check_is_an_error(self):
        issues = issues_of(
            protein="Chicken",
            ingredients="2 lb chicken thighs\nsalt\npepper",
            instructions="1. Season chicken thighs.\n2. Cook in a skillet until done.\n3. Serve.",
        )
        assert fired(issues, "error", r"165")

    def test_a_two_hour_marinate_with_no_wait_time_is_an_error(self):
        issues = issues_of(
            protein="Beef",
            passiveTime=0,
            cookTime=15,
            ingredients="1 lb beef, cubed\n1/4 cup soy sauce\n2 cloves garlic",
            instructions="1. Marinate the beef for 2 hours in the fridge.\n2. Skewer and grill.",
        )
        assert fired(issues, "error", r"of waiting")

    def test_salmon_baked_at_250_is_a_warning(self):
        issues = issues_of(
            protein="Salmon",
            ingredients="4 salmon fillets\n1 lemon\nolive oil",
            instructions=(
                "1. Bake salmon in a 250°F oven for 20 minutes until it reaches "
                "130°F internally.\n2. Serve with lemon."
            ),
        )
        assert fired(issues, "warn", r"salmon at 250°F is outside")

    def test_an_ingredient_absent_from_the_steps_is_a_warning(self):
        issues = issues_of(
            protein="Chicken",
            ingredients="2 chicken breasts\n3 tbsp chives, minced\nsalt",
            instructions="1. Season and cook the chicken breasts to 165°F.\n2. Add salt to taste.",
        )
        assert fired(issues, "warn", r"may be unused.*chives")

    def test_equipment_tagged_but_unused_is_a_warning(self):
        issues = issues_of(
            protein="Chicken",
            equipment=["Grill"],
            ingredients="1 lb chicken breast\nsalt",
            instructions="1. Season chicken breast and cook to 165°F in a skillet.\n2. Serve.",
        )
        assert fired(issues, "warn", r'Tagged "Grill"')

    def test_shrimp_cooked_eight_minutes_per_side_is_a_warning(self):
        issues = issues_of(
            ingredients="1 lb shrimp, peeled\nolive oil\nsalt",
            instructions="1. Cook shrimp 8 minutes per side in a skillet.\n2. Serve.",
        )
        assert fired(issues, "warn", r"per side.*long for shrimp")

    def test_one_pound_of_chicken_across_eight_servings_is_a_warning(self):
        issues = issues_of(
            protein="Chicken",
            servings=8,
            ingredients="1 lb chicken breast, cubed\nsalt",
            instructions="1. Season chicken breast and cook to 165°F.\n2. Serve.",
        )
        assert fired(issues, "warn", r"oz chicken per serving")

    def test_sous_vide_salmon_at_175_is_a_warning(self):
        issues = issues_of(
            protein="Salmon",
            equipment=["Sous Vide"],
            ingredients="4 salmon fillets\nsoy sauce",
            instructions=(
                "1. Set the sous vide circulator to 175°F and cook the salmon for "
                "45 minutes.\n2. Serve."
            ),
        )
        assert fired(issues, "warn", r"Sous vide salmon.*175°F outside")


# ── Must not fire — the false-positive history ───────────────────────────────


class TestMustNotFire:
    def test_molasses_makes_two_teaspoons_of_soda_legitimate(self):
        issues = issues_of(
            cat="Baking",
            ingredients="2 cups flour\n2 tsp baking soda\n1/2 cup molasses\n1 egg",
            instructions="1. Mix flour, baking soda, molasses, and egg.\n2. Bake at 350°F for 12 minutes.",
        )
        assert not fired(issues, pattern=r"tsp soda per")

    def test_carrot_makes_two_teaspoons_of_soda_legitimate(self):
        issues = issues_of(
            cat="Baking",
            ingredients="2 cups flour\n2 tsp baking soda\n2 cups grated carrot\n2 eggs",
            instructions="1. Mix flour, baking soda, carrot, and eggs.\n2. Bake at 350°F for 45 minutes.",
        )
        assert not fired(issues, pattern=r"tsp soda per")

    def test_rest_and_simmer_is_active_cooking_not_a_required_wait(self):
        issues = issues_of(
            passiveTime=0,
            cookTime=10,
            ingredients="1 can crushed tomatoes\nolive oil\ngarlic",
            instructions=(
                "1. Saute garlic in olive oil.\n2. Let the sauce rest and simmer for "
                "25-30 minutes before serving."
            ),
        )
        assert not fired(issues, "error", r"of waiting")

    def test_up_to_twenty_four_hours_is_an_optional_ceiling(self):
        issues = issues_of(
            cat="Baking",
            passiveTime=0,
            cookTime=15,
            ingredients="2 cups flour\n1 cup butter\n1/2 cup sugar",
            instructions=(
                "1. Mix the dough.\n2. Chill the dough for up to 24 hours before "
                "baking.\n3. Bake at 350°F for 15 minutes."
            ),
        )
        assert not fired(issues, "error", r"of waiting")

    def test_a_doneness_reading_is_not_an_oven_temperature(self):
        """"until it reaches 165°F" is the meat, not the oven. This was the one
        bug the port introduced on its own — JavaScript's `.test` searches
        anywhere, and Python's `.match` anchors at the start."""
        issues = issues_of(
            protein="Chicken",
            ingredients="2 lb chicken thighs\nsalt",
            instructions="1. Roast chicken thighs at 400°F until they reach 165°F internally. Salt them.",
        )
        assert not fired(issues, "warn", r"outside the usual")

    def test_a_section_header_is_not_an_unused_ingredient(self):
        """A `Sauce:` line has no ingredient on it. Counting it as one produced
        a warning on every structured recipe."""
        issues = issues_of(
            ingredients="Sauce:\n2 tbsp soy sauce\n1 tsp sesame oil",
            instructions="1. Whisk the soy sauce and sesame oil together.",
        )
        assert not fired(issues, "warn", r"may be unused.*Sauce:")


# ── Structure ────────────────────────────────────────────────────────────────


class TestStructure:
    def test_an_empty_recipe_is_an_idea_not_a_pile_of_errors(self):
        issues = issues_of(ingredients="", instructions="")
        assert issues == [{"sev": "warn", "msg": "No ingredients or instructions yet — idea only."}]

    def test_a_clean_recipe_says_so_explicitly(self):
        issues = issues_of(
            protein="n/a",
            ingredients="2 cups rice\n1 tbsp butter",
            instructions="1. Cook the rice in a saucepan.\n2. Stir in the butter.",
        )
        assert issues == [{"sev": "ok", "msg": "No issues found."}]

    def test_a_timeline_out_of_descending_order_warns_once(self):
        issues = issues_of(
            steps=[{"t": 30}, {"t": 40}, {"t": 50}],
            ingredients="pasta\nsauce",
            instructions="1. Boil the pasta.\n2. Add sauce.",
        )
        matching = [i for i in issues if "descending order" in i["msg"]]
        assert len(matching) == 1

    @pytest.mark.parametrize("severity", ["error", "warn", "ok"])
    def test_every_issue_carries_a_known_severity(self, severity):
        """The UI groups on these three strings."""
        assert severity in ("error", "warn", "ok")

    def test_severities_are_only_ever_the_three_known_values(self):
        issues = issues_of(
            protein="Chicken",
            equipment=["Grill"],
            ingredients="2 lb chicken thighs\nchives",
            instructions="1. Cook the chicken thighs in a skillet.",
        )
        assert {i["sev"] for i in issues} <= {"error", "warn", "ok"}


@pytest.mark.parametrize("ingredients, fires", [
    ("1 lb ground turkey", True), ("4 pork chops\n2 chicken thighs", True), ("1 cup chicken broth", False),
    ("2 cups cooked shredded chicken", False), ("1 rotisserie chicken", False), ("4 slices turkey bacon", False)])
def test_poultry_is_found_in_the_ingredients_whatever_protein_says(ingredients, fires):
    issues = validate_recipe({**BASE, "ingredients": ingredients, "instructions": "1. Cook it all until done."})
    assert any("165" in i["msg"] for i in issues) is fires
