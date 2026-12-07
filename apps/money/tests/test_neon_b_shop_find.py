"""Neon review (2026-11-22) #23: the shop picker found a merged shop by the bank's words of a shop
merged into it, which the merge hides from her (privacy.renamed_keys).

Fails on b5e9c717 and passes with its fix.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import merges, sorting, store
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx
from core import access


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def merged(conn):
    card = add_account(conn, add_login(conn, "Amex"), "amex", "credit", "credit card", name="Amex")
    ids = insert(conn, plaid_tx(card, 90.0, "2026-10-04", merchant="Quiet Clinic LLC", tx_id="clinic"),
                 plaid_tx(card, 30.0, "2026-10-05", merchant="Health Co", tx_id="health"))
    sorting.sort_new(conn, ids, claude=False)
    conn.execute("UPDATE transactions SET kind = 'spend'")
    conn.commit()
    key = lambda tx: store.transaction(conn, tx)["merchant_key"]  # noqa: E731
    merges.merge(conn, key("clinic"), key("health"))
    conn.commit()


def _find(client, words):
    token = access.set_viewer(access.PARTNER)
    try:
        return client.post("/api/money/shops/find", json={"q": words}).json()["items"]
    finally:
        access.reset_viewer(token)


def test_she_cannot_find_the_merged_shop_by_the_words_the_merge_hides(client, merged):
    assert _find(client, "quiet clinic") == []
    assert [s["name"] for s in _find(client, "health")] == ["Health Co"]


def test_he_still_finds_it_by_either_bank_name(client, merged):
    assert client.post("/api/money/shops/find", json={"q": "quiet clinic"}).json()["items"]
