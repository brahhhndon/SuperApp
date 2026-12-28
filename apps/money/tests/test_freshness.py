"""An old balance says so (usability review, Dec 27 2026): with one bank waiting for a new sign-in, the
header's "Updated", Safe to spend and net worth all read as if every bank had just been read."""

from __future__ import annotations

from datetime import date

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import agent, freshness, goals, plaid, safe, signals, store, sync, views
from apps.money.routes import api_router
from apps.money.tests.conftest import add_login, plaid_account
from core import access

TODAY = date(2026, 12, 20)
OLD, NOW = "2026-12-12T17:00:00Z", "2026-12-20T17:00:00Z"


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def banks(conn):
    """Fabrikam signed out on Dec 12, holding checking; Contoso read today."""
    ids = {}
    for name, status, at, account in (
            ("Fabrikam", "reconnect", OLD, plaid_account("chk", "depository", "checking", 100, 90, "Everyday")),
            ("Contoso", "ok", NOW, plaid_account("sav", "depository", "savings", 500, 500, "Rainy day"))):
        ids[name] = add_login(conn, name)
        store.upsert_accounts(conn, ids[name], [account])
        conn.execute("UPDATE logins SET status = ?, synced_at = ? WHERE id = ?", (status, at, ids[name]))
        conn.execute("UPDATE accounts SET balance_at = ? WHERE login_id = ?", (at, ids[name]))
    conn.commit()
    return ids


@pytest.mark.parametrize("status, read, old", [
    ("reconnect", "2026-12-20T17:00:00Z", False),   # signed out today: today's balance is today's
    ("reconnect", "2026-12-19T17:00:00Z", True),
    ("error", "2026-12-19T17:00:00Z", True),
    ("ok", "2026-12-19T17:00:00Z", False),          # one missed day mends itself
    ("ok", "2026-12-18T17:00:00Z", True),
    ("reconnect", None, False),
    ("reconnect", "not a time", False),
])
def test_when_a_balance_is_old(status, read, old):
    assert freshness.since(status, read, TODAY) == (read if old else None)


def test_the_day_is_the_local_one(monkeypatch):
    import time
    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    try:
        # 8pm on the 19th in New York, already the 20th in UTC.
        assert freshness.since("reconnect", "2026-12-20T01:00:00Z", TODAY) is not None
        assert freshness.since("reconnect", "2026-12-20T01:00:00Z", date(2026, 12, 19)) is None
    finally:
        monkeypatch.undo()
        time.tzset()


def test_safe_to_spend_and_the_accounts_carry_it(conn, banks):
    assert [(c["name"], c["as_of"]) for c in safe.compute(conn, TODAY)["checking"]] == [("Everyday", OLD)]
    assert {a["name"]: a["as_of"] for a in views.accounts(conn, TODAY)} == {"Everyday": OLD, "Rainy day": None}
    assert {a["name"]: a["as_of"] for a in views.overview(conn, TODAY)["accounts"]} == {"Everyday": OLD, "Rainy day": None}


def test_status_names_the_bank_for_him_and_never_his_for_her(client, conn, banks):
    conn.execute("UPDATE logins SET synced_at = ? WHERE id = ?", (store.now(), banks["Contoso"]))
    conn.commit()
    assert client.get("/api/money/status").json()["behind"] == [{"name": "Fabrikam", "since": OLD}]
    token = access.set_viewer(access.PARTNER)
    try:
        assert client.get("/api/money/status").json()["behind"] == []
        conn.execute("UPDATE logins SET owner = 'partner' WHERE id = ?", (banks["Fabrikam"],))
        conn.commit()
        assert client.get("/api/money/status").json()["behind"] == [{"name": "Fabrikam", "since": OLD}]
    finally:
        access.reset_viewer(token)


def test_the_bell_opens_where_sign_in_is(conn, banks):
    href = lambda: signals.reconnects(conn, TODAY)[0]["actions"][0]["href"]  # noqa: E731
    assert href() == "/money#overview"
    conn.execute("UPDATE logins SET source = 'coinbase' WHERE id = ?", (banks["Fabrikam"],))
    assert href() == "/money#settings"


# ── A bank that is signed out while Plaid still answers for it ────────────────
# /item/get carries an `error` then, with a 200, and /transactions/sync can say "nothing new"
# (plaid.com/docs/api/items/).

def _plaid(error, item_answer=None):
    asked = []

    def handler(request):
        asked.append(request.url.path)
        if request.url.path == "/item/get":
            return item_answer or httpx.Response(200, json={"item": {"error": error}})
        if request.url.path == "/transactions/sync":
            return httpx.Response(200, json={
                "added": [], "modified": [], "removed": [], "next_cursor": "c2", "has_more": False,
                "accounts": [plaid_account("chk", "depository", "checking", 100, 90, "Everyday")]})
        return httpx.Response(200, json={"accounts": [], "liabilities": {}})

    return plaid.Client(plaid.Config("cid", "secret", "sandbox"), transport=httpx.MockTransport(handler)), asked


SIGNED_OUT = {"error_type": "ITEM_ERROR", "error_code": "ITEM_LOGIN_REQUIRED", "error_message": "made up"}


@pytest.fixture
def fine(conn, banks):
    """Fabrikam, last read on Dec 12 and thought to be fine."""
    conn.execute("UPDATE logins SET status = 'ok' WHERE id = ?", (banks["Fabrikam"],))
    conn.commit()
    return banks["Fabrikam"]


def _login(conn, login):
    return conn.execute("SELECT * FROM logins WHERE id = ?", (login,)).fetchone()


@pytest.mark.parametrize("job", ["daily", "transactions"])
def test_a_signed_out_bank_that_still_answers_is_named(client, conn, fine, job):
    answers, _ = _plaid(SIGNED_OUT)
    run = {"daily": lambda: sync.sync_daily(conn, _login(conn, fine), answers, TODAY),
           "transactions": lambda: sync.sync_transactions(conn, _login(conn, fine), answers, claude=False)}[job]
    assert not run()["ok"]
    row = _login(conn, fine)
    assert (row["status"], row["synced_at"], row["daily_at"]) == ("reconnect", OLD, None)
    assert row["status_detail"] == "Fabrikam needs you to sign in again"
    behind = client.get("/api/money/status").json()["behind"]
    assert {"name": "Fabrikam", "since": OLD} in behind
    assert safe.compute(conn, TODAY)["checking"][0]["as_of"] == OLD      # its balance keeps its own day


def test_it_stays_named_through_the_next_syncs_until_it_is_signed_in(conn, fine):
    out, _ = _plaid(SIGNED_OUT)
    sync.sync_daily(conn, _login(conn, fine), out, TODAY)
    sync.sync_transactions(conn, _login(conn, fine), out, claude=False)
    assert _login(conn, fine)["status"] == "reconnect"
    healed, _ = _plaid(None)
    assert sync.sync_transactions(conn, _login(conn, fine), healed, claude=False)["ok"]
    row = _login(conn, fine)
    assert (row["status"], row["cursor"]) == ("ok", "c2") and row["synced_at"] != OLD


@pytest.mark.parametrize("error", [None, {"error_type": "ITEM_ERROR", "error_code": "NO_LIABILITY_ACCOUNTS"},
                                   {"error_type": "INSTITUTION_ERROR", "error_code": "INSTITUTION_DOWN"}])
def test_any_other_answer_syncs_as_before(conn, fine, error):
    answers, _ = _plaid(error)
    assert sync.sync_transactions(conn, _login(conn, fine), answers, claude=False)["ok"]
    assert sync.sync_daily(conn, _login(conn, fine), answers, TODAY)["ok"]
    assert _login(conn, fine)["status"] == "ok"


def test_not_being_able_to_ask_does_not_stop_the_sync(conn, fine):
    answers, asked = _plaid(None, httpx.Response(500, json={"error_type": "API_ERROR", "error_code": "INTERNAL_SERVER_ERROR"}))
    assert sync.sync_transactions(conn, _login(conn, fine), answers, claude=False)["ok"]
    assert asked == ["/item/get", "/transactions/sync"]


def test_she_is_told_only_about_her_own_banks(conn, banks):
    token = access.set_viewer(access.PARTNER)
    try:
        assert {a["as_of"] for a in views.accounts(conn, TODAY)} == {None}
        assert safe.compute(conn, TODAY)["checking"] == []       # hers starts from her own banks alone
        conn.execute("UPDATE logins SET owner = 'partner' WHERE id = ?", (banks["Fabrikam"],))
        assert {a["name"]: a["as_of"] for a in views.accounts(conn, TODAY)} == {"Everyday": OLD, "Rainy day": None}
        assert [c["as_of"] for c in safe.compute(conn, TODAY)["checking"]] == [OLD]
    finally:
        access.reset_viewer(token)


@pytest.mark.parametrize("viewer", [access.OWNER, access.PARTNER])
def test_an_account_row_holds_what_the_screens_read(conn, banks, viewer):
    token = access.set_viewer(viewer)
    try:
        rows = views.overview(conn, TODAY)["accounts"]
    finally:
        access.reset_viewer(token)
    assert {a["name"] for a in rows} == {"Everyday", "Rainy day"}
    for a in rows:
        assert not {"login_status", "consent_expires"} & set(a)
        assert {"current", "institution_name", "as_of"} <= set(a)


def test_an_accounts_dates_go_to_whoever_signed_in_and_to_the_owner(conn, banks):
    """Whose sign-in it is decides, not whose account: a joint one read through his is his to date."""
    def dates():
        return {a["name"]: (a.get("balance_at"), a.get("synced_at")) for a in views.overview(conn, TODAY)["accounts"]}

    conn.execute("UPDATE logins SET owner = 'partner' WHERE id = ?", (banks["Contoso"],))
    conn.execute("UPDATE accounts SET owner = 'both' WHERE id = 'chk'")
    both = {"Everyday": (OLD, OLD), "Rainy day": (NOW, NOW)}
    assert dates() == both
    token = access.set_viewer(access.PARTNER)
    try:
        assert dates() == {**both, "Everyday": (None, None)}
        rows = {a["name"]: a for a in views.accounts(conn, TODAY)}
        assert not {"balance_at", "synced_at"} & set(rows["Everyday"]) and rows["Everyday"]["current"] == 100
    finally:
        access.reset_viewer(token)


@pytest.mark.parametrize("signed_in, told", [("me", False), ("partner", True)])
def test_a_goals_account_and_ask_money_date_it_by_the_same_rule(conn, banks, signed_in, told):
    conn.execute("UPDATE logins SET owner = ? WHERE id = ?", (signed_in, banks["Contoso"]))
    conn.execute("UPDATE accounts SET owner = 'partner' WHERE id = 'sav'")
    token = access.set_viewer(access.PARTNER)
    try:
        goals.create(conn, {"name": "Trip", "target": 900, "account_id": "sav"}, TODAY)
        out = goals.every(conn, TODAY)
        [asked] = agent.TOOLS["accounts"]["run"](conn, {}, TODAY)["accounts"]
    finally:
        access.reset_viewer(token)
    read = NOW if told else None
    assert [a["balance_at"] for a in out["accounts"]] == [read]
    assert [g["account"]["balance_at"] for g in out["items"]] == [read] and out["items"][0]["has"] == 500
    assert asked["as_of"] == (read and read[:10]) and asked["balance"] == 500
