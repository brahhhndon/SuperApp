"""Shared public-internet HTTPS image URL validator for capture and Recipe Box."""

from __future__ import annotations

import ipaddress
import socket
from html import unescape
from typing import Any, List, Optional
from urllib.parse import urljoin, urlparse


def addresses(host: str) -> List[str]:
    """Every address `host` resolves to; none when it cannot be found."""
    try:
        return [str(info[4][0]) for info in socket.getaddrinfo(host, None)]
    except (OSError, UnicodeError):
        return []


def is_public(address: str) -> bool:
    """On the public internet. `is_global` is false for private, loopback,
    link-local and reserved addresses and the 100.64.0.0/10 range the tailnet
    uses; a scoped address ("fe80::1%eth0") names an interface of this machine."""
    try:
        found = ipaddress.ip_address(address)
    except ValueError:
        return False
    return "%" not in address and found.is_global and not found.is_multicast


def public_address(host: str) -> Optional[str]:
    """Return a global IP address for `host` only if every resolved address is public."""
    found = addresses(host)
    return found[0] if found and all(is_public(a) for a in found) else None


def safe_image_url_syntax(raw: Any, base_url: str = "") -> str:
    """Resolve `raw` against optional `base_url` and check `https://` syntax without DNS."""
    if not isinstance(raw, str):
        return ""
    text = unescape(raw).strip()
    if not text:
        return ""
    resolved = urljoin(base_url, text) if base_url else text
    parsed = urlparse(resolved)
    if parsed.scheme.lower() != "https" or not parsed.netloc or not parsed.hostname:
        return ""
    if parsed.username or parsed.password:
        return ""
    return resolved


def safe_image_url(raw: Any, base_url: str = "") -> str:
    """Require valid `https://` image URL syntax and public DNS resolution."""
    resolved = safe_image_url_syntax(raw, base_url=base_url)
    if not resolved:
        return ""
    parsed = urlparse(resolved)
    if not parsed.hostname or public_address(parsed.hostname) is None:
        return ""
    return resolved
