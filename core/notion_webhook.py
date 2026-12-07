"""The Notion webhook: check who sent it, keep the page ids, do nothing else.

docs/ARCHITECTURE.md §3. `/hooks/notion` is reachable without Cloudflare
Access (a path-scoped Bypass policy) and without the app gate (exempted for
that one path in `core.access`), so this module is the only thing standing
between it and the internet. It therefore:

  * accepts Notion's one-time `verification_token` **only while the owner
    has opened a setup window and none is stored** (2026-11-14 review: it used
    to take the first token anyone posted while none was stored). The window
    is opened on the server, `bash scripts/notion-webhook-token.sh --expect`
    (`python -m core.notion_webhook expect`), lasts `EXPECT_MINUTES`, and
    closes when a token arrives. Once a token is set, a different one is
    refused, so nobody can replace the secret by posting their own (the same
    one again is fine: Notion's verify box has a "Resend token" button);
  * checks every other delivery's `X-Notion-Signature`, an HMAC-SHA256 of the
    raw body keyed with that token (developers.notion.com/reference/webhooks),
    in constant time;
  * takes the page ids out of a verified event and hands them to
    `core.mirror.add_hints`. It never fetches, writes or replies with data.

The token is kept in a file beside the mirror, readable by its owner only.
The owner reads it once, on the server, to paste into Notion's "Verify" box
(`scripts/notion-webhook-token.sh`); nothing prints it anywhere else.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import sys
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from core import mirror

log = logging.getLogger("core.notion_webhook")

MAX_BODY = 64 * 1024
SIGNATURE_HEADER = "X-Notion-Signature"
EXPECT_MINUTES = 15


def token_path() -> str:
    return os.path.join(os.path.dirname(mirror.path()) or ".", "notion-webhook.json")


def expect_path() -> str:
    return os.path.join(os.path.dirname(mirror.path()) or ".", "notion-webhook-expect.json")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def expect(minutes: int = EXPECT_MINUTES) -> str:
    """Open the setup window: for `minutes`, the first verification token that
    arrives is kept. Only the owner can, from a shell on the server; no route
    opens it. Returns when it closes (UTC)."""
    until = (_now() + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")
    target = expect_path()
    os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump({"until": until}, handle)
    return until


def _close_window() -> None:
    try:
        os.remove(expect_path())
    except OSError:
        pass


def expecting() -> bool:
    """Whether the owner's setup window is open now."""
    try:
        with open(expect_path(), encoding="utf-8") as handle:
            until = datetime.fromisoformat(str(json.load(handle).get("until") or "").replace("Z", "+00:00"))
    except (OSError, ValueError, AttributeError, TypeError):
        return False
    if until.tzinfo is None:
        return False
    return _now() < until


def state() -> str:
    """"set up" (a token is kept), "waiting" (the window is open), or "off"."""
    if stored_token():
        return "set up"
    return "waiting" if expecting() else "off"


def stored_token() -> Optional[str]:
    try:
        with open(token_path(), encoding="utf-8") as handle:
            value = json.load(handle).get("verification_token")
        return value if isinstance(value, str) and value else None
    except (OSError, ValueError, AttributeError):
        return None


def _store(value: str) -> None:
    target = token_path()
    os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump({"verification_token": value}, handle)


def signature_ok(raw: bytes, header: Optional[str], secret: Optional[str]) -> bool:
    if not secret or not header:
        return False
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
    # Bytes, not str: compare_digest raises TypeError on a str with any non-ASCII
    # character, and the header is anyone's to write (review Nov 15, F8).
    return hmac.compare_digest(expected.encode("ascii"), header.strip().encode("utf-8", "replace"))


def page_ids(event: Dict[str, Any]) -> List[str]:
    """The page an event is about. Data source and comment events name no
    row, so they hint nothing; the 5-minute poll covers what they imply."""
    entity = event.get("entity") or {}
    if entity.get("type") == "page" and isinstance(entity.get("id"), str):
        return [entity["id"]]
    return []


def handle(raw: bytes, signature: Optional[str]) -> Dict[str, Any]:
    """(status, body) for one delivery. Never raises over what was sent."""
    if len(raw) > MAX_BODY:
        return {"status": 413, "body": {"ok": False}}
    try:
        event = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {"status": 400, "body": {"ok": False}}
    if not isinstance(event, dict):
        return {"status": 400, "body": {"ok": False}}

    secret = stored_token()
    offered = event.get("verification_token")
    if offered is not None and set(event) == {"verification_token"}:
        if not isinstance(offered, str) or not offered.strip() or len(offered) > 200:
            return {"status": 400, "body": {"ok": False}}
        if secret:
            if hmac.compare_digest(secret.encode("utf-8", "replace"), offered.encode("utf-8", "replace")):
                return {"status": 200, "body": {"ok": True}}
            log.warning("notion webhook: a different verification token was offered and refused")
            return {"status": 409, "body": {"ok": False}}
        if not expecting():
            # Unsolicited: nobody asked for one. Nothing is kept, so a token posted
            # by anyone else before the owner sets the webhook up can't become the secret.
            log.warning("notion webhook: a verification token arrived with no setup window open and was refused "
                        "(bash scripts/notion-webhook-token.sh --expect opens one)")
            return {"status": 403, "body": {"ok": False}}
        _store(offered)
        _close_window()
        log.info("notion webhook: verification token received; paste it into Notion to finish")
        return {"status": 200, "body": {"ok": True}}

    if not signature_ok(raw, signature, secret):
        log.warning("notion webhook: refused a delivery with a missing or wrong signature")
        return {"status": 401, "body": {"ok": False}}
    queued = mirror.add_hints(page_ids(event))
    return {"status": 200, "body": {"ok": True, "queued": queued}}


def main(argv: List[str]) -> int:
    """`python -m core.notion_webhook expect [minutes]`: open the setup window.
    `status`: where it stands. Run in the container, as the app's user."""
    if argv[:1] == ["expect"]:
        if stored_token():
            print("A token is already kept. To start again, delete {} first.".format(token_path()))
            return 1
        minutes = int(argv[1]) if len(argv) > 1 else EXPECT_MINUTES
        if not 1 <= minutes <= 60:
            print("Between 1 and 60 minutes.")
            return 2
        until = expect(minutes)
        print("Waiting for Notion's verification token until {} UTC. Create the subscription now.".format(until))
        return 0
    if argv[:1] == ["status"]:
        print(state())
        return 0
    print("usage: python -m core.notion_webhook expect [minutes] | status")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
