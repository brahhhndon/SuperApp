"""Who gets in.

One gate for all three features, replacing three implementations that disagreed
about how much to trust. The disagreement mattered:

  * kitchen verified the signed Access JWT against Cloudflare's JWKS. Correct.
  * dining trusted the plaintext ``Cf-Access-Authenticated-User-Email`` header.
  * city trusted that same header behind a flag.

Anything that can reach the container can write a header. Only a signature
proves who sent it, so the JWT is what this module checks and the plaintext
email header is never consulted at all.

Two ways in, and both are needed:

  * **Through the Cloudflare tunnel.** Access authenticates at the edge and
    signs a JWT naming the user. Verified against the team's JWKS, checked for
    audience and issuer, then the email is checked against an allow-list.
  * **From your own network.** LAN and Tailscale traffic carries no Access
    header at all. Without this rule, turning the email check on would lock out
    every route that isn't the tunnel — including the one you'd use to fix it.

The network check uses the **direct peer address**, never ``X-Forwarded-For``.
That header is written by whatever sits upstream and can claim anything;
believing it would let a stranger in by asking nicely. Docker bridge subnets are
deliberately never trusted — a container on the same bridge is not "your
network".

Unlike the two ports it replaces, the CIDR check here handles IPv6, because
Tailscale hands out addresses in ``fd7a:115c:a1e0::/48`` and kitchen's IPv4-only
bit arithmetic silently answered "not trusted" for every one of them.
"""

from __future__ import annotations

import contextlib
import contextvars
import ipaddress
import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Generator, List, Optional, Sequence, Tuple

log = logging.getLogger(__name__)

# Reachable without authenticating: the container healthcheck, and the
# diagnostic that tells you why you're being turned away. Anything added here is
# public to whatever can reach the port, so keep the list short and boring.
EXEMPT_PATHS: Tuple[str, ...] = ("/healthz", "/livez", "/api/whoami")

# Writes must carry this header, which every call from the app sends
# (web/src/shared/api.js). A page on another site can't add it: a form post
# can't set headers, and a script adding one needs a CORS preflight this app
# never answers. So a forged write from elsewhere (from a browser on the
# tailnet, trusted by address, or with the Access cookie) is refused, where
# FastAPI's JSON-only bodies left bodiless POSTs open: run a schedule, send a
# test push, undo (sweep, 2026-11-05).
CSRF_HEADER = "X-Requested-With"
CSRF_VALUE = "XMLHttpRequest"
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
# Writers that are not the app's pages, each guarded another way:
#   /api/mcp     Claude's MCP clients, which send no such header; the endpoint
#                checks Origin itself (server/mcp.py origin_ok), so a browser
#                page elsewhere still can't drive it.
#   /api/vitals  navigator.sendBeacon, which can't set headers; it records page
#                timings and nothing else, so a forged one is noise.
CSRF_EXEMPT: Tuple[str, ...] = ("/api/mcp", "/api/vitals")
# Real form posts from the app's own pages. A form can't carry the header, and
# iOS only offers a calendar file to Calendar when it arrives by navigation
# (apps/city/city.py event_ics). The route turns the fields sent to it into a
# file and changes nothing; the browser's own Sec-Fetch-Site still turns away a
# form on another site. Who is asking is checked after this, as for any route.
CSRF_FORMS: Tuple[str, ...] = ("/api/city/event.ics",)


def csrf_ok(method: str, path: str, headers: Any) -> bool:
    """True when a request may write: a read, an exempt path, a write that
    carries the app's header, or one of the app's own form posts."""
    if method.upper() not in UNSAFE_METHODS or path in CSRF_EXEMPT:
        return True
    if (headers.get(CSRF_HEADER) or "").strip() == CSRF_VALUE:
        return True
    # A browser too old to send Sec-Fetch-Site sends nothing: allowed, as the route writes nothing.
    return method.upper() == "POST" and path in CSRF_FORMS and \
        (headers.get("Sec-Fetch-Site") or "same-origin").strip().lower() == "same-origin"


# ── Host allow-list (DNS rebinding) ──────────────────────────────────────────
#
# A tailnet peer is the owner with no token, so the name a browser used to reach
# the server matters: a page on `evil.example` whose DNS answer flips to the
# server's tailnet address is same-origin with itself, may set the CSRF header and
# read every answer, and arrives from the owner's own 100.x address (review Nov 15,
# server-deploy F1). Browsers always send the name they resolved as `Host`, so the
# gate refuses any name that is not this server's, with 421 Misdirected Request,
# before identity is looked at. Allowed (decided Nov 15): an IP literal (v4 or v6;
# the tailnet and the LAN by address are never locked out), `localhost`, any
# `*.ts.net` MagicDNS name, the host of OAUTH_REDIRECT_URI (the tunnel hostname;
# MAIL_REDIRECT_URI and PARTNER_CALENDAR_REDIRECT_URI too, which default to that
# same host, so a callback set apart from it still lands), and any name in the
# optional ALLOWED_HOSTS (comma list). A rebinding attacker controls the name, not
# the address, and none of those names is theirs.
HOST_REDIRECT_SETTINGS: Tuple[str, ...] = (
    "OAUTH_REDIRECT_URI", "MAIL_REDIRECT_URI", "PARTNER_CALENDAR_REDIRECT_URI",
)


def _bare_host(raw: Optional[str]) -> str:
    """The name in a Host header or an Origin, lowercased, without scheme, port,
    brackets or a trailing dot. "" for nothing usable."""
    value = (raw or "").strip().lower()
    value = re.sub(r"^[a-z][a-z0-9+.-]*://", "", value)
    value = value.split("/", 1)[0]
    if value.startswith("["):
        end = value.find("]")
        return value[1:end] if end > 0 else ""
    if value.count(":") == 1:
        value = value.split(":", 1)[0]
    return value.rstrip(".")


def allowed_hosts(env: Optional[Dict[str, str]] = None) -> Tuple[str, ...]:
    """The configured names (beyond IP literals, localhost and *.ts.net)."""
    env = os.environ if env is None else env
    names = []
    for setting in HOST_REDIRECT_SETTINGS:
        name = _bare_host(env.get(setting) or "")
        if name:
            names.append(name)
    for entry in (env.get("ALLOWED_HOSTS") or "").split(","):
        name = _bare_host(entry)
        if name:
            names.append(name)
    return tuple(names)


def host_allowed(host: Optional[str], env: Optional[Dict[str, str]] = None) -> bool:
    """True when `host` (a Host header, or an Origin) names this server."""
    name = _bare_host(host)
    if not name:
        return False
    try:
        ipaddress.ip_address(name.split("%", 1)[0])
        return True
    except ValueError:
        pass
    if name == "localhost" or name.endswith(".ts.net"):
        return True
    return name in allowed_hosts(env)


# What the gate judges at all. The shell and its assets are not data; every
# path under these prefixes is, so a future /hooks/x is gated until it is
# exempted by name.
GATED_PREFIXES: Tuple[str, ...] = ("/api/", "/auth/", "/hooks/")

# Paths kept out of the shadow *statistics*. A superset of EXEMPT_PATHS, and
# deliberately not the same list, because "not gated" and "not counted" are
# different questions:
#
#   /api/access-shadow must stay *gated* — it reports the allow-list and the
#   trusted networks, so it is not public. But it must not be *counted*, because
#   reading the report is not traffic the gate exists to judge. Counting it means
#   the instrument measures itself: every check adds one refusal, and
#   would_refuse can never reach zero while anyone is watching it.
UNOBSERVED_PATHS: Tuple[str, ...] = EXEMPT_PATHS + ("/api/access-shadow",)

# What an Access *service token* may read, and nothing else: GET only. A
# Home Screen widget cannot sign in through a browser, so off the tailnet it
# authenticates with a service token, and Cloudflare signs a JWT with the
# token's Client ID in `common_name`, an empty `sub` and no email (verified
# against developers.cloudflare.com, "Application token", Nov 2). The widget
# answer carries no Money or Career and never names a surprise
# (server/widgets.py). Cloudflare's docs offer no way to hold a token to one
# path, so this list is where it is held (Nov 2).
SERVICE_TOKEN_PATHS: Tuple[str, ...] = ("/api/widgets",)

JWT_HEADER = "Cf-Access-Jwt-Assertion"

# A request carrying this header is not counted in the shadow statistics.
#
# UNOBSERVED_PATHS handles the report endpoint, but not the rest of the problem:
# check-merged.sh probes /api/dining/restaurants and five other real paths from
# the host, over the Docker bridge, with no Access token. Those are exactly what
# the gate would refuse, so every run of the health check adds refusals to the
# log the health check exists to read — and would_refuse can never return to
# zero once you have run it. Reading the report before probing (which the script
# does) only protects the *current* run; the next one still sees them.
#
# Two deliberate limits on what this does:
#
#   * It suppresses *counting*, never the decision. The header is consulted only
#     inside the shadow branch; when the gate is enforcing it is not read at all,
#     so it can never be a way past the gate.
#   * Suppressed requests are still counted, as `diagnostic_probes` in the
#     report. Anything on the LAN could send this header, so it must not be a way
#     to make traffic *invisible* — only a way to keep known-local probes out of
#     a number that is about tunnel traffic. A count that climbs when you did not
#     run the script is itself worth seeing.
DIAGNOSTIC_HEADER = "X-Diagnostic-Probe"

# Cloudflare Access signs with RS256. Pinning the algorithm list is not
# decoration: accepting whatever the token's own header asks for is how you get
# talked into verifying an HS256 token against the public key as its secret.
_ALGORITHMS = ["RS256"]


class AccessError(Exception):
    """Configuration is missing or wrong, as opposed to a request being refused."""


@dataclass(frozen=True)
class AccessConfig:
    """Everything the gate needs, read once at startup.

    Passed in rather than reached for, so a feature can hand this module its own
    settings object and tests can build one inline without touching os.environ.
    """

    team_domain: str = ""
    # One or more Application Audience tags, comma-separated in the environment.
    #
    # Plural because a tag belongs to a Cloudflare Access *application*, not to
    # an account: three hostnames behind Access means three applications and
    # three different tags. Accepting a list means one deployment can sit behind
    # more than one — which is the state during the migration, and again briefly
    # in Phase 4 when everything moves to a single hostname.
    audience: str = ""
    allowed_emails: Tuple[str, ...] = ()
    trusted_networks: Tuple[str, ...] = ()
    # Whether a request whose peer address is loopback is trusted.
    #
    # **Off by default, and the container turns it on** — `docker-compose.yml`
    # sets TRUST_LOOPBACK=true. That split is deliberate rather than timid.
    #
    # The property actually being trusted is "this request did not come from
    # outside the process's own host". In the container, loopback proves that:
    # measured, a curl from the *host* to the published port arrives as the bridge
    # gateway, so only code already inside can present as 127.0.0.1. In a test,
    # loopback proves nothing — Starlette's TestClient reports 127.0.0.1 for every
    # request it makes. Two different facts that happen to share an address, and
    # only the deployment knows which one it has.
    #
    # So the safe reading is the default: a default of True made every refusal in
    # the suite untestable through TestClient, across all four sections, which is
    # how this was caught.
    trust_loopback: bool = False
    # Client IDs of the Access service tokens let in, and only to
    # SERVICE_TOKEN_PATHS. An ID is not a secret (the secret stays between the
    # widget and Cloudflare's edge); this names which tokens count.
    service_tokens: Tuple[str, ...] = ()
    # Emails let in through the tunnel as the *partner* rather than the owner
    # (2026-11-11: the owner's partner signs in with Google, as he does). Not a
    # second allow-list for the same person: her requests are held to
    # PARTNER_RULES below and are refused anywhere those do not name. Never
    # also in `allowed_emails` (`ambiguous`).
    partner_emails: Tuple[str, ...] = ()
    # The deployment says it must not run open (docker-compose.yml sets
    # ACCESS_FAIL_CLOSED=true). A redeploy that lost .env, or a gate left in
    # shadow, then refuses to boot instead of admitting every request as the
    # owner (Nov 13 review, Fix-first 9). A laptop leaves it unset, and
    # ACCESS_ALLOW_OPEN=1 is the one deliberate way past it on a server.
    fail_closed: bool = False
    allow_open: bool = False

    @property
    def ambiguous(self) -> Tuple[str, ...]:
        """Emails on both lists. Neither reading is safe to guess, so the gate
        refuses them (`email-ambiguous`) and startup refuses to boot (`validate`)."""
        return tuple(e for e in self.partner_emails if e in self.allowed_emails)

    def validate(self, shadow: bool = False) -> None:
        """Raise AccessError for a configuration that cannot be read one way.

        `shadow`: the gate is observing, refusing nothing. A partner address in that
        state is a configuration that does not do what it says: shadow mode admits a
        request with no token (the LAN) or one that fails to verify (a JWKS fetch, a
        rotated AUD) as the OWNER, so her limits would hold only while her token
        verifies. The server refuses to start rather than run that way."""
        if self.fail_closed and not self.allow_open:
            if not self.enforced:
                raise AccessError(
                    "ACCESS_FAIL_CLOSED is set and nothing is configured (CF_TEAM_DOMAIN, CF_ACCESS_AUD "
                    "and CF_ACCESS_ALLOWED_EMAILS, or TRUSTED_NETWORKS): the gate would admit every "
                    "request as the owner. Restore .env, or set ACCESS_ALLOW_OPEN=1 to run open on purpose.")
            if shadow:
                raise AccessError(
                    "ACCESS_FAIL_CLOSED is set while ACCESS_SHADOW_MODE is on: shadow mode admits a "
                    "request whose token fails to verify (a typo in CF_TEAM_DOMAIN, a rotated AUD) as "
                    "the owner. Set ACCESS_SHADOW_MODE=false, or ACCESS_ALLOW_OPEN=1 to observe on purpose.")
        if self.ambiguous:
            raise AccessError(
                "CF_ACCESS_PARTNER_EMAILS and CF_ACCESS_ALLOWED_EMAILS both list {}: one address "
                "cannot be both the owner and the partner".format(", ".join(self.ambiguous)))
        if self.partner_emails and not self.access_configured:
            raise AccessError(
                "CF_ACCESS_PARTNER_EMAILS is set but Cloudflare Access is not configured "
                "(CF_TEAM_DOMAIN, CF_ACCESS_AUD and CF_ACCESS_ALLOWED_EMAILS): the gate would be "
                "off and every request, hers included, would be the owner's.")
        if self.partner_emails:
            # Her Notion user id is required before she can sign in (the owner, 2026-11-12): what she adds and
            # edits in Notion is recorded by that id, and without it a person nobody mapped could not be told
            # from her. Imported here, not at the top: attribution reads this module for who is asking.
            from core import attribution
            if "partner" not in attribution.notion_people().values():
                raise AccessError(
                    "CF_ACCESS_PARTNER_EMAILS is set but ATTRIBUTION_NOTION_USERS names no Notion user for the partner "
                    "(add <her Notion user id>=partner). She must have a Notion account in the workspace first; the "
                    "member list shows her id.")
        if shadow and self.partner_emails:
            raise AccessError(
                "CF_ACCESS_PARTNER_EMAILS is set while ACCESS_SHADOW_MODE is on. Shadow mode "
                "admits a request whose token does not verify as the owner, so the partner's "
                "limits would not hold. Set ACCESS_SHADOW_MODE=false (after GET /api/access-shadow "
                "reports would_refuse: 0) before she signs in, or clear CF_ACCESS_PARTNER_EMAILS.")

    @property
    def audiences(self) -> Tuple[str, ...]:
        """Every accepted AUD tag. A token matching any one of them is valid,
        which is what PyJWT does when handed a list."""
        return _split(self.audience)

    @property
    def access_configured(self) -> bool:
        """Can a tunnel request ever be approved?"""
        return bool(self.team_domain and self.audiences and self.allowed_emails)

    @property
    def enforced(self) -> bool:
        """Is anything being checked at all?

        False means every request is allowed. That is the right default for a
        laptop and a dangerous one for a server, so `warn_if_open` says so out
        loud at startup rather than leaving it to be discovered.
        """
        return bool(self.access_configured or self.trusted_networks)

    @property
    def issuer(self) -> str:
        return "https://{}.cloudflareaccess.com".format(self.team_domain)

    @property
    def jwks_url(self) -> str:
        return "{}/cdn-cgi/access/certs".format(self.issuer)

    @classmethod
    def from_env(cls, env: Optional[Dict[str, str]] = None) -> "AccessConfig":
        """Read the environment, accepting the names all three apps already use.

        dining spelled the allow-list ``CF_ACCESS_ALLOWED_EMAILS`` and the CIDR
        list ``TRUSTED_NETWORKS``; kitchen used ``ALLOWED_ACCESS_EMAILS`` and
        ``TRUSTED_CIDRS``. Both spellings are accepted so neither app's existing
        .env stops working the moment it switches to this module. The dining
        spelling wins if somehow both are set.
        """
        env = os.environ if env is None else env

        def first(*names: str) -> str:
            for name in names:
                value = (env.get(name) or "").strip()
                if value:
                    return value
            return ""

        return cls(
            team_domain=first("CF_TEAM_DOMAIN"),
            audience=first("CF_ACCESS_AUD"),
            allowed_emails=_split_lower(
                first("CF_ACCESS_ALLOWED_EMAILS", "ALLOWED_ACCESS_EMAILS")
            ),
            trusted_networks=_split(first("TRUSTED_NETWORKS", "TRUSTED_CIDRS")),
            trust_loopback=_flag(first("TRUST_LOOPBACK"), default=False),
            service_tokens=_split(first("CF_ACCESS_SERVICE_TOKENS")),
            partner_emails=_split_lower(first("CF_ACCESS_PARTNER_EMAILS")),
            fail_closed=_flag(first("ACCESS_FAIL_CLOSED"), default=False),
            allow_open=_flag(first("ACCESS_ALLOW_OPEN"), default=False),
        )


def _flag(raw: str, default: bool) -> bool:
    if not raw:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _split(raw: str) -> Tuple[str, ...]:
    return tuple(part.strip() for part in (raw or "").split(",") if part.strip())


def _split_lower(raw: str) -> Tuple[str, ...]:
    return tuple(part.lower() for part in _split(raw))


@dataclass(frozen=True)
class Decision:
    """What the gate decided, and enough detail to explain it to a person.

    ``rule`` is stable and machine-readable — assert on it in tests, grep for it
    in logs. ``why`` is prose meant to be read in a log line or a /whoami body
    at the moment someone is locked out and confused.
    """

    allowed: bool
    rule: str
    why: str
    ip: Optional[str] = None
    email: Optional[str] = None
    # Who an allowed request is: OWNER (a trusted source or his email), PARTNER
    # (a verified, listed partner email), or WIDGET (a service token). Empty on a
    # refusal. The only way to be PARTNER is a verified token naming a listed
    # email; nothing about a request can turn it into OWNER.
    person: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return {
            "allowed": self.allowed,
            "rule": self.rule,
            "reason": self.why,
            "client_ip": self.ip,
            "access_email": self.email,
            "person": self.person or None,
        }


# ── Network ──────────────────────────────────────────────────────────────────


def parse_networks(entries: Sequence[str]) -> List[Any]:
    """CIDRs that parse. A typo is dropped with a warning rather than raising:
    one bad entry should not take the whole gate down, and the warning is what
    tells you the entry you meant to add isn't doing anything."""
    out: List[Any] = []
    for entry in entries:
        try:
            out.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            log.warning("trusted networks: %r isn't a valid CIDR, ignoring", entry)
    return out


def wide_networks(entries: Sequence[str]) -> List[str]:
    """Trusted entries that cover more than one device (wider than /32 or /128).

    A trusted network is read as the OWNER, Career and private purchases
    included, so a whole tailnet CIDR makes any device that ever joins it the
    owner (a shared Plex or Home Assistant node is the usual way). Startup says
    so; listing each of the owner's devices as a /32 is the narrow form."""
    out: List[str] = []
    for net in parse_networks(entries):
        if net.num_addresses > 1:
            out.append(str(net))
    return out


def is_loopback(ip: Optional[str]) -> bool:
    """True for 127.0.0.0/8 and ::1 — a peer inside this process's own host.

    Its own function rather than a CIDR in the trusted list, because it means
    something different from "a machine I trust on the LAN" and `/whoami` should
    be able to say so.
    """
    if not ip:
        return False
    try:
        return ipaddress.ip_address(ip).is_loopback
    except ValueError:
        return False


def is_trusted_network(ip: Optional[str], networks: Sequence[Any]) -> bool:
    if not ip:
        return False
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return False
    for network in networks:
        # An IPv4 address is never "in" an IPv6 network; ipaddress raises
        # TypeError on the comparison rather than returning False.
        if address.version != network.version:
            continue
        if address in network:
            return True
    return False


def normalize_ip(raw: Optional[str]) -> Optional[str]:
    """Strip the ``::ffff:`` prefix a dual-stack socket puts on IPv4 peers.

    Without this, a LAN address arrives as ``::ffff:192.168.1.10``, fails to
    match ``192.168.0.0/16``, and the gate refuses traffic it was configured to
    allow — with nothing in the log to suggest why.
    """
    if not raw:
        return None
    value = raw.strip()
    if value.lower().startswith("::ffff:") and "." in value:
        return value[7:]
    return value


# ── JWT ──────────────────────────────────────────────────────────────────────

# PyJWKClient fetches the team's public keys over HTTPS and caches them. One per
# JWKS URL, kept for the process's life — rebuilding it per request would mean a
# network round trip on every call.
_jwks_clients: Dict[str, Any] = {}


def _jwks_client(config: AccessConfig) -> Any:
    url = config.jwks_url
    if url not in _jwks_clients:
        try:
            from jwt import PyJWKClient
        except ImportError as exc:  # pragma: no cover - dependency is declared
            raise AccessError(
                "PyJWT[crypto] is required to verify Access tokens"
            ) from exc
        # timeout=5, not PyJWT's 30: a slow Cloudflare cert endpoint holds the request
        # that needed a key for this long, and /livez's healthcheck gives up at 5s
        # (review Nov 15, core F12; the gate also runs this off the event loop).
        _jwks_clients[url] = PyJWKClient(url, cache_keys=True, timeout=5)
    return _jwks_clients[url]


def reset_jwks_cache() -> None:
    """Drop cached JWKS clients. For tests, and for a config reload."""
    _jwks_clients.clear()


def verify_jwt(token: str, config: AccessConfig) -> Dict[str, Any]:
    """Verify a Cloudflare Access token and return its claims.

    Raises on anything wrong — bad signature, wrong audience, wrong issuer,
    expired. Callers turn that into a refusal; this function never decides
    policy, only authenticity.
    """
    import jwt as pyjwt

    signing_key = _jwks_client(config).get_signing_key_from_jwt(token)
    return pyjwt.decode(
        token,
        signing_key.key,
        algorithms=_ALGORITHMS,
        # A list: the token is valid if its `aud` matches any configured tag.
        audience=list(config.audiences),
        issuer=config.issuer,
    )


# ── People ───────────────────────────────────────────────────────────────────
#
# The app was one person's. On 2026-11-11 the owner asked to let his partner in
# to Today, Date Night, Recipe Box, NYC Today, Trip and Money, and not Career,
# signing in with Google as he does (Cloudflare Access with its Google identity
# provider; nothing here depends on the provider, only on the verified email).
#
# **Who is asking is decided once, per request, in the gate** (`Decision.person`)
# and published two ways: `request.state.person` and `viewer()`, a ContextVar
# for code with no request in hand (a privacy filter, a search). It is OWNER
# anywhere no one is being told apart: a trusted network, loopback, the jobs the
# scheduler runs. Only a verified token naming a listed partner email is
# PARTNER.
#
# **A partner's reach is an allow-list, and the default is no.** PARTNER_RULES
# names what she may call; a route added later is refused to her until someone
# adds it here. The failure that costs a bug report ("she can't open X") is the
# one chosen over the failure that costs a secret (a deny-list that forgot X).

OWNER = "owner"
PARTNER = "partner"
WIDGET = "widget"

# The refusal's `rule`: stable, asserted on in tests and greppable in logs.
PERSON_NOT_ALLOWED = "person-not-allowed"

_viewer: "contextvars.ContextVar[str]" = contextvars.ContextVar("access_viewer", default=OWNER)


def viewer() -> str:
    """Who the code running now is acting for: OWNER unless the gate said PARTNER."""
    return _viewer.get()


def is_partner() -> bool:
    return viewer() == PARTNER


def set_viewer(person: str) -> "contextvars.Token[str]":
    """Set by the gate for the length of one request; give the token to `reset_viewer`.
    A person it does not know is the most restricted one, never the owner."""
    return _viewer.set(person if person in (OWNER, PARTNER, WIDGET) else PARTNER)


def reset_viewer(token: "contextvars.Token[str]") -> None:
    _viewer.reset(token)


@contextlib.contextmanager
def as_the_app() -> Generator[None]:
    """Run as the server does when a schedule fires, not as whoever asked.
    A pull-to-refresh the partner makes starts a sync, and a sync reads and writes
    the whole of what is there: it must not read it as her (privacy.show and the
    tag lists would answer to her) nor decide anything by who asked."""
    token = set_viewer(OWNER)
    try:
        yield
    finally:
        reset_viewer(token)


# The verified email behind the person, for code that keeps something per
# person and has no request in hand (Today reads NYC Today's saved events, which
# are kept per verified email). "" wherever no one is told apart.
_viewer_email: "contextvars.ContextVar[str]" = contextvars.ContextVar("access_viewer_email", default="")


def viewer_email() -> str:
    return _viewer_email.get()


def set_viewer_email(email: Optional[str]) -> "contextvars.Token[str]":
    return _viewer_email.set((email or "").strip().lower())


def reset_viewer_email(token: "contextvars.Token[str]") -> None:
    _viewer_email.reset(token)


_READ = frozenset({"GET", "HEAD"})
_ANY: Optional[frozenset] = None            # any method

Rule = Tuple[Optional[frozenset], "re.Pattern[str]"]


def _rules(*entries: Tuple[Any, str]) -> Tuple[Rule, ...]:
    out = []
    for methods, pattern in entries:
        if methods is None or isinstance(methods, frozenset):
            allowed = methods
        else:
            allowed = frozenset([methods] if isinstance(methods, str) else methods)
        out.append((allowed, re.compile(pattern)))
    return tuple(out)


# Named first, and they win over any allow below: what a broad allow must never
# re-open. Each is the owner's own machinery or a cost he carries.
PARTNER_DENY: Tuple[Rule, ...] = _rules(
    # NYC Today: the owner's backups, the gate's own report, the sources probe.
    (_ANY, r"^/api/city/(backups|access-shadow|health)(/|$)"),
    # NYC Today: importing follows from the owner's Lidarr library (and its Undo).
    # She follows artists and venues of her own (/api/city/follows stays open).
    (_ANY, r"^/api/city/follows/lidarr(/|$)"),
    # Trip: writes to HIS Google Calendar.
    (_ANY, r"^/api/trip/calendar(/|$)"),
    # Trip: the Unfiled tray (a booking that matched no trip may be the surprise one) and the
    # flight-status budget (his AeroAPI account's spend) (2026-11-14).
    (_ANY, r"^/api/trip/bookings/unfiled(/|$)"),
    (_ANY, r"^/api/trip/flights/settings(/|$)"),
    # Money (PR 2): what is the owner's own, or names a private thing. The
    # subscription audit is his monthly check of his subscriptions (Ask Money is
    # hers too since 2026-11-14, scoped to her accounts: below), and the weekly check-in
    # goes with his weekly page; Your changes, Heads-up,
    # Private purchases, Renamed shops, Merged shops and the private labels
    # are the privacy settings themselves; Face ID is a lock on his phone,
    # never an identity check, so none of it ever answers her whatever the
    # `face_id` setting says; the Coinbase key and a sync of every bank are
    # his connections'; the export is every purchase in one file.
    (_ANY, r"^/api/money/(audit|changes|check-in|coinbase|face-id|heads-up|labels|name-rules|private-shops|"
           r"shop-merges|shop-names)(/|$)"),
    (_ANY, r"^/api/money/activity/export/?$"),
    # One purchase's own privacy and name: making it private, naming it, the
    # whole of it behind Face ID, and whether its shop is private.
    (_ANY, r"^/api/money/transactions/[^/]+/(name|private|shop-private|unlocked)(/|$)"),
    # Who added and last edited each entry (core/attribution.py): the owner's
    # record of the two of them, not hers to read; Recipe Box is open to her
    # whole, so its added-by is named here, and Date Night's beside it.
    (_ANY, r"^/api/(kitchen|dining)/added-by(/|$)"),
)

# What she may call, and nothing else. Tested route by route in
# server/tests/test_partner_access.py, whose sweep fails on any route that is
# neither here nor refused.
#
# **Open: what is safe as it is, and what has a filter behind it.** Recipe Box
# and NYC Today keep their own data (NYC Today's saved events and digests are
# keyed to the verified email already). Trip is shared by nature. Money (PR 2)
# and Today and Date Night's nights (PR 3) are open route by route, each with
# the redaction it needs: a surprise night is "Busy", Career is absent, a
# private purchase has no label.
#
# **Never:** Career, capture, schedules and every job's timing, MCP, the weekly
# review, the AI log, vitals,
# widgets, the gate's own report.
PARTNER_RULES: Tuple[Rule, ...] = _rules(
    (_READ, r"^/api/me$"),
    (_ANY, r"^/api/kitchen(/|$)"),
    (_ANY, r"^/api/timers(/|$)"),
    (_ANY, r"^/api/city(/|$)"),
    # Her own profile: accents, saved searches, sent layouts. Kept per person
    # (core/prefs.py), so she reads and writes hers and never his.
    (_ANY, r"^/api/prefs(/|$)"),
    # Date Night (PR 3). What she reads: the restaurants (not the export or
    # Measure all), a night's opportunities, the calendar's months and blocks,
    # the planned nights (not their .ics: the file is his nights, a surprise's
    # status among them, and her screen never offers it; Neon review
    # 2026-11-22, #18), the drop alarms, checks, discoveries and scans, the
    # launch pad. Every route that can carry a surprise night serves her a
    # "Busy" in its place (apps/dining/app/viewer.py) and a calendar block's
    # title (his own calendar's) is left off; she sees that a day is taken.
    (_READ, r"^/api/dining/restaurants/?$"),
    (_READ, r"^/api/dining/restaurants/(?!export/?$|measure-all/?$)[^/]+(/nights)?/?$"),
    (_READ, r"^/api/dining/(first-screen|alarms|launchpad/(next|upcoming)|nights/[^/]+|"
            r"planned-nights|planned-nights/(?!export\.ics/?$)[^/]+|calendar/(months|blocks|sync/status)|"
            r"discoveries|discoveries/(status|run/progress|[^/]+)|drop-checks/pending|drop-checks/[^/]+|"
            r"scans|scans/summary)/?$"),
    # What she writes: a plan for a night (not onto a surprise's date, and not
    # touching one: the routes refuse her), and her own star on a restaurant (the
    # route refuses any other field: Closed and what the app measures stay his).
    # Not making a calendar hold, or taking one off a night that stays (HIS Google
    # Calendar; a night removed takes its event with it, as the app), not a restaurant's creation or removal, not a scan, a
    # discovery's decision, a calendar block, settings, backups or Google's own.
    ("POST", r"^/api/dining/planned-nights/?$"),
    (("PATCH", "DELETE"), r"^/api/dining/planned-nights/(?!by-date/)[^/]+/?$"),
    ("DELETE", r"^/api/dining/planned-nights/by-date/[^/]+/?$"),
    # A table already booked, recorded on a night by its number (the owner, 2026-12-28: "Yes, let
    # them"). It books nothing. The time she gives moves the start and end of the event that night
    # already has on his calendar ("Yes, move it"), written as the app (as_the_app), and makes none.
    # A surprise is refused by the route as every other change to one is.
    ("POST", r"^/api/dining/planned-nights/[0-9]+/confirm/?$"),
    # Check our nights (2027-01-01): a live check like Check now, which is hers since 2026-11-13 (below).
    # It reads Resy once, saves nothing, and a surprise's evening is only one that isn't free.
    ("POST", r"^/api/dining/restaurants/[0-9]+/check-nights/?$"),
    ("PATCH", r"^/api/dining/restaurants/[^/]+/?$"),
    # Her vote on a restaurant, Want to go or Not for me (the owner, 2026-11-14:
    # partner voting, "Yes"): her own, beside his; the route changes nothing else.
    ("PUT", r"^/api/dining/restaurants/[^/]+/vote/?$"),
    # Date Night's tools (the owner, 2026-11-13: "Let her use the date night tools"): a scan she
    # logs or asks for live, the scan queue, drop checks and their accept, the drop alarms' sync
    # and removal, what the scans taught, a calendar block, and a pull of the calendar. Each
    # route holds the surprise's dates (apps/dining/app/viewer.py): she cannot delete a scan
    # or block on one, or write over a block already on a date. Still his: the hold,
    # settings and which calendars, a restaurant's creation, discoveries' decisions.
    ("POST", r"^/api/dining/(scans|scans/live|scans/queue|drop-checks|alarms/sync|calendar/blocks|calendar/sync)/?$"),
    ("POST", r"^/api/dining/drop-checks/[^/]+/accept/?$"),
    # Not an alarm's removal (2026-11-14): a written alarm is an event on HIS calendar. The
    # alarms' sync is hers to call ("Let her sync to her own calendar, not mine"): with her own
    # calendar connected it writes HER drops there through HER token, and otherwise nothing.
    ("DELETE", r"^/api/dining/(scans|calendar/blocks)/[^/]+/?$"),
    (_READ, r"^/api/dining/prime-speed/?$"),
    # The airport board (2026-11-14, apps/dining/app/routers/board.py): HER targets only, from her stars
    # and the nights she can see, never a surprise's restaurant or evening; her own window, skip,
    # Booked/Missed and Notify on, kept as hers (board_targets.person), and her own history.
    (_READ, r"^/api/dining/board(/history)?/?$"),
    ("PATCH", r"^/api/dining/board/target/?$"),
    ("POST", r"^/api/dining/board/(outcome|notify)/?$"),
    # Her own Google Calendar (2026-11-14, apps/dining/app/routers/partner_calendar.py): its state,
    # its disconnect, and the consent's round-trip, calendar.events only, under its own state and
    # PKCE verifier. Each route also refuses the owner; his /auth/google/... stays refused to her.
    (_READ, r"^/api/dining/alarms/calendar/?$"),
    ("POST", r"^/api/dining/alarms/calendar/disconnect/?$"),
    (_READ, r"^/auth/my-calendar/(start|callback)/?$"),
    # Today (PR 3): the day, Home and the brief, each served to her without
    # Career, his private notes, or a surprise's name; Needs-you with only what
    # is hers (the trip's deadlines, a table's release); search across her
    # sections; the event stream, which tells her the time and nothing else; her
    # own phone's alerts (core/push.py keeps them per person).
    (_READ, r"^/api/(home|brief|attention|events|week-strip)/?$"),
    (_READ, r"^/api/day/[^/]+/?$"),
    # Today's brief (2026-11-14): her own triage of her own cards, her feedback log, the mode she
    # taps and her evening shutdown, each kept per person (server/today_store.py). Her cards are
    # built from what she already sees (a surprise is "Busy" and makes no card), and none of it pushes.
    ("POST", r"^/api/today/triage(/undo)?/?$"),
    (_READ, r"^/api/today/feedback/?$"),
    ("DELETE", r"^/api/today/feedback/[^/]+/?$"),
    ("PUT", r"^/api/today/(mode|shutdown)/?$"),
    ("POST", r"^/api/search/?$"),
    (_READ, r"^/api/push/status/?$"),
    ("POST", r"^/api/push/(subscribe|unsubscribe|prefs|test)/?$"),
    # Pull to refresh (2026-11-11): the one sync each pull sends, and nothing beyond it (not a
    # sync's schedule, not a bank's own sync, not Connect). Each holds a gap between pulls
    # (core/cooldown.py) and runs as the app, not as her (access.as_the_app).
    ("POST", r"^/api/money/sync/?$"),
    ("POST", r"^/api/trip/sync/?$"),
    # Trip: everything it shows, and the edits two people planning a trip make.
    (_READ, r"^/api/trip(/|$)"),
    ("POST", r"^/api/trip/stops/?$"),
    ("POST", r"^/api/trip/places/?$"),
    ("DELETE", r"^/api/trip/places/[^/]+/?$"),
    (("PATCH", "DELETE"), r"^/api/trip/stops/[^/]+/?$"),
    ("POST", r"^/api/trip/stops/[^/]+/(booked|reservation)/?$"),
    # Undo for a stop removed or marked booked (the owner, 2026-12-28): their own only, checked in edits.py.
    ("POST", r"^/api/trip/stops/[^/]+/(restore|booked/undo)/?$"),
    ("POST", r"^/api/trip/places/[^/]+/status/?$"),
    # "When should I leave?" with real transit times (2026-11-14): a POST so her location is in the
    # body, never a URL; it answers only for a trip she can see (routes._trip_is_visible).
    ("POST", r"^/api/trip/transit/leave/?$"),
    # What is near a point: a read, and a POST so the position is in the body.
    ("POST", r"^/api/trip/nearby/?$"),
    # Trip's AI and research tools (the owner, 2026-11-14: "Let her use the AI budget wherever it is
    # applicable"): Read a menu (a photo, no trip), Re-check hours and Find events, and a place's live
    # check. Each route that names a trip or a page answers a trip hidden from her (a private one) as
    # a 404 (routes._trip_is_visible, routes._page_is_visible). The calendar switch stays his (deny
    # list above): it writes HIS Google Calendar.
    ("POST", r"^/api/trip/menu/?$"),
    ("POST", r"^/api/trip/research/[^/]+/?$"),
    ("POST", r"^/api/trip/places/[^/]+/live/?$"),
    # Making a trip (2026-11-12: "let the partner also create trips"): the geocode for the form, the new trip, and
    # changing, setting up or trashing a trip: each checks in creation.py that it is hers (she made it) and that
    # it is not private. Pin, unpin and a look at Travel Plans stay the owner's: they change what is current for him.
    ("POST", r"^/api/trip/trips/?$"),
    ("POST", r"^/api/trip/trips/geocode/?$"),
    ("PATCH", r"^/api/trip/trips/[^/]+/?$"),
    ("POST", r"^/api/trip/trips/[^/]+/(setup|trash)/?$"),
    # Money (PR 2): she reads everything Money shows, all accounts included
    # (the owner, 2026-11-11), and sorts: categories, tags, shop rules, a
    # recurring charge, a purchase's category and its Paid from. Each of those
    # routes holds its own content rules (a private purchase is a label-less
    # "A private purchase" to her and none of her edits reach it; an account's
    # owner switch and Hidden are his; a connection is hers only if she made
    # it). The deny list above wins over anything here.
    (_READ, r"^/api/money/(status|overview|accounts/[^/]+/balances|activity|cards|cashflow|categories|debts|"
            r"forecast|goals|holdings|holdings/summary|holdings/[^/]+|left-to-spend|month-review|"
            r"month-review/months|net-worth|net-worth/days|recurring|recurring/calendar|recurring/[^/]+|"
            r"review|review/need|rules|safe|settings|shops/[^/]+|signals|spending|spending/category|"
            r"spending/category/purchases|spending/days|spending/flow|spending/shops|staking|tags|trips|"
            r"who-paid|who-saved|with-partner|work|work/chart|work/trips|yearly)/?$"),
    (_READ, r"^/api/money/transactions/[^/]+/?$"),
    (_READ, r"^/api/money/transactions/[^/]+/(repeats|rule|split|tags)/?$"),
    # Reads that are a POST because the words or the picks do not belong in an address.
    ("POST", r"^/api/money/(search|rules/preview|shops/find|transactions/batch/preview)/?$"),
    # What she sorts.
    ("POST", r"^/api/money/categories(/order)?/?$"),
    ("PATCH", r"^/api/money/categories/[^/]+/?$"),
    (("PATCH", "DELETE"), r"^/api/money/tags/[^/]+/?$"),
    ("PATCH", r"^/api/money/transactions/[^/]+/?$"),
    ("PUT", r"^/api/money/transactions/[^/]+/(split|tags)/?$"),
    ("POST", r"^/api/money/transactions/[^/]+/(split/undo|repeats|repeats/undo)/?$"),
    ("DELETE", r"^/api/money/transactions/[^/]+/repeats/?$"),
    ("POST", r"^/api/money/transactions/batch(/undo)?/?$"),
    ("POST", r"^/api/money/review/(accept|accept-all|unaccept)/?$"),
    ("POST", r"^/api/money/rules/?$"),
    (("PATCH", "DELETE"), r"^/api/money/rules/[^/]+/?$"),
    ("POST", r"^/api/money/shops/tag/?$"),
    ("DELETE", r"^/api/money/shop-tags/[^/]+/?$"),
    ("PATCH", r"^/api/money/recurring/[^/]+/?$"),
    ("POST", r"^/api/money/recurring/[^/]+/(bill|bill/undo|edit|edit/undo|together|together/undo)/?$"),
    # An account: Paid from only (the route refuses her any other field).
    ("PATCH", r"^/api/money/accounts/[^/]+/?$"),
    # Her own connections: she links a bank (its accounts are `partner`'s) and
    # disconnects or relinks one she made. The routes refuse her any of his.
    ("POST", r"^/api/money/link/(token|exchange)/?$"),
    ("DELETE", r"^/api/money/logins/[^/]+/?$"),
    ("POST", r"^/api/money/logins/[^/]+/reconnected/?$"),
    # Her own goals and Money trips (the owner, 2026-11-14: "Give her her own"): each person's list is
    # their own (goals.mine, insights.visible), so these reach only hers and never one of his.
    ("POST", r"^/api/money/goals/?$"),
    (("PATCH", "DELETE"), r"^/api/money/goals/[^/]+/?$"),
    ("POST", r"^/api/money/goals/[^/]+/(undo|restore|amounts)/?$"),
    ("DELETE", r"^/api/money/goals/[^/]+/amounts/[^/]+/?$"),
    ("POST", r"^/api/money/trips/?$"),
    ("DELETE", r"^/api/money/trips/[^/]+/?$"),
    # Her own Safe to spend's cushion and payday (2026-11-14: "let her set her own limit"): the route
    # takes only those two from her and writes her own (db.PARTNER_OWN), never his.
    ("PATCH", r"^/api/money/settings/?$"),
    # Ask Money (2026-11-14: "Let her use the AI budget wherever it is applicable"): her questions are
    # answered from her own accounts only, never a private purchase or one of his (agent.py).
    ("POST", r"^/api/money/ask/?$"),
    (_READ, r"^/api/money/ask/[^/]+/?$"),
)

# Characters a route this app serves can contain; anything else in a path asked
# for by a partner is refused before the rules are read. (`..` and `//` are
# refused separately: both are legal in these characters.)
_PATH_OK = re.compile(r"/[A-Za-z0-9_\-./~:@+,=]*")    # matched whole (`fullmatch`): `$` would let a trailing newline through

# The methods this app's routes use. Anything else (OPTIONS, TRACE, CONNECT ...)
# is refused to a partner whatever the path, so an "any method" rule is these six.
_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"})


def _matches(rules: Sequence[Rule], method: str, path: str) -> bool:
    return any((methods is None or method in methods) and pattern.search(path) for methods, pattern in rules)


def partner_allows(method: str, path: str) -> bool:
    """May a partner make this request? Default no."""
    method = (method or "").upper()
    if method not in _METHODS:
        return False
    if not _PATH_OK.fullmatch(path or "") or "//" in path or any(seg in ("..", ".") for seg in path.split("/")):
        return False
    if _matches(PARTNER_DENY, method, path):
        return False
    return _matches(PARTNER_RULES, method, path)


def allows(person: str, method: str, path: str) -> bool:
    """Whether `person` may call this. The owner may call anything (the gate
    already admitted them); a widget's one path is held in `decide`."""
    if person == PARTNER:
        return partner_allows(method, path)
    return person != ""


# The one route whose answer says whether a section is open to a person, per
# section id (web/src/shared/sections.js; "today" is the Home screen). Derived
# from PARTNER_RULES rather than listed again, so what /api/me says can never
# drift from what the gate does.
SECTION_PROBES: Dict[str, str] = {
    "today": "/api/home",
    "dining": "/api/dining/planned-nights",
    "kitchen": "/api/kitchen/recipes",
    "city": "/api/city/saved",
    "trip": "/api/trip/plan",
    "money": "/api/money/overview",
    "career": "/api/career/stats",
}


def sections_for(person: str) -> List[str]:
    """The sections a person may open: those whose main data the gate lets them read."""
    return [section for section, probe in SECTION_PROBES.items() if allows(person, "GET", probe)]


# The verifier is injectable so tests can exercise `decide` without a network,
# and so a feature could swap in a different identity provider later without
# this module growing a branch for it.
Verifier = Callable[[str, AccessConfig], Dict[str, Any]]


# ── The decision ─────────────────────────────────────────────────────────────


def decide(
    *,
    ip: Optional[str],
    token: Optional[str],
    config: AccessConfig,
    verifier: Optional[Verifier] = None,
    path: Optional[str] = None,
    method: str = "GET",
) -> Decision:
    """The single source of truth. Both the enforcing middleware and /whoami
    call this, so /whoami always reports exactly what the gate would do rather
    than an approximation that can drift away from it.

    `path` and `method` matter only to a service token, which may read
    SERVICE_TOKEN_PATHS and nothing else; without them it is refused."""
    ip = normalize_ip(ip)
    verify = verifier or verify_jwt

    if not config.enforced:
        return Decision(True, "not-configured", "no access control configured", ip, person=OWNER)

    # **Loopback is the container talking to itself.** Measured on the real
    # deployment rather than assumed, because getting it wrong opens the gate to
    # every tunnel request:
    #
    #   from inside the container   client_ip 127.0.0.1
    #   from the host's own shell,
    #   to the published port       client_ip 172.23.0.1   (the bridge gateway)
    #
    # Even a curl to `localhost:8090` on the host arrives as the gateway, because
    # the published port is proxied into the container. So nothing outside the
    # container can present as loopback: to be seen as 127.0.0.1 you must already
    # be executing inside it, where this gate protects nothing — such code can
    # read the databases directly.
    #
    # It has to be trusted because the diagnostics run there. `check-sources.sh`
    # and `check-merged.sh` both call the app over HTTP from inside the container
    # via `docker exec`, and both died on `403 Forbidden` the day
    # ACCESS_SHADOW_MODE went to false — reporting, in check-sources' case, that
    # the *search* had failed. A gate that refuses the tools you diagnose it with
    # is a gate you stop being able to reason about.
    #
    # **It is off unless something turns it on**, and `docker-compose.yml` does.
    # The reasoning above holds for the container and not everywhere: an app run
    # directly on a host with cloudflared beside it would see the tunnel's own
    # connection as loopback, and Starlette's TestClient reports 127.0.0.1 for
    # every request — so a default of True silently trusted every test client and
    # made refusal untestable. The deployment is the only thing that knows its
    # loopback is internal, so the deployment is what says so.
    #
    # Its own rule rather than a CIDR folded into TRUSTED_NETWORKS, so /whoami
    # says which of the two reasons let a request through.
    if config.trust_loopback and is_loopback(ip):
        return Decision(True, "loopback", "loopback ({}) — inside the container".format(ip), ip, person=OWNER)

    # Network next: it's cheap, it needs no network round trip, and it's the
    # path that stays working when Cloudflare is the thing that's broken.
    if is_trusted_network(ip, parse_networks(config.trusted_networks)):
        return Decision(True, "trusted-network", "trusted network ({})".format(ip), ip, person=OWNER)

    if not token:
        return Decision(
            False,
            "no-token",
            "no Access token, and {} is not a trusted network".format(ip or "unknown peer"),
            ip,
        )

    if not config.access_configured:
        return Decision(
            False,
            "access-not-configured",
            "an Access token arrived but CF_TEAM_DOMAIN, CF_ACCESS_AUD or the "
            "allowed-email list is unset, so it cannot be checked",
            ip,
        )

    try:
        claims = verify(token, config)
    except Exception as exc:
        # Deliberately broad: PyJWT raises a dozen distinct exception types and
        # every one of them means the same thing here — this token is not
        # trustworthy. The specific reason is logged, not returned, since it is
        # the caller's own token and the detail helps an attacker more than it
        # helps them.
        log.warning("Access token rejected: %s: %s", type(exc).__name__, exc)
        return Decision(False, "token-invalid", "Access token failed verification", ip)

    email = (claims.get("email") or "").strip().lower() or None
    service = (claims.get("common_name") or "").strip()
    if not email and service:
        if service not in config.service_tokens:
            return Decision(False, "service-token-not-allowed",
                            "service token {} is not on the allowed list".format(service), ip)
        if method.upper() != "GET" or path not in SERVICE_TOKEN_PATHS:
            return Decision(False, "service-token-path",
                            "service token {} may only read {}".format(service, ", ".join(SERVICE_TOKEN_PATHS)), ip)
        return Decision(True, "service-token", "Cloudflare Access service token {}".format(service), ip,
                        person=WIDGET)

    # An address on both lists is refused whichever way it came: it is not
    # known which person was meant, and guessing "owner" is the unsafe guess.
    if email and email in config.ambiguous:
        return Decision(False, "email-ambiguous",
                        "Access email {} is on both the owner and partner lists".format(email), ip, email)

    # The partner list first, so a partner address can never be read as the
    # owner's. Her decision still goes through PARTNER_RULES in the gate.
    if email and email in config.partner_emails:
        return Decision(True, "access-jwt-partner", "Cloudflare Access email {} (partner)".format(email),
                        ip, email, PARTNER)

    if email and email in config.allowed_emails:
        return Decision(True, "access-jwt", "Cloudflare Access email {}".format(email), ip, email, OWNER)

    if email:
        return Decision(
            False,
            "email-not-allowed",
            "Access email {} is not on the allowed list".format(email),
            ip,
            email,
        )
    return Decision(False, "token-without-email", "Access token carries no email claim", ip)


def warn_if_open(config: AccessConfig) -> None:
    """Say so at startup when nothing is being enforced.

    dining's default was to run wide open when unconfigured, which is correct on
    a box only Tailscale can reach and quietly wrong anywhere else. Keeping the
    permissive default but making it loud is the compromise: a laptop still
    works with no environment at all, and a server that lost its config says so
    in the first lines of `docker logs`.
    """
    if not config.enforced:
        log.warning(
            "ACCESS CONTROL IS OFF — every request is allowed. Set CF_TEAM_DOMAIN, "
            "CF_ACCESS_AUD and CF_ACCESS_ALLOWED_EMAILS, or TRUSTED_NETWORKS."
        )
    elif not config.access_configured:
        log.warning(
            "Cloudflare Access is not fully configured (need CF_TEAM_DOMAIN, "
            "CF_ACCESS_AUD and CF_ACCESS_ALLOWED_EMAILS). Only trusted networks "
            "will be let in — tunnel traffic will be refused."
        )


# ── Shadow mode ──────────────────────────────────────────────────────────────


@dataclass
class ShadowGate:
    """Run the new gate without letting it decide anything.

    Auth is the one change in this migration that can lock you out of your own
    server from outside your network, and the failure is not obvious in advance:
    a wrong ``CF_ACCESS_AUD`` looks exactly like correct configuration until a
    request arrives. So the new gate runs alongside the old one for a week,
    logging what it *would* have done, and only takes over once the log is
    boring.

    Every disagreement is logged at WARNING with the rule that caused it. A
    ``would-refuse`` line for a request the old gate allowed is the one to care
    about: it is a lockout that hasn't happened yet.
    """

    config: AccessConfig
    verifier: Optional[Verifier] = None
    agreements: int = 0
    disagreements: List[Dict[str, Any]] = field(default_factory=list)
    diagnostic_probes: int = 0

    def note_probe(self) -> None:
        """Count a request that asked not to be observed, and observe nothing."""
        self.diagnostic_probes += 1

    def observe(
        self,
        *,
        ip: Optional[str],
        token: Optional[str],
        path: str,
        legacy_allowed: bool,
        method: str = "GET",
    ) -> Decision:
        """Record what the new gate would decide. Never refuses anything."""
        decision = decide(
            ip=ip, token=token, config=self.config, verifier=self.verifier, path=path, method=method
        )
        if decision.allowed == legacy_allowed:
            self.agreements += 1
        else:
            record = {
                "path": path,
                "legacy_allowed": legacy_allowed,
                "would_allow": decision.allowed,
                "rule": decision.rule,
                "why": decision.why,
                "ip": decision.ip,
                "email": decision.email,
            }
            self.disagreements.append(record)
            log.warning(
                "SHADOW %s %s — old gate %s, new gate would %s (%s: %s)",
                "would-refuse" if legacy_allowed else "would-admit",
                path,
                "allowed" if legacy_allowed else "refused",
                "allow" if decision.allowed else "refuse",
                decision.rule,
                decision.why,
            )
        return decision

    def report(self) -> Dict[str, Any]:
        """Is it safe to switch over yet, and if not, why not?

        `by_rule` is the part worth reading when the answer is no. A refusal
        count on its own says something is wrong; the rule says *what*, and the
        three causes need completely different fixes:

          * ``token-invalid`` — the token did not verify. Almost always the
            wrong AUD tag for this application.
          * ``no-token`` — the request carried no Access token at all. Either
            something internal (a healthcheck, a monitor) that should not be
            observed, or a client reaching the app without going through the
            tunnel.
          * ``email-not-allowed`` — the token verified but the address is not
            on the allow-list.
        """
        total = self.agreements + len(self.disagreements)
        by_rule: Dict[str, int] = {}
        for d in self.disagreements:
            by_rule[d["rule"]] = by_rule.get(d["rule"], 0) + 1
        return {
            "observed": total,
            "agreements": self.agreements,
            "disagreements": len(self.disagreements),
            "would_refuse": sum(
                1 for d in self.disagreements if d["legacy_allowed"] and not d["would_allow"]
            ),
            "would_admit": sum(
                1 for d in self.disagreements if not d["legacy_allowed"] and d["would_allow"]
            ),
            "by_rule": by_rule,
            "diagnostic_probes": self.diagnostic_probes,
            "safe_to_enforce": total > 0 and not self.disagreements,
            "recent": self.disagreements[-20:],
        }
