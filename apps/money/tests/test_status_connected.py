"""/status says whether anything is connected at all (review Nov 15, #1): her `logins` lists only
the connections she made, so the first-run Connect page must not be decided from that list."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core import access
from apps.money.routes import api_router
from apps.money.tests.conftest import add_login


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


def test_nothing_connected_says_so(client):
    body = client.get("/api/money/status").json()
    assert body["connected"] is False and body["synced_at"] is None


def test_his_banks_count_as_connected_for_her(client, conn):
    login = add_login(conn, "Chase")
    conn.execute("UPDATE logins SET synced_at = '2026-11-15T12:00:00+00:00' WHERE id = ?", (login,))
    conn.commit()
    token = access.set_viewer(access.PARTNER)
    try:
        body = client.get("/api/money/status").json()
    finally:
        access.reset_viewer(token)
    assert body["logins"] == []                      # his connections stay his
    assert body["connected"] is True                 # but Money has something to show her
    assert body["synced_at"] == "2026-11-15T12:00:00+00:00"
    assert "daily_at" not in str(body)


def test_owner_sees_the_same_fields(client, conn):
    add_login(conn, "Chase")
    body = client.get("/api/money/status").json()
    assert body["connected"] is True and len(body["logins"]) == 1
