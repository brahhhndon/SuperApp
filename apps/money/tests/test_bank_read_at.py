"""A balance is dated by when Plaid last read the bank, not by when Money asked; a refusal keeps Plaid's
reference number; a connection that no longer exists says so (the Dec 28 2026 Plaid review, gaps 2 to 4).
Plaid's answers here are made up after its docs: nothing in this file has met Plaid."""

from __future__ import annotations

import logging
from datetime import date

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import freshness, insights, plaid, routes, safe, signals, store, sync, vault
from apps.money.tests.conftest import add_login, plaid_account
from server import needs_push

TODAY = date(2026, 12, 20)
READ, ASKED = "2026-12-12T17:00:00Z", "2026-12-20T17:00:00Z"
GONE = {"error_type": "ITEM_ERROR", "error_code": "ITEM_NOT_FOUND", "error_message": "made up", "request_id": "ref-gone"}


@pytest.fixture(autouse=True)
def stopped(monkeypatch):
    class Day(date):
        @classmethod
        def today(cls):
            return TODAY

    monkeypatch.setattr(routes, "date", Day)
    monkeypatch.setattr(store, "now", lambda: ASKED)


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(routes.api_router, prefix="/api/money")
    return TestClient(app)


def _bank(conn, kind="bank"):
    login = add_login(conn, "Fabrikam", kind)
    conn.execute("UPDATE logins SET synced_at = ? WHERE id = ?", (ASKED, login))
    conn.commit()
    return login


def _login(conn, login):
    return conn.execute("SELECT * FROM logins WHERE id = ?", (login,)).fetchone()


def _plaid(item=None, **answers):
    """`item`: /item/get's whole answer, or a Response. `answers` by the path's last words."""
    def handler(request):
        path = request.url.path
        if path == "/item/get":
            return item if isinstance(item, httpx.Response) else httpx.Response(200, json=item or {"item": {}})
        for end, answer in answers.items():
            if path.replace("/", "_").endswith(end):
                return answer
        if path == "/transactions/sync":
            return httpx.Response(200, json={
                "added": [], "modified": [], "removed": [], "next_cursor": "c2", "has_more": False,
                "accounts": [plaid_account("chk", "depository", "checking", 100, 90, "Everyday")]})
        if path == "/investments/holdings/get":
            return httpx.Response(200, json={
                "accounts": [plaid_account("brk", "investment", "brokerage", 500, None, "Brokerage")],
                "holdings": [], "securities": []})
        if path == "/investments/transactions/get":
            return httpx.Response(200, json={"investment_transactions": [], "securities": [],
                                             "total_investment_transactions": 0})
        return httpx.Response(200, json={"accounts": [], "liabilities": {}})
    return plaid.Client(plaid.Config("cid", "secret", "sandbox"), transport=httpx.MockTransport(handler))


def _status(**products):
    return {"item": {}, "status": {k: {"last_successful_update": v} for k, v in products.items()}}


def _balance_at(conn, account="chk"):
    return conn.execute("SELECT balance_at FROM accounts WHERE id = ?", (account,)).fetchone()[0]


# ── Gap 2: when the bank was read ─────────────────────────────────────────────

def test_a_balance_has_the_day_the_bank_was_read(client, conn):
    login = _bank(conn)
    assert sync.sync_transactions(conn, _login(conn, login), _plaid(_status(transactions="2026-12-12T17:00:00.291Z")),
                                  claude=False)["ok"]
    row = _login(conn, login)
    assert (row["read_at"], row["synced_at"], _balance_at(conn)) == (READ, ASKED, READ)
    # Plaid can't reach the bank and says nothing is wrong: every screen that dates it says so.
    said = client.get("/api/money/status").json()
    assert said["behind"] == [{"name": "Fabrikam", "since": READ}] and said["synced_at"] == READ
    assert safe.compute(conn, TODAY)["checking"][0]["as_of"] == READ
    assert insights._stale(conn, insights.datetime.fromisoformat("2026-12-20T17:00:00+00:00")) == ["Fabrikam"]


def test_the_daily_run_dates_statements_and_holdings_each_by_its_own_reading(conn):
    bank = _bank(conn)
    card = httpx.Response(200, json={"accounts": [plaid_account("card", "credit", "credit card", 40, None, "Card")],
                                     "liabilities": {}})
    answer = _status(transactions=READ, investments="2026-12-18T02:00:00Z")
    assert sync.sync_daily(conn, _login(conn, bank), _plaid(answer, liabilities_get=card), TODAY)["ok"]
    assert _balance_at(conn, "card") == READ
    brokerage = _bank(conn, "investments")
    assert sync.sync_daily(conn, _login(conn, brokerage), _plaid(answer), TODAY)["ok"]
    assert _balance_at(conn, "brk") == _login(conn, brokerage)["read_at"] == "2026-12-18T02:00:00Z"


@pytest.mark.parametrize("item", [{"item": {}}, {"item": {}, "status": None}, _status(transactions=None),
                                  _status(transactions="soon")])
def test_where_plaid_does_not_say_it_is_when_money_asked(conn, item):
    login = _bank(conn)
    conn.execute("UPDATE logins SET read_at = ? WHERE id = ?", (READ, login))
    assert sync.sync_transactions(conn, _login(conn, login), _plaid(item), claude=False)["ok"]
    assert (_balance_at(conn), _login(conn, login)["read_at"]) == (ASKED, None)


def test_when_plaid_could_not_be_asked_the_old_date_stays(conn):
    login = _bank(conn)
    sync.sync_transactions(conn, _login(conn, login), _plaid(_status(transactions=READ)), claude=False)
    down = httpx.Response(500, json={"error_type": "API_ERROR", "error_code": "INTERNAL_SERVER_ERROR"})
    assert sync.sync_transactions(conn, _login(conn, login), _plaid(down), claude=False)["ok"]
    assert (_balance_at(conn), _login(conn, login)["read_at"]) == (READ, READ)


def test_the_time_is_kept_as_money_writes_it_and_never_in_the_future():
    at = lambda v, product="transactions": plaid.last_read(_status(**v), product)  # noqa: E731
    assert at({"transactions": "2026-12-12T12:00:00-05:00"}) == READ
    assert at({"transactions": "2026-12-12T17:00:00"}) == READ
    assert at({"transactions": "2999-01-01T00:00:00Z"}) < "2999"
    assert at({"transactions": READ}, "investments") == READ          # the other product's, when that is all
    assert at({}) is None


def test_a_brokerage_is_read_on_market_days():
    friday = "2026-12-18T17:00:00Z"
    assert freshness.since("ok", friday, date(2026, 12, 21), market=True) is None       # Monday
    assert freshness.since("ok", friday, date(2026, 12, 21)) == friday                  # a bank is read daily
    assert freshness.since("ok", friday, date(2026, 12, 22), market=True) == friday
    assert freshness.since("reconnect", friday, date(2026, 12, 21), market=True) == friday


# ── Gap 3: Plaid's reference number ───────────────────────────────────────────

def test_a_refusal_keeps_the_reference_number_and_no_secret(conn, caplog):
    login = _bank(conn)
    refused = httpx.Response(400, json={"error_type": "INVALID_REQUEST", "error_code": "INVALID_FIELD",
                                        "error_message": "x" * 400, "request_id": "ref-7"})
    with caplog.at_level(logging.WARNING):
        assert not sync.sync_transactions(conn, _login(conn, login), _plaid(None, transactions_sync=refused),
                                          claude=False)["ok"]
    kept = conn.execute("SELECT message FROM sync_runs ORDER BY id DESC LIMIT 1").fetchone()[0]
    for said in (kept, _login(conn, login)["status_detail"], caplog.text):
        assert "(Plaid reference ref-7)" in said and "secret" not in said
    assert "/transactions/sync: INVALID_FIELD" in caplog.text


def test_a_sign_in_keeps_its_plain_words_and_the_run_the_number(conn):
    login = _bank(conn)
    out = {"item": {"error": {"error_type": "ITEM_ERROR", "error_code": "ITEM_LOGIN_REQUIRED"}}, "request_id": "ref-8"}
    sync.sync_daily(conn, _login(conn, login), _plaid(out), TODAY)
    assert _login(conn, login)["status_detail"] == "Fabrikam needs you to sign in again"
    assert conn.execute("SELECT message FROM sync_runs ORDER BY id DESC LIMIT 1").fetchone()[0] \
        == "Fabrikam needs you to sign in again (Plaid reference ref-8)"


# ── Gap 4: a connection that no longer exists ─────────────────────────────────

@pytest.mark.parametrize("item", [httpx.Response(400, json=GONE), {"item": {"error": GONE}}])
@pytest.mark.parametrize("job", ["daily", "transactions"])
def test_a_connection_that_is_gone_says_so_in_plain_words(client, conn, item, job):
    login = _bank(conn)
    run = {"daily": lambda p: sync.sync_daily(conn, _login(conn, login), p, TODAY),
           "transactions": lambda p: sync.sync_transactions(conn, _login(conn, login), p, claude=False)}[job]
    assert not run(_plaid(item))["ok"]
    row = _login(conn, login)
    assert row["status"] == "error" and row["daily_at"] is None
    assert row["status_detail"] == ("Fabrikam is no longer connected at Plaid. In Settings, disconnect it, "
                                    "then connect it again. Its history stays.")
    assert client.get("/api/money/status").json()["logins"][0]["gone"] is True
    item = signals.reconnects(conn, TODAY)[0]
    assert item["title"] == "Fabrikam is no longer connected"
    assert item["actions"][0]["href"] == "/money#settings"
    kind = needs_push.kind_of(item)[1]
    assert kind in needs_push.WORDS and kind in needs_push.MONEY_GROUPS


def test_a_later_failure_or_a_good_sync_is_no_longer_gone(client, conn):
    login = _bank(conn)
    gone = lambda: client.get("/api/money/status").json()["logins"][0]["gone"]  # noqa: E731
    sync.sync_transactions(conn, _login(conn, login), _plaid(httpx.Response(400, json=GONE)), claude=False)
    assert gone()
    sync.sync_transactions(conn, _login(conn, login), _plaid(), claude=False)
    assert not gone()
    down = httpx.Response(500, json={"error_type": "API_ERROR", "error_code": "INTERNAL_SERVER_ERROR"})
    sync.sync_transactions(conn, _login(conn, login), _plaid(None, transactions_sync=down), claude=False)
    assert _login(conn, login)["status"] == "error" and not gone()


def test_signing_in_to_one_that_is_gone_says_what_works_instead(client, conn, monkeypatch):
    login = _bank(conn)
    monkeypatch.setattr(vault, "open_", lambda token, item_id: "access-x")
    refused = httpx.Response(400, json=GONE)
    monkeypatch.setattr(routes, "_plaid", lambda: _plaid(refused, link_token_create=refused))
    answer = client.post("/api/money/link/token", json={"login_id": login})
    assert answer.status_code == 409 and "disconnect it, then connect it again" in answer.json()["detail"]
    # Connecting the same bank a second time meets the one that is gone, and says the same of it.
    said = routes._already_connected(conn, _login(conn, login), _plaid(refused))
    assert said.detail.startswith("Fabrikam is no longer connected at Plaid") and _login(conn, login)["gone"]
