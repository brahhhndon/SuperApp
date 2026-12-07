"""A shop's category, set once for every purchase there (2026-11-06:
"classify any merchant to a specific category for future purchases")."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import sorting, store
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

GROCER = dict(merchant="Whole Foods", primary="FOOD_AND_DRINK", detailed="FOOD_AND_DRINK_RESTAURANT")


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def card(conn):
    login = add_login(conn, "Amex")
    return add_account(conn, login, "amex", "credit", "credit card", name="Amex")


def _cat(conn, tx):
    return store.transaction(conn, tx)["category"]


def test_a_rule_from_one_purchase_files_the_next_ones(conn, client, card):
    [first] = insert(conn, plaid_tx(card, 80, "2026-10-01", **GROCER))
    sorting.sort_new(conn, [first], claude=False)
    conn.commit()
    assert _cat(conn, first) == "restaurants"                   # the bank's guess (a type of Eating out)
    assert client.get("/api/money/transactions/{}/rule".format(first)).json() == {"rule": None}

    r = client.post("/api/money/rules", json={"transaction_id": first, "category": "groceries"}).json()
    assert r["ok"] and r["changed"] == 1 and r["id"]
    assert client.get("/api/money/transactions/{}/rule".format(first)).json()["rule"] == {
        "id": r["id"], "category": "groceries", "category_name": "Groceries"}

    [later] = insert(conn, plaid_tx(card, 64, "2026-11-02", **GROCER))
    sorting.sort_new(conn, [later], claude=False)
    row = store.transaction(conn, later)
    assert (row["category"], row["category_source"], row["guess"]) == ("groceries", "rule", 0)


def test_changing_a_rule_moves_what_it_filed_but_not_what_you_chose(conn, client, card):
    a, b = insert(conn, plaid_tx(card, 80, "2026-10-01", **GROCER), plaid_tx(card, 12, "2026-10-08", **GROCER))
    sorting.sort_new(conn, [a, b], claude=False)
    conn.commit()
    rule = client.post("/api/money/rules", json={"transaction_id": a, "category": "groceries"}).json()["id"]
    client.patch("/api/money/transactions/{}".format(b), json={"category": "home"})
    r = client.patch("/api/money/rules/{}".format(rule), json={"category": "shopping"})
    assert r.status_code == 200 and r.json()["changed"] == 1
    assert (_cat(conn, a), _cat(conn, b)) == ("shopping", "home")
    assert client.patch("/api/money/rules/{}".format(rule), json={"category": "nope"}).status_code == 400
    assert client.patch("/api/money/rules/99999", json={"category": "groceries"}).status_code == 404


def test_a_category_rule_never_turns_off_a_shops_privacy(conn, client, card):
    """A shop private by rule, then given a category rule without a word about
    privacy: its next purchase must still arrive private."""
    [gift] = insert(conn, plaid_tx(card, 186, "2026-10-01", merchant="Catbird", primary="GENERAL_MERCHANDISE",
                                   detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES"))
    sorting.sort_new(conn, [gift], claude=False)
    conn.commit()
    client.post("/api/money/rules", json={"transaction_id": gift, "category": "gifts", "private": True,
                                          "private_label": "A present"})
    client.post("/api/money/rules", json={"transaction_id": gift, "category": "shopping"})
    [next_one] = insert(conn, plaid_tx(card, 90, "2026-11-01", merchant="Catbird", primary="GENERAL_MERCHANDISE",
                                       detailed="GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES"))
    sorting.sort_new(conn, [next_one], claude=False)
    row = store.transaction(conn, next_one)
    assert (row["private"], row["private_label"], row["category"]) == (1, "A present", "shopping")


def test_stopping_a_rule_leaves_the_shop_to_be_sorted_again(conn, client, card):
    [a] = insert(conn, plaid_tx(card, 80, "2026-10-01", **GROCER))
    sorting.sort_new(conn, [a], claude=False)
    conn.commit()
    rule = client.post("/api/money/rules", json={"transaction_id": a, "category": "groceries"}).json()["id"]
    assert client.delete("/api/money/rules/{}".format(rule)).status_code == 200
    assert client.get("/api/money/transactions/{}/rule".format(a)).json() == {"rule": None}
    [b] = insert(conn, plaid_tx(card, 50, "2026-11-01", **GROCER))
    sorting.sort_new(conn, [b], claude=False)
    assert store.transaction(conn, b)["category_source"] != "rule"
