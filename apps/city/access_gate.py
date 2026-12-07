"""city's binding to the shared access gate.

The gate itself is the merged server's (`server/main.py`, `core/access.py`):
it decides every `/api/city/*` request, enforces the partner allow-list and
the write header, and sets who is asking (`core.access.viewer`). This module
keeps city's side of that.

**1. Observe.** `GET /api/access-shadow` reports what the shared gate would
decide for a request (`observe`), from city's own process. It dates from when
city ran alone (as `app.py`, before Phase 4) with no gate of its own; under
the merged server it refuses nothing itself.

**2. Identify.** `verified_user_key` derives a person's key from a *verified*
Access token. The derivation is deliberately unchanged from the original
`app.py` (`sha256(lowercased email)[:16]` behind a `u_` prefix), so a user who
already has saved digests keeps them. Get this wrong and every existing digest
silently orphans into a directory nobody looks in again.

**3. Whose rows.** `saved_scope` is the one rule every reader of saved events
(and follows, and digest folders) uses: the partner's are hers alone; the
owner's are everyone's but hers. A request nothing identifies is the owner's,
so the anonymous per-browser cookie in city.py's `_current_user_key` no longer
decides what he sees, only (when no Access email is configured) which folder
a new digest lands in.
"""

from __future__ import annotations

import hashlib
import logging
import os
from typing import Optional

from core.access import AccessConfig, Decision, ShadowGate, decide

log = logging.getLogger(__name__)

FEATURE = "city"


def _flag(name: str, default: bool) -> bool:
    raw = (os.environ.get(name) or "").strip().lower()
    if not raw:
        return default
    return raw in ("1", "true", "yes", "on")


def shadow_mode() -> bool:
    return _flag("ACCESS_SHADOW_MODE", True)


def config() -> AccessConfig:
    """Read straight from the environment — city has no settings object."""
    return AccessConfig.from_env()


_gate: Optional[ShadowGate] = None


def gate() -> Optional[ShadowGate]:
    global _gate
    if not shadow_mode():
        return None
    if _gate is None:
        _gate = ShadowGate(config=config())
    return _gate


def reset() -> None:
    """Drop accumulated observations. For tests, and after a config change."""
    global _gate
    _gate = None


# ── Identity ─────────────────────────────────────────────────────────────────


def user_key_for_email(email: str) -> str:
    """The existing derivation, kept byte-for-byte.

    city has produced `u_ + sha256(lowercased email)[:16]` since the digests
    feature shipped. Changing it would orphan every saved digest into a
    directory nothing reads.
    """
    normalized = (email or "").strip().lower()
    if not normalized:
        return ""
    return "u_" + hashlib.sha256(normalized.encode()).hexdigest()[:16]


def verified_user_key(ip: Optional[str], token: Optional[str]) -> str:
    """Who this request is, according to a *verified* token. "" if unknown.

    Unlike city.py's header fallbacks in `_current_user_key`, a forged header cannot reach another
    person's digests through this path — the signature has to check out first.
    Returns "" rather than raising when Access is unconfigured or the token is
    bad, so the caller can fall back to the owner's default.
    """
    cfg = config()
    if not cfg.access_configured or not token:
        return ""
    result = decide(ip=ip, token=token, config=cfg)
    # `trusted-network` short-circuits before the token is examined, so it
    # proves nothing about identity even though it permits the request.
    if result.rule != "access-jwt" or not result.email:
        return ""
    return user_key_for_email(result.email)


# ── Whose saved events ───────────────────────────────────────────────────────


def partner_user_keys() -> list:
    """The `user_key`s the partner's saved events are kept under, one per partner email."""
    keys = [user_key_for_email(e) for e in config().partner_emails]
    return [k for k in keys if k]


def saved_scope(person: str = "owner") -> tuple:
    """Whose saved events a reader sees, as an SQL clause on `user_key` and its arguments.

    The one rule every reader of `saved_events` follows, the screens and the
    jobs alike: the partner's are hers alone; the owner's are everyone's but
    hers (as it was with one user, so rows saved before the partner existed,
    or without an identity, stay his). With no partner email known she has none.
    """
    keys = partner_user_keys()
    if person == "partner":
        return (" AND user_key IN ({})".format(",".join("?" * len(keys))), keys) if keys else (" AND 0", [])
    return (" AND user_key NOT IN ({})".format(",".join("?" * len(keys))), keys) if keys else ("", [])


# ── Observation ──────────────────────────────────────────────────────────────


def observe(
    *, ip: Optional[str], token: Optional[str], path: str
) -> Optional[Decision]:
    """Record what the shared gate would have done with this request.

    `legacy_allowed=True` unconditionally, and that is the honest encoding:
    city has no gate, so today every request that arrives is allowed. Every
    disagreement is therefore something the new gate would newly refuse — which
    is exactly the list worth reading before turning it on.

    Never raises. A bug in the observer must not take down the app it observes.
    """
    try:
        active = gate()
        if active is None:
            return None
        return active.observe(ip=ip, token=token, path=path, legacy_allowed=True)
    except Exception:
        # gate() is inside the try on purpose: building the config reads the
        # environment and can fail too, and a crash there would otherwise
        # escape into the before_request hook and 500 the whole app.
        log.exception("shadow access check failed (request was unaffected)")
        return None


def report() -> dict:
    active = gate()
    if active is None:
        return {
            "shadow_mode": False,
            "note": "ACCESS_SHADOW_MODE is off; core/access.py is not being consulted.",
        }
    cfg = config()
    body = {"shadow_mode": True, "feature": FEATURE}
    body.update(active.report())
    body["config"] = {
        "team_domain_set": bool(cfg.team_domain),
        "audience_set": bool(cfg.audience),
        "allowed_emails": list(cfg.allowed_emails),
        "trusted_networks": list(cfg.trusted_networks),
        "access_configured": cfg.access_configured,
    }
    body["note"] = (
        "city has no access gate today, so every observed request is currently "
        "allowed. 'would_refuse' is what turning the gate on would newly refuse."
    )
    if not cfg.access_configured:
        body["blocked_on"] = (
            "CF_TEAM_DOMAIN, CF_ACCESS_AUD and an allowed-email list must all be set "
            "before a token can be verified. Until then every tunnel request reports "
            "'access-not-configured' and the comparison is meaningless."
        )
    return body
