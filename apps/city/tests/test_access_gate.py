"""city's first tests.

The app has had none, which is the single largest risk in the migration — but
these are not that fix. Characterization tests for the ten scrapers are a Phase
3 entry requirement and a much bigger job. What is covered here is only the new
access wiring, which is exactly the part that could quietly lock someone out or
orphan their saved digests.
"""

from __future__ import annotations

import datetime as dt
import hashlib

import pytest

import access_gate
from core import access as core_access
from core.access import AccessConfig

pyjwt = pytest.importorskip("jwt")
pytest.importorskip("cryptography")


TEAM = "example-team"
AUD = "aud-abc123"
EMAIL = "me@example.com"


@pytest.fixture(autouse=True)
def _clean_gate():
    access_gate.reset()
    yield
    access_gate.reset()


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv("CF_TEAM_DOMAIN", TEAM)
    monkeypatch.setenv("CF_ACCESS_AUD", AUD)
    monkeypatch.setenv("CF_ACCESS_ALLOWED_EMAILS", EMAIL)
    monkeypatch.setenv("TRUSTED_NETWORKS", "192.168.0.0/16")
    monkeypatch.setenv("ACCESS_SHADOW_MODE", "true")
    access_gate.reset()


@pytest.fixture(scope="module")
def keypair():
    from cryptography.hazmat.primitives.asymmetric import rsa

    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return private, private.public_key()


@pytest.fixture
def signed(monkeypatch, keypair):
    """Signs real tokens and points the verifier at the matching public key."""
    private, public = keypair

    class _Key:
        key = public

    class _Client:
        def get_signing_key_from_jwt(self, token):
            return _Key()

    monkeypatch.setattr(core_access, "_jwks_client", lambda cfg: _Client())
    core_access.reset_jwks_cache()

    def make(**overrides):
        now = dt.datetime.now(dt.timezone.utc)
        claims = {
            "email": EMAIL,
            "aud": AUD,
            "iss": "https://{}.cloudflareaccess.com".format(TEAM),
            "iat": now,
            "exp": now + dt.timedelta(minutes=10),
        }
        claims.update(overrides)
        return pyjwt.encode(claims, private, algorithm="RS256")

    return make


# ── Identity ─────────────────────────────────────────────────────────────────


class TestIdentity:
    def test_derivation_matches_what_app_py_has_always_produced(self):
        """`u_ + sha256(lowercased email)[:16]`. Changing this orphans every
        saved digest into a directory nothing reads again."""
        expected = "u_" + hashlib.sha256(EMAIL.encode()).hexdigest()[:16]
        assert access_gate.user_key_for_email(EMAIL) == expected

    def test_email_case_and_padding_do_not_change_the_key(self):
        assert access_gate.user_key_for_email("  Me@EXAMPLE.com ") == (
            access_gate.user_key_for_email(EMAIL)
        )

    def test_a_verified_token_yields_that_users_key(self, configured, signed):
        key = access_gate.verified_user_key(ip="8.8.8.8", token=signed())
        assert key == access_gate.user_key_for_email(EMAIL)

    def test_a_forged_token_yields_nothing(self, configured, signed, keypair):
        """The point of the change: a forged header could previously reach
        another person's digests. A bad signature now resolves to nobody."""
        from cryptography.hazmat.primitives.asymmetric import rsa

        attacker = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        now = dt.datetime.now(dt.timezone.utc)
        forged = pyjwt.encode(
            {
                "email": EMAIL,
                "aud": AUD,
                "iss": "https://{}.cloudflareaccess.com".format(TEAM),
                "exp": now + dt.timedelta(minutes=10),
            },
            attacker,
            algorithm="RS256",
        )
        assert access_gate.verified_user_key(ip="8.8.8.8", token=forged) == ""

    def test_an_unlisted_email_yields_nothing(self, configured, signed):
        token = signed(email="someone@else.com")
        assert access_gate.verified_user_key(ip="8.8.8.8", token=token) == ""

    def test_no_token_yields_nothing(self, configured):
        assert access_gate.verified_user_key(ip="8.8.8.8", token=None) == ""

    def test_a_trusted_network_peer_is_not_an_identity(self, configured):
        """`trusted-network` short-circuits before the token is read, so it
        permits the request but proves nothing about who is asking."""
        assert access_gate.verified_user_key(ip="192.168.1.5", token=None) == ""

    def test_unconfigured_access_yields_nothing_rather_than_raising(self, monkeypatch):
        for name in ("CF_TEAM_DOMAIN", "CF_ACCESS_AUD", "CF_ACCESS_ALLOWED_EMAILS"):
            monkeypatch.delenv(name, raising=False)
        access_gate.reset()
        assert access_gate.verified_user_key(ip="8.8.8.8", token="whatever") == ""


# ── Observation ──────────────────────────────────────────────────────────────


class TestShadowObservation:
    def test_observing_never_refuses(self, configured):
        """city has no gate; the observer must not become one by accident."""
        decision = access_gate.observe(ip="8.8.8.8", token=None, path="/api/events")
        assert decision is not None and decision.allowed is False
        # ...but the caller (a before_request hook) ignores it and proceeds.
        assert access_gate.report()["would_refuse"] == 1

    def test_a_trusted_peer_agrees_with_todays_behavior(self, configured):
        access_gate.observe(ip="192.168.1.5", token=None, path="/api/events")
        report = access_gate.report()
        assert report["agreements"] == 1 and report["would_refuse"] == 0

    def test_a_verified_user_agrees_with_todays_behavior(self, configured, signed):
        access_gate.observe(ip="8.8.8.8", token=signed(), path="/api/events")
        assert access_gate.report()["would_refuse"] == 0

    def test_every_stranger_counts_as_a_future_refusal(self, configured):
        for i in range(3):
            access_gate.observe(ip="8.8.8.8", token=None, path="/api/%d" % i)
        report = access_gate.report()
        assert report["would_refuse"] == 3
        assert report["safe_to_enforce"] is False

    def test_a_crash_in_the_observer_is_swallowed(self, configured, monkeypatch):
        def boom():
            raise RuntimeError("gate exploded")

        monkeypatch.setattr(access_gate, "gate", boom)
        assert access_gate.observe(ip="1.2.3.4", token=None, path="/x") is None

    def test_shadow_mode_off_observes_nothing(self, monkeypatch):
        monkeypatch.setenv("ACCESS_SHADOW_MODE", "false")
        access_gate.reset()
        assert access_gate.observe(ip="8.8.8.8", token=None, path="/x") is None
        assert access_gate.report()["shadow_mode"] is False


# ── The report ───────────────────────────────────────────────────────────────


class TestReport:
    def test_report_explains_that_city_currently_allows_everything(self, configured):
        assert "no access gate today" in access_gate.report()["note"]

    def test_report_flags_missing_configuration(self, monkeypatch):
        for name in ("CF_TEAM_DOMAIN", "CF_ACCESS_AUD", "CF_ACCESS_ALLOWED_EMAILS"):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("ACCESS_SHADOW_MODE", "true")
        access_gate.reset()
        report = access_gate.report()
        assert report["config"]["access_configured"] is False
        assert "blocked_on" in report

    def test_report_does_not_leak_the_token(self, configured, signed):
        token = signed()
        access_gate.observe(ip="8.8.8.8", token=token, path="/x")
        assert token not in repr(access_gate.report())


# ── Wiring into FastAPI ────────────────────────────────────────────────────────────────────────────────────────────────────────────


class TestAsgiWiring:
    @pytest.fixture
    def client(self, configured):
        import city as city_app
        from fastapi.testclient import TestClient

        # FastAPI's TestClient, not Flask's. It is httpx-backed, so responses
        # answer `.json()` rather than `.json()`, and it drives the ASGI app
        # through a real event loop — which is the only way the async routes and
        # the per-loop search semaphore get exercised at all.
        return TestClient(city_app.app)

    def test_requests_still_succeed_with_no_credentials(self, client):
        """The whole point of shadow mode: nothing is refused yet."""
        assert client.get("/healthz").status_code == 200

    def test_the_shadow_endpoint_answers(self, client):
        body = client.get("/api/access-shadow").json()
        assert body["shadow_mode"] is True
        assert body["feature"] == "city"

    def test_ordinary_traffic_is_observed(self, client):
        """A real endpoint, not /healthz — that one is deliberately uncounted."""
        client.get("/api/boroughs")
        assert client.get("/api/access-shadow").json()["observed"] >= 1

    def test_config_endpoint_still_works_unauthenticated(self, client):
        assert client.get("/api/boroughs").status_code == 200


class TestExemptPathsAreNotObserved:
    """The container healthcheck must not look like a would-be refusal.

    Docker hits /healthz every 30 seconds from 127.0.0.1 — no Access token, not
    a trusted network. Observing it recorded a refusal twice a minute forever,
    so `would_refuse` climbed with no real user involved and could never reach
    zero. That number is the one gate on turning enforcement on, so this made
    the whole shadow mechanism useless. It shipped, and the deployment check
    caught it on day one.
    """

    @pytest.fixture
    def client(self, configured):
        import city as city_app
        from fastapi.testclient import TestClient

        # FastAPI's TestClient, not Flask's. It is httpx-backed, so responses
        # answer `.json()` rather than `.json()`, and it drives the ASGI app
        # through a real event loop — which is the only way the async routes and
        # the per-loop search semaphore get exercised at all.
        return TestClient(city_app.app)

    def test_healthz_is_not_observed(self, client):
        for _ in range(5):
            client.get("/healthz")
        assert access_gate.report()["observed"] == 0

    def test_a_real_request_still_is(self, client):
        client.get("/api/boroughs")
        assert access_gate.report()["observed"] >= 1

    def test_healthchecks_cannot_inflate_would_refuse(self, client):
        """The exact shape of the bug: healthchecks only, and the report has to
        stay clean rather than reporting five refusals."""
        for _ in range(5):
            client.get("/healthz")
        assert access_gate.report()["would_refuse"] == 0

    def test_reading_the_report_does_not_appear_in_the_report(self, client):
        """The instrument must not measure itself. Counting a read of the
        report inside the report means every check adds a refusal, and
        would_refuse can never reach zero while anyone is watching it."""
        for _ in range(3):
            client.get("/api/access-shadow")
        assert client.get("/api/access-shadow").json()["observed"] == 0

    def test_the_deployment_check_leaves_the_counters_clean(self, client):
        """One healthz, one report — what a deployment check asks for.

        This mirrored scripts/check-deploy.sh, which covered the three separate
        containers and was deleted with them. scripts/verify-deploy.sh is the
        replacement, and asks the merged app the same two questions."""
        client.get("/healthz")
        body = client.get("/api/access-shadow").json()
        assert body["observed"] == 0
        assert body["would_refuse"] == 0
