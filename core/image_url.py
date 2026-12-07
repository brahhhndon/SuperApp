"""Shared public-internet HTTPS image URL validator for capture and Recipe Box."""

from __future__ import annotations

import ipaddress
import socket
from html import unescape
from typing import Any, Optional
from urllib.parse import urljoin, urlparse


def public_address(host: str) -> Optional[str]:
    """Return a global IP address for `host` only if every resolved address is public."""
    try:
        infos = socket.getaddrinfo(host, None)
    except (OSError, UnicodeError):
        return None
    chosen: Optional[str] = None
    for info in infos:
        raw = str(info[4][0])
        try:
            addr = ipaddress.ip_address(raw.split("%", 1)[0])
        except ValueError:
            return None
        if "%" in raw or not addr.is_global:
            return None
        chosen = chosen or str(addr)
    return chosen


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
