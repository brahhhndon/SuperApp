"""Coinbase with a view-only key, against a MockTransport shaped like
Coinbase's reference (field names from docs.cdp.coinbase.com, 2026-11-05).

A real ECDSA key is made per test, so the JWT each request carries is checked
with the matching public key: what Coinbase would verify, it verifies here.
"""

from __future__ import annotations

import base64
import json
from typing import Any, Dict, List
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import coinbase, routes, sync, vault, views
from apps.money.tests.conftest import add_account, add_login

NAME = "organizations/org-1/apiKeys/key-1"
PORTFOLIO = "3a5b1d2c-0000-4000-8000-000000000001"
BTC_WALLET = "11111111-0000-4000-8000-000000000001"
USD_WALLET = "22222222-0000-4000-8000-000000000002"
ETH_WALLET = "33333333-0000-4000-8000-000000000003"
DOGE_WALLET = "44444444-0000-4000-8000-000000000004"


def _pem(private) -> str:
    return private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                 serialization.NoEncryption()).decode()


@pytest.fixture
def ec_key():
    return ec.generate_private_key(ec.SECP256R1())


def _tx(id_: str, type_: str, amount: str, code: str, usd: str, day: str, status: str = "completed",
        **extra) -> Dict[str, Any]:
    return dict({"id": id_, "type": type_, "status": status, "amount": {"amount": amount, "currency": code},
                 "native_amount": {"amount": usd, "currency": "USD"}, "created_at": day + "T15:00:00Z",
                 "resource": "transaction"}, **extra)


class FakeCoinbase:
    """Answers the five GETs Money makes, and remembers what was asked."""

    def __init__(self, public_key) -> None:
        self.public_key = public_key
        self.perms = {"can_view": True, "can_trade": False, "can_transfer": False,
                      "portfolio_uuid": PORTFOLIO, "portfolio_type": "DEFAULT"}
        self.paths: List[str] = []
        self.status = 200
        self.wallets = [
            {"id": BTC_WALLET, "name": "BTC Wallet", "primary": True, "type": "wallet",
             "currency": {"code": "BTC", "name": "Bitcoin", "type": "crypto"},
             "balance": {"amount": "0.05", "currency": "BTC"}, "updated_at": "2026-11-04T10:00:00Z"},
            {"id": USD_WALLET, "name": "Cash (USD)", "primary": False, "type": "fiat",
             "currency": {"code": "USD", "name": "US Dollar", "type": "fiat"},
             "balance": {"amount": "120.00", "currency": "USD"}, "updated_at": "2026-11-04T10:00:00Z"},
            {"id": ETH_WALLET, "name": "ETH Wallet", "primary": False, "type": "wallet",
             "currency": {"code": "ETH", "name": "Ethereum", "type": "crypto"},
             "balance": {"amount": "1.5", "currency": "ETH"}, "updated_at": "2026-11-01T10:00:00Z"},
            {"id": DOGE_WALLET, "name": "DOGE Wallet", "primary": False, "type": "wallet",
             "currency": {"code": "DOGE", "name": "Dogecoin", "type": "crypto"},
             "balance": {"amount": "0", "currency": "DOGE"}, "updated_at": "2024-01-01T00:00:00Z"},
        ]
        self.history = {
            BTC_WALLET: [
                _tx("t-btc-buy", "buy", "0.05", "BTC", "3500.00", "2026-11-04"),
                _tx("t-btc-pending", "send", "-0.001", "BTC", "-70.00", "2026-11-04", status="pending"),
                _tx("t-btc-cancel", "buy", "0.01", "BTC", "700.00", "2026-11-03", status="canceled"),
            ],
            USD_WALLET: [
                # The dollar side of the BTC buy: Coinbase lists it in both wallets.
                _tx("t-usd-buy", "buy", "-3500.00", "USD", "-3500.00", "2026-11-04"),
                _tx("t-usd-in", "fiat_deposit", "3620.00", "USD", "3620.00", "2026-11-02"),
            ],
            ETH_WALLET: [
                _tx("t-eth-fill", "advanced_trade_fill", "1.5", "ETH", "4800.00", "2026-10-30",
                    advanced_trade_fill={"fill_price": "3200", "product_id": "ETH-USD", "order_id": "o1",
                                         "commission": "9.60", "order_side": "BUY"}),
                _tx("t-eth-reward", "earn_payout", "0.001", "ETH", "3.20", "2026-10-31"),
            ],
            DOGE_WALLET: [],
        }

    def breakdown(self) -> Dict[str, Any]:
        return {"breakdown": {
            "portfolio": {"name": "Default", "uuid": PORTFOLIO, "type": "DEFAULT", "deleted": False},
            "portfolio_balances": {"total_balance": {"value": "8420.50", "currency": "USD"}},
            "spot_positions": [
                {"asset": "BTC", "account_uuid": BTC_WALLET, "total_balance_fiat": 3400.0,
                 "total_balance_crypto": 0.05, "cost_basis": {"value": "3500.00", "currency": "USD"},
                 "is_cash": False},
                {"asset": "ETH", "account_uuid": ETH_WALLET, "total_balance_fiat": 4900.5,
                 "total_balance_crypto": 1.5, "cost_basis": {"value": "4809.60", "currency": "USD"},
                 "is_cash": False},
                {"asset": "USD", "account_uuid": USD_WALLET, "total_balance_fiat": 120.0,
                 "total_balance_crypto": 120.0, "is_cash": True},
                {"asset": "DOGE", "account_uuid": DOGE_WALLET, "total_balance_fiat": 0.0,
                 "total_balance_crypto": 0.0, "is_cash": False},
            ],
        }}

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.method == "GET", "Money only reads"
        path = request.url.path
        self.paths.append(path)
        # The JWT: signed by the key, for exactly this request, two minutes long.
        token = request.headers["Authorization"].split(" ", 1)[1]
        header = jwt.get_unverified_header(token)
        claims = jwt.decode(token, self.public_key, algorithms=["ES256"], options={"verify_nbf": False})
        assert header["kid"] == NAME and header["nonce"] and header["alg"] == "ES256"
        assert claims["sub"] == NAME and claims["iss"] == "cdp"
        assert claims["uri"] == "GET api.coinbase.com" + path
        assert claims["exp"] - claims["nbf"] == 120
        if self.status != 200:
            return httpx.Response(self.status, json={"errors": [{"id": "unauthorized", "message": "invalid key"}]})
        if path == "/api/v3/brokerage/key_permissions":
            return httpx.Response(200, json=self.perms)
        if path == "/api/v3/brokerage/portfolios/" + PORTFOLIO:
            assert parse_qs(urlsplit(str(request.url)).query) == {"currency": ["USD"]}
            return httpx.Response(200, json=self.breakdown())
        if path == "/v2/accounts":
            # Two pages, joined by next_uri as Coinbase does.
            after = parse_qs(urlsplit(str(request.url)).query).get("starting_after")
            if not after:
                return httpx.Response(200, json={"pagination": {"next_uri": "/v2/accounts?limit=100&starting_after="
                                                                + USD_WALLET}, "data": self.wallets[:2]})
            return httpx.Response(200, json={"pagination": {"next_uri": None}, "data": self.wallets[2:]})
        for wid, txs in self.history.items():
            if path == "/v2/accounts/{}/transactions".format(wid):
                return httpx.Response(200, json={"pagination": {"next_uri": None}, "data": txs})
        return httpx.Response(404, json={"errors": [{"id": "not_found", "message": "no " + path}]})


@pytest.fixture
def fake(ec_key):
    return FakeCoinbase(ec_key.public_key())


@pytest.fixture
def transport(fake, monkeypatch):
    t = httpx.MockTransport(fake.handler)
    real = coinbase.Client

    class Wired(real):
        def __init__(self, key, transport=None):
            super().__init__(key, transport=transport or t)

    monkeypatch.setattr(coinbase, "Client", Wired)
    return t


def _connect(conn, ec_key) -> int:
    login_id = coinbase.connect(conn, NAME, _pem(ec_key))
    conn.commit()
    return login_id


class TestKey:
    def test_newlines_pasted_as_backslash_n_are_read(self, ec_key):
        one_line = _pem(ec_key).strip().replace("\n", "\\n")
        key = coinbase.Key.parse(NAME, one_line)
        assert key.private_key.startswith("-----BEGIN EC PRIVATE KEY-----\n")

    def test_the_downloaded_file_pasted_whole_is_read(self, ec_key):
        blob = json.dumps({"name": NAME, "privateKey": _pem(ec_key)})
        assert coinbase.Key.parse("", blob).name == NAME

    def test_something_else_pasted_is_not_called_ed25519(self):
        with pytest.raises(ValueError) as exc:
            coinbase.Key.parse(NAME, NAME)
        assert "Ed25519" not in str(exc.value) and "BEGIN EC PRIVATE KEY" in str(exc.value)

    def test_an_ed25519_key_says_to_make_an_ecdsa_one(self):
        raw = ed25519.Ed25519PrivateKey.generate().private_bytes(
            serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
        with pytest.raises(ValueError) as exc:
            coinbase.Key.parse(NAME, base64.b64encode(raw + raw).decode())
        assert "ECDSA" in str(exc.value)

    def test_a_pem_that_is_not_p256_is_refused(self):
        pem = ec.generate_private_key(ec.SECP384R1()).private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption()).decode()
        with pytest.raises(ValueError, match="ECDSA"):
            coinbase.Key.parse(NAME, pem)

    @pytest.mark.parametrize("name", ["", "has spaces in it", "short"])
    def test_a_wrong_name_says_what_it_looks_like(self, ec_key, name):
        with pytest.raises(ValueError):
            coinbase.Key.parse(name, _pem(ec_key))

    def test_a_cut_off_key_says_so(self):
        with pytest.raises(ValueError, match="BEGIN"):
            coinbase.Key.parse(NAME, "-----BEGIN EC PRIVATE KEY-----\nMHcCAQEE\n")

    def test_the_private_key_never_shows(self, ec_key):
        key = coinbase.Key.parse(NAME, _pem(ec_key))
        assert "PRIVATE" not in repr(key)


class TestConnect:
    def test_a_view_only_key_is_kept_sealed(self, conn, ec_key, fake, transport):
        login_id = _connect(conn, ec_key)
        row = conn.execute("SELECT * FROM logins WHERE id = ?", (login_id,)).fetchone()
        assert (row["source"], row["kind"], row["institution_name"]) == ("coinbase", "investments", "Coinbase")
        assert row["item_id"] == "coinbase:" + PORTFOLIO
        assert b"PRIVATE KEY" not in bytes(row["token"])
        assert coinbase.Key.loads(vault.open_(row["token"], row["item_id"])).name == NAME
        assert fake.paths == ["/api/v3/brokerage/key_permissions"]

    @pytest.mark.parametrize("flag,words", [("can_trade", "trade"), ("can_transfer", "move money")])
    def test_a_key_that_can_do_more_than_look_is_refused(self, conn, ec_key, fake, transport, flag, words):
        fake.perms[flag] = True
        with pytest.raises(ValueError) as exc:
            coinbase.connect(conn, NAME, _pem(ec_key))
        assert words in str(exc.value) and "only View" in str(exc.value)
        assert conn.execute("SELECT COUNT(*) FROM logins").fetchone()[0] == 0

    def test_a_key_coinbase_refuses_says_so(self, conn, ec_key, fake, transport):
        fake.status = 401
        with pytest.raises(coinbase.CoinbaseError) as exc:
            coinbase.connect(conn, NAME, _pem(ec_key))
        assert exc.value.needs_key and "didn't accept" in str(exc.value)

    def test_a_new_key_for_the_same_portfolio_replaces_the_old(self, conn, ec_key, fake, transport):
        first = _connect(conn, ec_key)
        conn.execute("UPDATE logins SET status = 'reconnect', status_detail = 'old key' WHERE id = ?", (first,))
        second_key = ec.generate_private_key(ec.SECP256R1())
        fake.public_key = second_key.public_key()
        assert _connect(conn, second_key) == first
        row = conn.execute("SELECT status, status_detail FROM logins WHERE id = ?", (first,)).fetchone()
        assert tuple(row) == ("ok", "")
        assert conn.execute("SELECT COUNT(*) FROM logins").fetchone()[0] == 1


class TestSync:
    def _sync(self, conn, login_id, day="2026-11-05"):
        from datetime import date

        login = conn.execute("SELECT * FROM logins WHERE id = ?", (login_id,)).fetchone()
        return sync.sync_coinbase(conn, login, date.fromisoformat(day))

    def test_balance_holdings_and_activity_arrive(self, conn, ec_key, fake, transport):
        login_id = _connect(conn, ec_key)
        out = self._sync(conn, login_id)
        assert out["ok"], out
        acct = conn.execute("SELECT * FROM accounts WHERE id = ?", ("coinbase:" + PORTFOLIO,)).fetchone()
        assert (acct["name"], acct["role"], acct["current"]) == ("Coinbase", "investment", 8420.5)
        assert views.net_worth(conn)["invested"] == 8420.5

        held = {h["ticker"]: h for h in views.holdings(conn)["items"]}
        assert set(held) == {"BTC", "ETH", "USD"}           # an empty DOGE wallet isn't a holding
        assert held["BTC"]["name"] == "Bitcoin" and held["BTC"]["type"] == "cryptocurrency"
        assert (held["ETH"]["quantity"], held["ETH"]["value"], held["ETH"]["cost_basis"]) == (1.5, 4900.5, 4809.6)
        assert held["ETH"]["price"] == pytest.approx(3267.0)
        assert held["USD"]["type"] == "cash" and held["USD"]["cost_basis"] is None
        assert views.holdings(conn)["day"] == "2026-11-05"

        rows = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM investment_activity")}
        assert set(rows) == {"coinbase:t-btc-buy", "coinbase:t-btc-pending", "coinbase:t-usd-in",
                             "coinbase:t-eth-fill", "coinbase:t-eth-reward"}
        buy = rows["coinbase:t-btc-buy"]
        assert (buy["name"], buy["type"], buy["subtype"], buy["quantity"], buy["amount"]) == \
            ("Bought Bitcoin", "buy", "buy", 0.05, 3500.0)
        assert buy["security_id"] == "coinbase:BTC" and buy["price"] == pytest.approx(70000.0)
        assert rows["coinbase:t-btc-pending"]["name"] == "Sent Bitcoin"
        assert rows["coinbase:t-btc-pending"]["type"] == "transfer"
        cash = rows["coinbase:t-usd-in"]
        assert (cash["name"], cash["type"], cash["amount"], cash["security_id"]) == \
            ("Moved in from the bank", "cash", -3620.0, None)
        fill = rows["coinbase:t-eth-fill"]
        assert (fill["name"], fill["type"], fill["fees"]) == ("Bought Ethereum", "buy", 9.6)
        assert rows["coinbase:t-eth-reward"]["name"] == "Ethereum reward"

        login = conn.execute("SELECT * FROM logins WHERE id = ?", (login_id,)).fetchone()
        assert login["status"] == "ok" and login["synced_at"]

    def test_only_changed_or_unsettled_wallets_are_read_again(self, conn, ec_key, fake, transport):
        login_id = _connect(conn, ec_key)
        self._sync(conn, login_id)
        fake.paths.clear()
        self._sync(conn, login_id)
        # The BTC wallet holds a pending send, so it's read again; the rest
        # haven't moved and aren't.
        reads = [p for p in fake.paths if p.endswith("/transactions")]
        assert reads == ["/v2/accounts/{}/transactions".format(BTC_WALLET)]

        # Coinbase cancels the send without moving the wallet's updated_at:
        # it still goes.
        fake.history[BTC_WALLET][1]["status"] = "canceled"
        self._sync(conn, login_id)
        assert conn.execute("SELECT 1 FROM investment_activity WHERE id = 'coinbase:t-btc-pending'").fetchone() is None

        # Settled now: nothing is read until a wallet moves.
        fake.paths.clear()
        self._sync(conn, login_id)
        assert not [p for p in fake.paths if p.endswith("/transactions")]
        fake.wallets[2]["updated_at"] = "2026-11-05T09:00:00Z"
        fake.paths.clear()
        self._sync(conn, login_id)
        assert [p for p in fake.paths if p.endswith("/transactions")] == \
            ["/v2/accounts/{}/transactions".format(ETH_WALLET)]

    def test_no_write_lock_is_held_while_coinbase_is_asked(self, conn, ec_key, fake, transport):
        """Another connection can write while every Coinbase request is made."""
        from apps.money import db

        login_id = _connect(conn, ec_key)
        other = db.connect()
        other.execute("PRAGMA busy_timeout = 0")
        real = fake.handler
        wrote = []

        def handler(request):
            other.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('cushion', ?)", (str(len(wrote)),))
            other.commit()                       # raises "database is locked" if the sync holds the lock
            wrote.append(request.url.path)
            return real(request)

        fake.handler = handler
        monkey = httpx.MockTransport(lambda r: fake.handler(r))
        login = conn.execute("SELECT * FROM logins WHERE id = ?", (login_id,)).fetchone()
        from datetime import date

        out = coinbase.sync(conn, login, date(2026, 11, 5), transport=monkey)
        conn.commit()
        other.close()
        assert out["ok"] and len(wrote) >= 6

    def test_activity_is_dated_in_new_york(self, monkeypatch):
        monkeypatch.setenv("TZ", "America/New_York")
        assert coinbase.local_day("2026-11-06T02:00:00Z") == "2026-11-05"
        assert coinbase.local_day("2026-11-06T15:00:00Z") == "2026-11-06"

    def test_a_coin_sold_out_today_leaves_todays_holdings(self, conn, ec_key, fake, transport):
        login_id = _connect(conn, ec_key)
        self._sync(conn, login_id)
        positions = fake.breakdown()["breakdown"]
        positions["spot_positions"] = [p for p in positions["spot_positions"] if p["asset"] != "ETH"]
        fake.breakdown = lambda: {"breakdown": positions}
        self._sync(conn, login_id)
        assert {h["ticker"] for h in views.holdings(conn)["items"]} == {"BTC", "USD"}

    def test_a_key_that_gained_trade_stops_before_reading_anything(self, conn, ec_key, fake, transport):
        login_id = _connect(conn, ec_key)
        fake.perms["can_trade"] = True
        fake.paths.clear()
        out = self._sync(conn, login_id)
        assert not out["ok"]
        assert fake.paths == ["/api/v3/brokerage/key_permissions"]
        login = conn.execute("SELECT status, status_detail FROM logins WHERE id = ?", (login_id,)).fetchone()
        assert login["status"] == "reconnect" and "only View" in login["status_detail"]

    def test_a_revoked_key_asks_for_a_new_one(self, conn, ec_key, fake, transport):
        from datetime import date

        from apps.money import signals

        login_id = _connect(conn, ec_key)
        fake.status = 401
        self._sync(conn, login_id)
        items = signals.reconnects(conn, date(2026, 11, 5))
        assert [i["title"] for i in items] == ["Coinbase needs a new key"]

    def test_coinbase_syncs_without_plaid(self, conn, ec_key, fake, transport, monkeypatch):
        for name in ("PLAID_CLIENT_ID", "PLAID_SECRET", "PLAID_ENV"):
            monkeypatch.delenv(name, raising=False)
        _connect(conn, ec_key)
        result = sync.run_all("daily")
        assert result["ok"] and result["logins"]["Coinbase"]["holdings"] == 3

    def test_a_plaid_login_beside_it_is_skipped_not_failed_without_plaid(self, conn, ec_key, fake, transport,
                                                                       monkeypatch):
        for name in ("PLAID_CLIENT_ID", "PLAID_SECRET", "PLAID_ENV"):
            monkeypatch.delenv(name, raising=False)
        add_login(conn, "Robinhood", kind="investments")
        _connect(conn, ec_key)
        result = sync.run_all("transactions")
        assert result["logins"]["Robinhood"] == {"ok": True, "skipped": "Plaid is not configured"}
        assert result["logins"]["Coinbase"]["ok"]


class TestHoldingsPerAccount:
    def test_a_failed_pull_elsewhere_does_not_hide_coinbase(self, conn):
        from apps.money import store

        rh = add_login(conn, "Robinhood", kind="investments")
        add_account(conn, rh, "rh-1", "investment", "brokerage", current=1000, name="Robinhood")
        cb = add_login(conn, "Coinbase", kind="investments")
        add_account(conn, cb, "cb-1", "investment", "crypto exchange", current=500, name="Coinbase")
        store.upsert_securities(conn, [{"security_id": "s-aapl", "name": "Apple", "ticker_symbol": "AAPL"},
                                       {"security_id": "s-btc", "name": "Bitcoin", "ticker_symbol": "BTC"}])
        store.upsert_holdings(conn, "2026-11-04", [{"account_id": "rh-1", "security_id": "s-aapl",
                                                    "quantity": 5, "institution_value": 1000}])
        store.upsert_holdings(conn, "2026-11-05", [{"account_id": "cb-1", "security_id": "s-btc",
                                                    "quantity": 0.01, "institution_value": 500}])
        got = views.holdings(conn)
        assert {i["ticker"] for i in got["items"]} == {"AAPL", "BTC"}
        assert got["value"] == 1500 and got["day"] == "2026-11-04"


class TestRoutes:
    @pytest.fixture
    def client(self, monkeypatch):
        monkeypatch.setattr(routes, "_first_sync", lambda: None)
        app = FastAPI()
        app.include_router(routes.api_router, prefix="/api/money")
        return TestClient(app)

    def test_connect_and_status(self, client, ec_key, fake, transport):
        r = client.post("/api/money/coinbase", json={"name": NAME, "private_key": _pem(ec_key)})
        assert r.status_code == 200, r.text
        logins = client.get("/api/money/status").json()["logins"]
        assert [(l["institution_name"], l["source"]) for l in logins] == [("Coinbase", "coinbase")]

    def test_a_trading_key_is_a_400_that_says_why(self, client, ec_key, fake, transport):
        fake.perms["can_transfer"] = True
        r = client.post("/api/money/coinbase", json={"name": NAME, "private_key": _pem(ec_key)})
        assert r.status_code == 400 and "move money" in r.json()["detail"]

    def test_coinbase_unreachable_is_a_502(self, client, ec_key, fake, transport):
        fake.status = 503
        r = client.post("/api/money/coinbase", json={"name": NAME, "private_key": _pem(ec_key)})
        assert r.status_code == 502

    def test_the_key_never_comes_back(self, client, ec_key, fake, transport):
        client.post("/api/money/coinbase", json={"name": NAME, "private_key": _pem(ec_key)})
        pem_body = _pem(ec_key).splitlines()[1]
        for path in ("/status", "/overview", "/settings"):
            assert pem_body not in client.get("/api/money" + path).text

    def test_disconnecting_never_calls_plaid(self, client, conn, ec_key, fake, transport, monkeypatch):
        login_id = client.post("/api/money/coinbase", json={"name": NAME, "private_key": _pem(ec_key)}).json()["login_id"]
        monkeypatch.setattr(routes, "_plaid", lambda: (_ for _ in ()).throw(AssertionError("called Plaid")))
        assert client.delete("/api/money/logins/{}".format(login_id)).status_code == 200
        row = conn.execute("SELECT status, token FROM logins WHERE id = ?", (login_id,)).fetchone()
        assert row["status"] == "removed" and bytes(row["token"]) == b""

    def test_sign_in_again_is_not_offered_for_coinbase(self, client, ec_key, fake, transport, monkeypatch):
        monkeypatch.setenv("PLAID_CLIENT_ID", "cid")
        monkeypatch.setenv("PLAID_SECRET", "s")
        monkeypatch.setenv("PLAID_ENV", "sandbox")
        login_id = client.post("/api/money/coinbase", json={"name": NAME, "private_key": _pem(ec_key)}).json()["login_id"]
        r = client.post("/api/money/link/token", json={"login_id": login_id})
        assert r.status_code == 400 and "new key" in r.json()["detail"]
