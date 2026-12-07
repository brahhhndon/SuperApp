"""Accept, and remember the shop (the owner, 2026-11-10): approving a guess at a
coffee shop looks over that shop's earlier guesses in the same category and
makes a rule for what comes next, so one shop is not approved a dozen times."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import sorting, store
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

CAFE = dict(merchant="Blue Bottle", primary="FOOD_AND_DRINK", detailed="FOOD_AND_DRINK_COFFEE")


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def card(conn):
    return add_account(conn, add_login(conn, "Amex"), "amex", "credit", "credit card", name="Amex")


def _guesses(conn, card, *specs):
    """Purchases sorted as guesses in `coffee`, still to look over."""
    ids = insert(conn, *specs)
    sorting.sort_new(conn, ids, claude=False)
    for i in ids:
        conn.execute("UPDATE transactions SET category='coffee', category_source='claude', guess=1 WHERE id=?", (i,))
    conn.commit()
    return ids


def _tx(conn, tx_id):
    return store.transaction(conn, tx_id)


def _accept(client, ids, **body):
    r = client.post("/api/money/review/accept", json=dict(ids=ids, shops=True, **body))
    assert r.status_code == 200, r.text
    return r.json()


class TestEarlierAndLater:
    def test_the_shops_other_guesses_in_that_category_are_looked_over_too(self, client, conn, card):
        ids = _guesses(conn, card, *[plaid_tx(card, 5 + n, "2026-10-{:02d}".format(n + 1), **CAFE) for n in range(6)])
        out = _accept(client, ids[:1])
        assert out["accepted"] == 1 and out["earlier"] == 5
        assert all(_tx(conn, i)["looked_at"] for i in ids)
        assert all(_tx(conn, i)["guess"] == 0 for i in ids)

    def test_one_in_another_category_stays_for_you(self, client, conn, card):
        ids = _guesses(conn, card, *[plaid_tx(card, 5 + n, "2026-10-{:02d}".format(n + 1), **CAFE) for n in range(3)])
        conn.execute("UPDATE transactions SET category='groceries' WHERE id=?", (ids[2],))
        conn.commit()
        _accept(client, ids[:1])
        assert _tx(conn, ids[1])["looked_at"]
        assert _tx(conn, ids[2])["looked_at"] is None and _tx(conn, ids[2])["guess"] == 1

    def test_the_next_purchase_there_is_sorted_by_a_rule_not_guessed(self, client, conn, card):
        ids = _guesses(conn, card, plaid_tx(card, 5, "2026-10-01", **CAFE))
        out = _accept(client, ids)
        assert out["shops"] == 1 and len(out["rules"]) == 1
        [later] = insert(conn, plaid_tx(card, 6, "2026-11-02", **CAFE))
        sorting.sort_new(conn, [later], claude=False)
        row = _tx(conn, later)
        assert (row["category"], row["category_source"], row["guess"]) == ("coffee", "rule", 0)

    def test_nothing_already_here_in_another_category_is_moved_by_the_rule(self, client, conn, card):
        ids = _guesses(conn, card, plaid_tx(card, 5, "2026-10-01", **CAFE), plaid_tx(card, 7, "2026-10-02", **CAFE))
        conn.execute("UPDATE transactions SET category='groceries', category_source='claude' WHERE id=?", (ids[1],))
        conn.commit()
        _accept(client, ids[:1])
        assert _tx(conn, ids[1])["category"] == "groceries"

    def test_a_plain_accept_is_as_it_was(self, client, conn, card):
        ids = _guesses(conn, card, plaid_tx(card, 5, "2026-10-01", **CAFE), plaid_tx(card, 6, "2026-10-02", **CAFE))
        out = client.post("/api/money/review/accept", json={"ids": ids[:1]}).json()
        assert out == {"accepted": 1, "guessed": [ids[0]]}
        assert _tx(conn, ids[1])["looked_at"] is None
        assert conn.execute("SELECT COUNT(*) FROM rules").fetchone()[0] == 0


class TestWhenThereIsNoRule:
    def test_a_shop_that_already_has_a_rule_keeps_it(self, client, conn, card):
        ids = _guesses(conn, card, plaid_tx(card, 5, "2026-10-01", **CAFE))
        key = _tx(conn, ids[0])["merchant_key"]
        sorting.make_rule(conn, key, "restaurants", label="Blue Bottle", apply_to_past=False, conditions={"flag": True})
        conn.commit()
        out = _accept(client, ids)
        assert out["shops"] == 0
        assert conn.execute("SELECT category FROM rules WHERE merchant_key=?", (key,)).fetchone()[0] == "restaurants"

    def test_a_shop_you_have_sorted_another_way_by_hand_is_not_made_a_rule(self, client, conn, card):
        ids = _guesses(conn, card, plaid_tx(card, 5, "2026-10-01", **CAFE), plaid_tx(card, 6, "2026-10-02", **CAFE))
        key = _tx(conn, ids[0])["merchant_key"]
        sorting.record_choice(conn, key, "restaurants")
        conn.commit()
        out = _accept(client, ids[:1])
        assert out["shops"] == 0 and out["accepted"] == 1
        # Its earlier same-category guess is still looked over.
        assert _tx(conn, ids[1])["looked_at"]

    def test_two_categories_for_one_shop_among_the_picks_make_no_rule(self, client, conn, card):
        ids = _guesses(conn, card, plaid_tx(card, 5, "2026-10-01", **CAFE), plaid_tx(card, 6, "2026-10-02", **CAFE))
        conn.execute("UPDATE transactions SET category='restaurants' WHERE id=?", (ids[1],))
        conn.commit()
        assert _accept(client, ids)["shops"] == 0

    def test_a_refund_makes_no_rule(self, client, conn, card):
        ids = _guesses(conn, card, plaid_tx(card, -5, "2026-10-01", **CAFE))
        conn.execute("UPDATE transactions SET kind='refund' WHERE id=?", (ids[0],))
        conn.commit()
        assert _accept(client, ids)["shops"] == 0

    def test_an_empty_pick_is_not_an_error(self, client):
        assert client.post("/api/money/review/accept", json={"ids": [], "shops": True}).status_code == 200


class TestUndo:
    def test_undo_puts_back_the_earlier_ones_and_takes_the_rule_away(self, client, conn, card):
        ids = _guesses(conn, card, *[plaid_tx(card, 5 + n, "2026-10-{:02d}".format(n + 1), **CAFE) for n in range(4)])
        out = _accept(client, ids[:1])
        assert client.post("/api/money/review/unaccept", json={
            "ids": out["ids"], "guessed": out["guessed"], "rules": out["rules"]}).status_code == 200
        assert all(_tx(conn, i)["looked_at"] is None and _tx(conn, i)["guess"] == 1 for i in ids)
        assert conn.execute("SELECT COUNT(*) FROM rules").fetchone()[0] == 0
