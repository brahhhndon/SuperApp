"""A purchase he renamed by itself is no shop's to the partner, in every door that groups by shop
(Neon review, Nov 22, findings 2 and 5).

privacy._as_renamed already gives her such a purchase with no key ("Renamed by itself, its shop is
the one the bank named, so no key to it is hers"), and views.shops and shop_detail leave it out of
its shop. But a rule made from it (POST /rules, /rules/preview, batch "rule", Accept with shops)
was the bank shop's rule, labeled with the bank's name in GET /rules; Activity filtered to the
shop's key listed it; and the selection preview said it shared a shop with an ordinary purchase
there. Each tied his new name to the shop the bank named.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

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
def world(conn):
    chk = add_account(conn, add_login(conn, "Coastal"), "chk", "depository", "checking", name="Basic")
    [renamed, ordinary] = insert(conn, plaid_tx(chk, 42.10, "2026-10-15", merchant="Quexlimart", name="QUEXLIMART"),
                                 plaid_tx(chk, 12.00, "2026-10-16", merchant="Quexlimart", name="QUEXLIMART"))
    conn.execute("UPDATE transactions SET kind = 'spend', category = 'shopping', looked_at = NULL, guess = 1 "
                 "WHERE id IN (?, ?)", (renamed, ordinary))
    conn.execute("UPDATE transactions SET own_name = 'Gift shop' WHERE id = ?", (renamed,))
    conn.commit()
    key = conn.execute("SELECT merchant_key FROM transactions WHERE id = ?", (ordinary,)).fetchone()[0]
    return {"renamed": renamed, "ordinary": ordinary, "key": key}


def _no_rule(conn):
    return conn.execute("SELECT COUNT(*) FROM rules").fetchone()[0] == 0


def test_her_rule_from_his_renamed_purchase_is_refused(client, partner, conn, world):
    made = client.post("/api/money/rules", json={"transaction_id": world["renamed"], "category": "gifts",
                                                 "apply_to_past": False})
    assert made.status_code == 403
    assert _no_rule(conn)
    assert "quexlimart" not in client.get("/api/money/rules").text.lower()


def test_her_rule_preview_from_his_renamed_purchase_is_refused(client, partner, world):
    out = client.post("/api/money/rules/preview", json={"transaction_id": world["renamed"], "category": "gifts"})
    assert out.status_code == 403


def test_a_renamed_purchase_shares_no_shop_in_her_selection(client, partner, conn, world):
    ids = [world["renamed"], world["ordinary"]]
    preview = client.post("/api/money/transactions/batch/preview", json={"ids": ids}).json()
    assert preview["one_shop"] is False and preview["shops"] == 2
    rule = client.post("/api/money/transactions/batch", json={"ids": ids, "action": "rule", "category": "gifts"})
    assert rule.status_code == 400 and _no_rule(conn)


def test_her_accept_with_shops_does_not_reach_the_renamed_purchases_shop(client, partner, conn, world):
    done = client.post("/api/money/review/accept", json={"ids": [world["renamed"]], "shops": True}).json()
    assert done["accepted"] == 1 and done["earlier"] == 0 and done["rules"] == []
    assert _no_rule(conn)
    looked = conn.execute("SELECT looked_at FROM transactions WHERE id = ?", (world["ordinary"],)).fetchone()[0]
    assert looked is None                                 # the shop's other purchase is untouched


def test_activity_by_the_shop_does_not_list_his_renamed_purchase(client, partner, world):
    got = client.get("/api/money/activity", params={"shop": world["key"], "start": "2026-10-01",
                                                    "end": "2026-10-31"}).json()
    ids = {i["id"] for i in got["items"]}
    assert world["ordinary"] in ids and world["renamed"] not in ids


def test_the_owner_still_works_from_his_renamed_purchase(client, conn, world):
    ids = [world["renamed"], world["ordinary"]]
    assert client.post("/api/money/transactions/batch/preview", json={"ids": ids}).json()["one_shop"] is True
    got = client.get("/api/money/activity", params={"shop": world["key"], "start": "2026-10-01",
                                                    "end": "2026-10-31"}).json()
    assert world["renamed"] in {i["id"] for i in got["items"]}
    assert client.post("/api/money/rules", json={"transaction_id": world["renamed"], "category": "gifts"}).status_code == 200
