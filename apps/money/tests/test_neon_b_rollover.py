"""Neon review (2026-11-22) #21: a rolling-over target's stored carry is made with his private
purchases in it. Read by her, it told what he spent privately in the category; written by her
edit, it dropped them from his.

Each test fails on b5e9c717 and passes with its fix. Months are this month and the one before,
as PATCH /categories stamps the real month.
"""

from __future__ import annotations

from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx
from core import access

THIS = date.today().replace(day=1)
LAST = (THIS.replace(day=1) - __import__("datetime").timedelta(days=1)).replace(day=1)
SECRET = 40.0


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def gifts(conn):
    card = add_account(conn, add_login(conn, "Amex"), "amex", "credit", "credit card", name="Amex")
    day = LAST.replace(day=10).isoformat()
    ids = insert(conn, plaid_tx(card, 10.0, day, merchant="Paper Source", name="PAPER SOURCE"),
                 plaid_tx(card, SECRET, day, merchant="Catbird", name="CATBIRD"))
    conn.execute("UPDATE transactions SET kind = 'spend', category = 'gifts' WHERE id IN (?, ?)", ids)
    conn.execute("UPDATE transactions SET private = 1, private_label = 'ring', private_source = 'you' WHERE id = ?",
                 (ids[1],))
    conn.execute("UPDATE categories SET target = 100, rollover = 1, rollover_since = ?, rollover_carry = 0 "
                 "WHERE id = 'gifts'", (LAST.strftime("%Y-%m"),))
    conn.commit()


def _as(person):
    return access.set_viewer(person)


def _her_carry(client):
    token = _as(access.PARTNER)
    try:
        rows = client.get("/api/money/spending", params={"month": THIS.strftime("%Y-%m")}).json()["categories"]
        listed = next(c for c in client.get("/api/money/categories").json()["items"] if c["id"] == "gifts")
    finally:
        access.reset_viewer(token)
    return next(r for r in rows if r["id"] == "gifts")["carried"], listed["rollover_carry"]


def test_his_target_change_tells_her_nothing_of_his_private_spend(client, conn, gifts):
    before = _her_carry(client)
    assert before[0] == 90.0                         # 100 less her visible 10
    assert client.patch("/api/money/categories/gifts", json={"target": 150}).status_code == 200
    assert _her_carry(client) == (90.0, 90.0)        # not 50: that would be his private 40
    # His own carry keeps his private purchase in it.
    row = conn.execute("SELECT rollover_carry FROM categories WHERE id = 'gifts'").fetchone()
    assert row["rollover_carry"] == 100 - 10 - SECRET


def test_her_target_change_leaves_his_carry_whole(client, conn, gifts):
    token = _as(access.PARTNER)
    try:
        assert client.patch("/api/money/categories/gifts", json={"target": 150}).status_code == 200
    finally:
        access.reset_viewer(token)
    row = conn.execute("SELECT rollover_carry FROM categories WHERE id = 'gifts'").fetchone()
    assert row["rollover_carry"] == 100 - 10 - SECRET
