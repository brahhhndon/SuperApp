"""The shadow gate observes dining's traffic without ever changing the outcome.

The property that matters most here is negative: turning shadow mode on must not
alter a single access decision. If it can, the safety mechanism has become the
risk it was added to remove.
"""

import logging

import pytest
from fastapi.testclient import TestClient

from app import shadow
from app.config import settings
from app.main import app


@pytest.fixture(autouse=True)
def _clean_shadow_state():
    """Each test gets a fresh gate — observations accumulate process-wide."""
    shadow.reset()
    yield
    shadow.reset()


@pytest.fixture
def enforced(monkeypatch):
    """dining configured the way it runs in production, minus token verification."""
    monkeypatch.setattr(settings, "cf_access_allowed_emails", "me@example.com")
    monkeypatch.setattr(settings, "trusted_networks", "192.168.0.0/16")
    monkeypatch.setattr(settings, "access_shadow_mode", True)
    shadow.reset()


class TestNeverChangesTheOutcome:
    def test_a_refused_request_is_still_refused(self, enforced):
        with TestClient(app) as client:
            r = client.get("/api/restaurants")
        assert r.status_code == 403

    def test_an_allowed_request_is_still_allowed(self, enforced, monkeypatch):
        monkeypatch.setattr(settings, "cf_access_allowed_emails", "")
        monkeypatch.setattr(settings, "trusted_networks", "")
        shadow.reset()
        with TestClient(app) as client:
            r = client.get("/api/restaurants")
        assert r.status_code == 200

    def test_a_crash_in_the_shadow_path_cannot_break_a_request(self, monkeypatch, caplog):
        """A bug in the observer must not become an outage in the thing observed.

        Uses a *non-exempt* path deliberately. An earlier version of this test
        hit /healthz, which the middleware returns from before the observer runs
        — so it passed while `gate()` sat outside the try block and a crash there
        really would have 500'd every real request.
        """
        monkeypatch.setattr(settings, "cf_access_allowed_emails", "")
        monkeypatch.setattr(settings, "trusted_networks", "")
        monkeypatch.setattr(settings, "access_shadow_mode", True)
        shadow.reset()

        def boom(*a, **k):
            raise RuntimeError("shadow exploded")

        monkeypatch.setattr(shadow, "gate", boom)
        with caplog.at_level(logging.ERROR):
            with TestClient(app) as client:
                r = client.get("/api/restaurants")
        assert r.status_code == 200
        assert "shadow exploded" in caplog.text

    def test_healthz_stays_exempt(self, enforced):
        with TestClient(app) as client:
            assert client.get("/healthz").status_code == 200

    def test_whoami_stays_exempt(self, enforced):
        with TestClient(app) as client:
            assert client.get("/api/whoami").status_code == 200


class TestReport:
    def test_report_is_behind_the_gate(self, enforced):
        """It lists the allow-list and trusted networks, so it is not exempt."""
        with TestClient(app) as client:
            assert client.get("/api/access-shadow").status_code == 403

    def test_report_reachable_when_the_legacy_gate_admits_you(self, monkeypatch):
        monkeypatch.setattr(settings, "cf_access_allowed_emails", "")
        monkeypatch.setattr(settings, "trusted_networks", "")
        monkeypatch.setattr(settings, "access_shadow_mode", True)
        shadow.reset()
        with TestClient(app) as client:
            body = client.get("/api/access-shadow").json()
        assert body["shadow_mode"] is True
        assert "observed" in body

    def test_report_says_when_token_verification_is_unconfigured(self, monkeypatch):
        monkeypatch.setattr(settings, "cf_access_allowed_emails", "")
        monkeypatch.setattr(settings, "trusted_networks", "")
        monkeypatch.setattr(settings, "cf_team_domain", "")
        monkeypatch.setattr(settings, "cf_access_aud", "")
        monkeypatch.setattr(settings, "access_shadow_mode", True)
        shadow.reset()
        with TestClient(app) as client:
            body = client.get("/api/access-shadow").json()
        assert body["config"]["access_configured"] is False
        assert "blocked_on" in body

    def test_shadow_mode_off_reports_that_and_observes_nothing(self, monkeypatch):
        monkeypatch.setattr(settings, "cf_access_allowed_emails", "")
        monkeypatch.setattr(settings, "trusted_networks", "")
        monkeypatch.setattr(settings, "access_shadow_mode", False)
        shadow.reset()
        with TestClient(app) as client:
            body = client.get("/api/access-shadow").json()
        assert body["shadow_mode"] is False
        assert shadow.gate() is None

    def test_traffic_is_actually_observed(self, monkeypatch):
        monkeypatch.setattr(settings, "cf_access_allowed_emails", "")
        monkeypatch.setattr(settings, "trusted_networks", "")
        monkeypatch.setattr(settings, "access_shadow_mode", True)
        shadow.reset()
        with TestClient(app) as client:
            client.get("/api/restaurants")
            body = client.get("/api/access-shadow").json()
        assert body["observed"] >= 1


class TestConfigTranslation:
    def test_settings_map_onto_the_shared_config(self, monkeypatch):
        monkeypatch.setattr(settings, "cf_access_allowed_emails", "A@B.com, c@d.com")
        monkeypatch.setattr(settings, "trusted_networks", "192.168.0.0/16,100.64.0.0/10")
        monkeypatch.setattr(settings, "cf_team_domain", "example-team")
        monkeypatch.setattr(settings, "cf_access_aud", "aud-1")
        cfg = shadow.access_config()
        assert cfg.team_domain == "example-team"
        assert cfg.audience == "aud-1"
        assert "a@b.com" in cfg.allowed_emails
        assert cfg.trusted_networks == ("192.168.0.0/16", "100.64.0.0/10")
        assert cfg.access_configured is True

    def test_trusted_networks_are_shared_verbatim(self, monkeypatch):
        """Both gates read the same list, so a disagreement in the report is
        always about token verification and never about CIDR parsing."""
        monkeypatch.setattr(settings, "trusted_networks", "10.1.0.0/16")
        assert shadow.access_config().trusted_networks == tuple(settings.trusted_network_list)


class TestUnobservedPaths:
    def test_reading_the_report_is_not_counted(self, monkeypatch):
        """dining's report sits behind its own gate, so a read arrives
        authenticated and would register as an agreement rather than a refusal —
        but it is still the instrument measuring itself."""
        monkeypatch.setattr(settings, "cf_access_allowed_emails", "")
        monkeypatch.setattr(settings, "trusted_networks", "")
        monkeypatch.setattr(settings, "access_shadow_mode", True)
        shadow.reset()
        with TestClient(app) as client:
            client.get("/api/access-shadow")
            assert client.get("/api/access-shadow").json()["observed"] == 0

    def test_ordinary_traffic_is_still_counted(self, monkeypatch):
        monkeypatch.setattr(settings, "cf_access_allowed_emails", "")
        monkeypatch.setattr(settings, "trusted_networks", "")
        monkeypatch.setattr(settings, "access_shadow_mode", True)
        shadow.reset()
        with TestClient(app) as client:
            client.get("/api/restaurants")
            assert client.get("/api/access-shadow").json()["observed"] == 1

    def test_the_report_is_still_gated(self, enforced):
        """Excluded from the statistics, not made public."""
        with TestClient(app) as client:
            assert client.get("/api/access-shadow").status_code == 403
