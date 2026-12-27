"""Building the URL handed back to Google's token exchange.

The app sits behind a TLS-terminating proxy: the browser's request is https and
the hop into the container is plain http. Reconstructing the callback URL from
the request therefore produces `http://`, and oauthlib refuses it with
"(insecure_transport) OAuth 2 MUST utilize https" — the whole exchange fails at
the last step, after the user has already granted consent.
"""

from __future__ import annotations


from app.config import settings
from app.routers.auth import _authorization_response


class FakeUrl:
    def __init__(self, url, query):
        self._url = url
        self.query = query

    def __str__(self):
        return self._url


class FakeRequest:
    def __init__(self, url, query):
        self.url = FakeUrl(url, query)


def test_the_configured_https_uri_is_used_not_the_http_one_seen(monkeypatch):
    monkeypatch.setattr(
        settings, "oauth_redirect_uri", "https://superapp.example.com/auth/google/callback"
    )
    request = FakeRequest(
        "http://192.168.1.20:8090/auth/google/callback?code=abc&state=xyz",
        "code=abc&state=xyz",
    )
    assert _authorization_response(request) == (
        "https://superapp.example.com/auth/google/callback?code=abc&state=xyz"
    )


def test_the_query_string_is_preserved_exactly(monkeypatch):
    """`code` and `state` both live here — dropping either fails the exchange."""
    monkeypatch.setattr(settings, "oauth_redirect_uri", "https://x.example/cb")
    request = FakeRequest("http://origin/cb?code=a%2Fb&state=s&scope=one+two",
                          "code=a%2Fb&state=s&scope=one+two")
    assert _authorization_response(request).endswith("?code=a%2Fb&state=s&scope=one+two")


def test_no_query_means_no_trailing_question_mark(monkeypatch):
    monkeypatch.setattr(settings, "oauth_redirect_uri", "https://x.example/cb")
    assert _authorization_response(FakeRequest("http://origin/cb", "")) == "https://x.example/cb"


def test_it_falls_back_to_the_request_when_nothing_is_configured(monkeypatch):
    """build_web_flow refuses to start without OAUTH_REDIRECT_URI, so this only
    happens on a direct hit to the route. Better to hand oauthlib something and
    let it complain than to raise here."""
    monkeypatch.setattr(settings, "oauth_redirect_uri", "")
    request = FakeRequest("http://origin/cb?code=a", "code=a")
    assert _authorization_response(request) == "http://origin/cb?code=a"


def test_a_configured_uri_that_already_has_a_query_is_left_alone(monkeypatch):
    """Google appends its parameters to whatever was registered, so a redirect
    URI carrying its own query would arrive merged. Not a shape this app
    produces, but worth not corrupting."""
    monkeypatch.setattr(settings, "oauth_redirect_uri", "https://x.example/cb")
    request = FakeRequest("http://origin/cb?code=a", "code=a")
    assert _authorization_response(request).count("?") == 1


# ── PKCE ─────────────────────────────────────────────────────────────────────


class TestCodeVerifierSurvivesTheRoundTrip:
    """The consent URL carries a `code_challenge`; the token exchange needs the
    `code_verifier` it was derived from.

    `authorization_url()` generates the verifier, hashes it into the challenge
    it sends to Google, and leaves it on the flow object. The consent URL is
    built in one request and the callback arrives in another, with a new flow —
    so unless the verifier is carried across, the exchange fails with
    "(invalid_grant) Missing code verifier" *after* the user has approved
    everything, which reads like a Google problem rather than a local one.
    """

    def _configured(self, monkeypatch):
        monkeypatch.setattr(settings, "google_client_id", "cid.apps.googleusercontent.com")
        monkeypatch.setattr(settings, "google_client_secret", "secret")
        monkeypatch.setattr(settings, "oauth_redirect_uri", "https://x.example/auth/google/callback")

    def test_the_url_carries_a_challenge_and_the_verifier_comes_back(self, monkeypatch):
        self._configured(monkeypatch)
        from app.services import google_calendar

        url, state, verifier = google_calendar.web_authorization_url()
        assert "code_challenge=" in url
        assert "code_challenge_method=S256" in url
        assert state
        # The half that never goes to Google, and the half that gets dropped.
        assert verifier and len(verifier) >= 43

    def test_the_challenge_in_the_url_is_the_hash_of_the_returned_verifier(self, monkeypatch):
        """Proves the two halves actually match, rather than that both exist."""
        import base64
        import hashlib
        import urllib.parse

        self._configured(monkeypatch)
        from app.services import google_calendar

        url, _state, verifier = google_calendar.web_authorization_url()
        sent = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["code_challenge"][0]

        digest = hashlib.sha256(verifier.encode()).digest()
        expected = base64.urlsafe_b64encode(digest).decode().rstrip("=")
        assert sent == expected

    def test_finish_puts_the_verifier_on_the_flow(self, monkeypatch):
        self._configured(monkeypatch)
        from app.services import google_calendar

        seen = {}

        class FakeFlow:
            def __init__(self):
                self.code_verifier = None
                self.credentials = object()

            def fetch_token(self, authorization_response):
                seen["verifier"] = self.code_verifier
                seen["response"] = authorization_response

        monkeypatch.setattr(google_calendar, "build_web_flow", lambda state=None: FakeFlow())
        monkeypatch.setattr(google_calendar, "_write_token", lambda creds: None)

        google_calendar.finish_web_flow(
            "https://x.example/auth/google/callback?code=abc",
            state="s",
            code_verifier="the-verifier",
        )
        assert seen["verifier"] == "the-verifier"
        assert seen["response"].startswith("https://")

    def test_a_missing_verifier_is_not_forced_onto_the_flow(self, monkeypatch):
        """scripts/authorize.py runs the loopback flow and manages its own
        verifier, so None must leave the flow's own value alone."""
        self._configured(monkeypatch)
        from app.services import google_calendar

        class FakeFlow:
            def __init__(self):
                self.code_verifier = "its-own"
                self.credentials = object()

            def fetch_token(self, authorization_response):
                pass

        flow = FakeFlow()
        monkeypatch.setattr(google_calendar, "build_web_flow", lambda state=None: flow)
        monkeypatch.setattr(google_calendar, "_write_token", lambda creds: None)

        google_calendar.finish_web_flow("https://x.example/cb?code=a", state="s")
        assert flow.code_verifier == "its-own"


# ── What the consent asks for, and what is stored ────────────────────────────


class TestOnlyTheCalendarsScopes:
    """Once Gmail was connected on the same account, `include_granted_scopes`
    had Google add gmail.readonly to the Calendar's reply, and every reconnect
    ended in "Scope has changed" (review 2026-12-24)."""

    def _flow(self, monkeypatch, scopes):
        """The real library's flow, with Google's token reply made up."""
        import json

        import requests

        monkeypatch.setattr(settings, "google_client_id", "cid.apps.googleusercontent.com")
        monkeypatch.setattr(settings, "google_client_secret", "secret")
        monkeypatch.setattr(settings, "oauth_redirect_uri", "https://x.example/auth/google/callback")
        from app.services import google_calendar

        reply = requests.Response()
        reply.status_code = 200
        reply._content = json.dumps({"access_token": "a", "refresh_token": "r", "expires_in": 3599,
                                     "token_type": "Bearer", "scope": " ".join(scopes)}).encode()
        reply.request = requests.Request("POST", "https://oauth2.googleapis.com/token").prepare()
        build = google_calendar.build_web_flow

        def built(state=None):
            flow = build(state=state)
            flow.oauth2session.request = lambda *a, **k: reply
            return flow

        stored = []
        monkeypatch.setattr(google_calendar, "build_web_flow", built)
        monkeypatch.setattr(google_calendar, "_write_token", stored.append)
        return google_calendar, stored

    def _finish(self, google_calendar):
        google_calendar.finish_web_flow("https://x.example/auth/google/callback?code=c&state=s", state="s",
                                        code_verifier="v" * 43)

    def test_the_consent_does_not_ask_for_what_was_granted_before(self, monkeypatch):
        google_calendar, _ = self._flow(monkeypatch, [])
        assert "include_granted_scopes=false" in google_calendar.web_authorization_url()[0]

    def test_the_calendars_scopes_are_stored(self, monkeypatch):
        google_calendar, stored = self._flow(monkeypatch, [])
        google_calendar, stored = self._flow(monkeypatch, reversed(google_calendar.SCOPES))
        self._finish(google_calendar)
        assert len(stored) == 1

    def test_a_reply_that_carries_gmail_is_never_stored(self, monkeypatch):
        import pytest

        from app.services import google_calendar as module

        google_calendar, stored = self._flow(
            monkeypatch, module.SCOPES + ["https://www.googleapis.com/auth/gmail.readonly"])
        with pytest.raises(module.GoogleCalendarError, match="more access than the calendar needs"):
            self._finish(google_calendar)
        assert stored == []

    def test_an_unticked_box_says_so(self, monkeypatch):
        import pytest

        from app.services import google_calendar as module

        google_calendar, stored = self._flow(monkeypatch, module.SCOPES[:1])
        with pytest.raises(module.GoogleCalendarError, match="tick every calendar box"):
            self._finish(google_calendar)
        assert stored == []
