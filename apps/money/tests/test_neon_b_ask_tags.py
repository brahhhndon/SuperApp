"""Neon review (2026-11-22) #19 and #20: answers to the partner that told a private name of his from
a name nobody has.

Each test fails on b5e9c717 and passes with its fix.
"""

from __future__ import annotations

from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import agent, privacy, sorting
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx
from core import access

TODAY = date(2026, 11, 5)
ALL = {"start": "2026-01-01", "end": "2026-12-31"}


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
    card = add_account(conn, add_login(conn, "Amex"), "amex", "credit", "credit card", name="Amex")
    hers = add_login(conn, "Capital One")
    conn.execute("UPDATE logins SET owner = 'partner' WHERE id = ?", (hers,))
    her_card = add_account(conn, hers, "her-card", "credit", "credit card", name="Her card")
    ids = insert(conn, plaid_tx(card, 186.0, "2026-10-12", merchant="Catbird"),
                 plaid_tx(her_card, 5.0, "2026-10-13", merchant="Her Coffee"))
    sorting.sort_new(conn, ids, claude=False)
    privacy.make_private(conn, ids[0], "A present")
    conn.commit()
    return {"secret": ids[0], "hers": ids[1]}


# ── 19: Ask Money's propose_category ─────────────────────────────────────────────────────────

def _error(conn, words):
    with pytest.raises(ValueError) as got:
        agent.t_propose_category(conn, {"shop": words, "category": "gifts", **ALL}, TODAY, {"proposals": []})
    return str(got.value)


def test_her_proposal_for_his_private_shop_reads_as_one_for_no_shop(conn, partner, world):
    assert _error(conn, "catbird") == _error(conn, "no such shop zz")


def test_his_own_refusal_still_says_why(conn, world):
    assert _error(conn, "catbird").startswith("No purchases")


# ── 20: a tag only his private purchases carry ───────────────────────────────────────────────

@pytest.fixture
def his_tag(conn, world):
    conn.execute("INSERT INTO tags (name) VALUES ('ringsize')")
    conn.execute("INSERT INTO transaction_tags (transaction_id, tag_id) SELECT ?, id FROM tags WHERE name = 'ringsize'",
                 (world["secret"],))
    conn.commit()


def test_her_untag_of_his_private_only_tag_reads_as_no_such_tag(client, partner, world, his_tag):
    hidden = client.post("/api/money/transactions/batch",
                         json={"action": "untag", "ids": [world["hers"]], "tag": "ringsize"})
    missing = client.post("/api/money/transactions/batch",
                          json={"action": "untag", "ids": [world["hers"]], "tag": "nothing-like-it"})
    assert hidden.status_code == missing.status_code == 404
    assert hidden.json()["detail"].replace("ringsize", "X") == missing.json()["detail"].replace("nothing-like-it", "X")


def test_his_untag_still_finds_it(client, world, his_tag):
    got = client.post("/api/money/transactions/batch", json={"action": "untag", "ids": [world["secret"]], "tag": "ringsize"})
    assert got.status_code == 200 and got.json()["untagged"] == 1
