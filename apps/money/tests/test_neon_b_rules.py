"""Neon review (2026-11-22) #8: an ordinary purchase at a shop he keeps private is no way to his rule.

Each test fails on b5e9c717 and passes with its fix. The partner is the viewer set by `partner`.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import sorting
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx
from core import access


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def partner():
    token = access.set_viewer(access.PARTNER)
    yield
    access.reset_viewer(token)


@pytest.fixture
def card(conn):
    return add_account(conn, add_login(conn, "Amex"), "amex", "credit", "credit card", name="Amex")


def _add(conn, card, amount, day, merchant="Catbird", private=False, category=None):
    [tx] = insert(conn, plaid_tx(card, amount, day, merchant=merchant, name=merchant.upper()))
    sorting.sort_new(conn, [tx], claude=False)
    conn.execute("UPDATE transactions SET kind = 'spend' WHERE id = ?", (tx,))
    if category:
        conn.execute("UPDATE transactions SET category = ? WHERE id = ?", (category, tx))
    if private:
        conn.execute("UPDATE transactions SET private = 1, private_label = 'a surprise', private_source = 'you' "
                     "WHERE id = ?", (tx,))
    conn.commit()
    return tx


# ── 8: an ordinary purchase at a shop he keeps private is no way to his rule ────────────────────

def _private_rule(conn, key="e:ent-catbird"):
    sorting.make_rule(conn, key, "gifts", label="Catbird", private=True, private_label="ring",
                      apply_to_past=False, conditions={"amount_min": 100})
    # He shows one purchase there again (DELETE /transactions/{id}/private): an ordinary one at his
    # private shop, named to her like any other.
    conn.execute("UPDATE transactions SET private = 0 WHERE merchant_key = ?", (key,))
    conn.commit()


def test_her_purchase_sheet_does_not_show_his_private_rule(client, partner, conn, card):
    ordinary = _add(conn, card, 40, "2026-10-10")
    _private_rule(conn)
    assert client.get("/api/money/transactions/{}/rule".format(ordinary)).json() == {"rule": None}


def test_her_rule_preview_does_not_read_his_private_rule(client, partner, conn, card):
    ordinary = _add(conn, card, 40, "2026-10-10")
    _private_rule(conn)
    got = client.post("/api/money/rules/preview", json={"transaction_id": ordinary, "category": "shopping"})
    assert got.status_code == 403


def test_she_cannot_make_a_rule_for_a_shop_on_his_private_list(client, partner, conn, card):
    ordinary = _add(conn, card, 40, "2026-10-10")
    conn.execute("INSERT INTO private_shops (merchant_key) VALUES ('e:ent-catbird')")
    conn.commit()
    assert client.post("/api/money/rules", json={"transaction_id": ordinary, "category": "gifts"}).status_code == 403
    assert conn.execute("SELECT COUNT(*) FROM rules").fetchone()[0] == 0


def test_her_accept_makes_no_rule_for_a_shop_on_his_private_list(client, partner, conn, card):
    ordinary = _add(conn, card, 40, "2026-10-10", category="coffee")
    conn.execute("UPDATE transactions SET looked_at = NULL WHERE id = ?", (ordinary,))
    conn.execute("INSERT INTO private_shops (merchant_key) VALUES ('e:ent-catbird')")
    conn.commit()
    done = client.post("/api/money/review/accept", json={"ids": [ordinary], "shops": True})
    assert done.status_code == 200 and done.json()["accepted"] == 1
    assert conn.execute("SELECT COUNT(*) FROM rules").fetchone()[0] == 0


def test_her_rules_still_work_at_an_ordinary_shop(client, partner, conn, card):
    ordinary = _add(conn, card, 40, "2026-10-10", merchant="Trader Joes")
    assert client.post("/api/money/rules/preview", json={"transaction_id": ordinary, "category": "groceries"}).status_code == 200
    assert client.post("/api/money/rules", json={"transaction_id": ordinary, "category": "groceries"}).status_code == 200
    assert client.get("/api/money/transactions/{}/rule".format(ordinary)).json()["rule"]["category"] == "groceries"
