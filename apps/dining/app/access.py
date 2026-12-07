"""Who gets in.

There is no login in this app. Two routes reach it, and each is trusted for a
different reason:

  * **Through the Cloudflare tunnel.** Access authenticates at the edge and
    injects a verified email. Requests carrying an allowed one are let through.
  * **From your own network.** LAN and Tailscale traffic carries no Access
    header at all, so without a second rule, turning the email check on would
    lock out every route that isn't the tunnel.

So: a request is allowed if it has an approved Access email *or* comes from a
trusted network. With `CF_ACCESS_ALLOWED_EMAILS` unset, nothing is enforced and
the app is wide open to whatever can reach the port — which is the right
default for a box where only Tailscale can.

The network check uses the **direct peer address**, never `X-Forwarded-For`.
That header is written by whatever sits upstream and can claim anything;
believing it would let a stranger through by asking nicely.
"""

import ipaddress
import logging
from typing import List, Optional, Tuple

from app.config import settings

log = logging.getLogger(__name__)

ACCESS_EMAIL_HEADER = "Cf-Access-Authenticated-User-Email"

# Both lists come from core/access.py rather than being restated here, so the
# two implementations cannot drift apart on which paths are public and which are
# merely uncounted. See that module for why those are different questions.
from core.access import EXEMPT_PATHS, UNOBSERVED_PATHS  # noqa: F401,E402


def _networks() -> List[ipaddress._BaseNetwork]:
    out = []
    for entry in settings.trusted_network_list:
        try:
            out.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            log.warning("TRUSTED_NETWORKS: %r isn't a valid CIDR, ignoring", entry)
    return out


def client_ip(request) -> Optional[str]:
    return request.client.host if request.client else None


def access_email(request) -> Optional[str]:
    value = (request.headers.get(ACCESS_EMAIL_HEADER) or "").strip().lower()
    return value or None


def is_trusted_network(ip: Optional[str]) -> bool:
    if not ip:
        return False
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(address in network for network in _networks())


def evaluate(request) -> Tuple[bool, str]:
    """(allowed, why). `why` is written to be read in a log line."""
    if not settings.access_enforced:
        return True, "no access control configured"

    email = access_email(request)
    if email and email in settings.allowed_emails:
        return True, "Cloudflare Access email {}".format(email)

    ip = client_ip(request)
    if is_trusted_network(ip):
        return True, "trusted network ({})".format(ip)

    if email:
        return False, "Access email {} is not on the allowed list".format(email)
    return False, "no Access email, and {} is not a trusted network".format(ip or "unknown peer")
