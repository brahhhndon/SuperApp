"""Who saved (2026-11-10): a month's transfers into savings and investments,
by whose account the money left."""

from __future__ import annotations

from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import views
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def accounts(conn):
    login = add_login(conn, "Coastal")
    add_account(conn, login, "chk", "depository", "checking", name="Mine")
    add_account(conn, login, "her", "depository", "checking", name="Hers", owner="partner")
    add_account(conn, login, "joint", "depository", "checking", name="Joint", owner="both")
    add_account(conn, login, "sav", "depository", "savings", name="Savings", owner="both")
    add_account(conn, add_login(conn, "Schwab", kind="investments"), "brk", "investment", "brokerage", name="Brokerage")
    return "chk", "her", "joint", "sav", "brk"


def _move(conn, source, dest, day, amount, kind="saving"):
    """Money out of `source` and into `dest`, both legs read as saving."""
    ids = insert(conn, plaid_tx(source, amount, day, merchant=None, name="TRANSFER"),
                 plaid_tx(dest, -amount, day, merchant=None, name="TRANSFER IN"))
    for i in ids:
        conn.execute("UPDATE transactions SET kind = ? WHERE id = ?", (kind, i))
    conn.commit()


class TestAMonth:
    def test_each_transfer_counts_for_the_owner_of_the_account_it_left(self, conn, accounts):
        chk, her, joint, sav, brk = accounts
        _move(conn, chk, sav, "2026-10-03", 500)
        _move(conn, her, sav, "2026-10-04", 300)
        _move(conn, joint, brk, "2026-10-05", 200)
        o = views.who_saved(conn, "2026-10", date(2026, 11, 10))["owners"]
        assert (o["me"]["saved"], o["me"]["count"]) == (500.0, 1)
        assert (o["partner"]["saved"], o["partner"]["count"]) == (300.0, 1)
        assert (o["both"]["saved"], o["both"]["count"]) == (200.0, 1)

    def test_where_it_went_is_savings_or_investments(self, conn, accounts):
        chk, _her, _joint, sav, brk = accounts
        _move(conn, chk, sav, "2026-10-03", 500)
        _move(conn, chk, brk, "2026-10-10", 250)
        me = views.who_saved(conn, "2026-10", date(2026, 11, 10))["owners"]["me"]
        assert (me["saved"], me["savings"], me["investments"], me["elsewhere"]) == (750.0, 500.0, 250.0, 0.0)

    def test_a_leg_with_no_match_is_still_saved_and_says_elsewhere(self, conn, accounts):
        chk = accounts[0]
        [i] = insert(conn, plaid_tx(chk, 400, "2026-10-03", merchant=None, name="TRANSFER"))
        conn.execute("UPDATE transactions SET kind = 'saving' WHERE id = ?", (i,))
        conn.commit()
        me = views.who_saved(conn, "2026-10", date(2026, 11, 10))["owners"]["me"]
        assert (me["saved"], me["elsewhere"]) == (400.0, 400.0)

    def test_a_withdrawal_a_plain_transfer_and_a_removed_one_count_for_nothing(self, conn, accounts):
        chk, _her, _joint, sav, _brk = accounts
        _move(conn, sav, chk, "2026-10-03", 100, kind="transfer")          # back out of savings
        _move(conn, chk, sav, "2026-10-04", 60, kind="transfer")           # not read as saving
        _move(conn, chk, sav, "2026-10-05", 70)
        conn.execute("UPDATE transactions SET removed = 1 WHERE amount = 70")
        conn.commit()
        assert views.who_saved(conn, "2026-10", date(2026, 11, 10))["owners"]["me"]["saved"] == 0.0

    def test_only_that_month(self, conn, accounts):
        chk, _her, _joint, sav, _brk = accounts
        _move(conn, chk, sav, "2026-09-30", 11)
        _move(conn, chk, sav, "2026-10-01", 22)
        _move(conn, chk, sav, "2026-10-31", 33)
        _move(conn, chk, sav, "2026-11-01", 44)
        assert views.who_saved(conn, "2026-10", date(2026, 11, 10))["owners"]["me"]["saved"] == 55.0

    def test_an_empty_month_is_zeros_for_all_three(self, conn, accounts):
        o = views.who_saved(conn, "2026-10", date(2026, 11, 10))["owners"]
        assert set(o) == {"me", "partner", "both"} and all(v["saved"] == 0.0 and v["count"] == 0 for v in o.values())


class TestTheYear:
    def test_twelve_months_to_this_one(self, conn, accounts):
        chk, _her, _joint, sav, _brk = accounts
        _move(conn, chk, sav, "2025-11-15", 10)
        _move(conn, chk, sav, "2026-10-15", 20)
        out = views.who_saved(conn, "2026-10", date(2026, 11, 10))
        months = [h["month"] for h in out["history"]]
        assert len(months) == 12 and months[0] == "2025-11" and months[-1] == "2026-10"
        by = {h["month"]: h["owners"]["me"]["saved"] for h in out["history"]}
        assert by["2025-11"] == 10.0 and by["2026-10"] == 20.0
        assert out["history"][-1]["owners"] == out["owners"]


class TestTheRoute:
    def test_it_answers_for_a_month(self, client, conn, accounts):
        chk, _her, _joint, sav, _brk = accounts
        _move(conn, chk, sav, "2026-10-03", 125)
        r = client.get("/api/money/who-saved", params={"month": "2026-10", "today": "2026-11-10"})
        assert r.status_code == 200 and r.json()["owners"]["me"]["saved"] == 125.0

    def test_a_month_that_is_not_one_is_refused(self, client):
        assert client.get("/api/money/who-saved", params={"month": "soon"}).status_code == 422

    def test_without_a_month_it_is_this_one(self, client):
        assert client.get("/api/money/who-saved").status_code == 200


class TestTheMonthItAsks:
    @pytest.mark.parametrize("month", ["2026-13", "2026-00"])
    def test_a_month_that_does_not_exist_is_refused_not_an_error(self, client, month):
        assert client.get("/api/money/who-saved", params={"month": month}).status_code == 422
        assert client.get("/api/money/who-paid", params={"month": month}).status_code == 422
