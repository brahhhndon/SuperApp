"""HER Google Calendar: the partner's own connection, for her drop alarms.

The owner, 2026-11-14: "Let her sync to her own calendar, not mine". Until
then the app held one Google token, his (token.json, google_calendar.py), so
her drops reached her only as pushes. This is a second, separate connection,
built the way the owner's Gmail is (core/mail.py) and kept apart from his in
every part:

* **Her consent, her callback.** `/auth/my-calendar/start` and `/callback`
  (routers/partner_calendar.py), refused to the owner, with their own state and
  PKCE verifier. His `/auth/google/...` round-trip and token.json are not
  touched: nothing here reads, moves or rewrites them.
* **calendar.events and nothing else.** No calendar list, no Gmail, no
  `include_granted_scopes`: the token can make, change and remove events and
  that is all. Events go to her `primary` calendar only.
* **Sealed.** The refresh token is AES-GCM sealed under the key that seals the
  owner's Gmail token (`MAIL_TOKEN_KEY`, or `MONEY_TOKEN_KEY`), with its own
  associated data, so a blob copied from his Gmail row will not open here, nor
  this one there; a copied dining.db cannot write to her calendar.
* **Never his account.** A consent that comes back naming one of the owner's
  addresses (`CF_ACCESS_ALLOWED_EMAILS`) is refused and its token dropped, so
  a tap on the wrong Google account on a shared device cannot put her drops on
  his calendar. It is not revoked: Google revokes per account and project, so
  that would end his own Calendar and Gmail connections (review 2026-12-24).
* **Her alarms only.** drop_alarms.sync_partner_alarms writes HER drops
  (plan_alarms person="partner": never a surprise's night), and keeps its own ledger
  (PartnerDropAlarm); his sync never sees either.

Every call to Google goes through `_client()`, which tests replace with an
httpx.MockTransport.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import os
import secrets
import threading
import time
from datetime import timedelta
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote, urlencode

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import PartnerCalendarAccount, PartnerDropAlarm, now_stamp

log = logging.getLogger(__name__)

SCOPE = "https://www.googleapis.com/auth/calendar.events"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
# Her primary calendar, and only it.
API = "https://www.googleapis.com/calendar/v3/calendars/primary"

ACCOUNT_ID = "partner"
# Bound into the sealed token: a blob copied from another row (his Gmail's,
# sealed under the same key) does not open here.
AAD = b"gcal:partner"
START_PATH = "/auth/my-calendar/start"
CALLBACK_PATH = "/auth/my-calendar/callback"
# Google ends a refresh token 7 days after consent while the project's
# publishing status is Testing (docs/runbooks/partner-calendar.md).
TESTING_DAYS = 7
AFTER_EDIT_SECONDS = 5

EXPIRED_MESSAGE = ("Google ended the connection to your calendar. Press Reconnect my Google Calendar "
                   "to connect it again.")


class PartnerCalendarError(RuntimeError):
    """Something she needs to read and act on. Never carries a token."""


class TokenExpired(PartnerCalendarError):
    """Google refused her refresh token: reconnect."""


# ── Settings ─────────────────────────────────────────────────────────────────


def redirect_uri() -> str:
    """PARTNER_CALENDAR_REDIRECT_URI, or the owner's OAUTH_REDIRECT_URI with
    its path swapped for /auth/my-calendar/callback. Either way it must be on
    the Web OAuth client's authorized redirect URIs."""
    own = (os.environ.get("PARTNER_CALENDAR_REDIRECT_URI") or "").strip()
    if own:
        return own
    calendar = (settings.oauth_redirect_uri or "").strip()
    marker = "/auth/google/callback"
    if marker in calendar:
        return calendar.split(marker, 1)[0] + CALLBACK_PATH
    return ""


def _key() -> bytes:
    from core import mail

    try:
        return mail._key()
    except mail.MailError as exc:
        raise PartnerCalendarError(str(exc).replace("a Gmail token", "a calendar token")) from None


def key_configured() -> bool:
    try:
        _key()
    except PartnerCalendarError:
        return False
    return True


def missing_settings() -> List[str]:
    missing = [name for name, value in (("GOOGLE_CLIENT_ID", settings.google_client_id),
                                        ("GOOGLE_CLIENT_SECRET", settings.google_client_secret)) if not value]
    if not redirect_uri():
        missing.append("OAUTH_REDIRECT_URI (or PARTNER_CALENDAR_REDIRECT_URI)")
    if not key_configured():
        missing.append("MAIL_TOKEN_KEY")
    return missing


def testing_mode() -> bool:
    """The Google project is still in Testing (the Gmail setting says so too):
    the status then counts down the 7 days."""
    return (os.environ.get("MAIL_GOOGLE_TESTING") or "").strip().lower() in ("1", "true", "yes", "on")


def owner_emails() -> List[str]:
    raw = os.environ.get("CF_ACCESS_ALLOWED_EMAILS") or ""
    return [e.strip().lower() for e in raw.split(",") if e.strip()]


def owner_accounts(db: Optional[Session] = None) -> List[str]:
    """Every address that is his: the Access allow-list, and the Google
    calendars his own sync reads and writes when they are named by address
    (a Google account's primary calendar id is its address). Read from the
    settings only; nothing here touches his token."""
    out = set(owner_emails())
    ids = [settings.google_calendar_id or ""]
    if db is not None:
        try:
            from app.services import settings_store

            ids += [entry.get("id") or "" for entry in settings_store.get_calendars(db)]
            ids.append(settings_store.get_write_calendar_id(db))
        except Exception as exc:                      # noqa: BLE001 — the allow-list still stands
            log.warning("partner calendar: could not read his calendar ids: %s", type(exc).__name__)
    out.update(i.strip().lower() for i in ids if "@" in (i or ""))
    return sorted(out)


# ── The sealed token ─────────────────────────────────────────────────────────


def seal(token: str) -> str:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce = os.urandom(12)
    blob = b"\x01" + nonce + AESGCM(_key()).encrypt(nonce, token.encode("utf-8"), AAD)
    return base64.b64encode(blob).decode("ascii")


def unseal(text: str) -> str:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    try:
        blob = base64.b64decode(text or "")
    except ValueError:
        blob = b""
    if blob[:1] != b"\x01":
        raise PartnerCalendarError("the stored calendar token is in an unknown format: reconnect your calendar")
    try:
        return AESGCM(_key()).decrypt(blob[1:13], blob[13:], AAD).decode("utf-8")
    except InvalidTag:
        raise PartnerCalendarError("the stored calendar token will not decrypt (the key changed): "
                                   "reconnect your calendar") from None


# ── Storage ──────────────────────────────────────────────────────────────────


def account(db: Session) -> Optional[PartnerCalendarAccount]:
    return db.get(PartnerCalendarAccount, ACCOUNT_ID)


def connected(db: Session) -> bool:
    row = account(db)
    return row is not None and row.state == "connected"


def _save(db: Session, refresh_token: str, email: str, scopes: str) -> None:
    row = account(db)
    if row is None:
        row = PartnerCalendarAccount(id=ACCOUNT_ID, sealed="")
        db.add(row)
    row.sealed = seal(refresh_token)
    row.email, row.scopes, row.state, row.error = email, scopes, "connected", ""
    row.connected_at, row.refreshed_at = now_stamp(), None
    # It may be another account of hers than the events were written with, so the
    # next sync checks each one there and writes again those it does not find.
    for alarm in db.scalars(select(PartnerDropAlarm)).all():
        alarm.digest = None
    db.commit()


def _mark(db: Session, state: str, error: str = "") -> None:
    row = account(db)
    if row is not None:
        row.state, row.error = state, error[:300]
        db.commit()


def status(db: Session) -> Dict[str, Any]:
    """Her connection, as her Alarms panel shows it. Never a token."""
    row = account(db)
    missing = missing_settings()
    out: Dict[str, Any] = {"state": "not_connected", "email": "", "can_connect": not missing,
                           "connect_url": START_PATH, "message": "", "expires_on": None}
    if row is None:
        out["message"] = ("Connect your own Google Calendar and your drops go on it as alarms, "
                          "private, with a reminder." if not missing else
                          "Connecting your own calendar is not set up on the server yet.")
        return out
    out["email"] = row.email or ""
    out["state"] = row.state if row.state in ("connected", "expired") else "connected"
    if out["state"] == "expired":
        out["message"] = EXPIRED_MESSAGE
    else:
        out["message"] = "Your drops go on your own calendar{}.".format(
            " ({})".format(row.email) if row.email else "")
        if testing_mode() and row.connected_at:
            out["expires_on"] = (row.connected_at + timedelta(days=TESTING_DAYS)).date().isoformat()
    return out


# ── HTTP ─────────────────────────────────────────────────────────────────────


def _client() -> httpx.Client:
    """Every call to Google goes through this; tests swap it for a MockTransport."""
    return httpx.Client(timeout=20.0)


def _google_error(response: httpx.Response) -> str:
    try:
        data = response.json()
    except ValueError:
        return "HTTP {}".format(response.status_code)
    if isinstance(data.get("error"), dict):
        return "HTTP {}: {}".format(response.status_code, data["error"].get("message") or "")
    return "HTTP {}: {} {}".format(response.status_code, data.get("error") or "",
                                   data.get("error_description") or "").strip()


# ── OAuth: her consent ───────────────────────────────────────────────────────


def authorization_url(login_hint: str = "") -> Tuple[str, str, str]:
    """(url, state, code_verifier) for a consent to calendar.events alone.

    `include_granted_scopes` is off: this token carries her calendar's events
    and nothing else. `prompt=consent` because Google re-issues a refresh
    token only then. `login_hint` is the address she signed in to the app
    with, so Google offers her own account first."""
    missing = missing_settings()
    if missing:
        raise PartnerCalendarError("Your calendar can't be connected yet: the server needs {} "
                                   "(docs/runbooks/partner-calendar.md)".format(", ".join(missing)))
    state = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode()
    params = {
        "client_id": settings.google_client_id, "redirect_uri": redirect_uri(), "response_type": "code",
        "scope": SCOPE, "access_type": "offline", "prompt": "consent", "include_granted_scopes": "false",
        "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
    }
    if login_hint:
        params["login_hint"] = login_hint
    return "{}?{}".format(AUTH_URL, urlencode(params)), state, verifier


def _revoke(token: str) -> None:
    try:
        with _client() as client:
            client.post(REVOKE_URL, data={"token": token})
    except Exception as exc:                          # noqa: BLE001 — best effort
        log.warning("partner calendar: could not revoke at Google: %s", type(exc).__name__)


def finish(db: Session, code: str, verifier: str) -> Dict[str, Any]:
    """Trade her consent's code for tokens and store the refresh token sealed.

    Which account consented is read from her primary calendar's own name
    (an events list carries it, and needs no scope beyond calendar.events).
    One of the owner's addresses is refused. So is a
    consent whose account can't be told (2026-11-15: this failed open, so a
    probe that was not a 200, or a renamed primary calendar, let any account
    through, his included), and so is any consent while the server knows no
    address of his to compare it with. A refused token is dropped here and never
    revoked at Google, since it may be his: revoking one token ends every
    connection that account has given this app."""
    with _client() as client:
        response = client.post(TOKEN_URL, data={
            "code": code, "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret, "redirect_uri": redirect_uri(),
            "grant_type": "authorization_code", "code_verifier": verifier,
        })
        if response.status_code != 200:
            raise PartnerCalendarError("Google refused the sign-in: {}".format(_google_error(response)))
        data = response.json()
        scopes = data.get("scope") or ""
        refresh = data.get("refresh_token") or ""
        if SCOPE not in scopes.split():
            raise PartnerCalendarError("Calendar access was not granted (tick the calendar box on Google's "
                                       "consent screen)")
        if not refresh:
            raise PartnerCalendarError("Google sent no refresh token: remove the app at "
                                       "myaccount.google.com/permissions and connect again")
        email = ""
        probe = client.get(API + "/events", params={"maxResults": 1},
                           headers={"Authorization": "Bearer " + (data.get("access_token") or "")})
        if probe.status_code == 200:
            email = (probe.json().get("summary") or "").strip()
    his = owner_accounts(db)
    if not his:
        raise PartnerCalendarError("Your calendar can't be connected yet: the server needs "
                                   "CF_ACCESS_ALLOWED_EMAILS to tell your account from the owner's")
    if "@" not in email:
        raise PartnerCalendarError("Google didn't say which account this is, so it was not connected. If "
                                   "you renamed your main Google calendar, name it back to your address, "
                                   "then press Connect again.")
    if email.lower() in his:
        raise PartnerCalendarError("That Google account is the owner's, and his calendar stays his. "
                                   "Sign in to Google with your own account and press Connect again.")
    _save(db, refresh, email, scopes)
    _cache(data.get("access_token") or "", data.get("expires_in"))
    return {"email": email}


_access: Dict[str, Any] = {"token": "", "until": 0.0}
_access_lock = threading.Lock()


def _cache(token: str, expires_in: Any) -> None:
    try:
        seconds = int(expires_in or 0)
    except (TypeError, ValueError):
        seconds = 0
    _access["token"], _access["until"] = token, time.monotonic() + max(0, seconds - 60)


def forget_access() -> None:
    _cache("", 0)


def access_token(db: Session, force: bool = False) -> str:
    """A live access token from her sealed refresh token. A refusal from
    Google (`invalid_grant`) marks the connection expired and raises."""
    with _access_lock:
        if not force and _access["token"] and time.monotonic() < _access["until"]:
            return _access["token"]
        row = account(db)
        if row is None:
            raise PartnerCalendarError("Your calendar is not connected")
        if row.state == "expired":
            raise TokenExpired(EXPIRED_MESSAGE)
        refresh = unseal(row.sealed)
        with _client() as client:
            response = client.post(TOKEN_URL, data={
                "client_id": settings.google_client_id, "client_secret": settings.google_client_secret,
                "refresh_token": refresh, "grant_type": "refresh_token",
            })
        if response.status_code != 200:
            reason = _google_error(response)
            try:
                code = response.json().get("error")
            except ValueError:
                code = ""
            if code in ("invalid_grant", "unauthorized_client"):
                _mark(db, "expired", reason)
                forget_access()
                raise TokenExpired(EXPIRED_MESSAGE)
            raise PartnerCalendarError("Google would not refresh your calendar's token: {}".format(reason))
        data = response.json()
        _cache(data.get("access_token") or "", data.get("expires_in"))
        row.refreshed_at = now_stamp()
        db.commit()
        return _access["token"]


# ── Her primary calendar's events ────────────────────────────────────────────


def _call(db: Session, method: str, path: str, body: Optional[Dict[str, Any]] = None) -> httpx.Response:
    url = API + "/events" + path
    with _client() as client:
        response = client.request(method, url, json=body,
                                  headers={"Authorization": "Bearer " + access_token(db)})
        if response.status_code == 401:
            response = client.request(method, url, json=body,
                                      headers={"Authorization": "Bearer " + access_token(db, force=True)})
    return response


def insert_event(db: Session, body: Dict[str, Any]) -> str:
    response = _call(db, "POST", "", body)
    if response.status_code not in (200, 201):
        raise PartnerCalendarError("Your calendar refused a new alarm: {}".format(_google_error(response)))
    return response.json()["id"]


class EventGone(PartnerCalendarError):
    """Her alarm is not on her calendar any more (she removed it): a patch
    can't land, so the reconcile writes it again."""

    event_gone = True


def patch_event(db: Session, event_id: str, body: Dict[str, Any]) -> None:
    response = _call(db, "PATCH", "/" + quote(event_id, safe=""), body)
    if response.status_code in (404, 410):
        raise EventGone("that alarm is no longer on your calendar")
    if response.status_code != 200:
        raise PartnerCalendarError("Your calendar refused a change to an alarm: {}".format(
            _google_error(response)))


def delete_event(db: Session, event_id: str) -> None:
    """Delete one of her alarms. Already gone counts as success."""
    response = _call(db, "DELETE", "/" + quote(event_id, safe=""))
    if response.status_code in (200, 204, 404, 410):
        return
    raise PartnerCalendarError("Your calendar refused to remove an alarm: {}".format(_google_error(response)))


# ── Disconnect ───────────────────────────────────────────────────────────────


def disconnect(db: Session) -> Dict[str, Any]:
    """Take her alarms off her calendar (best effort), forget her ledger,
    revoke at Google (best effort) and forget the token here."""
    row = account(db)
    if row is None:
        return {"disconnected": False, "removed": 0}
    from app.services import removals

    # A deleted restaurant's alarm still to come off: the last chance to.
    removals.drain(db, removals.PARTNER)
    removed = 0
    for alarm in db.scalars(select(PartnerDropAlarm)).all():
        if alarm.calendar_event_id and row.state == "connected":
            try:
                delete_event(db, alarm.calendar_event_id)
                removed += 1
            except Exception as exc:                  # noqa: BLE001 — forgetting it matters more
                log.warning("partner calendar: could not remove an alarm on disconnect: %s", type(exc).__name__)
        elif alarm.calendar_event_id:
            # Her token had expired, so the event is still on her calendar.
            # Its row stays: if she connects again, the first reconcile
            # updates or removes that event instead of writing it twice.
            continue
        db.delete(alarm)
    try:
        _revoke(unseal(row.sealed))
    except PartnerCalendarError:
        pass
    db.delete(row)
    db.commit()
    forget_access()
    return {"disconnected": True, "removed": removed}


# ── A sync soon after an edit ────────────────────────────────────────────────

_pending: Dict[str, Optional[threading.Timer]] = {"timer": None}
_pending_lock = threading.Lock()


def after_change() -> None:
    """A night planned or changed, or her star: reconcile her calendar a few
    seconds from now, so a night that just became a surprise leaves her
    calendar's drops in seconds, not at the next scheduled sync. Never raises."""
    from app.database import SessionLocal

    try:
        db = SessionLocal()
        try:
            if not connected(db):
                return
        finally:
            db.close()
    except Exception:                                 # noqa: BLE001
        return

    def run() -> None:
        from app.services import drop_alarms

        session = SessionLocal()
        try:
            result = drop_alarms.sync_partner_alarms(session)
            log.info("partner calendar after an edit: %s", result.message)
        except Exception:                             # noqa: BLE001 — a thread must not die silently
            log.exception("partner calendar: the sync after an edit failed")
        finally:
            session.close()

    with _pending_lock:
        old = _pending.get("timer")
        if old is not None:
            old.cancel()
        timer = threading.Timer(AFTER_EDIT_SECONDS, run)
        timer.daemon = True
        _pending["timer"] = timer
        timer.start()
