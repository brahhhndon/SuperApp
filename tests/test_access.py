"""Tests for the one access gate.

Two layers, deliberately:

  * Most tests inject a fake verifier, so policy (who is allowed, what the rule
    is called, what the log line says) is tested without crypto or network.
  * `TestRealCrypto` signs actual RS256 tokens with a generated keypair and
    pushes them through the real `verify_jwt`, so the parts that matter most —
    signature, audience, issuer, expiry — are exercised for real rather than
    mocked into always passing.
"""

from __future__ import annotations

import datetime as dt
import logging

import pytest

from core import access
from core.access import AccessConfig, ShadowGate, decide


# ── Fixtures ─────────────────────────────────────────────────────────────────


@pytest.fixture
def config() -> AccessConfig:
    return AccessConfig(
        team_domain="example-team",
        audience="aud-abc123",
        allowed_emails=("me@example.com",),
        trusted_networks=("192.168.0.0/16", "100.64.0.0/10", "fd7a:115c:a1e0::/48"),
    )


def allow(email: str):
    """A verifier that accepts any token and reports this email."""
    return lambda token, cfg: {"email": email}


def reject(exc: Exception):
    def _verify(token, cfg):
        raise exc

    return _verify


# ── Configuration ────────────────────────────────────────────────────────────


class TestConfig:
    def test_accepts_both_apps_env_spellings(self):
        dining = AccessConfig.from_env(
            {"CF_ACCESS_ALLOWED_EMAILS": "a@b.com", "TRUSTED_NETWORKS": "10.0.0.0/8"}
        )
        kitchen = AccessConfig.from_env(
            {"ALLOWED_ACCESS_EMAILS": "a@b.com", "TRUSTED_CIDRS": "10.0.0.0/8"}
        )
        assert dining.allowed_emails == kitchen.allowed_emails == ("a@b.com",)
        assert dining.trusted_networks == kitchen.trusted_networks == ("10.0.0.0/8",)

    def test_emails_are_lowercased_and_trimmed(self):
        cfg = AccessConfig.from_env({"CF_ACCESS_ALLOWED_EMAILS": " Me@Example.COM , b@c.com "})
        assert cfg.allowed_emails == ("me@example.com", "b@c.com")

    def test_empty_env_is_not_enforced(self):
        assert AccessConfig.from_env({}).enforced is False

    def test_networks_alone_are_enough_to_enforce(self):
        cfg = AccessConfig.from_env({"TRUSTED_NETWORKS": "10.0.0.0/8"})
        assert cfg.enforced is True
        assert cfg.access_configured is False

    def test_access_needs_all_three_parts(self):
        assert not AccessConfig(team_domain="t", audience="a").access_configured
        assert not AccessConfig(team_domain="t", allowed_emails=("a@b",)).access_configured
        assert AccessConfig(
            team_domain="t", audience="a", allowed_emails=("a@b",)
        ).access_configured

    def test_issuer_and_jwks_url(self, config):
        assert config.issuer == "https://example-team.cloudflareaccess.com"
        assert config.jwks_url.endswith("/cdn-cgi/access/certs")


# ── Network rule ─────────────────────────────────────────────────────────────


class TestTrustedNetwork:
    @pytest.mark.parametrize("ip", ["192.168.1.50", "100.101.102.103"])
    def test_lan_and_tailscale_are_allowed_without_a_token(self, config, ip):
        d = decide(ip=ip, token=None, config=config)
        assert d.allowed and d.rule == "trusted-network"

    def test_ipv6_tailscale_is_allowed(self, config):
        """kitchen's IPv4-only bit arithmetic answered 'not trusted' for every
        IPv6 peer, which is what Tailscale actually hands out."""
        d = decide(ip="fd7a:115c:a1e0::1234", token=None, config=config)
        assert d.allowed and d.rule == "trusted-network"

    def test_ipv4_mapped_ipv6_peer_is_matched(self, config):
        """A dual-stack socket reports a LAN peer as ::ffff:192.168.1.50."""
        d = decide(ip="::ffff:192.168.1.50", token=None, config=config)
        assert d.allowed and d.rule == "trusted-network"
        assert d.ip == "192.168.1.50"

    def test_outside_address_is_refused(self, config):
        d = decide(ip="8.8.8.8", token=None, config=config)
        assert not d.allowed and d.rule == "no-token"

    def test_docker_bridge_is_not_trusted_by_default(self, config):
        assert not decide(ip="172.17.0.2", token=None, config=config).allowed

    def test_unparseable_peer_is_not_trusted(self, config):
        assert not decide(ip="not-an-ip", token=None, config=config).allowed

    def test_missing_peer_is_not_trusted(self, config):
        assert not decide(ip=None, token=None, config=config).allowed

    def test_a_bad_cidr_is_ignored_not_fatal(self, caplog):
        cfg = AccessConfig(trusted_networks=("192.168.0.0/16", "garbage/99"))
        with caplog.at_level(logging.WARNING):
            assert decide(ip="192.168.1.5", token=None, config=cfg).allowed
        assert "garbage/99" in caplog.text

    def test_ipv4_address_does_not_match_ipv6_network(self):
        cfg = AccessConfig(trusted_networks=("fd7a:115c:a1e0::/48",))
        assert not decide(ip="192.168.1.5", token=None, config=cfg).allowed


# ── Token rule ───────────────────────────────────────────────────────────────


class TestAccessToken:
    def test_allowed_email_gets_in(self, config):
        d = decide(
            ip="8.8.8.8", token="t", config=config, verifier=allow("me@example.com")
        )
        assert d.allowed and d.rule == "access-jwt"
        assert d.email == "me@example.com"

    def test_email_match_is_case_insensitive(self, config):
        d = decide(ip="8.8.8.8", token="t", config=config, verifier=allow("Me@EXAMPLE.com"))
        assert d.allowed

    def test_verified_but_unlisted_email_is_refused(self, config):
        d = decide(ip="8.8.8.8", token="t", config=config, verifier=allow("someone@else.com"))
        assert not d.allowed and d.rule == "email-not-allowed"
        assert "someone@else.com" in d.why

    def test_invalid_token_is_refused(self, config):
        d = decide(ip="8.8.8.8", token="t", config=config, verifier=reject(ValueError("bad sig")))
        assert not d.allowed and d.rule == "token-invalid"

    def test_invalid_token_reason_is_logged_not_returned(self, config, caplog):
        """The detail helps an attacker more than the person holding the token."""
        with caplog.at_level(logging.WARNING):
            d = decide(
                ip="8.8.8.8", token="t", config=config, verifier=reject(ValueError("audience mismatch"))
            )
        assert "audience mismatch" not in d.why
        assert "audience mismatch" in caplog.text

    def test_token_without_email_claim_is_refused(self, config):
        d = decide(ip="8.8.8.8", token="t", config=config, verifier=lambda t, c: {"sub": "x"})
        assert not d.allowed and d.rule == "token-without-email"

    def test_token_arrives_but_access_is_unconfigured(self):
        cfg = AccessConfig(trusted_networks=("10.0.0.0/8",))
        d = decide(ip="8.8.8.8", token="t", config=cfg)
        assert not d.allowed and d.rule == "access-not-configured"

    def test_plaintext_email_header_is_never_consulted(self):
        """The whole reason this module exists: dining and city trusted a header
        anything on the docker network could forge.

        Checked structurally rather than by grepping the source, since the
        module docstring names the header precisely to explain why it is
        ignored. What must not exist is a *live* string constant carrying it —
        docstrings excluded — because that is what a header lookup would need.
        """
        import ast
        import inspect

        tree = ast.parse(inspect.getsource(access))
        docstrings = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                doc = ast.get_docstring(node, clean=False)
                if doc is not None:
                    docstrings.add(doc)

        live = [
            n.value
            for n in ast.walk(tree)
            if isinstance(n, ast.Constant)
            and isinstance(n.value, str)
            and n.value not in docstrings
        ]
        assert not [s for s in live if "authenticated-user-email" in s.lower()]

    def test_decide_cannot_be_handed_headers_at_all(self):
        """A structural guarantee: the gate takes a token, never a header bag,
        so no future edit can quietly start trusting a second header."""
        import inspect

        params = set(inspect.signature(access.decide).parameters)
        # path and method (Nov 2) are where a request goes, not who sent it:
        # they only narrow what a service token may read (SERVICE_TOKEN_PATHS).
        assert params == {"ip", "token", "config", "verifier", "path", "method"}


# ── Unconfigured ─────────────────────────────────────────────────────────────


class TestUnconfigured:
    def test_nothing_configured_allows_everything(self):
        d = decide(ip="8.8.8.8", token=None, config=AccessConfig())
        assert d.allowed and d.rule == "not-configured"

    def test_open_config_warns_loudly(self, caplog):
        with caplog.at_level(logging.WARNING):
            access.warn_if_open(AccessConfig())
        assert "ACCESS CONTROL IS OFF" in caplog.text

    def test_networks_only_warns_that_the_tunnel_will_fail(self, caplog):
        with caplog.at_level(logging.WARNING):
            access.warn_if_open(AccessConfig(trusted_networks=("10.0.0.0/8",)))
        assert "tunnel traffic will be refused" in caplog.text

    def test_fully_configured_says_nothing(self, config, caplog):
        with caplog.at_level(logging.WARNING):
            access.warn_if_open(config)
        assert caplog.text == ""


# ── Shadow mode ──────────────────────────────────────────────────────────────


class TestShadowMode:
    def test_never_refuses_anything(self, config):
        gate = ShadowGate(config=config, verifier=reject(ValueError("bad")))
        # Returns a decision, but the caller is the legacy gate — nothing here
        # can turn a request away.
        d = gate.observe(ip="8.8.8.8", token="t", path="/api/x", legacy_allowed=True)
        assert not d.allowed
        assert gate.report()["would_refuse"] == 1

    def test_agreement_is_silent(self, config, caplog):
        gate = ShadowGate(config=config)
        with caplog.at_level(logging.WARNING):
            gate.observe(ip="192.168.1.5", token=None, path="/api/x", legacy_allowed=True)
        assert caplog.text == ""
        assert gate.report()["agreements"] == 1

    def test_would_refuse_is_the_lockout_warning(self, config, caplog):
        gate = ShadowGate(config=config, verifier=allow("stranger@else.com"))
        with caplog.at_level(logging.WARNING):
            gate.observe(ip="8.8.8.8", token="t", path="/api/x", legacy_allowed=True)
        assert "would-refuse" in caplog.text
        report = gate.report()
        assert report["would_refuse"] == 1 and report["would_admit"] == 0
        assert report["safe_to_enforce"] is False

    def test_would_admit_is_recorded_separately(self, config):
        gate = ShadowGate(config=config)
        gate.observe(ip="192.168.1.5", token=None, path="/api/x", legacy_allowed=False)
        report = gate.report()
        assert report["would_admit"] == 1 and report["would_refuse"] == 0

    def test_safe_to_enforce_needs_traffic_not_just_silence(self, config):
        """An untouched gate agreeing with nothing is not evidence of safety."""
        assert ShadowGate(config=config).report()["safe_to_enforce"] is False

    def test_safe_to_enforce_after_clean_observations(self, config):
        gate = ShadowGate(config=config)
        for _ in range(5):
            gate.observe(ip="192.168.1.5", token=None, path="/api/x", legacy_allowed=True)
        assert gate.report()["safe_to_enforce"] is True

    def test_recent_disagreements_are_capped(self, config):
        gate = ShadowGate(config=config, verifier=allow("stranger@else.com"))
        for i in range(30):
            gate.observe(ip="8.8.8.8", token="t", path="/api/%d" % i, legacy_allowed=True)
        report = gate.report()
        assert report["disagreements"] == 30
        assert len(report["recent"]) == 20


# ── Real crypto ──────────────────────────────────────────────────────────────

crypto = pytest.importorskip("cryptography", reason="PyJWT[crypto] not installed")
pyjwt = pytest.importorskip("jwt", reason="PyJWT not installed")


class TestRealCrypto:
    """Signs genuine RS256 tokens and runs them through the real `verify_jwt`.

    No network: the JWKS client is replaced with one that hands back the public
    key we just generated. Everything after that — signature check, audience,
    issuer, expiry — is PyJWT doing the real thing.
    """

    @pytest.fixture(scope="class")
    def keypair(self):
        from cryptography.hazmat.primitives.asymmetric import rsa

        private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        return private, private.public_key()

    @pytest.fixture(autouse=True)
    def _stub_jwks(self, monkeypatch, keypair):
        _, public = keypair

        class _Key:
            key = public

        class _Client:
            def get_signing_key_from_jwt(self, token):
                return _Key()

        monkeypatch.setattr(access, "_jwks_client", lambda cfg: _Client())
        access.reset_jwks_cache()

    def sign(self, keypair, config, **overrides):
        private, _ = keypair
        now = dt.datetime.now(dt.timezone.utc)
        claims = {
            "email": "me@example.com",
            "aud": config.audience,
            "iss": config.issuer,
            "iat": now,
            "exp": now + dt.timedelta(minutes=10),
        }
        claims.update(overrides)
        return pyjwt.encode(claims, private, algorithm="RS256")

    def test_a_real_token_is_accepted(self, keypair, config):
        d = decide(ip="8.8.8.8", token=self.sign(keypair, config), config=config)
        assert d.allowed and d.rule == "access-jwt"

    def test_a_real_service_token_reads_the_widgets_and_nothing_else(self, keypair, config):
        """Cloudflare's own payload for a service token (developers.cloudflare.com,
        "Application token"): type app, the Client ID in common_name, an empty
        sub, no email."""
        from dataclasses import replace
        cfg = replace(config, service_tokens=("0123456789abcdef0123456789abcdef.access",))
        token = self.sign(keypair, cfg, email=None, type="app", sub="",
                          common_name="0123456789abcdef0123456789abcdef.access")
        assert decide(ip="8.8.8.8", token=token, config=cfg, path="/api/widgets").allowed
        assert not decide(ip="8.8.8.8", token=token, config=cfg, path="/api/home").allowed

    def test_wrong_audience_is_rejected(self, keypair, config):
        """The mistake most likely to lock you out — and the one shadow mode is
        there to catch, since a wrong AUD looks like correct config until a
        request actually arrives."""
        token = self.sign(keypair, config, aud="someone-elses-app")
        assert decide(ip="8.8.8.8", token=token, config=config).rule == "token-invalid"

    def test_wrong_issuer_is_rejected(self, keypair, config):
        token = self.sign(keypair, config, iss="https://evil.cloudflareaccess.com")
        assert decide(ip="8.8.8.8", token=token, config=config).rule == "token-invalid"

    def test_expired_token_is_rejected(self, keypair, config):
        past = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=2)
        token = self.sign(keypair, config, iat=past, exp=past + dt.timedelta(minutes=10))
        assert decide(ip="8.8.8.8", token=token, config=config).rule == "token-invalid"

    def test_token_signed_by_a_different_key_is_rejected(self, config):
        from cryptography.hazmat.primitives.asymmetric import rsa

        attacker = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        now = dt.datetime.now(dt.timezone.utc)
        token = pyjwt.encode(
            {
                "email": "me@example.com",
                "aud": config.audience,
                "iss": config.issuer,
                "exp": now + dt.timedelta(minutes=10),
            },
            attacker,
            algorithm="RS256",
        )
        assert decide(ip="8.8.8.8", token=token, config=config).rule == "token-invalid"

    def test_unsigned_none_algorithm_token_is_rejected(self, config):
        """`alg: none` is the classic JWT bypass. Pinning RS256 is what stops it."""
        token = pyjwt.encode(
            {"email": "me@example.com", "aud": config.audience, "iss": config.issuer},
            key="",
            algorithm="none",
        )
        assert decide(ip="8.8.8.8", token=token, config=config).rule == "token-invalid"

    def test_a_real_token_matching_the_second_tag_is_accepted(self, keypair):
        """The case this exists for: dining's token arriving at a deployment
        configured with both dining's and city's tags."""
        import datetime as _dt

        cfg = AccessConfig(
            team_domain="example-team",  # matches the `config` fixture and the stubbed JWKS
            audience="aud-city,aud-dining",
            allowed_emails=("me@example.com",),
        )
        private, _ = keypair
        now = _dt.datetime.now(_dt.timezone.utc)
        token = pyjwt.encode(
            {
                "email": "me@example.com",
                "aud": "aud-dining",
                "iss": cfg.issuer,
                "exp": now + _dt.timedelta(minutes=10),
            },
            private,
            algorithm="RS256",
        )
        assert decide(ip="8.8.8.8", token=token, config=cfg).rule == "access-jwt"

    def test_a_tag_belonging_to_no_configured_application_is_rejected(self, keypair):
        import datetime as _dt

        cfg = AccessConfig(
            team_domain="example-team",  # matches the `config` fixture and the stubbed JWKS
            audience="aud-city,aud-dining",
            allowed_emails=("me@example.com",),
        )
        private, _ = keypair
        now = _dt.datetime.now(_dt.timezone.utc)
        token = pyjwt.encode(
            {
                "email": "me@example.com",
                "aud": "aud-somebody-elses-app",
                "iss": cfg.issuer,
                "exp": now + _dt.timedelta(minutes=10),
            },
            private,
            algorithm="RS256",
        )
        assert decide(ip="8.8.8.8", token=token, config=cfg).rule == "token-invalid"

    def test_trusted_network_wins_before_any_token_work(self, config):
        """A LAN peer is admitted without the token being looked at, which is
        what keeps Tailscale working when Cloudflare is the broken thing."""
        d = decide(ip="192.168.1.5", token="not-even-a-jwt", config=config)
        assert d.allowed and d.rule == "trusted-network"


# ── Multiple Access applications ─────────────────────────────────────────────


class TestMultipleAudiences:
    """An AUD tag belongs to a Cloudflare Access *application*, not an account.

    Three hostnames behind Access means three applications and three different
    tags, so a deployment sitting behind more than one has to accept more than
    one. This is the state during the migration, and again briefly in Phase 4
    when everything moves to a single hostname.
    """

    def test_a_single_tag_still_works(self):
        assert AccessConfig(audience="aud-1").audiences == ("aud-1",)

    def test_several_tags_are_split(self):
        cfg = AccessConfig(audience="aud-dining, aud-city")
        assert cfg.audiences == ("aud-dining", "aud-city")

    def test_whitespace_and_blanks_are_ignored(self):
        assert AccessConfig(audience="  a , , b  ").audiences == ("a", "b")

    def test_no_tag_means_access_is_not_configured(self):
        cfg = AccessConfig(team_domain="t", audience="", allowed_emails=("a@b",))
        assert cfg.access_configured is False

    def test_a_blank_tag_string_does_not_count_as_configured(self):
        """"CF_ACCESS_AUD=" in a .env must not read as a working setup."""
        cfg = AccessConfig(team_domain="t", audience="   ", allowed_emails=("a@b",))
        assert cfg.access_configured is False

    def test_from_env_reads_a_list(self):
        cfg = AccessConfig.from_env({"CF_ACCESS_AUD": "one,two"})
        assert cfg.audiences == ("one", "two")


class TestReportDiagnostics:
    """A refusal count says something is wrong; the rule says what.

    The three causes need completely different fixes, and telling them apart
    from the number alone is impossible.
    """

    def test_by_rule_names_the_cause(self, config):
        gate = ShadowGate(config=config, verifier=reject(ValueError("bad aud")))
        for i in range(3):
            gate.observe(ip="8.8.8.8", token="t", path="/api/%d" % i, legacy_allowed=True)
        assert gate.report()["by_rule"] == {"token-invalid": 3}

    def test_by_rule_separates_causes(self, config):
        gate = ShadowGate(config=config, verifier=allow("stranger@else.com"))
        gate.observe(ip="8.8.8.8", token="t", path="/a", legacy_allowed=True)
        gate.observe(ip="8.8.8.8", token=None, path="/b", legacy_allowed=True)
        assert gate.report()["by_rule"] == {"email-not-allowed": 1, "no-token": 1}

    def test_a_clean_run_has_no_rules_to_report(self, config):
        gate = ShadowGate(config=config)
        gate.observe(ip="192.168.1.5", token=None, path="/a", legacy_allowed=True)
        report = gate.report()
        assert report["by_rule"] == {}
        assert report["safe_to_enforce"] is True


class TestUnobservedPaths:
    """"Not gated" and "not counted" are different questions."""

    def test_the_shadow_report_is_not_counted(self):
        assert "/api/access-shadow" in access.UNOBSERVED_PATHS

    def test_but_it_is_still_gated(self):
        """It reports the allow-list and the trusted networks, so it is not
        public — only excluded from the statistics."""
        assert "/api/access-shadow" not in access.EXEMPT_PATHS

    def test_everything_public_is_also_uncounted(self):
        """A path nobody has to authenticate for cannot tell you anything about
        whether authentication would have succeeded."""
        for path in access.EXEMPT_PATHS:
            assert path in access.UNOBSERVED_PATHS


class TestLoopbackIsTheContainerTalkingToItself:
    """Loopback is trusted, and the measurement is why.

    Taken from the real deployment rather than reasoned about, because getting it
    wrong opens the gate to every tunnel request:

        from inside the container            client_ip 127.0.0.1
        from the host shell, published port  client_ip 172.23.0.1

    Even a curl to `localhost:8090` on the host arrives as the docker bridge
    gateway, because the published port is proxied into the container. So nothing
    outside the container can present as loopback — to be seen as 127.0.0.1 you
    must already be executing inside it, where this gate protects nothing at all:
    such code can read the databases directly.

    It has to be trusted because the diagnostics run there. `check-sources.sh` and
    `check-merged.sh` both reach the app from inside the container, and both
    returned `403 Forbidden` the day `ACCESS_SHADOW_MODE` went to false —
    check-sources reporting, wrongly, that the *search* had failed.
    """

    def _config(self, **over):
        # `trust_loopback=True` explicitly: the library default is False so that a
        # TestClient peer, which reports 127.0.0.1, does not become trusted
        # everywhere. docker-compose.yml is what turns it on in the container.
        fields = dict(team_domain="", audience="", allowed_emails=(),
                      trusted_networks=("192.168.0.0/16",), trust_loopback=True)
        fields.update(over)
        return access.AccessConfig(**fields)

    def test_loopback_is_allowed_under_its_own_rule(self):
        """Its own rule, not a CIDR folded into TRUSTED_NETWORKS, so /whoami can
        say which of the two reasons let a request through."""
        for ip in ("127.0.0.1", "127.5.5.5", "::1"):
            decision = access.decide(ip=ip, token=None, config=self._config())
            assert decision.allowed is True, ip
            assert decision.rule == "loopback", ip
            assert "inside the container" in decision.why, ip

    def test_the_docker_bridge_gateway_is_not_trusted(self):
        """**The one shortcut that would actually open the gate.** cloudflared on
        the host reaches the app through the published port and arrives as this
        address, exactly as the host's own curl did — so trusting it would admit
        every tunnel request with no token."""
        decision = access.decide(ip="172.23.0.1", token=None, config=self._config())
        assert decision.allowed is False
        assert decision.rule == "no-token"

    def test_no_private_range_is_trusted_by_accident(self):
        for ip in ("172.17.0.1", "10.0.0.5", "169.254.1.1", "8.8.8.8", "::2"):
            decision = access.decide(ip=ip, token=None, config=self._config())
            assert decision.allowed is False, ip

    def test_a_configured_network_still_works(self):
        decision = access.decide(ip="192.168.1.9", token=None, config=self._config())
        assert decision.allowed is True
        assert decision.rule == "trusted-network"

    def test_it_can_be_switched_off(self):
        """For the one shape where the measurement does not hold: the app running
        directly on a host, not in a container, with cloudflared beside it."""
        decision = access.decide(ip="127.0.0.1", token=None,
                                 config=self._config(trust_loopback=False))
        assert decision.allowed is False
        assert decision.rule == "no-token"

    def test_the_default_is_off_and_the_container_opts_in(self):
        """A default of True made every refusal in the suite untestable through
        TestClient, which reports 127.0.0.1 for every request it makes."""
        assert access.AccessConfig(team_domain="", audience="",
                                   allowed_emails=()).trust_loopback is False

        import pathlib
        import re

        compose = pathlib.Path(__file__).resolve().parents[1] / "docker-compose.yml"
        text = compose.read_text(encoding="utf-8")
        assert re.search(r'TRUST_LOOPBACK: "\$\{TRUST_LOOPBACK:-true\}"', text), (
            "the container has to turn it on, or the diagnostics stay refused")

    def test_the_flag_is_read_from_the_environment(self):
        for raw, expected in (("false", False), ("0", False), ("no", False),
                              ("off", False), ("true", True), ("1", True),
                              ("", False), ("yes", True)):
            config = access.AccessConfig.from_env({"TRUST_LOOPBACK": raw})
            assert config.trust_loopback is expected, raw

    def test_is_loopback_rejects_what_is_not_an_address(self):
        for value in (None, "", "not-an-ip", "127.0.0.256", "localhost"):
            assert access.is_loopback(value) is False, value

    def test_trusting_loopback_does_not_make_the_gate_look_configured(self):
        """`enforced` must still depend on real configuration. If loopback alone
        counted, an install with nothing set would start enforcing."""
        bare = access.AccessConfig(team_domain="", audience="", allowed_emails=(),
                                   trusted_networks=())
        assert bare.enforced is False
        decision = access.decide(ip="8.8.8.8", token=None, config=bare)
        assert decision.rule == "not-configured"


# ── Service tokens: the Home Screen widgets, off the tailnet ─────────────────


class TestServiceToken:
    """A widget cannot sign in through a browser, so it sends an Access service
    token; Cloudflare's JWT then names the token's Client ID in `common_name`
    and carries no email. It may read the widget answer and nothing else."""

    ID = "0123456789abcdef0123456789abcdef.access"

    @pytest.fixture
    def cfg(self, config):
        from dataclasses import replace
        return replace(config, service_tokens=(self.ID,))

    def service(self, common_name=ID):
        return lambda token, cfg: {"type": "app", "sub": "", "common_name": common_name}

    def test_a_listed_token_reads_the_widgets(self, cfg):
        d = decide(ip="8.8.8.8", token="t", config=cfg, verifier=self.service(), path="/api/widgets")
        assert d.allowed and d.rule == "service-token"
        assert d.email is None

    @pytest.mark.parametrize("path", ["/api/home", "/api/money/overview", "/api/career/coach",
                                      "/api/widgets/", "/api/widgetsx", "/api/dining/first-screen", None])
    def test_and_nothing_else(self, cfg, path):
        d = decide(ip="8.8.8.8", token="t", config=cfg, verifier=self.service(), path=path)
        assert not d.allowed and d.rule == "service-token-path"

    @pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "PATCH"])
    def test_only_by_reading(self, cfg, method):
        d = decide(ip="8.8.8.8", token="t", config=cfg, verifier=self.service(),
                   path="/api/widgets", method=method)
        assert not d.allowed and d.rule == "service-token-path"

    def test_an_unlisted_token_is_refused_even_for_the_widgets(self, cfg):
        d = decide(ip="8.8.8.8", token="t", config=cfg, verifier=self.service("other.access"),
                   path="/api/widgets")
        assert not d.allowed and d.rule == "service-token-not-allowed"

    def test_none_listed_means_none_get_in(self, config):
        d = decide(ip="8.8.8.8", token="t", config=config, verifier=self.service(), path="/api/widgets")
        assert not d.allowed and d.rule == "service-token-not-allowed"

    def test_a_token_that_fails_verification_never_reaches_the_list(self, cfg):
        d = decide(ip="8.8.8.8", token="t", config=cfg, verifier=reject(ValueError("bad sig")),
                   path="/api/widgets")
        assert not d.allowed and d.rule == "token-invalid"

    def test_a_person_is_still_judged_by_email(self, cfg):
        d = decide(ip="8.8.8.8", token="t", config=cfg, path="/api/home",
                   verifier=lambda t, c: {"email": "someone@else.com", "common_name": self.ID})
        assert not d.allowed and d.rule == "email-not-allowed"

    def test_read_from_the_environment(self):
        cfg = AccessConfig.from_env({"CF_ACCESS_SERVICE_TOKENS": " a.access , b.access "})
        assert cfg.service_tokens == ("a.access", "b.access")


# ── People: owner and partner (2026-11-11) ───────────────────────────────────


@pytest.fixture
def people() -> AccessConfig:
    return AccessConfig(
        team_domain="example-team",
        audience="aud-abc123",
        allowed_emails=("me@example.com",),
        partner_emails=("her@example.com",),
        trusted_networks=("100.64.0.0/10",),
        service_tokens=("widget.access",),
    )


class TestWhoIsAsking:
    def test_a_listed_partner_email_is_the_partner(self, people):
        d = decide(ip="8.8.8.8", token="t", config=people, verifier=allow("her@example.com"))
        assert d.allowed and d.rule == "access-jwt-partner" and d.person == access.PARTNER
        assert d.email == "her@example.com"

    def test_the_owners_email_is_the_owner(self, people):
        d = decide(ip="8.8.8.8", token="t", config=people, verifier=allow("me@example.com"))
        assert d.allowed and d.rule == "access-jwt" and d.person == access.OWNER

    def test_case_does_not_change_who_it_is(self, people):
        d = decide(ip="8.8.8.8", token="t", config=people, verifier=allow(" HER@Example.COM "))
        assert d.person == access.PARTNER

    def test_a_trusted_network_loopback_and_no_configuration_are_the_owner(self, people):
        assert decide(ip="100.101.102.103", token=None, config=people).person == access.OWNER
        loopback = AccessConfig(trusted_networks=("100.64.0.0/10",), trust_loopback=True)
        assert decide(ip="127.0.0.1", token=None, config=loopback).person == access.OWNER
        assert decide(ip="8.8.8.8", token=None, config=AccessConfig()).person == access.OWNER

    def test_a_trusted_network_is_the_owner_even_with_a_partner_token(self, people):
        """The network rule comes first: she must not be on the tailnet."""
        d = decide(ip="100.101.102.103", token="t", config=people, verifier=allow("her@example.com"))
        assert d.rule == "trusted-network" and d.person == access.OWNER

    def test_a_service_token_is_a_widget_and_keeps_its_one_path(self, people):
        verify = lambda token, cfg: {"common_name": "widget.access", "sub": ""}   # noqa: E731
        ok = decide(ip="8.8.8.8", token="t", config=people, verifier=verify, path="/api/widgets")
        assert ok.allowed and ok.person == access.WIDGET
        assert not decide(ip="8.8.8.8", token="t", config=people, verifier=verify, path="/api/me").allowed

    def test_an_unlisted_email_is_refused_and_is_nobody(self, people):
        d = decide(ip="8.8.8.8", token="t", config=people, verifier=allow("stranger@example.com"))
        assert not d.allowed and d.rule == "email-not-allowed" and d.person == ""

    def test_a_token_that_fails_verification_is_never_the_partner(self, people):
        d = decide(ip="8.8.8.8", token="t", config=people, verifier=reject(ValueError("bad")))
        assert not d.allowed and d.rule == "token-invalid" and d.person == ""

    def test_no_token_off_the_network_is_nobody(self, people):
        d = decide(ip="8.8.8.8", token=None, config=people)
        assert not d.allowed and d.person == ""

    def test_a_token_with_no_email_is_not_the_partner(self, people):
        d = decide(ip="8.8.8.8", token="t", config=people, verifier=lambda t, c: {"sub": "x"})
        assert not d.allowed and d.rule == "token-without-email"

    def test_an_address_on_both_lists_is_refused_not_guessed(self):
        both = AccessConfig(team_domain="t", audience="a", allowed_emails=("x@example.com",),
                            partner_emails=("x@example.com",))
        d = decide(ip="8.8.8.8", token="t", config=both, verifier=allow("x@example.com"))
        assert not d.allowed and d.rule == "email-ambiguous"

    def test_partner_emails_alone_do_not_configure_the_tunnel(self):
        """The owner's list is what turns Access on; a partner list cannot do it for him."""
        only = AccessConfig(team_domain="t", audience="a", partner_emails=("her@example.com",))
        assert not only.access_configured
        d = decide(ip="8.8.8.8", token="t", config=AccessConfig(
            team_domain="t", audience="a", partner_emails=("her@example.com",), trusted_networks=("10.0.0.0/8",)),
            verifier=allow("her@example.com"))
        assert not d.allowed and d.rule == "access-not-configured"

    def test_the_decision_says_who_it_is(self, people):
        d = decide(ip="8.8.8.8", token="t", config=people, verifier=allow("her@example.com"))
        assert d.as_dict()["person"] == "partner"
        assert decide(ip="8.8.8.8", token=None, config=people).as_dict()["person"] is None


class TestPartnerConfig:
    def test_it_is_read_from_the_environment_lowercased_and_empty_by_default(self):
        assert AccessConfig.from_env({}).partner_emails == ()
        cfg = AccessConfig.from_env({"CF_ACCESS_PARTNER_EMAILS": " Her@Example.COM , other@x.test "})
        assert cfg.partner_emails == ("her@example.com", "other@x.test")

    def test_the_two_lists_are_separate(self):
        cfg = AccessConfig.from_env({"CF_ACCESS_ALLOWED_EMAILS": "me@x.test", "CF_ACCESS_PARTNER_EMAILS": "her@x.test"})
        assert cfg.allowed_emails == ("me@x.test",) and cfg.partner_emails == ("her@x.test",)
        assert cfg.ambiguous == ()

    def test_an_address_on_both_is_ambiguous_and_validate_says_so(self):
        cfg = AccessConfig.from_env({"CF_ACCESS_ALLOWED_EMAILS": "a@x.test", "CF_ACCESS_PARTNER_EMAILS": "A@x.test"})
        assert cfg.ambiguous == ("a@x.test",)
        with pytest.raises(access.AccessError):
            cfg.validate()


class TestTheViewer:
    def test_the_code_with_no_request_in_hand_is_the_owner(self):
        assert access.viewer() == access.OWNER and not access.is_partner()

    def test_it_is_the_partner_for_the_length_of_one_request_and_no_longer(self):
        marker = access.set_viewer(access.PARTNER)
        try:
            assert access.is_partner() and access.viewer() == access.PARTNER
        finally:
            access.reset_viewer(marker)
        assert access.viewer() == access.OWNER

    def test_a_person_it_does_not_know_is_the_most_restricted_never_the_owner(self):
        marker = access.set_viewer("admin")
        try:
            assert access.viewer() == access.PARTNER
        finally:
            access.reset_viewer(marker)
