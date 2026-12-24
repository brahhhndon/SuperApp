"""Investments, version 2 (roadmap X12): allocation, day change, income by
month, realized against unrealized, and the portfolio against the S&P 500,
with Finnhub's quotes kept by the daily job (market.py, mocked: no test
reaches the network)."""

from __future__ import annotations

import json
from datetime import date, datetime, timezone

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import market, portfolio, routes, store, sync

from .conftest import add_account, add_login

TODAY = date(2026, 11, 7)


def _security(conn, sid, name, ticker, type_):
    store.upsert_securities(conn, [{"security_id": sid, "name": name, "ticker_symbol": ticker, "type": type_}])


def _hold(conn, account, sid, quantity, value, cost=None, day="2026-11-07", price=None):
    store.upsert_holdings(conn, day, [{"account_id": account, "security_id": sid, "quantity": quantity,
                                       "institution_price": price if price is not None else
                                       (value / quantity if quantity else None),
                                       "institution_value": value, "cost_basis": cost}])


def _act(conn, account, id_, date_, type_, subtype, name="", security=None, quantity=None, price=None,
         amount=None):
    store.upsert_activity(conn, [{"investment_transaction_id": id_, "account_id": account, "security_id": security,
                                  "date": date_, "name": name, "type": type_, "subtype": subtype,
                                  "quantity": quantity, "price": price, "amount": amount}])


def _quote(conn, symbol, day, price, change=None, pct=None, t=None):
    conn.execute("INSERT INTO market_quotes (symbol, day, price, change, change_pct, prev_close, quote_time, "
                 "fetched_at) VALUES (?,?,?,?,?,?,?,?)", (symbol, day, price, change, pct, None, t, "x"))


@pytest.fixture
def world(conn):
    rh = add_login(conn, "Robinhood", kind="investments")
    add_account(conn, rh, "rh-1", "investment", "brokerage", current=0, name="Individual")
    cb = add_login(conn, "Coinbase", kind="investments")
    conn.execute("UPDATE logins SET source = 'coinbase' WHERE id = ?", (cb,))
    add_account(conn, cb, "cb-1", "investment", "crypto exchange", current=0, name="Coinbase")
    _security(conn, "s-aapl", "Apple", "AAPL", "equity")
    _security(conn, "s-voo", "Vanguard S&P 500", "VOO", "etf")
    _security(conn, "s-cash", "U S Dollar", "USD", "cash")
    _security(conn, "coinbase:BTC", "Bitcoin", "BTC", "cryptocurrency")
    _security(conn, "coinbase:USDC", "USD Coin", "USDC", "cryptocurrency")
    _hold(conn, "rh-1", "s-aapl", 10, 2000, cost=1500)
    _hold(conn, "rh-1", "s-voo", 2, 1000, cost=900)
    _hold(conn, "rh-1", "s-cash", 500, 500)
    _hold(conn, "cb-1", "coinbase:BTC", 0.05, 5000, cost=3000)
    _hold(conn, "cb-1", "coinbase:USDC", 1500, 1500, cost=1500)
    conn.commit()
    return conn


def _http(conn):
    app = FastAPI()
    app.include_router(routes.api_router, prefix="/api/money")
    return TestClient(app)


class TestAllocation:
    def test_by_type_counts_a_stablecoin_as_cash(self, world):
        got = portfolio.allocation(portfolio._latest(world))
        by = {r["id"]: r for r in got["by_type"]}
        assert got["value"] == 10000
        # USD 500 + USDC 1500: the dollar coin is cash, not crypto.
        assert by["cash"]["value"] == 2000 and by["cash"]["count"] == 2 and by["cash"]["label"] == "Cash"
        assert by["crypto"]["value"] == 5000 and by["crypto"]["share"] == 0.5
        assert by["stock"]["value"] == 2000 and by["etf"]["value"] == 1000
        assert [r["id"] for r in got["by_type"]] == ["crypto", "stock", "cash", "etf"]

    def test_stocks_against_crypto_always_three_in_order(self, world):
        split = portfolio.allocation(portfolio._latest(world))["split"]
        assert [(s["id"], s["label"], s["value"], s["share"]) for s in split] == [
            ("market", "Stocks and funds", 3000, 0.3), ("crypto", "Crypto", 5000, 0.5), ("cash", "Cash", 2000, 0.2)]

    def test_by_account_and_the_largest_holding(self, world):
        got = portfolio.allocation(portfolio._latest(world))
        assert [(a["name"], a["value"], a["institution"]) for a in got["by_account"]] == [
            ("Coinbase", 6500, "Coinbase"), ("Individual", 3500, "Robinhood")]
        # Concentration: the largest holding that isn't cash.
        assert got["largest"]["ticker"] == "BTC" and got["largest"]["share"] == 0.5

    def test_kinds(self):
        assert portfolio.kind({"type": "cryptocurrency", "ticker": "usdt"}) == "cash"
        assert portfolio.kind({"type": "cryptocurrency", "ticker": "DAI"}) == "cash"
        assert portfolio.kind({"type": "cryptocurrency", "ticker": "ETH"}) == "crypto"
        assert portfolio.kind({"type": "mutual fund", "ticker": "VTSAX"}) == "fund"
        assert portfolio.kind({"type": "fixed income", "ticker": None}) == "other"

    def test_nothing_held(self, conn):
        got = portfolio.summary(conn, TODAY)
        assert got["allocation"]["by_type"] == [] and got["allocation"]["largest"] is None
        assert got["day_change"] is None and got["benchmark"] is None
        assert [s["value"] for s in got["allocation"]["split"]] == [0, 0, 0]


class TestDayChange:
    def test_a_quote_for_a_stock_a_reading_for_a_coin_nothing_for_cash(self, world):
        friday_close = int(datetime(2026, 11, 6, 21, 0, tzinfo=timezone.utc).timestamp())
        _quote(world, "AAPL", "2026-11-07", 200, change=4, pct=2.04, t=friday_close)
        _hold(world, "cb-1", "coinbase:BTC", 0.05, 4800, day="2026-11-06")      # was $96,000 a coin
        _hold(world, "cb-1", "coinbase:USDC", 1500, 1500, day="2026-11-06")
        world.commit()
        got = portfolio.day_change(world, portfolio._latest(world))
        items = {i["ticker"]: i for i in got["items"]}
        assert items["AAPL"]["change"] == 40 and items["AAPL"]["pct"] == 0.0204
        assert items["AAPL"]["source"] == "quote" and items["AAPL"]["since"] == "2026-11-06"
        assert items["BTC"]["change"] == 200 and items["BTC"]["source"] == "reading"
        assert items["BTC"]["pct"] == pytest.approx(0.0417, abs=1e-4)
        # Cash and the stablecoin never move; VOO has neither a quote nor a reading before.
        assert set(items) == {"AAPL", "BTC"}
        assert got["covered"] == 2 and got["of"] == 3
        assert got["change"] == 240
        assert got["pct"] == pytest.approx(240 / (7000 - 240), abs=1e-4)
        assert [i["ticker"] for i in got["items"]] == ["BTC", "AAPL"]          # biggest move first
        assert got["quote_day"] == "2026-11-06" and got["reading_since"] == "2026-11-06"

    def test_a_coins_quote_is_never_used_even_under_its_ticker(self, world):
        # "BTC" is also an ETF's ticker; a coin's change is from its readings.
        _quote(world, "BTC", "2026-11-07", 40, change=10, pct=33)
        world.commit()
        got = portfolio.day_change(world, portfolio._latest(world))
        assert got is None

    def test_a_split_is_not_a_crash(self, world):
        _hold(world, "rh-1", "s-voo", 1, 1000, day="2026-11-06")              # 1 at $1,000, now 2 at $500
        world.commit()
        assert portfolio.day_change(world, portfolio._latest(world)) is None


class TestIncome:
    def test_dividends_and_rewards_by_month_without_staking(self, world):
        _act(world, "rh-1", "d1", "2026-02-12", "cash", "dividend", "Cash dividend from AAPL", amount=-2.6)
        _act(world, "rh-1", "d2", "2026-02-20", "cash", "qualified dividend", "VOO dividend",
             security="s-voo", amount=-10)
        _act(world, "rh-1", "d3", "2025-10-15", "cash", "dividend", "too old", amount=-99)      # 13 months back
        _act(world, "cb-1", "r1", "2026-11-01", "cash", "earn_payout", "USDC reward",
             security="coinbase:USDC", quantity=5, amount=5)
        _act(world, "cb-1", "s1", "2026-11-02", "transfer", "staking_reward", "ETH staking",
             security="coinbase:BTC", quantity=0.0001, amount=9)                              # X13's
        _act(world, "rh-1", "b1", "2026-03-01", "buy", "buy", "buy", security="s-aapl", quantity=1, amount=200)
        world.commit()
        got = portfolio.income(world, TODAY)
        months = {m["month"]: m for m in got["months"]}
        assert len(got["months"]) == 12 and got["months"][0]["month"] == "2025-12"
        assert got["months"][-1]["month"] == "2026-11"
        assert months["2026-02"]["dividends"] == 12.6 and months["2026-02"]["rewards"] == 0
        assert months["2026-11"]["rewards"] == 5 and months["2026-11"]["dividends"] == 0
        assert got["dividends"] == 12.6 and got["rewards"] == 5 and got["total"] == 17.6


class TestRealized:
    def test_fifo_when_the_activity_explains_the_position(self, world):
        # Bought 5 then 5, sold 4, 6 held today: every unit arrived in the
        # window, so the activity alone says what each one cost.
        _hold(world, "rh-1", "s-aapl", 6, 1200, cost=900)
        _act(world, "rh-1", "b1", "2025-03-01", "buy", "buy", security="s-aapl", quantity=5, price=100, amount=500)
        _act(world, "rh-1", "b2", "2025-06-01", "buy", "buy", security="s-aapl", quantity=5, price=200, amount=1000)
        _act(world, "rh-1", "x1", "2026-04-01", "sell", "sell", security="s-aapl", quantity=-4, price=250,
             amount=-1000)
        world.commit()
        got = portfolio.realized(world, portfolio._latest(world), TODAY)
        sale = got["sales"][0]
        # First in, first out: 4 of the $100 lot.
        assert sale["cost"] == 400 and sale["proceeds"] == 1000 and sale["gain"] == 600 and sale["method"] == "fifo"
        assert got["this_year"]["gain"] == 600 and got["this_year"]["unknown"] == 0
        assert got["since"] == "2025-03-01"

    def test_unknown_cost_is_said_never_zero(self, world):
        # 10 held, a sale of 3 and no buys kept: 13 were there before the
        # window, at a cost the activity doesn't know, and no reading before.
        _act(world, "rh-1", "x1", "2026-01-10", "sell", "sell", security="s-aapl", quantity=-3, price=150,
             amount=-450)
        world.commit()
        got = portfolio.realized(world, portfolio._latest(world), TODAY)
        sale = got["sales"][0]
        assert sale["gain"] is None and sale["cost"] is None and sale["method"] is None
        assert got["this_year"] == {"gain": None, "sales": 1, "known": 0, "unknown": 1, "unknown_proceeds": 450,
                                    "sheltered": 0}

    def test_average_cost_from_the_reading_before_the_sale(self, world):
        _hold(world, "rh-1", "s-aapl", 13, 2600, cost=1300, day="2026-11-01")   # $100 a share then
        _act(world, "rh-1", "x1", "2026-11-03", "sell", "sell", security="s-aapl", quantity=-3, price=200,
             amount=-600)
        world.commit()
        sale = portfolio.realized(world, portfolio._latest(world), TODAY)["sales"][0]
        assert sale["cost"] == 300 and sale["gain"] == 300 and sale["method"] == "average"

    def test_a_coin_sent_in_has_no_known_cost(self, world):
        _hold(world, "cb-1", "coinbase:BTC", 0, 0)
        world.execute("DELETE FROM holdings WHERE security_id = 'coinbase:BTC'")
        _act(world, "cb-1", "c1", "2026-01-01", "transfer", "receive", security="coinbase:BTC", quantity=0.1,
             amount=9000)
        _act(world, "cb-1", "c2", "2026-02-01", "sell", "sell", security="coinbase:BTC", quantity=-0.1,
             amount=-10000)
        world.commit()
        sale = portfolio.realized(world, portfolio._latest(world), TODAY)["sales"][0]
        assert sale["gain"] is None and sale["proceeds"] == 10000

    def test_unrealized_is_the_existing_gain(self, world):
        got = portfolio.summary(world, TODAY)["unrealized"]
        # AAPL +500, VOO +100, BTC +2000, USDC 0: cash left out.
        assert got["gain"] == 2600 and got["cost_basis"] == 6900 and got["without_cost"] == 0


class TestBenchmark:
    def _days(self, world, prices):
        for day, (aapl, spy) in prices.items():
            _hold(world, "rh-1", "s-aapl", 10, aapl * 10, cost=1500, day=day)
            if spy is not None:
                _quote(world, "SPY", day, spy)
        world.commit()

    def test_both_indexed_to_100_from_the_first_day_with_both(self, conn):
        rh = add_login(conn, "Robinhood", kind="investments")
        add_account(conn, rh, "rh-1", "investment", "brokerage", current=0, name="Individual")
        _security(conn, "s-aapl", "Apple", "AAPL", "equity")
        self._days(conn, {"2026-11-03": (180, None), "2026-11-04": (200, 500), "2026-11-05": (210, 505),
                          "2026-11-06": (220, 510)})
        got = portfolio.benchmark(conn)
        assert got["since"] == "2026-11-04" and got["ready"] and got["symbol"] == "SPY"
        assert got["points"] == [
            {"day": "2026-11-04", "portfolio": 100.0, "spy": 100.0},
            {"day": "2026-11-05", "portfolio": 105.0, "spy": 101.0},
            {"day": "2026-11-06", "portfolio": 110.0, "spy": 102.0}]

    def test_money_moved_in_is_not_a_gain(self, conn):
        rh = add_login(conn, "Robinhood", kind="investments")
        add_account(conn, rh, "rh-1", "investment", "brokerage", current=0, name="Individual")
        _security(conn, "s-aapl", "Apple", "AAPL", "equity")
        _security(conn, "s-voo", "VOO", "VOO", "etf")
        self._days(conn, {"2026-11-04": (200, 500), "2026-11-05": (200, 500)})
        # $5,000 of VOO bought on the 5th: the value jumps, the return doesn't.
        _hold(conn, "rh-1", "s-voo", 10, 5000, day="2026-11-05")
        conn.commit()
        got = portfolio.benchmark(conn)
        assert [p["portfolio"] for p in got["points"]] == [100.0, 100.0]
        assert not got["ready"]

    def test_no_spy_kept_no_benchmark(self, world):
        assert portfolio.benchmark(world) is None


def _transport(seen, answers=None, status=200):
    def handle(request):
        seen.append(request)
        symbol = request.url.params.get("symbol")
        body = (answers or {}).get(symbol, {"c": 100.0, "d": 1.5, "dp": 1.52, "pc": 98.5, "t": 1762462800})
        return httpx.Response(status, json=body)
    return httpx.MockTransport(handle)


class TestFinnhub:
    def test_only_ticker_symbols_are_sent(self, world, monkeypatch):
        monkeypatch.setenv("FINNHUB_API_KEY", "k" * 40)
        seen = []
        got = market.fetch_daily(world, TODAY, transport=_transport(seen), sleep=lambda s: None)
        assert got["kept"] == 3 and got["ok"]
        assert [r.url.params.get("symbol") for r in seen] == ["SPY", "AAPL", "VOO"]
        for r in seen:
            assert r.method == "GET" and r.url.host == "finnhub.io" and r.url.path == "/api/v1/quote"
            # One parameter, the symbol: no quantity, value, account or key.
            assert dict(r.url.params) == {"symbol": r.url.params["symbol"]}
            assert r.content == b""
            assert r.headers["X-Finnhub-Token"] == "k" * 40
            assert "k" * 40 not in str(r.url)
        sent = " ".join(str(r.url) for r in seen)
        for private in ("2000", "Individual", "Robinhood", "Coinbase", "BTC", "USDC", "USD"):
            assert private not in sent.replace("api/v1", "")
        row = world.execute("SELECT * FROM market_quotes WHERE symbol = 'AAPL'").fetchone()
        assert (row["day"], row["price"], row["change"], row["change_pct"]) == ("2026-11-07", 100.0, 1.5, 1.52)

    def test_paced_and_asked_once_a_day(self, world, monkeypatch):
        monkeypatch.setenv("FINNHUB_API_KEY", "k" * 40)
        seen, waits = [], []
        market.fetch_daily(world, TODAY, transport=_transport(seen), sleep=waits.append)
        assert waits == [market.PACE_SECONDS] * 2
        again = market.fetch_daily(world, TODAY, transport=_transport(seen), sleep=waits.append)
        assert again == {"ok": True, "asked": 0, "kept": 0} and len(seen) == 3

    def test_no_key_asks_nothing_and_nothing_breaks(self, world, monkeypatch):
        monkeypatch.delenv("FINNHUB_API_KEY", raising=False)
        seen = []
        assert market.fetch_daily(world, TODAY, transport=_transport(seen))["skipped"]
        assert seen == []
        got = portfolio.summary(world, TODAY)
        assert got["benchmark"] is None and got["quotes"] is False
        assert got["allocation"]["value"] == 10000

    def test_a_refused_key_stops_the_run_without_saying_it(self, world, monkeypatch, caplog):
        monkeypatch.setenv("FINNHUB_API_KEY", "s" * 40)
        seen = []
        got = market.fetch_daily(world, TODAY, transport=_transport(seen, status=401), sleep=lambda s: None)
        assert not got["ok"] and len(seen) == 1 and "refused" in got["message"]
        assert "s" * 40 not in json.dumps(got) and "s" * 40 not in caplog.text

    def test_an_unknown_symbol_is_skipped(self, world, monkeypatch):
        monkeypatch.setenv("FINNHUB_API_KEY", "k" * 40)
        zeros = {"c": 0, "d": None, "dp": None, "pc": 0, "t": 0}
        got = market.fetch_daily(world, TODAY, transport=_transport([], {"VOO": zeros}), sleep=lambda s: None)
        assert got["kept"] == 2 and got["no_quote"] == ["VOO"]

    def test_a_bad_ticker_is_never_asked(self, world, monkeypatch):
        _security(world, "s-opt", "An option", "AAPL  261218C00200000", "equity")
        _hold(world, "rh-1", "s-opt", 1, 10)
        world.commit()
        assert "AAPL  261218C00200000" not in market.symbols(world)

    def test_the_daily_job_asks_after_the_holdings_and_survives_finnhub(self, world, monkeypatch):
        monkeypatch.setenv("FINNHUB_API_KEY", "k" * 40)

        def boom(conn, today=None, **kw):
            raise RuntimeError("Finnhub fell over")

        monkeypatch.setattr(market, "fetch_daily", boom)
        out = sync._market(world, TODAY)
        assert out["ok"] is False and "RuntimeError" in out["message"]


class TestRoute:
    def test_summary_route_is_not_taken_for_a_security(self, world):
        _quote(world, "SPY", "2026-11-07", 500)
        world.commit()
        response = _http(world).get("/api/money/holdings/summary?today=2026-11-07")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["allocation"]["value"] == 10000 and body["benchmark"]["since"] == "2026-11-07"
        assert len(body["income"]["months"]) == 12
