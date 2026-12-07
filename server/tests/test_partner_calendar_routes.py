"""Her own Google Calendar through the real gate (2026-11-14: "Let her sync to
her own calendar, not mine"): the consent's round-trip at /auth/my-calendar/...,
her status and disconnect, open to her and refused to the owner; his
/auth/google/... stays refused to her. Google is a MockTransport."""

from __future__ import annotations

import base64
from urllib.parse import parse_qs

import httpx
import pytest

from server.tests.test_partner_access import (  # noqa: F401  (the fixtures)
    OWNER_EMAIL, PARTNER_EMAIL, app, env, gate, owner, partner, refused,
)

KEY = base64.urlsafe_b64encode(b"q" * 32).decode()

HER_ROUTES = [
    ("GET", "/api/dining/alarms/calendar"), ("POST", "/api/dining/alarms/calendar/disconnect"),
    ("GET", "/auth/my-calendar/start"), ("GET", "/auth/my-calendar/callback"),
]


@pytest.fixture
def cal(monkeypatch, app):
    from app.config import settings
    from app.database import SessionLocal
    from app.models import PartnerCalendarAccount, PartnerDropAlarm
    from app.services import partner_calendar

    monkeypatch.setattr(settings, "google_client_id", "cid")
    monkeypatch.setattr(settings, "google_client_secret", "secret")
    monkeypatch.setattr(settings, "oauth_redirect_uri", "https://app.example/auth/google/callback")
    monkeypatch.setenv("MAIL_TOKEN_KEY", KEY)
    monkeypatch.setattr(partner_calendar, "after_change", lambda: None)
    seen = []

    def google(request):
        seen.append(request)
        url = str(request.url)
        if url.startswith(partner_calendar.TOKEN_URL):
            return httpx.Response(200, json={"access_token": "at", "expires_in": 3600, "refresh_token": "her-refresh-zq7",
                                             "scope": partner_calendar.SCOPE})
        if url.startswith(partner_calendar.REVOKE_URL):
            return httpx.Response(200)
        if request.method == "GET":
            return httpx.Response(200, json={"summary": "her@example.com", "items": []})
        if request.method == "POST":
            return httpx.Response(200, json={"id": "e{}".format(len(seen))})
        return httpx.Response(204)

    monkeypatch.setattr(partner_calendar, "_client", lambda: httpx.Client(transport=httpx.MockTransport(google)))
    partner_calendar.forget_access()
    yield seen
    partner_calendar.forget_access()
    session = SessionLocal()
    try:
        for model in (PartnerDropAlarm, PartnerCalendarAccount):
            for row in session.query(model).all():
                session.delete(row)
        session.commit()
    finally:
        session.close()


class TestHersAlone:
    def test_on_her_list(self):
        from core import access

        assert all(access.partner_allows(m, p) for m, p in HER_ROUTES)

    @pytest.mark.parametrize("method,path", HER_ROUTES)
    def test_the_owner_is_refused_by_the_route_itself(self, owner, cal, method, path):
        r = owner.request(method, path, follow_redirects=False)
        assert r.status_code == 403 and not refused(r)

    @pytest.mark.parametrize("path", ["/auth/google/start", "/auth/google/callback", "/api/dining/auth/google/status"])
    def test_his_consent_stays_refused_to_her(self, partner, path):
        assert refused(partner.get(path, follow_redirects=False))


class TestHerRoundTrip:
    def test_start_redirects_to_google_for_calendar_events_and_the_callback_connects(self, partner, cal):
        from app.services import partner_calendar

        start = partner.get("/auth/my-calendar/start", follow_redirects=False)
        assert start.status_code in (302, 307)
        location = httpx.URL(start.headers["location"])
        assert str(location).startswith(partner_calendar.AUTH_URL)
        assert location.params["scope"] == partner_calendar.SCOPE
        assert location.params["login_hint"] == PARTNER_EMAIL
        assert location.params["redirect_uri"] == "https://app.example/auth/my-calendar/callback"
        back = partner.get("/auth/my-calendar/callback", params={"state": location.params["state"], "code": "c"})
        assert back.status_code == 200 and "Calendar connected" in back.text, back.text
        exchange = [r for r in cal if str(r.url).startswith(partner_calendar.TOKEN_URL)][0]
        assert parse_qs(exchange.content.decode())["code_verifier"]
        status = partner.get("/api/dining/alarms/calendar").json()
        assert status["state"] == "connected" and status["email"] == "her@example.com"
        assert "her-refresh-zq7" not in partner.get("/api/dining/alarms").text
        panel = partner.get("/api/dining/alarms").json()
        assert panel["own_calendar"]["state"] == "connected" and panel["can_sync"] is True
        out = partner.post("/api/dining/alarms/calendar/disconnect").json()
        assert out["disconnected"] is True and out["status"]["state"] == "not_connected"

    def test_a_callback_nobody_started_is_refused(self, partner, cal):
        from app.database import SessionLocal
        from app.services import partner_calendar

        r = partner.get("/auth/my-calendar/callback", params={"state": "made-up", "code": "c"})
        assert r.status_code == 400 and cal == []
        session = SessionLocal()
        try:
            assert partner_calendar.account(session) is None
        finally:
            session.close()

    def test_a_declined_consent_says_so(self, partner, cal):
        start = partner.get("/auth/my-calendar/start", follow_redirects=False)
        state = httpx.URL(start.headers["location"]).params["state"]
        r = partner.get("/auth/my-calendar/callback", params={"state": state, "error": "access_denied"})
        assert r.status_code == 400 and "access_denied" in r.text and cal == []

    def test_start_without_settings_says_so_and_names_no_value(self, partner, cal, monkeypatch):
        from app.config import settings

        monkeypatch.setattr(settings, "google_client_id", "")
        r = partner.get("/auth/my-calendar/start", follow_redirects=False)
        assert r.status_code == 400 and "GOOGLE_CLIENT_ID" in r.text and "secret" not in r.text
