"""Face ID for private purchases, as a passkey (WebAuthn, through `webauthn`).

Decided Nov 1: Face ID is on by default and can be turned off. What it guards
is a private purchase's shop, and the list of shops that are always private.

The phone holds the private key (Secure Enclave, synced by iCloud Keychain to
the Mac); the server keeps the public half and checks a signature over a
challenge it handed out, with user verification required, which is the part
that is Face ID (or Touch ID, or the device passcode) rather than a tap.

A check buys a few minutes (`UNLOCK_SECONDS`): a token, sent back as the
`X-Money-Unlock` header, under which the unlock routes answer in full. The
database keeps only its hash.

Once a passkey exists, three things need a check first, because each would
otherwise undo the protection for whoever holds the phone: turning Face ID
off, adding another passkey, and removing one. The first passkey needs none:
there is nothing yet to ask. If every device is lost, `python -m
apps.money.probe --forget-passkeys` on the server clears them.

The address: a passkey belongs to one host (its RP ID). The host is read from
the request's Origin header, which browsers set on every POST and scripts on a
page cannot change; a forged one from outside the browser gets nothing,
because no device will sign for a host its passkey was not made for.
"""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import (
    base64url_to_bytes,
    bytes_to_base64url,
    parse_attestation_object,
    parse_authenticator_data,
)
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AuthenticatorAttachment,
    AuthenticatorSelectionCriteria,
    AuthenticatorTransport,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from apps.money import db
from core.prefs import device_name

log = logging.getLogger("money.passkeys")

UNLOCK_SECONDS = 5 * 60
CHALLENGE_SECONDS = 5 * 60
HEADER = "X-Money-Unlock"

# One person. The user handle only has to be stable, and it says nothing.
USER_ID = b"superapp-money-owner"
RP_NAME = "SuperApp"
LOCAL_HOSTS = ("localhost", "127.0.0.1", "[::1]")


class Locked(Exception):
    """Needs a Face ID check first (423 at the route)."""


class Refused(Exception):
    """The check itself failed: wrong signature, stale challenge, wrong host.
    Its message is shown as it is, so it is written for the owner."""


# A password manager may answer in the device's place. Bitwarden's browser
# extension "does not yet fully support user verification" (its contributor
# docs, read 2026-11-01), so its answer can arrive without the flag that says
# Face ID or a fingerprint ran. Money needs that flag, so it says what happened
# rather than a bare refusal, and how to save the passkey on the device itself.
NO_VERIFICATION = ("That passkey answered without Face ID or a fingerprint, so Money can't use it. "
                   "If a password manager such as Bitwarden offered to save or use it, choose this "
                   "device's own passkeys instead (iCloud Keychain, or Windows Hello on the laptop).")
NOT_CHECKED_OUT = "The device's answer didn't check out. Tap again."


def _verified_flag(credential: Dict[str, Any], registering: bool) -> bool:
    try:
        response = credential["response"]
        if registering:
            return parse_attestation_object(base64url_to_bytes(response["attestationObject"])).auth_data.flags.uv
        return parse_authenticator_data(base64url_to_bytes(response["authenticatorData"])).flags.uv
    except Exception:  # unreadable: let the library's own check refuse it
        return True


def _now(now: Optional[datetime]) -> datetime:
    return now or datetime.now(timezone.utc)


def _iso(when: datetime) -> str:
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def origin_of(header: Optional[str]) -> Tuple[str, str]:
    """(origin, rp_id) from an Origin header. https only, except on this Mac
    while developing, where browsers allow passkeys on localhost."""
    parts = urlsplit((header or "").strip())
    host = parts.hostname or ""
    if parts.scheme == "https" and host:
        pass
    elif parts.scheme == "http" and parts.netloc.split(":")[0] in LOCAL_HOSTS:
        pass
    else:
        raise Refused("Face ID works only at the app's https address.")
    if parts.path not in ("", "/") or parts.query:
        raise Refused("Face ID works only at the app's https address.")
    return "{}://{}".format(parts.scheme, parts.netloc), host


# ── Unlocks ───────────────────────────────────────────────────────────────────

def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def grant(conn: sqlite3.Connection, now: Optional[datetime] = None) -> Dict[str, Any]:
    now = _now(now)
    conn.execute("DELETE FROM unlocks WHERE expires_at <= ?", (_iso(now),))
    token = secrets.token_urlsafe(32)
    until = now + timedelta(seconds=UNLOCK_SECONDS)
    conn.execute("INSERT INTO unlocks (token_hash, expires_at) VALUES (?, ?)", (_hash(token), _iso(until)))
    return {"token": token, "expires_at": _iso(until), "seconds": UNLOCK_SECONDS}


def valid(conn: sqlite3.Connection, token: Optional[str], now: Optional[datetime] = None) -> bool:
    if not token:
        return False
    row = conn.execute("SELECT expires_at FROM unlocks WHERE token_hash = ?", (_hash(token),)).fetchone()
    return bool(row) and row["expires_at"] > _iso(_now(now))


def guarded(conn: sqlite3.Connection) -> bool:
    """Whether private purchases need a check: Face ID is on."""
    return db.setting(conn, "face_id") == "on"


def open_to(conn: sqlite3.Connection, token: Optional[str], now: Optional[datetime] = None) -> bool:
    """May this request see a private purchase in full?"""
    return not guarded(conn) or valid(conn, token, now)


# ── Passkeys ──────────────────────────────────────────────────────────────────

def count(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM passkeys").fetchone()[0]


def devices(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    return [dict(r) for r in conn.execute(
        "SELECT id, name, rp_id, backed_up, created_at, used_at FROM passkeys ORDER BY created_at")]


def _challenge(conn: sqlite3.Connection, kind: str, rp_id: str, now: datetime) -> bytes:
    conn.execute("DELETE FROM passkey_challenges WHERE expires_at <= ?", (_iso(now),))
    raw = secrets.token_bytes(32)
    conn.execute("INSERT INTO passkey_challenges (challenge, kind, rp_id, expires_at) VALUES (?, ?, ?, ?)",
                 (bytes_to_base64url(raw), kind, rp_id, _iso(now + timedelta(seconds=CHALLENGE_SECONDS))))
    return raw


def _take_challenge(conn: sqlite3.Connection, credential: Dict[str, Any], kind: str, rp_id: str,
                    now: datetime) -> bytes:
    """The challenge this answer signed, if we handed it out, for this kind of
    check, at this host, and it is unused and fresh. Used up either way."""
    try:
        client_data = json.loads(base64url_to_bytes(credential["response"]["clientDataJSON"]))
        said = str(client_data["challenge"])
    except (KeyError, TypeError, ValueError):
        raise Refused(NOT_CHECKED_OUT)
    # One statement, so only the request whose delete took the row has it: a
    # SELECT then DELETE let a second request read the row before the first
    # committed, and spend the same answer for a second unlock (a synced passkey's
    # sign count stays 0, so the count does not catch it). SQLite 3.35+.
    # fetchall: the statement runs to its end before anything else touches the connection.
    taken = conn.execute("DELETE FROM passkey_challenges WHERE challenge = ? RETURNING kind, rp_id, expires_at",
                         (said,)).fetchall()
    row = taken[0] if taken else None
    if not row or row["kind"] != kind or row["rp_id"] != rp_id or row["expires_at"] <= _iso(now):
        raise Refused("That check ran out or was already used. Tap again.")
    return base64url_to_bytes(said)


def begin(conn: sqlite3.Connection, origin_header: Optional[str], add: bool = False,
          now: Optional[datetime] = None) -> Dict[str, Any]:
    """What tapping "Show the shop" (or "Add this device") will do here, with
    the options the browser needs, so the tap can go straight to Face ID.

    mode: "off" (no check needed), "unlock" (a passkey here: check it),
    "setup" (make one), or "elsewhere" (passkeys exist, none for this host)."""
    now = _now(now)
    if not add and not guarded(conn):
        return {"mode": "off"}
    origin, rp_id = origin_of(origin_header)
    here = conn.execute("SELECT id, transports FROM passkeys WHERE rp_id = ?", (rp_id,)).fetchall()
    if here and not add:
        options = generate_authentication_options(
            rp_id=rp_id,
            challenge=_challenge(conn, "unlock", rp_id, now),
            allow_credentials=[_descriptor(r) for r in here],
            user_verification=UserVerificationRequirement.REQUIRED,
        )
        return {"mode": "unlock", "options": json.loads(options_to_json(options))}
    if count(conn) and not add:
        hosts = sorted({r["rp_id"] for r in conn.execute("SELECT rp_id FROM passkeys")})
        return {"mode": "elsewhere", "hosts": hosts}
    options = generate_registration_options(
        rp_id=rp_id,
        rp_name=RP_NAME,
        user_id=USER_ID,
        user_name="Money",
        user_display_name="SuperApp Money",
        challenge=_challenge(conn, "register", rp_id, now),
        authenticator_selection=AuthenticatorSelectionCriteria(
            authenticator_attachment=AuthenticatorAttachment.PLATFORM,
            resident_key=ResidentKeyRequirement.PREFERRED,
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
        exclude_credentials=[_descriptor(r) for r in here],
    )
    return {"mode": "setup", "options": json.loads(options_to_json(options))}


def _descriptor(row: Any) -> PublicKeyCredentialDescriptor:
    """A passkey as the browser is told about it. "hybrid" is always among its
    transports: it is how a Windows laptop (Windows Hello, no iCloud Keychain)
    reaches the iPhone's passkey, by a QR code and Bluetooth, and Windows
    offers that only for a passkey listed as reachable that way. A phone that
    reported just "internal" would otherwise be unreachable from the laptop.
    Transports are hints, so listing one never stops another."""
    transports = []
    for t in (row["transports"] or "").split(",") + [AuthenticatorTransport.HYBRID.value]:
        try:
            transport = AuthenticatorTransport(t)
        except ValueError:
            continue
        if transport not in transports:
            transports.append(transport)
    return PublicKeyCredentialDescriptor(id=base64url_to_bytes(row["id"]), transports=transports)


def register(conn: sqlite3.Connection, origin_header: Optional[str], credential: Dict[str, Any],
             token: Optional[str] = None, user_agent: Optional[str] = None,
             now: Optional[datetime] = None) -> Dict[str, Any]:
    """Keep a new passkey, turn Face ID on, and unlock (the device just checked
    it was you). A second passkey needs a check with the first."""
    now = _now(now)
    if count(conn) and not valid(conn, token, now):
        raise Locked("Face ID first, with a device that already has it")
    origin, rp_id = origin_of(origin_header)
    challenge = _take_challenge(conn, credential, "register", rp_id, now)
    if not _verified_flag(credential, registering=True):
        raise Refused(NO_VERIFICATION)
    try:
        verified = verify_registration_response(
            credential=credential, expected_challenge=challenge, expected_rp_id=rp_id,
            expected_origin=origin, require_user_verification=True)
    except WebAuthnException as exc:
        log.info("money: a passkey was refused at setup: %s", exc)
        raise Refused(NOT_CHECKED_OUT)
    transports = (credential.get("response") or {}).get("transports") or []
    conn.execute(
        "INSERT INTO passkeys (id, public_key, sign_count, rp_id, transports, name, backed_up) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (bytes_to_base64url(verified.credential_id), verified.credential_public_key, verified.sign_count,
         rp_id, ",".join(str(t) for t in transports if isinstance(t, str)), device_name(user_agent),
         1 if verified.credential_backed_up else 0))
    db.set_setting(conn, "face_id", "on")
    return grant(conn, now)


def unlock(conn: sqlite3.Connection, origin_header: Optional[str], credential: Dict[str, Any],
           now: Optional[datetime] = None) -> Dict[str, Any]:
    now = _now(now)
    origin, rp_id = origin_of(origin_header)
    challenge = _take_challenge(conn, credential, "unlock", rp_id, now)
    row = conn.execute("SELECT * FROM passkeys WHERE id = ? AND rp_id = ?",
                       (str(credential.get("id") or ""), rp_id)).fetchone()
    if row is None:
        raise Refused("That passkey isn't one Money knows. If it's saved in a password manager, "
                      "it may be an older one; Settings lists the ones Money has.")
    if not _verified_flag(credential, registering=False):
        raise Refused(NO_VERIFICATION)
    try:
        verified = verify_authentication_response(
            credential=credential, expected_challenge=challenge, expected_rp_id=rp_id,
            expected_origin=origin, credential_public_key=row["public_key"],
            credential_current_sign_count=row["sign_count"], require_user_verification=True)
    except WebAuthnException as exc:
        log.info("money: a Face ID check was refused: %s", exc)
        raise Refused(NOT_CHECKED_OUT)
    conn.execute("UPDATE passkeys SET sign_count = ?, used_at = ? WHERE id = ?",
                 (verified.new_sign_count, _iso(now), row["id"]))
    return grant(conn, now)


def remove(conn: sqlite3.Connection, passkey_id: str, token: Optional[str],
           now: Optional[datetime] = None) -> None:
    if not valid(conn, token, now):
        raise Locked("Face ID first")
    if conn.execute("DELETE FROM passkeys WHERE id = ?", (passkey_id,)).rowcount == 0:
        raise LookupError("no passkey {}".format(passkey_id))
    if not count(conn):
        conn.execute("DELETE FROM unlocks")        # nothing vouches for an open one any more


def forget_all(conn: sqlite3.Connection) -> int:
    """For the server's shell only (the probe), when every device is lost."""
    n = conn.execute("DELETE FROM passkeys").rowcount
    conn.execute("DELETE FROM unlocks")
    conn.execute("DELETE FROM passkey_challenges")
    return n
