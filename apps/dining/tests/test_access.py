"""Access control.

The failure this guards against is not a break-in — it's locking yourself out.
Turning on the email check without trusted networks refuses every route that
isn't the tunnel, and the symptom is a 403 with no explanation.
"""

import pytest

from app.config import settings


@pytest.fixture()
def enforced(monkeypatch):
    """Email check on, LAN and Tailscale trusted."""
    monkeypatch.setattr(settings, "cf_access_allowed_emails", "me@example.com")
    monkeypatch.setattr(settings, "trusted_networks", "192.168.0.0/16,100.64.0.0/10")


@pytest.fixture()
def tunnel_only(monkeypatch):
    """Email check on, nothing else trusted."""
    monkeypatch.setattr(settings, "cf_access_allowed_emails", "me@example.com")
    monkeypatch.setattr(settings, "trusted_networks", "")


HEADER = "Cf-Access-Authenticated-User-Email"


def test_wide_open_when_nothing_is_configured(client):
    """The right default for a box only Tailscale can reach."""
    assert settings.access_enforced is False
    assert client.get("/api/restaurants").status_code == 200


def test_an_approved_access_email_gets_in(client, enforced):
    response = client.get("/api/restaurants", headers={HEADER: "me@example.com"})
    assert response.status_code == 200


def test_the_email_check_is_case_insensitive(client, enforced):
    response = client.get("/api/restaurants", headers={HEADER: "Me@Example.COM"})
    assert response.status_code == 200


def test_someone_elses_access_email_is_refused(client, enforced):
    response = client.get("/api/restaurants", headers={HEADER: "someone@else.com"})
    assert response.status_code == 403
    assert "whoami" in response.json()["detail"]


def test_no_header_from_an_untrusted_address_is_refused(client, tunnel_only):
    # TestClient presents as 'testclient', which matches no CIDR.
    assert client.get("/api/restaurants").status_code == 403


def test_healthz_stays_reachable(client, tunnel_only):
    """Or the container healthcheck fails and Docker restarts a working app."""
    assert client.get("/healthz").status_code == 200


def test_whoami_answers_even_while_refusing(client, tunnel_only):
    body = client.get("/api/whoami").json()

    assert body["allowed"] is False
    assert body["enforcement_on"] is True
    assert "no Access email" in body["reason"]
    # Configuration isn't shown to someone who isn't through.
    assert "allowed_emails" not in body
    assert "trusted_networks" not in body


def test_whoami_shows_the_configuration_once_you_are_through(client, enforced):
    body = client.get("/api/whoami", headers={HEADER: "me@example.com"}).json()

    assert body["allowed"] is True
    assert body["access_email"] == "me@example.com"
    assert body["allowed_emails"] == ["me@example.com"]
    assert body["trusted_networks"] == ["192.168.0.0/16", "100.64.0.0/10"]


def test_a_bad_cidr_is_ignored_rather_than_crashing(client, monkeypatch):
    """A typo in TRUSTED_NETWORKS should cost you that entry, not the app."""
    monkeypatch.setattr(settings, "cf_access_allowed_emails", "me@example.com")
    monkeypatch.setattr(settings, "trusted_networks", "192.168.0.0/16,not-a-cidr")

    assert client.get("/api/restaurants", headers={HEADER: "me@example.com"}).status_code == 200
    assert client.get("/api/restaurants").status_code == 403


# ── The IP rules, tested directly ────────────────────────────────────────────


@pytest.mark.parametrize(
    "ip,expected",
    [
        ("192.168.0.50", True),      # LAN
        ("192.168.1.10", True),
        ("100.101.102.103", True),   # Tailscale CGNAT range
        ("172.20.0.3", False),       # docker bridge — not trusted unless asked for
        ("8.8.8.8", False),
        ("", False),
        (None, False),
        ("not-an-ip", False),
    ],
)
def test_trusted_network_matching(ip, expected, enforced):
    from app import access

    assert access.is_trusted_network(ip) is expected


def test_forwarded_headers_cannot_talk_their_way_in(client, tunnel_only, monkeypatch):
    """X-Forwarded-For is written by whatever is upstream. Trusting it for the
    network check would let anyone claim a LAN address."""
    monkeypatch.setattr(settings, "trusted_networks", "192.168.0.0/16")

    response = client.get(
        "/api/restaurants",
        headers={"X-Forwarded-For": "192.168.0.50", "X-Real-IP": "192.168.0.50"},
    )
    assert response.status_code == 403
