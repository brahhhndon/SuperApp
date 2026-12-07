"""Neon review (2026-11-22) #22: his private purchases' categories and split lines, read through
rent's matching and the shared totals.

A private purchase's category and lines are not hers (privacy.show, GET /transactions/{id}/split), so
moving one between Rent and Utilities, or splitting one, must change nothing she reads.
Each test fails on b5e9c717 and passes with its fix.
"""

from __future__ import annotations

from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import splits
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx
from core import access

TODAY = "2026-11-10"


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
def venmo(conn):
    return add_account(conn, add_login(conn, "Venmo - Personal"), "venmo", "depository", "checking",
                       name="Personal Profile")


def _spend(conn, account, amount, day, name, category, private=False, merchant=None):
    [i] = insert(conn, plaid_tx(account, amount, day, merchant=merchant, name=name))
    conn.execute("UPDATE transactions SET kind = 'spend', category = ? WHERE id = ?", (category, i))
    if private:
        conn.execute("UPDATE transactions SET private = 1, private_label = 'x', private_source = 'you' WHERE id = ?", (i,))
    conn.commit()
    return i


def _her_reads(client):
    paid = client.get("/api/money/who-paid", params={"month": "2026-10", "today": TODAY}).json()
    spending = client.get("/api/money/spending", params={"month": "2026-10", "today": TODAY}).json()
    return paid, spending.get("bills")


def test_a_private_payment_in_rent_or_utilities_reads_the_same_to_her(client, partner, conn, venmo):
    _spend(conn, venmo, 900.0, "2026-10-02", 'Sam Lee "power"', "utilities")
    secret = _spend(conn, venmo, 500.0, "2026-10-03", 'Jordan Lee "rent"', "utilities", private=True)
    as_utilities = _her_reads(client)
    conn.execute("UPDATE transactions SET category = 'rent' WHERE id = ?", (secret,))
    conn.commit()
    assert _her_reads(client) == as_utilities


def test_a_private_split_adds_nothing_to_her_shared_totals(client, partner, conn):
    card = add_account(conn, add_login(conn, "Amex"), "amex", "credit", "credit card", name="Amex")
    secret = _spend(conn, card, 200.0, "2026-10-05", "CATBIRD", "gifts", private=True, merchant="Catbird")
    before_with = client.get("/api/money/with-partner", params={"month": "2026-10", "today": TODAY}).json()["shared"]
    before_flag = client.get("/api/money/activity", params={"flag": "shared", "start": "2026-10-01",
                                                             "end": "2026-10-31"}).json()
    token = access.set_viewer(access.OWNER)
    splits.set_lines(conn, secret, [{"amount": 150.0, "category": "gifts", "shared": False},
                                    {"amount": 50.0, "category": "gifts", "shared": True}])
    conn.commit()
    access.reset_viewer(token)
    assert client.get("/api/money/with-partner", params={"month": "2026-10", "today": TODAY}).json()["shared"] == before_with
    after_flag = client.get("/api/money/activity", params={"flag": "shared", "start": "2026-10-01",
                                                            "end": "2026-10-31"}).json()
    assert after_flag["items"] == before_flag["items"] and after_flag.get("summary") == before_flag.get("summary")


def test_his_own_shared_totals_still_hold_his_private_split(client, conn):
    card = add_account(conn, add_login(conn, "Amex"), "amex", "credit", "credit card", name="Amex")
    secret = _spend(conn, card, 200.0, "2026-10-05", "CATBIRD", "gifts", private=True, merchant="Catbird")
    splits.set_lines(conn, secret, [{"amount": 150.0, "category": "gifts", "shared": False},
                                    {"amount": 50.0, "category": "gifts", "shared": True}])
    conn.commit()
    assert client.get("/api/money/with-partner", params={"month": "2026-10", "today": TODAY}).json()["shared"]["total"] == 50.0
