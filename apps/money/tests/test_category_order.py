"""Categories in your own order (Settings › Categories, dragged or moved a
step at a time): POST /categories/order puts one level in order, and every
list of categories follows it."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import sorting
from apps.money.routes import api_router


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


def _ids(client, parent=None):
    items = client.get("/api/money/categories").json()["items"]
    return [c["id"] for c in items if c["parent"] == parent]


def _order(client, ids, parent=None):
    body = {"ids": ids}
    if parent:
        body["parent"] = parent
    return client.post("/api/money/categories/order", json=body)


class TestOrder:
    def test_the_top_level_moves_and_every_list_follows(self, client, conn):
        before = _ids(client)
        assert before[:3] == ["eating_out", "groceries", "shopping"]
        answer = _order(client, ["groceries", "eating_out"])
        assert answer.status_code == 200, answer.text
        after = [c["id"] for c in answer.json()["items"] if c["parent"] is None]
        # Only the two listed swapped places; the rest kept theirs.
        assert after == ["groceries", "eating_out"] + before[2:]
        assert _ids(client) == after
        assert answer.json()["undo"] == {"parent": None, "ids": before}
        # Subcategories still follow their own parent, and a plain ORDER BY
        # sort reads as the tree.
        listed = [c["id"] for c in client.get("/api/money/categories").json()["items"]]
        assert listed.index("coffee") > listed.index("eating_out") > listed.index("groceries")
        plain = [r[0] for r in conn.execute("SELECT id FROM categories ORDER BY sort")]
        assert plain.index("groceries") < plain.index("eating_out") < plain.index("coffee") < plain.index("shopping")
        # Spending's own list of categories (it ranks by money, so read the order it walks).
        assert [r["id"] for r in conn.execute(
            "SELECT id FROM categories WHERE kind = 'spend' AND hidden = 0 AND parent IS NULL ORDER BY sort")][:2] \
            == ["groceries", "eating_out"]
        # Claude's prompt lists them the same way.
        prompt = sorting.prompt_for(conn, [])
        assert prompt.index("Groceries") < prompt.index("Eating out")

    def test_undo_puts_the_order_back(self, client):
        before = _ids(client)
        undo = _order(client, list(reversed(before))).json()["undo"]
        assert _ids(client) == list(reversed(before))
        assert _order(client, undo["ids"]).status_code == 200
        assert _ids(client) == before

    def test_a_categorys_subcategories(self, client):
        bills = _ids(client, "bills")
        assert bills[:2] == ["rent", "utilities"]
        answer = _order(client, ["phone", "rent"], parent="bills")
        assert answer.status_code == 200, answer.text
        moved = _ids(client, "bills")
        # Rent and phone trade places; the top level is untouched.
        assert moved[0] == "phone" and moved[bills.index("phone")] == "rent"
        assert answer.json()["undo"] == {"parent": "bills", "ids": bills}
        top = _ids(client)
        assert top.index("bills") > top.index("other")

    def test_it_refuses_what_is_not_one_level(self, client):
        assert _order(client, []).status_code == 400
        assert _order(client, ["groceries", "groceries"]).status_code == 400
        assert _order(client, ["groceries", "coffee"]).status_code == 400            # two levels
        assert _order(client, ["rent", "coffee"], parent="bills").status_code == 400  # another's
        assert _order(client, ["coffee"], parent="coffee").status_code == 400        # not a top level
        assert _order(client, ["nope"]).status_code == 400
        assert client.post("/api/money/categories/order", json={"ids": "groceries"}).status_code == 400

    def test_a_new_category_still_goes_last_after_a_reorder(self, client):
        _order(client, ["groceries", "eating_out"])
        made = client.post("/api/money/categories", json={"name": "Hobbies"}).json()
        assert _ids(client)[-1] == made["id"]
        sub = client.post("/api/money/categories", json={"name": "Dog food", "parent": "groceries"}).json()
        assert _ids(client, "groceries")[-1] == sub["id"]
