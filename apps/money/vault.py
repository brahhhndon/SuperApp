"""Plaid access tokens, encrypted at rest.

An access token is a standing read of a bank account, so it is never stored in
the clear: AES-GCM with a 256-bit key from `MONEY_TOKEN_KEY`, a fresh 12-byte
nonce per token, and the login's Plaid item id bound in as associated data, so
a token copied onto another row does not decrypt there.

The key lives in `.env` and nowhere else. It is not in the database and not in
a backup, which is the point: a copied `money.db` holds transactions but cannot
be used to read anyone's bank. Losing the key costs one reconnect per bank,
never money.

`cryptography` is already installed (PyJWT's [crypto] extra), so this adds no
dependency.

Make a key with:

    python -c "import os,base64;print(base64.urlsafe_b64encode(os.urandom(32)).decode())"
"""

from __future__ import annotations

import base64
import binascii
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

NONCE_BYTES = 12
# A version byte in front, so a later change of scheme can read old rows.
VERSION = b"\x01"


class VaultError(RuntimeError):
    """No usable key, or a token that will not decrypt. Never carries a token
    or key in its message."""


def _key() -> bytes:
    raw = (os.environ.get("MONEY_TOKEN_KEY") or "").strip()
    if not raw:
        raise VaultError("MONEY_TOKEN_KEY is not set, so bank logins cannot be stored")
    try:
        key = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    except (binascii.Error, ValueError):
        raise VaultError("MONEY_TOKEN_KEY is not base64") from None
    if len(key) != 32:
        raise VaultError("MONEY_TOKEN_KEY must decode to 32 bytes, not {}".format(len(key)))
    return key


def configured() -> bool:
    try:
        _key()
    except VaultError:
        return False
    return True


def seal(token: str, item_id: str) -> bytes:
    nonce = os.urandom(NONCE_BYTES)
    sealed = AESGCM(_key()).encrypt(nonce, token.encode("utf-8"), item_id.encode("utf-8"))
    return VERSION + nonce + sealed


def open_(blob: bytes, item_id: str) -> str:
    blob = bytes(blob)
    if not blob or blob[:1] != VERSION:
        raise VaultError("a stored bank login is in an unknown format")
    nonce, sealed = blob[1:1 + NONCE_BYTES], blob[1 + NONCE_BYTES:]
    if len(nonce) < NONCE_BYTES:
        # AESGCM raises ValueError on a short nonce, and every caller catches
        # VaultError only: a cut-short blob crashed the daily sync instead of
        # marking the bank for reconnecting.
        raise VaultError("a stored bank login is damaged, so this bank needs connecting again")
    try:
        return AESGCM(_key()).decrypt(nonce, sealed, item_id.encode("utf-8")).decode("utf-8")
    except InvalidTag:
        raise VaultError("a stored bank login will not decrypt: MONEY_TOKEN_KEY has changed, "
                         "so this bank needs connecting again") from None
