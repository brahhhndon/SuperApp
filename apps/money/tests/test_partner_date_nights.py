"""The month review's Date Nights line does not tie a private purchase to a night for the partner
(second review, M2): Activity already hides `date_night` on a private row, and this was the one place
it was not, so a surprise evening's private dinner showed up as "1 Date Night, $777.31"."""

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
def world(conn):
    chk = add_account(conn, add_login(conn, "Coastal"), "chk", "depository", "checking", name="Basic")

    def file(amount, day, name, merchant, private=False):
        [i] = insert(conn, plaid_tx(chk, amount, day, merchant=merchant, name=name))
        conn.execute("UPDATE transactions SET kind = 'spend', category = 'restaurants' WHERE id = ?", (i,))
        if private:
            conn.execute("UPDATE transactions SET private = 1, private_label = 'a surprise', private_source = 'you' "
                         "WHERE id = ?", (i,))
        conn.commit()
        return i

    ordinary = file(120.00, "2026-10-09", "NOBU", "Nobu")
    secret = file(777.31, "2026-10-14", "SURPRISE DINNER", "Surprise Dinner", private=True)
    conn.execute("INSERT INTO plan_links (plan_key, transaction_id) VALUES ('dining:1', ?)", (ordinary,))
    conn.commit()
    return {"ordinary": ordinary, "secret": secret, "conn": conn}


def _nights(client):
    return client.get("/api/money/month-review", params={"month": "2026-10"}).json()["date_nights"]


def test_the_partner_gets_the_same_line_with_and_without_the_private_dinner_claimed(client, world):
    token = access.set_viewer(access.PARTNER)
    try:
        before = _nights(client)
        world["conn"].execute("INSERT INTO plan_links (plan_key, transaction_id) VALUES ('dining:2', ?)", (world["secret"],))
        world["conn"].commit()
        after = _nights(client)
    finally:
        access.reset_viewer(token)
    assert before == {"count": 1, "total": 120.0}
    assert after == before


def test_the_owner_still_counts_it(client, world):
    world["conn"].execute("INSERT INTO plan_links (plan_key, transaction_id) VALUES ('dining:2', ?)", (world["secret"],))
    world["conn"].commit()
    assert _nights(client) == {"count": 2, "total": pytest.approx(897.31)}
