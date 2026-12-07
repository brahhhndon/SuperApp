"""Investments: every holding grouped by account, and one holding's detail
(2026-11-06: "where are the others? How do I dive deeper into a
stock?"). Read-only, from what the syncs keep."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import routes, store, views

from .conftest import add_account, add_login

TODAY = date(2026, 11, 6)


def _security(conn, sid, name, ticker, type_):
    store.upsert_securities(conn, [{"security_id": sid, "name": name, "ticker_symbol": ticker, "type": type_}])


def _hold(conn, account, sid, quantity, value, cost=None, day="2026-11-06"):
    store.upsert_holdings(conn, day, [{"account_id": account, "security_id": sid, "quantity": quantity,
                                       "institution_price": value / quantity if quantity else None,
                                       "institution_value": value, "cost_basis": cost}])


def _act(conn, account, id_, date_, type_, subtype, name, security=None, quantity=None, price=None, amount=None):
    store.upsert_activity(conn, [{"investment_transaction_id": id_, "account_id": account, "security_id": security,
                                  "date": date_, "name": name, "type": type_, "subtype": subtype,
                                  "quantity": quantity, "price": price, "amount": amount}])


@pytest.fixture
def portfolio(conn):
    rh = add_login(conn, "Robinhood", kind="investments")
    add_account(conn, rh, "rh-1", "investment", "brokerage", current=0, name="Individual")
    cb = add_login(conn, "Coinbase", kind="investments")
    conn.execute("UPDATE logins SET source = 'coinbase' WHERE id = ?", (cb,))
    add_account(conn, cb, "cb-1", "investment", "crypto exchange", current=0, name="Coinbase")
    _security(conn, "s-aapl", "Apple", "AAPL", "equity")
    _security(conn, "s-msft", "Microsoft", "MSFT", "equity")
    _security(conn, "s-cash", "U S Dollar", "USD", "cash")
    _security(conn, "coinbase:BTC", "Bitcoin", "BTC", "cryptocurrency")
    _security(conn, "coinbase:DOGE", "Dogecoin", "DOGE", "cryptocurrency")
    # Seven holdings, more than the card's five.
    _hold(conn, "rh-1", "s-aapl", 10, 2000, cost=1500)      # up $500
    _hold(conn, "rh-1", "s-msft", 2, 800, cost=1000)        # down $200
    _hold(conn, "rh-1", "s-cash", 300, 300)                 # cash: no cost, no gain
    _hold(conn, "cb-1", "coinbase:BTC", 0.05, 5000, cost=3000)
    _hold(conn, "cb-1", "coinbase:DOGE", 1000, 100)         # cost not shared
    for i, (sid, name) in enumerate([("s-a", "A"), ("s-b", "B")]):
        _security(conn, sid, name, name, "equity")
        _hold(conn, "rh-1", sid, 1, 50 + i, cost=40)
    conn.commit()
    return conn


class TestEveryHolding:
    def test_every_holding_largest_first_grouped_by_account(self, portfolio):
        got = views.holdings(portfolio)
        assert len(got["items"]) == 7 and got["count"] == 7
        assert [i["ticker"] for i in got["items"]][:3] == ["BTC", "AAPL", "MSFT"]
        assert [a["name"] for a in got["accounts"]] == ["Coinbase", "Individual"]
        rh = next(a for a in got["accounts"] if a["id"] == "rh-1")
        assert rh["count"] == 5 and rh["institution"] == "Robinhood"
        assert rh["value"] == 2000 + 800 + 300 + 50 + 51
        # Gain over what has a cost: AAPL +500, MSFT -200, A +10, B +11.
        assert rh["gain"] == 321 and rh["cost_basis"] == 2580

    def test_gain_math_per_holding(self, portfolio):
        items = {i["ticker"]: i for i in views.holdings(portfolio)["items"]}
        assert items["AAPL"]["gain"] == 500 and items["AAPL"]["gain_pct"] == pytest.approx(0.3333, abs=1e-4)
        assert items["AAPL"]["avg_cost"] == 150
        assert items["MSFT"]["gain"] == -200 and items["MSFT"]["gain_pct"] == -0.2
        assert items["BTC"]["share"] == pytest.approx(5000 / 8301, abs=1e-4)

    def test_cash_and_missing_cost_never_count_as_gain(self, portfolio):
        got = views.holdings(portfolio)
        items = {i["ticker"]: i for i in got["items"]}
        assert items["USD"]["cash"] and items["USD"]["gain"] is None
        assert items["DOGE"]["cost_basis"] is None and items["DOGE"]["gain"] is None
        # The old card said value minus cost: $8,301 - $5,580, calling the
        # cash and the Dogecoin profit. Only holdings with a cost count.
        assert got["value"] == 8301 and got["cost_basis"] == 5580
        assert got["value_with_cost"] == 7901 and got["gain"] == 2321
        assert got["without_cost"] == 1

    def test_a_zero_cost_on_something_worth_money_is_missing_not_free(self, portfolio):
        _hold(portfolio, "rh-1", "s-msft", 2, 800, cost=0)
        items = {i["ticker"]: i for i in views.holdings(portfolio)["items"]}
        assert items["MSFT"]["cost_basis"] is None and items["MSFT"]["gain"] is None

    def test_nothing_held(self, conn):
        got = views.holdings(conn)
        assert got["items"] == [] and got["accounts"] == [] and got["gain"] is None


class TestOneHolding:
    def test_cost_gain_share_and_account(self, portfolio):
        got = views.holding(portfolio, "s-aapl", TODAY)
        assert got["security"]["ticker"] == "AAPL" and got["held"]
        assert got["quantity"] == 10 and got["value"] == 2000 and got["price"] == 200
        assert got["cost_basis"] == 1500 and got["avg_cost"] == 150 and got["complete_cost"]
        assert got["gain"] == 500 and got["share"] == pytest.approx(2000 / 8301, abs=1e-4)
        assert [p["account_name"] for p in got["positions"]] == ["Individual"]
        assert got["positions"][0]["institution"] == "Robinhood"

    def test_activity_newest_first_with_its_dividends(self, portfolio):
        _act(portfolio, "rh-1", "t1", "2025-01-28", "buy", "buy", "buy 5 shares of Apple for $150 each - PURCHASED",
             security="s-aapl", quantity=5, price=150, amount=750)
        _act(portfolio, "rh-1", "t2", "2025-10-01", "sell", "sell", "sell 1 share of Apple - SOLD",
             security="s-aapl", quantity=-1, price=210, amount=-210)
        # Robinhood's dividends come with no security; the name says which.
        _act(portfolio, "rh-1", "t3", "2026-02-12", "cash", "dividend",
             "Cash dividend of $2.60 from AAPL - DIV123", amount=-2.6)
        _act(portfolio, "rh-1", "t4", "2026-03-01", "cash", "dividend",
             "Cash dividend of $1.00 from MSFT - DIV124", amount=-1)
        _act(portfolio, "rh-1", "t5", "2026-04-01", "buy", "buy", "buy 1 share of Microsoft",
             security="s-msft", quantity=1, price=400, amount=400)
        portfolio.commit()
        got = views.holding(portfolio, "s-aapl", TODAY)
        assert [(a["date"], a["label"]) for a in got["activity"]] == [
            ("2026-02-12", "Dividend"), ("2025-10-01", "Sold"), ("2025-01-28", "Bought")]
        assert got["activity"][2]["quantity"] == 5 and got["activity"][2]["price"] == 150

    def test_a_ticker_inside_another_word_is_not_its_dividend(self, portfolio):
        _security(portfolio, "s-a2", "Agilent", "A", "equity")
        _act(portfolio, "rh-1", "t9", "2026-02-12", "cash", "dividend", "Cash dividend of $1 from AAPL - DIV9",
             amount=-1)
        portfolio.commit()
        assert views.holding(portfolio, "s-a", TODAY)["activity"] == []

    def test_robinhood_reaches_back_two_years_coinbase_all_of_it(self, portfolio):
        assert views.holding(portfolio, "s-aapl", TODAY, activity_days=730)["reach"] == [
            {"institution": "Robinhood", "since": (TODAY - timedelta(days=730)).isoformat()}]
        assert views.holding(portfolio, "coinbase:BTC", TODAY)["reach"] == []

    def test_missing_cost_is_none_not_zero(self, portfolio):
        got = views.holding(portfolio, "coinbase:DOGE", TODAY)
        assert got["cost_basis"] is None and got["avg_cost"] is None and got["gain"] is None
        assert not got["complete_cost"] and got["positions"][0]["institution"] == "Coinbase"

    def test_coinbase_words(self, portfolio):
        for i, (t, sub, q) in enumerate([("transfer", "staking_reward", 0.001), ("transfer", "send", -0.01),
                                         ("buy", "buy", 0.02), ("transfer", "send", 0.01)]):
            _act(portfolio, "cb-1", "c{}".format(i), "2024-0{}-01".format(i + 1), t, sub, "x",
                 security="coinbase:BTC", quantity=q)
        portfolio.commit()
        labels = [a["label"] for a in views.holding(portfolio, "coinbase:BTC", TODAY)["activity"]]
        assert labels == ["Received", "Bought", "Sent", "Staking reward"]

    def test_value_line_only_with_a_week_of_days(self, portfolio):
        assert views.holding(portfolio, "s-aapl", TODAY)["history"] == []
        for n in range(1, 7):
            _hold(portfolio, "rh-1", "s-aapl", 10, 2000 - n * 10, cost=1500,
                  day=(TODAY - timedelta(days=n)).isoformat())
        portfolio.commit()
        history = views.holding(portfolio, "s-aapl", TODAY)["history"]
        assert len(history) == 7 and history[-1] == {"day": "2026-11-06", "value": 2000}

    def test_unknown_security_is_not_found(self, portfolio):
        with pytest.raises(LookupError):
            views.holding(portfolio, "nope", TODAY)


class TestRoute:
    def test_detail_route_takes_a_coinbase_id(self, portfolio, monkeypatch):
        monkeypatch.setattr(routes, "_first_sync", lambda: None)
        app = FastAPI()
        app.include_router(routes.api_router, prefix="/api/money")
        client = TestClient(app)
        got = client.get("/api/money/holdings/coinbase%3ABTC")
        assert got.status_code == 200 and got.json()["security"]["ticker"] == "BTC"
        assert client.get("/api/money/holdings/nope").status_code == 404
        assert len(client.get("/api/money/holdings").json()["items"]) == 7
