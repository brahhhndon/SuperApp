"""Choose accounts (#24, Schwab): Plaid's update mode with account selection.

Schwab joined as a bank and shared nothing; Reconnect could only sign it in
again, because the link token never asked for account selection or for
Investments consent. Plaid's update-mode docs: "update":
{"account_selection_enabled": true} to add or remove accounts, and
`additional_consented_products` (not `products`) for a new product; no public
token to exchange afterwards (plaid.com/docs/link/update-mode/). After the
person picks, the accounts the login now shares are imported at once, an
unticked one is hidden with its history kept, and a bank login that now shares
a brokerage account reads its holdings on the daily run.
"""

from __future__ import annotations

import json
from datetime import date

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import plaid, signals, sync, views
from apps.money.routes import api_router

from .conftest import add_account, add_login, plaid_account

TODAY = date(2026, 11, 14)


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def plaid_answers(monkeypatch):
    """Plaid in the sandbox, answering from `answers` by path; `sent` keeps each body."""
    monkeypatch.setenv("PLAID_CLIENT_ID", "cid")
    monkeypatch.setenv("PLAID_SECRET", "secret")
    monkeypatch.setenv("PLAID_ENV", "sandbox")
    state = {"answers": {"/link/token/create": {"link_token": "link-sandbox"}}, "sent": []}

    def handler(request):
        state["sent"].append((request.url.path, json.loads(request.content or b"{}")))
        answer = state["answers"].get(request.url.path)
        if isinstance(answer, httpx.Response):
            return answer
        return httpx.Response(200, json=answer if answer is not None else {})

    real = plaid.Client.__init__
    monkeypatch.setattr(plaid.Client, "__init__",
                        lambda self, config=None, transport=None: real(self, config, transport=httpx.MockTransport(handler)))
    monkeypatch.setattr("apps.money.routes._first_sync", lambda: None)
    return state


@pytest.fixture
def schwab(conn):
    login = add_login(conn, "Charles Schwab")
    conn.execute("UPDATE logins SET synced_at = '2026-11-06T10:00:00Z' WHERE id = ?", (login,))
    add_account(conn, login, "sch-chk", "depository", "checking", current=500, name="Schwab checking")
    add_account(conn, login, "sch-old", "depository", "savings", current=20, name="Old savings")
    conn.commit()
    return login


def _sent(state, path):
    return [body for p, body in state["sent"] if p == path]


class TestTheLinkToken:
    def test_choose_accounts_asks_plaid_for_account_selection_and_investments_consent(self, client, schwab,
                                                                                      plaid_answers):
        # Schwab offers Investments on this login (Plaid's /item/get), not yet consented.
        plaid_answers["answers"]["/item/get"] = {"item": {"products": ["transactions"],
                                                          "available_products": ["investments", "liabilities"],
                                                          "consented_products": ["transactions"]}}
        r = client.post("/api/money/link/token", json={"login_id": schwab, "choose_accounts": True})
        assert r.status_code == 200, r.text
        [body] = _sent(plaid_answers, "/link/token/create")
        assert body["access_token"] == "access-sandbox-1"
        assert body["update"] == {"account_selection_enabled": True}
        assert body["additional_consented_products"] == ["investments"]
        assert "products" not in body

    def test_a_bank_without_investments_is_not_asked_for_that_consent(self, client, conn, plaid_answers):
        # Review, Nov 15: every bank login (Amex, Chase) was asked for Investments consent.
        amex = add_login(conn, "American Express")
        add_account(conn, amex, "amex-card", "credit", "credit card", current=300)
        plaid_answers["answers"]["/item/get"] = {"item": {"products": ["transactions", "liabilities"],
                                                          "available_products": ["auth", "identity"]}}
        r = client.post("/api/money/link/token", json={"login_id": amex, "choose_accounts": True})
        assert r.status_code == 200, r.text
        [body] = _sent(plaid_answers, "/link/token/create")
        assert body["update"] == {"account_selection_enabled": True}
        assert "additional_consented_products" not in body

    def test_a_bank_that_does_not_say_or_fails_is_not_asked(self, client, schwab, plaid_answers):
        plaid_answers["answers"]["/item/get"] = httpx.Response(500, json={
            "error_type": "API_ERROR", "error_code": "INTERNAL_SERVER_ERROR", "error_message": "no"})
        assert client.post("/api/money/link/token", json={"login_id": schwab, "choose_accounts": True}).status_code == 200
        [body] = _sent(plaid_answers, "/link/token/create")
        assert "additional_consented_products" not in body

    def test_a_bank_login_already_sharing_an_investment_account_is_asked(self, client, conn, schwab, plaid_answers):
        add_account(conn, schwab, "sch-brk", "investment", "brokerage", current=25000)
        client.post("/api/money/link/token", json={"login_id": schwab, "choose_accounts": True})
        [body] = _sent(plaid_answers, "/link/token/create")
        assert body["additional_consented_products"] == ["investments"]
        assert not _sent(plaid_answers, "/item/get")        # what it shares already says so

    def test_sign_in_again_is_unchanged(self, client, schwab, plaid_answers):
        client.post("/api/money/link/token", json={"login_id": schwab})
        [body] = _sent(plaid_answers, "/link/token/create")
        assert "update" not in body and "additional_consented_products" not in body

    def test_a_brokerage_login_needs_no_investments_consent(self, client, conn, plaid_answers):
        rh = add_login(conn, "Robinhood", kind="investments")
        client.post("/api/money/link/token", json={"login_id": rh, "choose_accounts": True})
        [body] = _sent(plaid_answers, "/link/token/create")
        assert body["update"] == {"account_selection_enabled": True}
        assert "additional_consented_products" not in body


class TestAfterChoosing:
    def test_new_accounts_arrive_at_once_and_an_unticked_one_is_hidden_not_deleted(self, client, conn, schwab,
                                                                                  plaid_answers):
        plaid_answers["answers"]["/accounts/get"] = {"accounts": [
            plaid_account("sch-chk", "depository", "checking", 510),
            plaid_account("sch-brk", "investment", "brokerage", 25000, name="Schwab One"),
        ]}
        r = client.post("/api/money/logins/{}/reconnected".format(schwab), json={"choose_accounts": True})
        assert r.status_code == 200, r.text
        got = r.json()
        assert (got["accounts"], got["added"], got["unshared"], got["investments"]) == (2, 1, 1, True)
        rows = {a["id"]: a for a in conn.execute("SELECT id, role, hidden, unshared_at, current FROM accounts")}
        assert rows["sch-brk"]["role"] == "investment" and rows["sch-brk"]["hidden"] == 0
        assert rows["sch-chk"]["current"] == 510
        assert rows["sch-old"]["hidden"] == 1 and rows["sch-old"]["unshared_at"]
        assert conn.execute("SELECT investments, status FROM logins WHERE id = ?", (schwab,)).fetchone()[:] == (1, "ok")
        # No public token is exchanged in update mode.
        assert not _sent(plaid_answers, "/item/public_token/exchange")

    def test_ticked_again_it_comes_back_and_one_he_hid_stays_hidden(self, client, conn, schwab, plaid_answers):
        conn.execute("UPDATE accounts SET hidden = 1, unshared_at = '2026-11-10T00:00:00Z' WHERE id = 'sch-old'")
        conn.execute("UPDATE accounts SET hidden = 1 WHERE id = 'sch-chk'")            # his own choice
        conn.commit()
        plaid_answers["answers"]["/accounts/get"] = {"accounts": [
            plaid_account("sch-chk", "depository", "checking", 510),
            plaid_account("sch-old", "depository", "savings", 20)]}
        got = client.post("/api/money/logins/{}/reconnected".format(schwab), json={"choose_accounts": True}).json()
        assert got["shown_again"] == 1 and got["investments"] is False
        rows = {a["id"]: a["hidden"] for a in conn.execute("SELECT id, hidden FROM accounts")}
        assert rows == {"sch-chk": 1, "sch-old": 0}

    def test_no_accounts_in_the_answer_hides_nothing(self, conn, schwab, plaid_answers):
        plaid_answers["answers"]["/accounts/get"] = {"accounts": []}
        login = conn.execute("SELECT * FROM logins WHERE id = ?", (schwab,)).fetchone()
        assert sync.choose_accounts(conn, login, plaid.Client())["unshared"] == 0
        assert conn.execute("SELECT SUM(hidden) FROM accounts").fetchone()[0] == 0

    def test_plaid_failing_still_signs_it_in(self, client, conn, schwab, plaid_answers):
        plaid_answers["answers"]["/accounts/get"] = httpx.Response(
            500, json={"error_code": "INTERNAL_SERVER_ERROR", "error_message": "x"})
        got = client.post("/api/money/logins/{}/reconnected".format(schwab), json={"choose_accounts": True}).json()
        assert got["ok"] and "INTERNAL_SERVER_ERROR" in got["accounts_error"]

    def test_plain_reconnected_calls_no_plaid(self, client, schwab, plaid_answers):
        assert client.post("/api/money/logins/{}/reconnected".format(schwab)).status_code == 200
        assert plaid_answers["sent"] == []


class TestWhenConsentRunsOut:
    """`logins.consent_expires` follows /item/get's consent_expiration_time, null included."""

    def _daily(self, conn, login, plaid_answers, item):
        plaid_answers["answers"].update({"/item/get": {"item": item},
                                         "/liabilities/get": {"accounts": [], "liabilities": {}}})
        row = conn.execute("SELECT * FROM logins WHERE id = ?", (login,)).fetchone()
        assert sync.sync_daily(conn, row, plaid.Client(), TODAY)["ok"]
        return conn.execute("SELECT consent_expires FROM logins WHERE id = ?", (login,)).fetchone()[0]

    def _asks(self, conn):
        return [i for i in signals.reconnects(conn, TODAY) if i["id"].startswith("money:consent:")]

    def test_a_renewal_with_no_end_date_stops_the_reminder(self, conn, schwab, plaid_answers):
        soon = "2026-11-20T00:00:00Z"
        assert self._daily(conn, schwab, plaid_answers, {"consent_expiration_time": soon}) == soon
        assert len(self._asks(conn)) == 1
        assert self._daily(conn, schwab, plaid_answers, {"consent_expiration_time": None}) is None
        assert self._asks(conn) == []

    def test_a_renewal_with_a_later_date_takes_it(self, conn, schwab, plaid_answers):
        self._daily(conn, schwab, plaid_answers, {"consent_expiration_time": "2026-11-20T00:00:00Z"})
        later = "2027-11-20T00:00:00Z"
        assert self._daily(conn, schwab, plaid_answers, {"consent_expiration_time": later}) == later
        assert self._asks(conn) == []

    @pytest.mark.parametrize("item", [{}, {"item_id": "x"}])
    def test_an_answer_without_the_field_changes_nothing(self, conn, schwab, plaid_answers, item):
        soon = "2026-11-20T00:00:00Z"
        self._daily(conn, schwab, plaid_answers, {"consent_expiration_time": soon})
        assert self._daily(conn, schwab, plaid_answers, item) == soon


class TestHoldingsOnABankLogin:
    def _daily(self, conn, login, plaid_answers):
        row = conn.execute("SELECT * FROM logins WHERE id = ?", (login,)).fetchone()
        return sync.sync_daily(conn, row, plaid.Client(), TODAY)

    def test_holdings_are_read_once_a_bank_login_shares_a_brokerage_account(self, conn, schwab, plaid_answers):
        plaid_answers["answers"].update({
            "/liabilities/get": {"accounts": [], "liabilities": {}},
            "/investments/holdings/get": {"accounts": [], "holdings": [], "securities": []},
            "/investments/transactions/get": {"investment_transactions": [], "securities": [],
                                              "total_investment_transactions": 0},
        })
        add_account(conn, schwab, "sch-brk", "investment", "brokerage", current=25000)
        self._daily(conn, schwab, plaid_answers)
        assert not _sent(plaid_answers, "/investments/holdings/get")        # not before Choose accounts
        conn.execute("UPDATE logins SET investments = 1 WHERE id = ?", (schwab,))
        conn.commit()
        self._daily(conn, schwab, plaid_answers)
        assert _sent(plaid_answers, "/investments/holdings/get")

    def test_a_hidden_investment_account_reads_no_holdings(self, client, conn, schwab, plaid_answers):
        # Review, Nov 15: one he hid himself still turned on the daily holdings call (Plaid bills it).
        plaid_answers["answers"].update({
            "/accounts/get": {"accounts": [plaid_account("sch-chk", "depository", "checking", 510),
                                           plaid_account("sch-brk", "investment", "brokerage", 25000)]},
            "/liabilities/get": {"accounts": [], "liabilities": {}},
            "/investments/holdings/get": {"accounts": [], "holdings": [], "securities": []},
        })
        add_account(conn, schwab, "sch-brk", "investment", "brokerage", current=25000, hidden=1)
        got = client.post("/api/money/logins/{}/reconnected".format(schwab), json={"choose_accounts": True}).json()
        assert got["investments"] is False
        assert conn.execute("SELECT investments FROM logins WHERE id = ?", (schwab,)).fetchone()[0] == 0
        # And one hidden after the flag was set: the daily run leaves holdings alone.
        conn.execute("UPDATE logins SET investments = 1 WHERE id = ?", (schwab,))
        conn.commit()
        self._daily(conn, schwab, plaid_answers)
        assert not _sent(plaid_answers, "/investments/holdings/get")
        conn.execute("UPDATE accounts SET hidden = 0 WHERE id = 'sch-brk'")
        conn.commit()
        self._daily(conn, schwab, plaid_answers)
        assert _sent(plaid_answers, "/investments/holdings/get")

    def test_consent_refused_is_a_skip_not_sign_in_again(self, conn, schwab, plaid_answers):
        add_account(conn, schwab, "sch-brk", "investment", "brokerage", current=25000)
        conn.execute("UPDATE logins SET investments = 1 WHERE id = ?", (schwab,))
        conn.commit()
        plaid_answers["answers"].update({
            "/liabilities/get": {"accounts": [], "liabilities": {}},
            "/investments/holdings/get": httpx.Response(400, json={
                "error_type": "ITEM_ERROR", "error_code": "ACCESS_NOT_GRANTED", "error_message": "no"}),
        })
        out = self._daily(conn, schwab, plaid_answers)
        assert out["holdings"] == "skipped: ACCESS_NOT_GRANTED"
        assert conn.execute("SELECT status FROM logins WHERE id = ?", (schwab,)).fetchone()[0] == "ok"

    def test_health_says_it_brings_holdings_and_drops_the_warning(self, conn, schwab):
        conn.execute("DELETE FROM accounts")
        add_account(conn, schwab, "sch-brk", "investment", "brokerage", current=25000)
        row = lambda: conn.execute("SELECT * FROM logins WHERE id = ?", (schwab,)).fetchone()  # noqa: E731
        assert "Choose accounts" in views.login_health(conn, row())["warning"]
        conn.execute("UPDATE logins SET investments = 1 WHERE id = ?", (schwab,))
        health = views.login_health(conn, row())
        assert health["warning"] == "" and "holdings" in health["shares"]
