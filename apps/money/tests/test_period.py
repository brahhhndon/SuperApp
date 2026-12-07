"""Periods (2026-11-11): every Spending screen answers for a month or a run of
months ("2026-07..2026-09": a quarter, a year, the last twelve months)."""

from __future__ import annotations

from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import sorting, views
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

TODAY = date(2026, 11, 10)


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def accounts(conn):
    mine = add_account(conn, add_login(conn, "Chase"), "mine", "credit", "credit card", name="Mine")
    hers = add_account(conn, add_login(conn, "Amex"), "hers", "credit", "credit card", name="Hers", owner="partner")
    return mine, hers


def _sorted(conn, *txs):
    ids = insert(conn, *txs)
    sorting.sort_new(conn, ids, claude=False)
    conn.commit()
    return ids


class TestAPeriod:
    @pytest.mark.parametrize("period,first,last", [
        ("2026-10", date(2026, 10, 1), date(2026, 10, 31)),
        ("2026-07..2026-09", date(2026, 7, 1), date(2026, 9, 30)),
        ("2025-12..2026-11", date(2025, 12, 1), date(2026, 11, 30)),
        ("2026-02..2026-02", date(2026, 2, 1), date(2026, 2, 28)),
    ])
    def test_runs_from_the_first_day_to_the_last(self, period, first, last):
        assert views._month_bounds(period) == (first, last)

    @pytest.mark.parametrize("period", ["2026-09..2026-07", "2024-01..2026-12"])
    def test_a_run_that_ends_first_or_runs_past_two_years_is_not_one(self, period):
        with pytest.raises(ValueError):
            views.period_ok(period)

    def test_the_history_ends_in_the_month_the_period_ends_in(self):
        months = views._history_months(date(2026, 9, 30))
        assert (months[0], months[-1], len(months)) == (date(2025, 10, 1), date(2026, 9, 1), 12)


class TestSpendingOverAPeriod:
    def test_a_quarter_adds_its_three_months(self, conn, accounts):
        mine, _ = accounts
        _sorted(conn, plaid_tx(mine, 10, "2026-06-30"), plaid_tx(mine, 20, "2026-07-01"),
                plaid_tx(mine, 30, "2026-08-15"), plaid_tx(mine, 40, "2026-09-30"), plaid_tx(mine, 50, "2026-10-01"))
        out = views.spending(conn, "2026-07..2026-09", TODAY)
        assert out["total"] == 90.0
        assert out["month"] == "2026-07..2026-09" and out["current"] is False
        # The bars are the twelve months to September, and a run has no usual month.
        assert [h["month"] for h in out["history"]][-1] == "2026-09"
        assert out["usual"] is None and all(c["usual"] is None for c in out["categories"])

    def test_a_run_that_holds_today_is_current(self, conn, accounts):
        assert views.spending(conn, "2026-01..2026-11", TODAY)["current"] is True

    def test_a_target_is_as_many_months_as_the_run(self, conn, accounts):
        mine, _ = accounts
        cat = conn.execute("SELECT id FROM categories WHERE kind = 'spend' AND parent IS NULL LIMIT 1").fetchone()[0]
        conn.execute("UPDATE categories SET target = 100 WHERE id = ?", (cat,))
        conn.commit()
        _sorted(conn, plaid_tx(mine, 10, "2026-08-02"))
        row = next(c for c in views.spending(conn, "2026-07..2026-09", TODAY)["categories"] if c["id"] == cat)
        assert (row["target"], row["available"], row["carried"]) == (300.0, 300.0, None)
        one = next(c for c in views.spending(conn, "2026-08", TODAY)["categories"] if c["id"] == cat)
        assert one["target"] == 100.0

    def test_one_month_is_what_it_was(self, conn, accounts):
        mine, _ = accounts
        _sorted(conn, plaid_tx(mine, 20, "2026-07-01"), plaid_tx(mine, 30, "2026-08-15"))
        out = views.spending(conn, "2026-08", TODAY)
        assert out["total"] == 30.0 and out["history"][-1]["month"] == "2026-08"


class TestShopsFlowAndOwnersOverAPeriod:
    def test_top_shops_over_a_run(self, conn, accounts):
        mine, _ = accounts
        _sorted(conn, plaid_tx(mine, 10, "2026-07-02", merchant="Blue Bottle"),
                plaid_tx(mine, 15, "2026-09-02", merchant="Blue Bottle"), plaid_tx(mine, 8, "2026-10-02", merchant="Blue Bottle"))
        shops = views.shops(conn, "2026-07..2026-09", "all", limit=10, today=TODAY)
        assert [(s["name"], s["spent"]) for s in shops] == [("Blue Bottle", 25.0)]

    def test_where_it_went_over_a_run(self, conn, accounts):
        mine, _ = accounts
        _sorted(conn, plaid_tx(mine, 10, "2026-07-02"), plaid_tx(mine, 15, "2026-09-02"), plaid_tx(mine, 8, "2026-10-02"))
        out = views.flow(conn, "2026-07..2026-09", TODAY)
        assert round(sum(c["spent"] for c in out["categories"]), 2) == 25.0

    def test_who_paid_totals_the_whole_period_not_its_last_month(self, conn, accounts):
        mine, hers = accounts
        _sorted(conn, plaid_tx(mine, 10, "2026-07-02"), plaid_tx(mine, 15, "2026-09-02"), plaid_tx(hers, 7, "2026-08-02"))
        out = views.who_paid(conn, "2026-07..2026-09", TODAY)
        assert (out["owners"]["me"]["spent"], out["owners"]["partner"]["spent"]) == (25.0, 7.0)
        assert (out["owners"]["me"]["count"], out["history"][-1]["month"]) == (2, "2026-09")
        assert views.who_paid(conn, "2026-09", TODAY)["owners"]["me"]["spent"] == 15.0

    def test_who_saved_totals_the_whole_period(self, conn, accounts):
        mine, _ = accounts
        for day in ("2026-07-03", "2026-09-03"):
            [i] = insert(conn, plaid_tx(mine, 500, day, merchant=None, name="TRANSFER"))
            conn.execute("UPDATE transactions SET kind = 'saving' WHERE id = ?", (i,))
        conn.commit()
        assert views.who_saved(conn, "2026-07..2026-09", TODAY)["owners"]["me"]["saved"] == 1000.0
        assert views.who_saved(conn, "2026-09", TODAY)["owners"]["me"]["saved"] == 500.0


class TestTheRoutes:
    @pytest.mark.parametrize("path", ["/spending", "/spending/shops", "/spending/flow", "/who-paid", "/who-saved"])
    def test_each_answers_for_a_run(self, client, path):
        r = client.get("/api/money" + path, params={"month": "2026-07..2026-09", "today": "2026-11-10"})
        assert r.status_code == 200, path

    @pytest.mark.parametrize("path", ["/spending", "/spending/shops", "/spending/flow", "/who-paid", "/who-saved"])
    @pytest.mark.parametrize("bad", ["2026-09..2026-07", "2024-01..2026-12", "2026-13", "2026-07..", "x"])
    def test_a_period_that_is_not_one_is_refused_not_an_error(self, client, path, bad):
        r = client.get("/api/money" + path, params={"month": bad, "today": "2026-11-10"})
        assert r.status_code == 422, (path, bad)
