"""Ingredient lines as amounts, added up, sorted by aisle (kitchen/grocery.py).

Table-driven: each row is a line a recipe in the box actually has, or one of
the ways a shopping list goes subtly wrong. The rule that makes summing safe
is the one most of these rows test: add only what is certainly the same.
"""

from __future__ import annotations

import json
import os
import time

import pytest

from kitchen import grocery
from kitchen.grocery import aisle_for, combine, format_amount, parse_amount, parse_line, scale


@pytest.mark.parametrize("text,expected", [
    ("1 1/2", 1.5), ("½", 0.5), ("2½", 2.5), ("2 ½", 2.5), ("0.75", 0.75), ("3", 3.0),
    ("1/3", 1 / 3), ("1/0", None), ("abc", None),
    ("1-1/2", 1.5), ("2-3/4", 2.75),                 # a mixed number written with a hyphen
])
def test_amounts_read_as_cook_mode_reads_them(text, expected):
    got = parse_amount(text)
    assert (got is None and expected is None) or got == pytest.approx(expected)


@pytest.mark.parametrize("n,expected", [
    (1.5, "1½"), (1 / 3, "⅓"), (2, "2"), (2.4, "2.4"), (0.25, "¼"), (1.625, "1⅝"), (2.999, "3"), (10, "10"),
])
def test_amounts_are_written_as_cook_mode_writes_them(n, expected):
    assert format_amount(n) == expected


# line → (qty, unit, name, key)
PARSE = [
    ("2 1/4 cups all-purpose flour", 2.25, "cup", "all-purpose flour", "flour"),
    ("1 1/2 cups flour, plus more for dusting", 1.5, "cup", "flour", "flour"),
    ("3 cloves garlic, minced", 3, "clove", "garlic", "garlic"),
    ("1 clove garlic", 1, "clove", "garlic", "garlic"),
    ("4 garlic cloves", 4, "clove", "garlic", "garlic"),
    ("1 can (15 oz) black beans, drained and rinsed", 1, "can", "black beans", "black bean"),
    ("1 (14 oz) can coconut milk", 1, "can", "coconut milk", "coconut milk"),
    ("1 can (14 oz) diced tomatoes", 1, "can", "diced tomatoes", "diced tomato"),   # canned: keeps "diced"
    ("4 boneless, skinless chicken breasts", 4, None, "chicken breasts", "chicken breast"),
    ("1.5 lb boneless, skinless chicken thighs", 1.5, "lb", "chicken thighs", "chicken thigh"),
    ("2-3 chipotle peppers in adobo, minced", 3, None, "chipotle peppers in adobo", "chipotle peppers in adobo"),
    ("2 to 3 tbsp honey", 3, "tbsp", "honey", "honey"),
    ("1-1/2 cups flour", 1.5, "cup", "flour", "flour"),                 # 1½, not a range 1 to ½
    ("1-1/2 to 2 cups milk", 2, "cup", "milk", "milk"),                 # a mixed number, then a range
    ("1 large head cauliflower, cut into florets", 1, "head", "cauliflower", "cauliflower"),
    ("2 large eggs", 2, None, "eggs", "egg"),
    ("1/2 cup softened butter, cut into pieces", 0.5, "cup", "butter", "butter"),
    ("1 cup butter, softened", 1, "cup", "butter", "butter"),
    ("1 tbsp fresh ginger, grated", 1, "tbsp", "ginger", "ginger"),
    ("1 T sugar", 1, "tbsp", "sugar", "sugar"),
    ("1 t kosher salt", 1, "tsp", "kosher salt", "salt"),
    ("a pinch of salt", 1, "pinch", "salt", "salt"),
    ("an onion", 1, None, "onion", "onion"),
    ("Juice of 2 lemons", 2, None, "lemons", "lemon"),
    ("8 oz soba noodles (whole wheat)", 8, "oz", "soba noodles", "soba noodle"),
    ("2 cups of milk", 2, "cup", "milk", "milk"),
    ("8 fl oz cream", 8, "fl oz", "cream", "cream"),
    ("500 ml stock", 500, "ml", "stock", "stock"),
    ("2 carrots", 2, None, "carrots", "carrot"),           # "c" is not a cup inside a word
    ("Salt and pepper", None, None, "Salt and pepper", "salt and pepper"),
    ("Lime wedges, for serving", None, None, "Lime wedges", "lime wedge"),
    ("- 2 tomatoes", 2, None, "tomatoes", "tomato"),
    ("1 tbsp molasses", 1, "tbsp", "molasses", "molasses"),
]


@pytest.mark.parametrize("line,qty,unit,name,key", PARSE)
def test_a_line_parses_into_amount_unit_and_thing(line, qty, unit, name, key):
    got = parse_line(line)
    assert got is not None
    assert (got["qty"], got["unit"], got["name"], got["key"]) == (
        pytest.approx(qty) if qty is not None else None, unit, name, key)


@pytest.mark.parametrize("line", ["", "   ", "Sauce:", "Frosting:", "For the glaze:"])
def test_blank_lines_and_headers_are_not_things_to_buy(line):
    assert parse_line(line) is None


def test_the_note_keeps_what_the_name_dropped():
    assert parse_line("1 can (15 oz) black beans, drained")["note"] == "15 oz; drained"
    assert parse_line("1 1/2 cups flour, plus more for dusting")["note"] == "plus more for dusting"


def _e(line, meal="Dinner", factor=1):
    return {**scale(parse_line(line), factor), "meal": meal}


# lines → the combined line's text (one key each)
COMBINE = [
    (["1 cup flour", "1 cup flour"], "2 cups flour"),
    (["1 1/2 cups flour", "2 tbsp flour"], "1⅝ cups flour"),                  # same system: converted
    (["2 tbsp olive oil", "1 tbsp olive oil"], "3 tbsp olive oil"),           # one unit: kept
    (["2 2/3 tbsp olive oil", "1 tsp olive oil"], "3 tbsp olive oil"),
    (["1 tsp cumin", "1 tsp cumin"], "2 tsp cumin"),
    (["2 tsp vanilla", "2 tsp vanilla"], "4 tsp vanilla"),                    # one unit: as written
    (["6 tbsp butter", "2 tbsp butter"], "½ cup butter"),                     # ...until it is a cup
    (["1 cup flour", "200 g flour"], "flour (1 cup + 200 g)"),               # cups and grams: side by side
    (["8 oz chicken thighs", "1.5 lb chicken thighs"], "2 lb chicken thighs"),
    (["500 g beef", "750 g beef"], "1¼ kg beef"),
    (["250 ml stock", "1 l stock"], "1¼ l stock"),
    (["1 can black beans", "2 cans black beans"], "3 cans black beans"),
    (["1 can (15 oz) black beans", "8 oz black beans"], "black beans (1 can + 8 oz)"),  # a can is not an ounce
    (["3 cloves garlic", "4 garlic cloves"], "7 cloves garlic"),
    (["1 lemon", "Juice of 2 lemons"], "3 lemons"),
    (["1 onion", "1 onion"], "2 onions"),
    (["1 cherry", "2 cherries"], "3 cherries"),
    (["1 tsp kosher salt", "Salt to taste"], "1 tsp kosher salt, plus more"),
    (["Salt to taste", "salt"], "Salt"),
    (["1 cup butter, softened", "1/2 cup softened butter"], "1½ cups butter"),
    (["2 large eggs", "1 egg"], "3 eggs"),
]


@pytest.mark.parametrize("lines,text", COMBINE)
def test_like_items_add_up_only_when_the_units_can(lines, text):
    out = combine([_e(line, "Meal {}".format(i)) for i, line in enumerate(lines)])
    assert len(out) == 1
    assert out[0]["text"] == text


def test_different_things_stay_different():
    out = combine([_e("2 cups cherry tomatoes"), _e("1 can (14 oz) diced tomatoes"), _e("2 tomatoes")])
    assert sorted(i["key"] for i in out) == ["cherry tomato", "diced tomato", "tomato"]


def test_each_line_says_which_meals_want_it_once_each():
    out = combine([_e("1 onion", "Tacos"), _e("1 onion", "Chili"), _e("1 onion", "Tacos")])
    assert out[0]["forMeals"] == ["Tacos", "Chili"]
    assert [line["meal"] for line in out[0]["lines"]] == ["Tacos", "Chili", "Tacos"]


@pytest.mark.parametrize("line,factor,text", [
    ("2 cups rice", 2, "4 cups rice"),
    ("1 1/2 cups flour", 0.5, "¾ cup flour"),
    ("3 cloves garlic", 2 / 3, "2 cloves garlic"),
    ("Salt to taste", 3, "Salt"),
    ("1/4 cup tahini", 0.5, "2 tbsp tahini"),                # ⅛ cup is written as tablespoons
])
def test_servings_scale_the_amount(line, factor, text):
    assert combine([_e(line, factor=factor)])[0]["text"] == text


# Review (Nov 15): amounts that slipped in the List.
@pytest.mark.parametrize("lines,text", [
    (["1 cup sugar", "1 tsp sugar"], "1 cup sugar"),                  # pluralized on 1.02, printed "1"
    (["1 tbsp. plus 1 tsp. soy sauce", "2 tsp soy sauce"], "2 tbsp soy sauce"),
    (["1 1/2-inch piece ginger", "1-inch piece ginger"], "2 pieces ginger"),
])
def test_amounts_that_used_to_slip(lines, text):
    out = combine([_e(line, "Meal {}".format(i)) for i, line in enumerate(lines)])
    assert [o["text"] for o in out] == [text]


@pytest.mark.parametrize("line,qty,unit,name,note", [
    ("1 1/2-inch piece ginger", 1, "piece", "ginger", "1½-inch"),
    ("1-inch piece ginger", 1, "piece", "ginger", "1-inch"),
    ("8-oz can tomato sauce", 1, "can", "tomato sauce", "8-oz"),
    ("8 oz cream cheese", 8, "oz", "cream cheese", ""),
    ("1 tbsp. plus 1 tsp. soy sauce", 4 / 3, "tbsp", "soy sauce", ""),
    ("1 cup plus 2 oz cheese", 1, "cup", "cheese", "plus 2 oz"),
])
def test_a_size_or_a_second_amount_is_not_the_thing(line, qty, unit, name, note):
    got = parse_line(line)
    assert (got["qty"], got["unit"], got["name"], got["note"]) == (pytest.approx(qty), unit, name, note)


def test_a_tiny_scaled_amount_is_not_zero():
    assert combine([_e("1 egg", factor=0.01)])[0]["text"] == "⅛ egg"
    assert format_amount(0.01) == "⅛" and format_amount(0.04) == "⅛"


@pytest.mark.parametrize("key,aisle", [
    ("garlic", "Produce"), ("chicken thigh", "Meat & seafood"), ("chicken broth", "Canned & jarred"),
    ("coconut milk", "Canned & jarred"), ("milk", "Dairy & eggs"), ("egg", "Dairy & eggs"),
    ("flour", "Baking"), ("garlic powder", "Spices & seasonings"), ("salt", "Spices & seasonings"),
    ("olive oil", "Oils, vinegars & sauces"), ("soy sauce", "Oils, vinegars & sauces"),
    ("spaghetti", "Pasta, rice & grains"), ("tortilla", "Bakery & bread"), ("black bean", "Canned & jarred"),
    ("green bean", "Produce"), ("frozen pea", "Frozen"), ("paper towel", "Household"),
    ("peanut butter", "Snacks & nuts"), ("butter", "Dairy & eggs"), ("lemon juice", "Produce"),
    ("bell pepper", "Produce"), ("pepper", "Spices & seasonings"), ("something unheard of", "Other"), ("", "Other"),
])
def test_every_item_has_one_aisle_and_always_the_same_one(key, aisle):
    assert aisle_for(key) == aisle
    assert aisle in grocery.AISLES


@pytest.mark.parametrize("word,single", [
    ("tomatoes", "tomato"), ("berries", "berry"), ("leaves", "leaf"), ("eggs", "egg"), ("peaches", "peach"),
    ("molasses", "molasses"), ("hummus", "hummus"), ("asparagus", "asparagus"), ("couscous", "couscous"),
    ("pea", "pea"), ("swiss", "swiss"),
])
def test_singular(word, single):
    assert grocery.singular(word) == single


@pytest.mark.parametrize("line,pieces", [
    ("2 tsp cumin, 2 tsp paprika, 1 tsp salt", ["2 tsp cumin", "2 tsp paprika", "1 tsp salt"]),
    ("Rub: 2 tsp cumin, 1 tsp paprika", ["2 tsp cumin", "1 tsp paprika"]),
    ("Tortillas, shredded cabbage, and salsa, for serving", ["Tortillas", "shredded cabbage", "salsa, for serving"]),
    ("Salt, pepper, 1 tbsp olive oil", ["Salt", "pepper", "1 tbsp olive oil"]),
    ("1 cucumber and 2 tomatoes, diced", ["1 cucumber", "2 tomatoes, diced"]),
    ("1 tsp salt, 1 tbsp fennel seed", ["1 tsp salt", "1 tbsp fennel seed"]),
    ("Sesame seed, Italian seasoning, grape jelly", ["Sesame seed", "Italian seasoning", "grape jelly"]),
    ("3 cloves garlic, minced", ["3 cloves garlic, minced"]),
    ("4 boneless, skinless chicken thighs, cut into pieces", ["4 boneless, skinless chicken thighs, cut into pieces"]),
    ("2 cups vegetables (broccoli, carrots, 1 onion), sliced", ["2 cups vegetables (broccoli, carrots, 1 onion), sliced"]),
    ("Zest and juice of 2 lemons", ["Zest and juice of 2 lemons"]),
    ("1,000 g flour", ["1,000 g flour"]),
    ("1 pack basil, \u00be finely chopped and the rest left whole", ["1 pack basil, \u00be finely chopped and the rest left whole"]),
    ("2 cups wine (, dry (Merlot, 1 bottle), or stock)", ["2 cups wine (, dry (Merlot, 1 bottle), or stock)"]),
])
def test_a_line_that_lists_several_things_is_several(line, pieces):
    assert grocery.split_line(line) == pieces


@pytest.mark.parametrize("line,qty,unit,name", [
    ("1\u20442 cup sugar", 0.5, "cup", "sugar"), ("1 1\u20442 cups flour", 1.5, "cup", "flour"),
    ("1 cup/240 ml milk", 1, "cup", "milk"), ("200g/7oz flour", 200, "g", "flour"),
    ("1 lb 4 oz beef", 1.25, "lb", "beef"), ("1 14-ounce can tomatoes", 1, "can", "tomatoes"),
    ("2 14.5 oz cans beans", 2, "can", "beans"), ("1 T-bone steak", 1, None, "T-bone steak"),
    ("1,000 g flour", 1000, "g", "flour"), ("2 x 400g tins plum tomatoes", 2, "can", "plum tomatoes"),
    ("1.2 kg / 2.4lb chuck beef (, cut into 1.5\" cubes (Note 1))", 1.2, "kg", "chuck beef"),
    ("2 carrots trimmed and finely chopped", 2, None, "carrots"),
])
def test_amounts_as_recipe_sites_write_them(line, qty, unit, name):
    got = parse_line(line)
    assert (got["qty"], got["unit"], got["name"]) == (pytest.approx(qty), unit, name)


@pytest.mark.parametrize("line", [
    "1 cup " + "(" * 20000, "1 cup " + "(" * 10000 + ")" * 10000, "1 cup a" + " and" * 5000, "1 cup a" + " " * 20000 + "b",
])
def test_a_hostile_line_is_read_quickly(line):
    """CodeQL, Dec 24: a pattern that backtracks made one line cost seconds."""
    started = time.perf_counter()
    for piece in grocery.split_line(line):
        parse_line(piece)
    assert time.perf_counter() - started < 1


# ── The same amounts as the recipe screen ────────────────────────────────────
# The list reads amounts here and Cook mode scales them in web/src/sections/kitchen/utils.js. Both read
# amounts.json, so a change to one alone fails (amounts.test.js is the other half).

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "amounts.json"), encoding="utf-8") as _handle:
    SHARED = json.load(_handle)


@pytest.mark.parametrize("text,value", SHARED["amounts"])
def test_shared_amounts_are_read_the_same(text, value):
    assert parse_amount(text) == (None if value is None else pytest.approx(value, abs=1e-4))


@pytest.mark.parametrize("value,text", SHARED["written"])
def test_shared_amounts_are_written_the_same(value, text):
    assert format_amount(value) == text


@pytest.mark.parametrize("case", SHARED["lines"], ids=lambda c: c["line"])
def test_shared_lines_shop_for_the_larger_amount(case):
    assert parse_line(case["line"])["qty"] == case.get("high", case["low"])


@pytest.mark.parametrize("line,heading", SHARED["headings"])
def test_shared_headings_are_not_bought(line, heading):
    assert bool(grocery.HEADING.match(line)) is heading
