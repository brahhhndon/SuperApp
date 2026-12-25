"""Partner leaks from the Gemini 4 Neon review (2026-11-22), the ones each reproduced here.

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


# ── 7: a stream with a private charge in it is not one she can read or change ──────────────────────

@pytest.fixture
def catbird(conn, client, card):
    a = _add(conn, card, 50, "2026-09-15")
    b = _add(conn, card, 50, "2026-10-15")
    secret = _add(conn, card, 50, "2026-11-15", private=True)          # one of the stream's own charges
    token = access.set_viewer(access.OWNER)         # he marks it, whatever the test's viewer
    made = client.post("/api/money/transactions/{}/repeats".format(a), params={"today": "2026-11-20"},
                       json={"cadence": "monthly", "kind": "subscription"})
    access.reset_viewer(token)
    assert made.status_code == 200, made.text
    return {"a": a, "b": b, "secret": secret}


def test_her_recurring_omits_the_shop(client, partner, catbird):
    names = [s["name"] for s in client.get("/api/money/recurring").json()["items"]]
    assert "Catbird" not in names


def test_her_repeats_shows_no_stream_at_the_shop(client, partner, catbird):
    got = client.get("/api/money/transactions/{}/repeats".format(catbird["a"])).json()
    assert got["stream"] is None and got["others"] == []


def test_she_cannot_change_or_forget_the_stream(client, partner, conn, catbird):
    url = "/api/money/transactions/{}/repeats".format(catbird["a"])
    assert client.post(url, params={"today": "2026-11-20"},
                       json={"cadence": "weekly", "kind": "bill"}).status_code == 404
    assert client.delete(url, params={"forget": True}).status_code == 404
    row = conn.execute("SELECT cadence, answer FROM recurring WHERE merchant_key = 'e:ent-catbird'").fetchone()
    assert row is not None and row["cadence"] == "monthly" and row["answer"] == "yes"


def test_her_batch_neither_counts_nor_answers_the_stream(client, partner, conn, catbird):
    ids = [catbird["a"], catbird["b"]]
    assert client.post("/api/money/transactions/batch/preview", json={"ids": ids}).json()["recurring"] == 0
    done = client.post("/api/money/transactions/batch", json={"action": "not_recurring", "ids": ids})
    assert done.status_code == 200 and done.json()["streams"] == 0
    assert conn.execute("SELECT answer FROM recurring").fetchone()["answer"] == "yes"


def test_the_owner_still_has_the_stream_on_the_purchase(client, catbird):
    assert client.get("/api/money/transactions/{}/repeats".format(catbird["a"])).json()["stream"] is not None
