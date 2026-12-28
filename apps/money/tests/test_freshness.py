"""An old balance says so (usability review, Dec 27 2026): with one bank waiting for a new sign-in, the
header's "Updated", Safe to spend and net worth all read as if every bank had just been read."""

from __future__ import annotations

from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import freshness, safe, signals, store, views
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
