"""Runs the shared access gate next to dining's own, without letting it decide.

`app/access.py` still governs every request. This module hands each one to
`core.access` as well and records where the two disagree, so the switchover is
made on evidence instead of hope.

Why it's worth the ceremony: the two gates check genuinely different things.
The old one trusts a plaintext `Cf-Access-Authenticated-User-Email` header; the
new one verifies Cloudflare's signature, audience and issuer. A wrong
`CF_ACCESS_AUD` is indistinguishable from a correct one until a real token
arrives — and being wrong means every tunnel request is refused, from a machine
you can only reach through the tunnel.

Read `GET /api/access-shadow` after a few days of ordinary use. `would_refuse`
is the number that matters: each one is a lockout that hasn't happened yet.
"""

from __future__ import annotations

import logging
from typing import Optional

from core.access import AccessConfig, ShadowGate

from app.config import settings

log = logging.getLogger(__name__)

_gate: Optional[ShadowGate] = None


def access_config() -> AccessConfig:
    """dining's settings, in the shape the shared gate expects.

    Note the trusted-network list is shared verbatim between old and new gates.
    That is what keeps the two agreeing on LAN and Tailscale traffic, so any
    disagreement the report shows is genuinely about token verification rather
    than about network parsing.
    """
    return AccessConfig(
        team_domain=settings.cf_team_domain,
        audience=settings.cf_access_aud,
        allowed_emails=tuple(settings.allowed_emails),
        trusted_networks=tuple(settings.trusted_network_list),
    )


def gate() -> Optional[ShadowGate]:
    """The process-wide shadow gate, or None when shadow mode is off."""
    global _gate
    if not settings.access_shadow_mode:
        return None
    if _gate is None:
        _gate = ShadowGate(config=access_config())
    return _gate


def reset() -> None:
    """Drop the accumulated observations. For tests, and after a config change."""
    global _gate
    _gate = None


def observe(request, legacy_allowed: bool) -> None:
    """Record what the shared gate would have done with this request.

    Never raises. A bug in the shadow path must not be able to take down the
    app it is only observing — that would make the safety mechanism the outage.
    """
    try:
        active = gate()
        if active is None:
            return
        active.observe(
            ip=request.client.host if request.client else None,
            token=request.headers.get("Cf-Access-Jwt-Assertion"),
            path=request.url.path,
            legacy_allowed=legacy_allowed,
        )
    except Exception:
        # gate() is inside the try on purpose: building the config reads
        # settings and can fail too, and a crash there would otherwise escape
        # into the middleware and 500 every request.
        log.exception("shadow access check failed (request was unaffected)")


def report() -> dict:
    active = gate()
    if active is None:
        return {
            "shadow_mode": False,
            "note": "ACCESS_SHADOW_MODE is off; core/access.py is not being consulted.",
        }
    body = {"shadow_mode": True}
    body.update(active.report())
    config = access_config()
    body["config"] = {
        "team_domain_set": bool(config.team_domain),
        "audience_set": bool(config.audience),
        "allowed_emails": list(config.allowed_emails),
        "trusted_networks": list(config.trusted_networks),
        "access_configured": config.access_configured,
    }
    if not config.access_configured:
        body["blocked_on"] = (
            "CF_TEAM_DOMAIN and CF_ACCESS_AUD must be set before the shadow gate can "
            "verify a token. Until then every tunnel request reports "
            "'access-not-configured' and the comparison is meaningless."
        )
    return body
