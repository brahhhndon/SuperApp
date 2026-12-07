"""The purchase sheet's category change carries an Undo that puts the purchase back as it was
(review Nov 15, #3): a PATCH back made Claude's guess "You chose it", looked it over, and told
the sorter a second choice."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core import access
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def guessed(conn):
    account = add_account(conn, add_login(conn, "Chase"), "card", "credit", "credit card")
    [tx] = insert(conn, plaid_tx(account, 42, "2026-11-02", merchant="Corner Shop"))
    conn.execute("UPDATE transactions SET category='groceries', category_source='claude', "
                 "category_reason='From the name', guess=1, looked_at=NULL WHERE id=?", (tx,))
    conn.commit()
    return tx


def test_undo_puts_the_guess_back(client, conn, guessed):
    answer = client.patch("/api/money/transactions/" + guessed, json={"category": "eating_out"}).json()
    assert answer["transaction"]["category"] == "eating_out" and answer["undo"]
    key = conn.execute("SELECT merchant_key FROM transactions WHERE id=?", (guessed,)).fetchone()[0]
    assert conn.execute("SELECT n FROM choices WHERE merchant_key=? AND category='eating_out'", (key,)).fetchone()
    r = client.post("/api/money/transactions/batch/undo", json={"undo": answer["undo"]})
    assert r.status_code == 200 and r.json()["restored"] == 1
    row = conn.execute("SELECT category, category_source, category_reason, guess, looked_at FROM transactions "
                       "WHERE id=?", (guessed,)).fetchone()
    assert tuple(row) == ("groceries", "claude", "From the name", 1, None)
    assert conn.execute("SELECT 1 FROM choices WHERE merchant_key=? AND category='eating_out'", (key,)).fetchone() is None


def test_a_patch_without_category_has_no_undo(client, guessed):
    assert client.patch("/api/money/transactions/" + guessed, json={"note": "hi"}).json()["undo"] is None


def test_looked_over_and_accept_undo_restore_exact_state(client, conn, guessed):
    # Mark a guessed purchase looked over, then undo via /review/unaccept (N9/R2).
    patch_res = client.patch(f"/api/money/transactions/{guessed}", json={"looked": True})
    assert patch_res.status_code == 200
    assert patch_res.json()["transaction"]["looked_at"] is not None

    unaccept_res = client.post("/api/money/review/unaccept", json={"ids": [guessed], "guessed": [guessed]})
    assert unaccept_res.status_code == 200
    assert unaccept_res.json()["restored"] == 1
    row = conn.execute("SELECT category, guess, looked_at FROM transactions WHERE id=?", (guessed,)).fetchone()
    assert tuple(row) == ("groceries", 1, None)

    # accept-all -> /review/unaccept restores all marked purchases back to unreviewed (H1/R2).
    acc_all = client.post("/api/money/review/accept-all", json={})
    assert acc_all.status_code == 200
    ids = acc_all.json()["ids"]
    assert guessed in ids
    assert client.post("/api/money/review/unaccept", json={"ids": ids, "guessed": [guessed]}).json()["restored"] >= 1
    assert tuple(conn.execute("SELECT guess, looked_at FROM transactions WHERE id=?", (guessed,)).fetchone()) == (1, None)


def test_partner_cannot_mark_private_purchase_looked_over(client, conn, guessed):
    conn.execute("UPDATE transactions SET private=1 WHERE id=?", (guessed,))
    conn.commit()
    token = access.set_viewer(access.PARTNER)
    try:
        res = client.patch(f"/api/money/transactions/{guessed}", json={"looked": True})
        assert res.status_code == 403
        assert conn.execute("SELECT looked_at FROM transactions WHERE id=?", (guessed,)).fetchone()[0] is None
    finally:
        access.reset_viewer(token)
