"""Listing the box is one request, and it used to cost 4N + 1 queries.

`GET /api/kitchen/recipes` is the request the app makes on every open, and it
is the whole client-side store: the card grid, the validator pass, "Make
Something" and the detail sheet all read from this one response. On the
production box that is 60 recipes and **241 queries**, because `list_recipes`
called `_equipment`, `_tools`, `_steps` and `audits` once per row.

Nothing was ever slow enough to notice — SQLite in-process on a LAN absorbs it —
which is exactly why it survived. The cost is paid over the tunnel, on a phone,
on the screen you open most.

The risk in fixing it is ordering. Four sorts moved from per-recipe queries into
one query each across the whole table, and three of them are load-bearing: the
step timeline reads backwards from serving, tools have an explicit `sort`, and
audit history breaks ties on rowid because `audited_at` has one-second
resolution. So the strongest test here is not the query count — it is that the
list still agrees with `load_full`, row for row, field for field.
"""

from __future__ import annotations

import pytest
from sqlalchemy import event

from kitchen import db as _db
from kitchen import repo


@pytest.fixture
def factory(tmp_path):
    engine = _db.make_engine(str(tmp_path / "recipes.db"))
    _db.create_all(engine)
    return engine, _db.make_session_factory(engine)


def a_recipe(title, **extra):
    base = {
        "title": title,
        "cat": "Dinner",
        "status": "In rotation",
        "cuisine": "Other",
        "ingredients": "chicken thighs\nolive oil\nsalt",
        "instructions": "Cook it.",
        "equipment": ["oven", "sheet pan"],
        "tools": ["tongs", "thermometer", "board"],
        "steps": [
            {"t": 60, "l": "Salt the chicken", "h": "prep"},
            {"t": 20, "l": "Into the oven", "h": "active"},
            {"t": 5, "l": "Rest", "h": "passive"},
        ],
    }
    base.update(extra)
    return base


def make(session, n):
    ids = []
    for i in range(n):
        rid = repo.new_id()
        from kitchen.db import Recipe
        from kitchen.shape import recipe_to_row

        body = a_recipe("Recipe %02d" % i)
        session.add(Recipe(**recipe_to_row(rid, body)))
        session.flush()
        repo.write_children(session, rid, body)
        session.flush()
        ids.append(rid)
    session.commit()
    return ids


class TestItDoesNotScaleWithTheNumberOfRecipes:
    def test_the_query_count_is_flat(self, factory):
        """Five queries: the recipes, then one per child table. The number that
        matters is that it does not move when the box grows."""
        engine, Factory = factory
        counts = {}
        for size in (1, 10, 40):
            with Factory() as s:
                # Fresh rows each round; the count is what is being compared.
                from kitchen.db import Recipe

                s.query(Recipe).delete()
                s.commit()
                make(s, size)

            seen = {"n": 0}
            listener = lambda *a, **k: seen.__setitem__("n", seen["n"] + 1)  # noqa: B023 — called in this turn of the loop
            event.listen(engine, "before_cursor_execute", listener)
            try:
                with Factory() as s:
                    rows = repo.list_recipes(s)
            finally:
                event.remove(engine, "before_cursor_execute", listener)
            assert len(rows) == size
            counts[size] = seen["n"]

        assert len(set(counts.values())) == 1, (
            "the query count moves with the number of recipes — the N+1 is back: "
            "{}".format(counts))
        assert counts[40] <= 6, counts

    def test_an_empty_box_asks_once(self, factory):
        """No recipes means no children to fetch. Four queries returning nothing
        is not wrong, but there is no reason to send them."""
        engine, Factory = factory
        seen = {"n": 0}
        listener = lambda *a, **k: seen.__setitem__("n", seen["n"] + 1)
        event.listen(engine, "before_cursor_execute", listener)
        try:
            with Factory() as s:
                assert repo.list_recipes(s) == []
        finally:
            event.remove(engine, "before_cursor_execute", listener)
        assert seen["n"] == 1


class TestTheListStillAgreesWithLoadFull:
    """`load_full` is the per-recipe path and did not change. If the grouped
    queries reorder anything, these diverge."""

    def test_every_recipe_is_identical_either_way(self, factory):
        _engine, Factory = factory
        with Factory() as s:
            ids = make(s, 12)
        with Factory() as s:
            listed = {r["id"]: r for r in repo.list_recipes(s)}
            for rid in ids:
                assert listed[rid] == repo.load_full(s, rid), rid

    def test_the_step_timeline_still_reads_backwards_from_serving(self, factory):
        _engine, Factory = factory
        with Factory() as s:
            make(s, 3)
        with Factory() as s:
            for recipe in repo.list_recipes(s):
                t = [step["t"] for step in recipe["steps"]]
                assert t == sorted(t, reverse=True), recipe["title"]
                assert t == [60, 20, 5]

    def test_tools_keep_their_explicit_order(self, factory):
        _engine, Factory = factory
        with Factory() as s:
            make(s, 3)
        with Factory() as s:
            for recipe in repo.list_recipes(s):
                assert recipe["tools"] == ["tongs", "thermometer", "board"]

    def test_recipes_are_still_newest_first(self, factory):
        """`added` is `created_at` in milliseconds — the shaped name the client
        reads. Seeded in one transaction, so the stamps tie and the assertion is
        that the order is non-increasing rather than strictly descending."""
        _engine, Factory = factory
        with Factory() as s:
            make(s, 5)
        with Factory() as s:
            added = [r["added"] for r in repo.list_recipes(s)]
            assert all(a is not None for a in added)
            assert added == sorted(added, reverse=True)

    def test_a_recipe_with_no_children_is_not_dropped(self, factory):
        """The grouped path builds dicts keyed by recipe_id and looks each row
        up. A recipe with no equipment must come back with an empty list, not
        be missing — `.get(id, [])` is what makes that true."""
        from kitchen.db import Recipe
        from kitchen.shape import recipe_to_row

        _engine, Factory = factory
        with Factory() as s:
            rid = repo.new_id()
            body = {"title": "Toast", "cat": "Breakfast", "status": "Idea"}
            s.add(Recipe(**recipe_to_row(rid, body)))
            s.commit()
        with Factory() as s:
            rows = repo.list_recipes(s)
            assert len(rows) == 1
            assert rows[0]["title"] == "Toast"
            assert rows[0]["equipment"] == []
            assert rows[0]["steps"] == []
