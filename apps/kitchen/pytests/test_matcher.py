"""Regression controls for the ingredient matcher.

A port of `tests/matcher.test.js`, which encodes MIGRATION-PLAN.md §3's
false-positive history. `test_parity.py` proves the Python and JavaScript agree
over a shared corpus; these are the readable statements of *why* each behavior
exists, and they are what remains once the JavaScript is deleted.
"""

from __future__ import annotations

import pytest

from kitchen.matcher import cover_line, part_matches


class TestMustNotMatch:
    def test_chicken_broth_is_not_chicken(self):
        """The head noun is what the ingredient IS. Without that, stock and
        broth match raw proteins."""
        assert part_matches("2 cups chicken broth", ["chicken thighs"]) is False

    def test_canned_tomatoes_are_not_fresh_tomatoes(self):
        assert part_matches("1 can crushed tomatoes", ["tomatoes"]) is False

    def test_chipotle_peppers_are_not_plain_peppers(self):
        assert part_matches("chipotle peppers in adobo", ["peppers"]) is False


class TestMustMatch:
    def test_lemon_juice_is_satisfied_by_a_lemon(self):
        assert part_matches("lemon juice", ["lemon"]) is True

    def test_a_preparation_note_does_not_block_the_match(self):
        result = cover_line("3 ears sweet corn, husked", ["sweet corn"], [])
        assert result == {"covered": True, "usesOnHand": True}

    def test_one_line_can_be_satisfied_from_two_lists(self):
        """Tzatziki needs pantry yogurt AND a farm cucumber."""
        result = cover_line(
            "Tzatziki: yogurt, lemon juice, cucumber, garlic",
            ["cucumber"],
            ["Greek yogurt", "garlic", "lemon"],
        )
        assert result == {"covered": True, "usesOnHand": True}


class TestCutShapeClauses:
    """Every one of these was a real false positive: a trailing cut description
    made an on-hand ingredient look like a different one."""

    @pytest.mark.parametrize(
        "line,on_hand",
        [
            ("1 large eggplant, cut into 1-inch cubes", "eggplant"),
            ("2 carrots, cut into coins", "carrot"),
            ("1 potato, cut into quarters", "potato"),
            ("1 zucchini, sliced into discs", "zucchini"),
            ("1 eggplant, cut into sticks", "eggplant"),
            ("chicken breasts, cut into cutlets", "chicken breasts"),
            ("1 pork tenderloin, sliced into medallions", "pork tenderloin"),
            ("1 lb chicken breast, cut into tenders", "chicken breast"),
            ("1 lb ground beef, formed into patties", "ground beef"),
            ("2 carrots, cut into batons", "carrot"),
            ("fresh basil, cut into chiffonade", "basil"),
        ],
    )
    def test_a_cut_shape_does_not_block_a_match(self, line, on_hand):
        result = cover_line(line, [on_hand], [])
        assert result is not None and result["covered"] is True

    def test_steaks_is_deliberately_not_a_shape_word(self):
        """Steaks and fillets are genuinely different cuts a shopper cares
        about — unlike cubes and tenders, "steaks" is not safe to treat as
        noise."""
        assert part_matches("cut into steaks", ["salmon"]) is False


class TestMeasurementClauses:
    @pytest.mark.parametrize(
        "line,on_hand",
        [
            (
                "boneless, skinless chicken breast, pounded to 1/2-inch thickness",
                "chicken breast",
            ),
            ("1 lime, cut to 1/4-inch diameter", "lime"),
        ],
    )
    def test_a_trailing_measurement_does_not_block_a_match(self, line, on_hand):
        result = cover_line(line, [on_hand], [])
        assert result is not None and result["covered"] is True


class TestNeverShopped:
    @pytest.mark.parametrize(
        "line", ["2 cups water", "1 cup ice", "1 tablespoon water", "2 teaspoons cold water"]
    )
    def test_water_and_ice_contribute_nothing_to_the_shopping_gap(self, line):
        """None, not False. The difference between "nothing to cover here" and
        "this is missing" is what keeps water out of a shopping list."""
        assert cover_line(line, [], []) is None


class TestThreeValuedReturn:
    """`part_matches` returns None as well as True/False, and `cover_line`
    depends on telling those apart."""

    def test_a_prep_fragment_returns_none_not_false(self):
        assert part_matches("husked", ["corn"]) is None

    def test_a_substanceless_part_returns_none(self):
        assert part_matches("2 cups", ["flour"]) is None

    def test_a_genuine_miss_returns_false(self):
        assert part_matches("saffron", ["salt"]) is False


class TestQualifiersAndForms:
    def test_smoked_paprika_is_not_plain_paprika(self):
        assert part_matches("smoked paprika", ["paprika"]) is False

    def test_pickled_onions_are_not_plain_onions(self):
        assert part_matches("pickled onions", ["onions"]) is False

    def test_frozen_must_line_up_in_both_directions(self):
        assert part_matches("1 cup frozen peas", ["peas"]) is False
        assert part_matches("1 cup frozen peas", ["frozen peas"]) is True

    def test_derived_forms_resolve_to_their_source(self):
        assert part_matches("orange zest", ["orange"]) is True
        assert part_matches("broccoli florets", ["broccoli"]) is True

    def test_broth_and_stock_are_deliberately_not_derived(self):
        """Having chicken does not mean having chicken stock."""
        assert part_matches("chicken stock", ["chicken"]) is False
        assert part_matches("beef broth", ["beef"]) is False

    def test_paste_in_the_qualifier_table_is_effectively_unreachable(self):
        """A finding about the original, recorded rather than fixed.

        `paste` is listed as a qualifier, but in every natural phrasing
        ("tomato paste", "red curry paste") it is also the *head noun*, and the
        head-noun check already rejects the match. Removing it from QUALIFIER
        changes no observable behavior. Left in place because this is a port,
        and a faithful port does not quietly improve the thing it copies.
        """
        assert part_matches("tomato paste", ["tomatoes"]) is False


class TestWholeWordsOnly:
    """Review, Dec 24: a part of a word counted, so the list left these off."""

    @pytest.mark.parametrize("line,have", [
        ("1 eggplant", "eggs"), ("1 cup buttermilk", "butter"), ("2 bell peppers", "black pepper"),
        ("3 tbsp fish sauce", "soy sauce"), ("1/3 cup cocoa powder", "baking powder"),
        ("1/2 cup kalamata olives", "olive oil"), ("2 tbsp red wine vinegar", "rice vinegar"),
        ("2 cups rice", "rice vinegar"), ("2 green onions", "onion"), ("1 cup powdered sugar", "sugar"),
        ("3 cups vegetable broth", "chicken broth"),
    ])
    def test_a_different_thing_is_still_to_buy(self, line, have):
        assert part_matches(line, [have]) is False

    @pytest.mark.parametrize("line,have", [
        ("1 pint berries", "berry"), ("1 berry", "berries"), ("1 tomato", "tomatoes"), ("2 radishes", "radish"),
        ("1 tsp freshly ground black pepper", "black pepper"), ("1 tsp pepper", "black pepper"),
        ("1 red bell pepper", "peppers"), ("2 tbsp vegetable oil", "neutral oil"),
        ("1 cup water or chicken broth", "chicken broth"), ("1/2 cup melted butter or oil", "butter"),
        ("1 cup chicken or vegetable broth", "chicken broth"),
    ])
    def test_the_same_thing_is_covered(self, line, have):
        assert part_matches(line, [have]) is True
