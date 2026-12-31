"""Gmail, read on one label, for every section that wants a confirmation email.

Five sections asked to read mail (the Nov 13 review): Date Night (bookings),
Trip (flights and hotels), Today (the brief), Money (Amazon receipts, work
reimbursements) and Recipe Box (grocery orders). This is the one pipeline they
share, so the mailbox is read in one place, under one set of rules:

* **Off until configured.** The job runs only with `MAIL_ENABLED=true`, a
  Google client (`GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET`, the Calendar's),
  a key to seal the token with (`MAIL_TOKEN_KEY`, or `MONEY_TOKEN_KEY`), and the
  owner's own consent, given with **Connect Gmail** in the Display menu.
* **One label, by construction.** Google has no per-label scope:
  `gmail.readonly` can read the whole mailbox. So the app asks only for
  `users.messages.list` with `labelIds=[<MAIL_LABEL>]` (default "SuperApp") and
  `users.messages.get` for the ids that call returned. There is no search
  query anywhere in this module, and no other list call: a message the owner
  did not label (by hand or with a Gmail filter) is never read.
* **Little is kept.** Per message: its id, the sender's address, the subject,
  and the handful of fields the readers in `core/mail_extract.py` take out.
  The body is kept for `MAIL_RAW_DAYS` (default 3, at most 30; 0 keeps none) so
  a reader fixed this week can read last week's again, then cleared by age at
  the start of every run (one that then fails too), and all at once by
  Disconnect.
* **The owner's only.** The routes are not on the partner's allow-list
  (`core/access.py` PARTNER_RULES), and also refuse her themselves.
* **The token is sealed.** The refresh token is AES-GCM sealed under a key in
  `.env` (the same scheme as Money's bank logins, apps/money/vault.py), so a
  copied mirror.db or backup cannot read the mailbox. (The Calendar's own
  token.json is not sealed; that is older and unchanged here.)

## Consumers

A section registers a handler for a kind (`register("reservation", "dining",
fn)`); each found item is handed to every handler of its kind and the outcome
is written on the message's row. What schema.org markup or a known sender's
fixed pattern found is applied at once (CLAUDE.md rule 7: a deterministic
import may write directly), but only from a known booking sender that Gmail's
Authentication-Results header shows is genuine (DKIM or DMARC pass for its
domain; `mail_extract.verify_sender`). From anyone else it is a draft. What the model read is stored as a **draft** and
handed to the handlers only when the owner presses Apply.

A kind nobody handles yet is stored, and handed over on the first run after a
handler for it is registered. A handler that found nothing to change
(`no_match`, e.g. the booking came before the night was planned) is asked again
on each run for RETRY_DAYS. So is one that failed, up to MAX_READ_ATTEMPTS
times. An email holding two bookings is `applied` once both are.

Registered today: Date Night's `reservation` (server/mail_nights.py), and Trip's
`flight` and `lodging` (apps/trip/bookings.py: the trip's Bookings, or its Unfiled
tray). Still to build, by kind (see PLANNED below): orders for Money and Recipe
Box, and Today's brief reading what arrived.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import logging
import os
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from email.utils import parseaddr, parsedate_to_datetime
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlencode

import httpx

from core import mail_extract

log = logging.getLogger("core.mail")

FEATURE = "mail"
JOB_ID = "mail_sync"
SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
API = "https://gmail.googleapis.com/gmail/v1/users/me"

# Google expires a refresh token 7 days after consent while the project's
# publishing status is Testing (docs/runbooks/gmail.md).
TESTING_DAYS = 7
INTERVAL_MINUTES = 15
# The label is listed whole on every run (ids only, one call per 500), and this many messages not read yet are
# read per run, the oldest first; the next run goes on from there. It stopped at the first page with nothing new, so
# an older email labeled by hand, or a first run's backlog, was never read (review 2026-12-24).
PAGE_SIZE = 500
MAX_PAGES = 40
MAX_NEW = 200
RETRY_DAYS = 14
RAW_MAX_CHARS = 300_000
# The longest answer asked for: 20 items at about 35 tokens each (every one its own key/value pair) and the rest of
# an order. At 800, a 15-item order was cut off, then asked again 11 more times for the same cut.
MODEL_MAX_TOKENS = 2000
ACCOUNT_ID = "owner"
# Bound into each sealed token, so a blob copied from another table will not open here.
AAD = b"gmail:owner"

STATUSES = ("applied", "draft", "stored", "no_match", "nothing", "ignored", "failed", "unread")

# A message whose read needed the model and the model could not be asked (the
# hourly personal-data budget, an Anthropic outage) is `unread`, not `failed`: it
# is not known yet, so each run reads it again from Gmail, at most this many
# times and within RETRY_DAYS of first sight, then it is `failed` for good
# (review Nov 15, core F3: the 41st message of a first run was lost).
MAX_READ_ATTEMPTS = 12

# Written on a message's row before it is parsed, so one that stops the app is known when it starts again. A
# second try is allowed (a deploy can land mid-read); a message that never finished twice is left alone.
READING = "being read"
READING_AGAIN = "being read again"

# Whether another Google connection of the owner's is in use (the Calendar's token.json; server/main sets it).
# Google revokes per account and project, so revoking Gmail's token would end that one too.
shares_grant: Callable[[], bool] = lambda: False

# The sections that asked, and what each would do with its kind. Documented
# here so the next consumer is a `register` call, not a second Gmail reader.
PLANNED: Dict[str, List[str]] = {
    "order": ["money: tie an Amazon order's total to its card charge, and flag a work reimbursement",
              "kitchen: a grocery order restocks the pantry (Recipe Box)"],
    "reservation": ["today: the brief names a booking that arrived overnight"],
}


class MailError(RuntimeError):
    """Something the owner needs to read and act on. Never carries a token."""


class TokenExpired(MailError):
    """Google refused the refresh token: reconnect."""


def _flag(name: str, default: str) -> bool:
    return (os.environ.get(name) or default).strip().lower() in ("1", "true", "yes", "on")


def enabled() -> bool:
    return _flag("MAIL_ENABLED", "false")


def label_name() -> str:
    return (os.environ.get("MAIL_LABEL") or "SuperApp").strip() or "SuperApp"


def raw_days() -> int:
    try:
        return max(0, min(30, int(os.environ.get("MAIL_RAW_DAYS") or 3)))
    except ValueError:
        return 3


def model_fallback() -> bool:
    return _flag("MAIL_MODEL_FALLBACK", "true")


def testing_mode() -> bool:
    """The owner says the Google project is still in Testing (MAIL_GOOGLE_TESTING):
    the status then counts down the 7 days."""
    return _flag("MAIL_GOOGLE_TESTING", "false")


def _client_id() -> str:
    return (os.environ.get("GOOGLE_CLIENT_ID") or "").strip()


def _client_secret() -> str:
    return (os.environ.get("GOOGLE_CLIENT_SECRET") or "").strip()


def redirect_uri() -> str:
    """MAIL_REDIRECT_URI, or the Calendar's OAUTH_REDIRECT_URI with its path
    swapped for /auth/gmail/callback. Either way it must be added to the Web
    OAuth client's authorized redirect URIs."""
    own = (os.environ.get("MAIL_REDIRECT_URI") or "").strip()
    if own:
        return own
    calendar = (os.environ.get("OAUTH_REDIRECT_URI") or "").strip()
    if not calendar:
        return ""
    marker = "/auth/google/callback"
    if marker in calendar:
        return calendar.split(marker, 1)[0] + "/auth/gmail/callback"
    return ""


def now() -> datetime:
    return datetime.now(timezone.utc)


def stamp(when: Optional[datetime] = None) -> str:
    return (when or now()).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_stamp(text: str) -> Optional[datetime]:
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


# ── The sealed token ─────────────────────────────────────────────────────────

def _key() -> bytes:
    raw = (os.environ.get("MAIL_TOKEN_KEY") or os.environ.get("MONEY_TOKEN_KEY") or "").strip()
    if not raw:
        raise MailError("MAIL_TOKEN_KEY is not set (nor MONEY_TOKEN_KEY), so a Gmail token cannot be stored")
    try:
        key = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    except (binascii.Error, ValueError):
        raise MailError("MAIL_TOKEN_KEY is not base64") from None
    if len(key) != 32:
        raise MailError("MAIL_TOKEN_KEY must decode to 32 bytes, not {}".format(len(key)))
    return key


def key_configured() -> bool:
    try:
        _key()
    except MailError:
        return False
    return True


def seal(token: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce = os.urandom(12)
    return b"\x01" + nonce + AESGCM(_key()).encrypt(nonce, token.encode("utf-8"), AAD)


def unseal(blob: bytes) -> str:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    blob = bytes(blob or b"")
    if blob[:1] != b"\x01":
        raise MailError("the stored Gmail token is in an unknown format: reconnect Gmail")
    try:
        return AESGCM(_key()).decrypt(blob[1:13], blob[13:], AAD).decode("utf-8")
    except InvalidTag:
        raise MailError("the stored Gmail token will not decrypt (the key changed): reconnect Gmail") from None


# ── Storage ──────────────────────────────────────────────────────────────────

def _conn():
    from core import records

    return records.connect()


def account() -> Optional[Dict[str, Any]]:
    conn = _conn()
    try:
        row = conn.execute("SELECT * FROM mail_account WHERE id = ?", (ACCOUNT_ID,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def _save_account(refresh_token: str, email: str, scopes: str) -> None:
    conn = _conn()
    try:
        conn.execute("DELETE FROM mail_account WHERE id = ?", (ACCOUNT_ID,))
        conn.execute("INSERT INTO mail_account (id, sealed, email, scopes, state, error, connected_at, refreshed_at) "
                     "VALUES (?, ?, ?, ?, 'connected', '', ?, '')",
                     (ACCOUNT_ID, seal(refresh_token), email, scopes, stamp()))
        conn.commit()
    finally:
        conn.close()


def _mark(state: str, error: str = "") -> None:
    conn = _conn()
    try:
        conn.execute("UPDATE mail_account SET state = ?, error = ? WHERE id = ?", (state, error[:300], ACCOUNT_ID))
        conn.commit()
    finally:
        conn.close()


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


# ── OAuth: the owner's consent ───────────────────────────────────────────────

def missing_settings() -> List[str]:
    missing = [name for name, value in (("GOOGLE_CLIENT_ID", _client_id()),
                                        ("GOOGLE_CLIENT_SECRET", _client_secret())) if not value]
    if not redirect_uri():
        missing.append("OAUTH_REDIRECT_URI (or MAIL_REDIRECT_URI)")
    if not key_configured():
        missing.append("MAIL_TOKEN_KEY")
    return missing


def authorization_url() -> Tuple[str, str, str]:
    """(url, state, code_verifier) for a consent to gmail.readonly alone.

    `include_granted_scopes` is off on purpose: this token should carry Gmail
    read and nothing else, and the Calendar's token stays the Calendar's.
    `prompt=consent` because Google re-issues a refresh token only then."""
    missing = missing_settings()
    if missing:
        raise MailError("Gmail can't be connected yet: set {} (docs/runbooks/gmail.md)".format(", ".join(missing)))
    state = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode()
    query = urlencode({
        "client_id": _client_id(), "redirect_uri": redirect_uri(), "response_type": "code", "scope": SCOPE,
        "access_type": "offline", "prompt": "consent", "include_granted_scopes": "false", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256",
    })
    return "{}?{}".format(AUTH_URL, query), state, verifier


def finish(code: str, verifier: str) -> Dict[str, Any]:
    """Trade the consent's code for tokens and store the refresh token sealed."""
    with _client() as client:
        response = client.post(TOKEN_URL, data={
            "code": code, "client_id": _client_id(), "client_secret": _client_secret(),
            "redirect_uri": redirect_uri(), "grant_type": "authorization_code", "code_verifier": verifier,
        })
        if response.status_code != 200:
            raise MailError("Google refused the sign-in: {}".format(_google_error(response)))
        data = response.json()
        scopes = data.get("scope") or ""
        if SCOPE not in scopes.split():
            raise MailError("Gmail read access was not granted (tick the Gmail box on Google's consent screen)")
        refresh = data.get("refresh_token") or ""
        if not refresh:
            raise MailError("Google sent no refresh token: remove the app at myaccount.google.com/permissions "
                            "and connect again")
        email = ""
        profile = client.get(API + "/profile", headers={"Authorization": "Bearer " + data.get("access_token", "")})
        if profile.status_code == 200:
            email = profile.json().get("emailAddress") or ""
    _save_account(refresh, email, scopes)
    _cache_access(data.get("access_token") or "", data.get("expires_in"))
    return {"email": email}


_access: Dict[str, Any] = {"token": "", "until": 0.0}
_access_lock = threading.Lock()


def _cache_access(token: str, expires_in: Any) -> None:
    try:
        seconds = int(expires_in or 0)
    except (TypeError, ValueError):
        seconds = 0
    _access["token"], _access["until"] = token, time.monotonic() + max(0, seconds - 60)


def forget_access() -> None:
    _cache_access("", 0)


def access_token(force: bool = False) -> str:
    """A live access token from the sealed refresh token. A refusal from
    Google (`invalid_grant`) marks the connection expired and raises."""
    with _access_lock:
        if not force and _access["token"] and time.monotonic() < _access["until"]:
            return _access["token"]
        row = account()
        if row is None:
            raise MailError("Gmail is not connected")
        refresh = unseal(row["sealed"])
        with _client() as client:
            response = client.post(TOKEN_URL, data={
                "client_id": _client_id(), "client_secret": _client_secret(),
                "refresh_token": refresh, "grant_type": "refresh_token",
            })
        if response.status_code != 200:
            reason = _google_error(response)
            try:
                code = response.json().get("error")
            except ValueError:
                code = ""
            if code in ("invalid_grant", "unauthorized_client"):
                _mark("expired", reason)
                forget_access()
                raise TokenExpired(EXPIRED_MESSAGE)
            raise MailError("Google would not refresh the Gmail token: {}".format(reason))
        data = response.json()
        _cache_access(data.get("access_token") or "", data.get("expires_in"))
        conn = _conn()
        try:
            conn.execute("UPDATE mail_account SET state = 'connected', error = '', refreshed_at = ? WHERE id = ?",
                         (stamp(), ACCOUNT_ID))
            conn.commit()
        finally:
            conn.close()
        return _access["token"]


def _others_use_google() -> bool:
    try:
        return bool(shares_grant())
    except Exception:                                 # noqa: BLE001 — not known: leave Google's side alone
        return True


def disconnect() -> Dict[str, bool]:
    """Forget the token here and clear every kept body (the read fields stay;
    the message text does not). Revoked at Google too (best effort), unless the
    Calendar is connected: revoking one ends both (`shares_grant`)."""
    forget_bodies()
    row = account()
    if row is None:
        return {"disconnected": False, "revoked": False}
    revoked = False
    if not _others_use_google():
        try:
            refresh = unseal(row["sealed"])
            with _client() as client:
                revoked = client.post(REVOKE_URL, data={"token": refresh}).status_code == 200
        except Exception as exc:                      # noqa: BLE001 — forgetting it here matters more
            log.warning("mail: could not revoke at Google: %s", type(exc).__name__)
    conn = _conn()
    try:
        conn.execute("DELETE FROM mail_account WHERE id = ?", (ACCOUNT_ID,))
        conn.commit()
    finally:
        conn.close()
    forget_access()
    return {"disconnected": True, "revoked": revoked}


def forget_bodies() -> int:
    """Clear every kept body now, whatever its days (Disconnect), and the email
    text the model was sent, which ai_log keeps with each call (decided Nov 15)."""
    from core import ai_log

    conn = _conn()
    try:
        cur = conn.execute("UPDATE mail_messages SET raw = NULL, raw_until = '' WHERE raw IS NOT NULL")
        conn.commit()
        cleared = cur.rowcount
    finally:
        conn.close()
    ai_log.forget(FEATURE)
    return cleared


# ── Gmail: one label, nothing else ───────────────────────────────────────────

def _get(client: httpx.Client, path: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    response = client.get(API + path, params=params, headers={"Authorization": "Bearer " + access_token()})
    if response.status_code == 401:
        response = client.get(API + path, params=params,
                              headers={"Authorization": "Bearer " + access_token(force=True)})
    if response.status_code != 200:
        raise MailError("Gmail answered {} for {}".format(_google_error(response), path.split("?")[0]))
    return response.json()


def label_id(client: httpx.Client, name: str) -> str:
    labels = _get(client, "/labels").get("labels") or []
    for label in labels:
        if (label.get("name") or "").strip().lower() == name.lower():
            return label["id"]
    raise MailError("There is no Gmail label named “{}”. Create it and a filter that applies it "
                    "(docs/runbooks/gmail.md).".format(name))


def labeled_ids(client: httpx.Client, label: str, known: Callable[[str], bool]) -> List[str]:
    """The ids carrying `label` not read yet, newest first: the oldest MAX_NEW of
    them, so a backlog's change is never read before its booking. `labelIds` is the only filter, and there is never a `q`."""
    out: List[str] = []
    token = None
    for _ in range(MAX_PAGES):
        params: Dict[str, Any] = {"labelIds": label, "maxResults": PAGE_SIZE}
        if token:
            params["pageToken"] = token
        page = _get(client, "/messages", params)
        out.extend(m["id"] for m in page.get("messages") or [] if m.get("id") and not known(m["id"]))
        token = page.get("nextPageToken")
        if not token:
            break
    return out[-MAX_NEW:]


def _decode(data: str) -> str:
    try:
        return base64.urlsafe_b64decode((data or "") + "=" * (-len(data or "") % 4)).decode("utf-8", "replace")
    except (binascii.Error, ValueError):
        return ""


def _parts(payload: Dict[str, Any]) -> Tuple[str, str]:
    html, text = [], []
    stack = [payload or {}]
    while stack:
        part = stack.pop(0)
        mime = (part.get("mimeType") or "").lower()
        body = (part.get("body") or {}).get("data")
        if body and not (part.get("filename") or ""):
            if mime == "text/html":
                html.append(_decode(body))
            elif mime == "text/plain":
                text.append(_decode(body))
        stack.extend(part.get("parts") or [])
    return "\n".join(html), "\n".join(text)


def read_message(client: httpx.Client, message_id: str, label: str) -> Optional[Dict[str, Any]]:
    """One message, or None when it no longer carries the label (Gmail is
    asked for this id only because the label listed it; this checks again)."""
    data = _get(client, "/messages/" + message_id, {"format": "full"})
    if label not in (data.get("labelIds") or []):
        return None
    raw_headers = (data.get("payload") or {}).get("headers") or []
    headers = {(h.get("name") or "").lower(): h.get("value") or "" for h in raw_headers}
    # The trace headers, in order: Gmail's verdict is the first Authentication-Results naming
    # mx.google.com with Gmail's delivery trace above it (mail_extract._gmail_verdict).
    auth = [((h.get("name") or "").lower(), h.get("value") or "") for h in raw_headers
            if (h.get("name") or "").lower() in mail_extract.TRACE_HEADERS]
    html, text = _parts(data.get("payload") or {})
    received = None
    try:
        received = datetime.fromtimestamp(int(data.get("internalDate")) / 1000, tz=timezone.utc)
    except (TypeError, ValueError):
        try:
            received = parsedate_to_datetime(headers.get("date", ""))
        except (TypeError, ValueError):
            received = None
    return {"id": message_id, "sender": parseaddr(headers.get("from", ""))[1].lower(),
            "subject": headers.get("subject", "")[:300], "received": received, "html": html, "text": text,
            "auth": auth}


# ── Consumers ────────────────────────────────────────────────────────────────

@dataclass
class Item:
    """One booking or order, as a handler receives it."""

    message_id: str
    kind: str
    fields: Dict[str, Any]
    source: str
    sender: str = ""
    subject: str = ""
    received_at: str = ""
    # True when the owner pressed Apply on a model-read draft.
    confirmed: bool = False


@dataclass
class Outcome:
    """What a handler did: 'applied' (it changed something), 'no_match'
    (nothing to change, yet), or 'skipped' (nothing to change, ever)."""

    status: str
    note: str = ""


Handler = Callable[[Item], Outcome]
_handlers: Dict[str, List[Tuple[str, Handler]]] = {}


def register(kind: str, name: str, handler: Handler) -> None:
    if kind not in mail_extract.KINDS:
        raise ValueError("unknown mail kind: {!r}".format(kind))
    entries = [e for e in _handlers.get(kind, []) if e[0] != name]
    entries.append((name, handler))
    _handlers[kind] = entries


def unregister(name: str) -> None:
    for kind in list(_handlers):
        _handlers[kind] = [e for e in _handlers[kind] if e[0] != name]


def handlers(kind: str) -> List[Tuple[str, Handler]]:
    return list(_handlers.get(kind, []))


def _found_in(fields_json: str) -> List[Dict[str, Any]]:
    """A row's items as they were read, without what became of each (`done`)."""
    return [{k: v for k, v in entry.items() if k != "done"} for entry in json.loads(fields_json or "[]")]


def _dispatch(row: Dict[str, Any], found: List[Dict[str, Any]], confirmed: bool = False) -> Tuple[str, str]:
    """(status, result) after handing each found item to its kind's handlers.

    One email can hold two bookings. What each handler settled is kept on its
    item (`done`, in `found`, which the caller stores), so the message counts
    as applied only once nothing in it is waiting, and a retry hands over only
    what is left (review 2026-12-24: one that matched hid one that had not)."""
    notes: List[str] = []
    applied = matched_any_handler = failed = False
    retry = False
    for entry in found:
        kind = entry.get("kind")
        for name, handler in handlers(kind):
            matched_any_handler = True
            done = (entry.get("done") or {}).get(name)
            if done:
                applied = applied or done[0] == "applied"
                if done[1]:
                    notes.append("{}: {}".format(name, done[1]))
                continue
            item = Item(row["message_id"], kind, dict(entry.get("fields") or {}), row.get("source") or "",
                        row.get("sender") or "", row.get("subject") or "", row.get("received_at") or "", confirmed)
            try:
                outcome = handler(item)
            except Exception as exc:                  # noqa: BLE001 — one handler must not stop the others
                log.exception("mail: the %s handler failed on a %s", name, kind)
                failed = True
                notes.append("{}: failed ({})".format(name, type(exc).__name__))
                continue
            applied = applied or outcome.status == "applied"
            retry = retry or outcome.status == "no_match"
            if outcome.status != "no_match":
                entry.setdefault("done", {})[name] = [outcome.status, outcome.note]
            if outcome.note:
                notes.append("{}: {}".format(name, outcome.note))
    if failed:
        status = "failed"
    elif retry:
        status = "no_match"
    elif applied:
        status = "applied"
    elif not matched_any_handler:
        status = "stored"
    else:
        status = "nothing"
    return status, "; ".join(notes)[:1000]


# ── The run ──────────────────────────────────────────────────────────────────

def _model_ask() -> Optional[Callable[[str], list]]:
    if not model_fallback():
        return None
    from core import budget, llm

    config = llm.LLMConfig.from_env()
    if not config.anthropic_api_key:
        return None

    def ask(prompt: str) -> list:
        # Personal data: Haiku only, logged to ai_log by call_personal itself.
        # Extraction: structured output, thinking off (no thinking room on top).
        _, reply = llm.call_personal(prompt, MODEL_MAX_TOKENS, config,
                                     within_budget=lambda key: budget.within_budget(key, feature=FEATURE),
                                     feature=FEATURE, schema=mail_extract.MODEL_SCHEMA, thinking=False,
                                     whole=True)
        return reply

    return ask


def _received_day(received: Optional[datetime]) -> Optional[date]:
    if received is None:
        return None
    return received.astimezone(mail_extract.local_zone()).date()


def _start(message: Dict[str, Any], before: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Write that this message is about to be read. The row says `failed`, and
    is not read again, when the last two reads never came back."""
    tried = (before or {}).get("result") or ""
    row = {
        "message_id": message["id"], "received_at": stamp(message["received"]) if message.get("received") else "",
        "sender": message.get("sender", "")[:200], "subject": message.get("subject", "")[:300],
        "kind": "", "source": "", "fields_json": "[]", "raw": None, "raw_until": "",
        "read_attempts": int((before or {}).get("read_attempts") or 0),
        "status": "unread", "result": READING_AGAIN if tried == READING else READING,
    }
    if tried == READING_AGAIN:
        row.update(status="failed", result="the app stopped twice while reading this, so it is left alone")
    _write(row)
    return row


def ingest(message: Dict[str, Any], ask: Optional[Callable[[str], list]] = None,
           reread: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Read one message, store what was found, and hand it to the handlers.

    `reread`: the stored row, when this is a reparse of its kept body (`reparse`)."""
    if reread is not None:
        return _ingest(message, ask, reread, reread)
    before = item(message["id"])
    started = _start(message, before)
    if started["status"] == "failed":
        return started
    try:
        return _ingest(message, ask, before)
    except Exception:
        # The app is still here, so this is not the message that stops it.
        _set_status(message["id"], "unread", "not read yet: tried again next run")
        raise


def _ingest(message: Dict[str, Any], ask: Optional[Callable[[str], list]], before: Optional[Dict[str, Any]],
            reread: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    from core.llm import AnswerCutOff, ClaudeRefusal, ProviderError, SpendCapReached

    received = message.get("received")
    attempts = int((before or {}).get("read_attempts") or 0)
    unread = False
    cut = False
    try:
        source, found = mail_extract.extract(message.get("sender", ""), message.get("subject", ""),
                                             message.get("html", ""), message.get("text", ""),
                                             _received_day(received), ask)
        error = ""
    except ClaudeRefusal as exc:                      # asked and declined: final, asking again gets the same
        attempts += 1
        source, found = "", []
        error = "Claude declined to read it ({}); not tried again".format(str(exc)[:200])
    except AnswerCutOff as exc:                       # too long for its room: final, asking again is cut there too
        attempts += 1
        found = mail_extract.checked_reply(exc.items, _received_day(received), "{}\n{}".format(
            message.get("subject", ""), mail_extract.words_of(message.get("html", ""), message.get("text", ""))))
        source, cut = ("model" if found else ""), bool(found)
        error = "" if found else "{}; not tried again".format(str(exc)[:200])
    except SpendCapReached as exc:                    # the daily dollar cap: the model was never asked
        # Not a try (review Nov 20, M2). The cap lifts at local midnight, and the 12
        # tries every 15 minutes are 3 hours, so counting it failed a message for
        # good that tomorrow's first run would have read. RETRY_DAYS still bounds it.
        source, found = "", []
        unread = True
        error = "not read yet, waiting for tomorrow (try {} of {} used): {}".format(
            attempts, MAX_READ_ATTEMPTS, str(exc)[:200])
    except ProviderError as exc:                      # the model could not be asked: not read yet
        attempts += 1
        source, found = "", []
        unread = attempts < MAX_READ_ATTEMPTS
        error = ("not read yet (try {} of {}): {}" if unread else "could not be read after {} of {} tries: {}").format(
            attempts, MAX_READ_ATTEMPTS, str(exc)[:200])
    except Exception as exc:                          # noqa: BLE001 — a parser; the row says so
        source, found, error = "", [], "could not be read: {}".format(str(exc)[:200])
    entries = [{"kind": kind, "fields": fields} for kind, fields in found]
    days = raw_days()
    raw = (message.get("html") or message.get("text") or "")[:RAW_MAX_CHARS] if days else None
    row = {
        "message_id": message["id"], "received_at": stamp(received) if received else "",
        "sender": message.get("sender", "")[:200], "subject": message.get("subject", "")[:300],
        "kind": ",".join(sorted({e["kind"] for e in entries})), "source": source,
        "fields_json": json.dumps(entries, sort_keys=True),
        "raw": raw, "raw_until": stamp(now() + timedelta(days=days)) if raw else "",
        "read_attempts": attempts,
    }
    if reread is not None:
        # A reparse reads the body it kept; it does not start the body's days again
        # (BRIEF Nov 15: a reparse extended retention past MAIL_RAW_DAYS).
        row.update(raw=reread.get("raw"), raw_until=reread.get("raw_until") or "")
    if unread:
        status, result = "unread", error
    elif error:
        status, result = "failed", error
    elif not entries:
        status, result = "nothing", ""
    elif source == "model":
        status, result = "draft", "read by the model: confirm before anything changes"
        if cut:
            result = "read by the model, and there may be more in the email than this: " + result.split(": ", 1)[1]
    else:
        # Markup or a sender's wording is applied at once only from a known booking sender that Gmail
        # authenticated; a From line alone is anyone's to write. (A reparse has no headers, so it drafts.)
        trusted, why = mail_extract.verify_sender(message.get("sender", ""), message.get("auth") or [])
        if trusted:
            status, result = _dispatch(row, entries)
        else:
            status, result = "draft", why
    row["fields_json"] = json.dumps(entries, sort_keys=True)          # with what became of each
    if (reread is not None and not error and _found_in(row["fields_json"]) == _found_in(reread.get("fields_json") or "")
            and reread.get("status") not in ("failed", "unread")):
        # A reparse that finds what was found before changes nothing: an applied
        # booking stays applied rather than becoming a draft because a reparse has
        # no headers to verify (BRIEF Nov 15).
        status, result = reread["status"], reread.get("result") or ""
        row["fields_json"] = reread["fields_json"]
    row.update(status=status, result=result)
    _write(row)
    return row


def _write(row: Dict[str, Any]) -> None:
    conn = _conn()
    try:
        conn.execute(
            "INSERT OR REPLACE INTO mail_messages (message_id, received_at, sender, subject, kind, source, "
            "fields_json, status, result, raw, raw_until, read_attempts, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, COALESCE((SELECT created_at FROM mail_messages "
            "WHERE message_id = ?), ?), ?)",
            (row["message_id"], row["received_at"], row["sender"], row["subject"], row["kind"], row["source"],
             row["fields_json"], row["status"], row["result"], row["raw"], row["raw_until"],
             int(row.get("read_attempts") or 0), row["message_id"], stamp(), stamp()))
        conn.commit()
    finally:
        conn.close()


def _set_status(message_id: str, status: str, result: str, found: Optional[List[Dict[str, Any]]] = None,
                attempts: int = 0) -> None:
    """`found`: the items as `_dispatch` left them, when it ran; `attempts`: failed tries to add."""
    conn = _conn()
    try:
        if found is not None:
            conn.execute("UPDATE mail_messages SET fields_json = ?, read_attempts = read_attempts + ? "
                         "WHERE message_id = ?", (json.dumps(found, sort_keys=True), attempts, message_id))
        conn.execute("UPDATE mail_messages SET status = ?, result = ?, updated_at = ? WHERE message_id = ?",
                     (status, result[:1000], stamp(), message_id))
        conn.commit()
    finally:
        conn.close()


def _known() -> set:
    """The ids read already: any row but an `unread` one from the last RETRY_DAYS,
    which the next run reads again from Gmail (headers and all)."""
    since = stamp(now() - timedelta(days=RETRY_DAYS))
    conn = _conn()
    try:
        return {r[0] for r in conn.execute("SELECT message_id FROM mail_messages "
                                           "WHERE NOT (status = 'unread' AND created_at >= ?)", (since,))}
    finally:
        conn.close()


def prune() -> int:
    """Clear every kept body whose days are up."""
    conn = _conn()
    try:
        cur = conn.execute("UPDATE mail_messages SET raw = NULL, raw_until = '' "
                           "WHERE raw IS NOT NULL AND (raw_until = '' OR raw_until <= ?)", (stamp(),))
        conn.commit()
        return cur.rowcount
    finally:
        conn.close()


def superseded(item: Item, same: Callable[[Dict[str, Any]], bool]) -> bool:
    """Whether a later email about the same booking (`same`, given its fields)
    has been handled: an older one waiting for its night must not undo it. One
    still waiting for a yes, left alone or unread doesn't count, and a press
    of Confirm on this one is the owner's word. In an email where another item
    failed, only what was settled (`done`) counts."""
    if item.confirmed or not item.received_at:
        return False
    conn = _conn()
    try:
        rows = conn.execute("SELECT fields_json, status FROM mail_messages WHERE received_at > ? AND message_id != ? "
                            "AND status IN ('applied', 'nothing', 'no_match', 'failed')",
                            (item.received_at, item.message_id)).fetchall()
    finally:
        conn.close()
    return any(entry.get("kind") == item.kind and same(dict(entry.get("fields") or {}))
               for row in rows for entry in json.loads(row[0] or "[]")
               if row[1] != "failed" or entry.get("done"))


def retry(skip: Iterable[str] = ()) -> int:
    """Hand over again what waited: a kind that has a handler now, a no_match
    from the last RETRY_DAYS (the night may have been planned since), and an item
    whose handler failed, at most MAX_READ_ATTEMPTS times.
    `skip`: the ids this run has just read, already asked once."""
    skip = set(skip)
    since = stamp(now() - timedelta(days=RETRY_DAYS))
    conn = _conn()
    try:
        # An unread message past its days is not tried again: say so on its row.
        conn.execute("UPDATE mail_messages SET status = 'failed', result = 'could not be read in {} days: ' "
                     "|| result, updated_at = ? WHERE status = 'unread' AND created_at < ?".format(RETRY_DAYS),
                     (stamp(), since))
        conn.commit()
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM mail_messages WHERE status = 'stored' OR (status = 'no_match' AND created_at >= ?) "
            "OR (status = 'failed' AND fields_json != '[]' AND created_at >= ? AND read_attempts < ?) "
            "ORDER BY received_at",
            (since, since, MAX_READ_ATTEMPTS))]
    finally:
        conn.close()
    changed = 0
    for row in rows:
        if row["message_id"] in skip:
            continue
        found = json.loads(row["fields_json"] or "[]")
        if not any(handlers(e.get("kind")) for e in found):
            continue
        status, result = _dispatch(row, found)
        if (status != row["status"] or result != row["result"] or status == "failed"
                or found != json.loads(row["fields_json"] or "[]")):
            _set_status(row["message_id"], status, result, found, attempts=status == "failed")
            changed += status == "applied"
    return changed


def item(message_id: str) -> Optional[Dict[str, Any]]:
    conn = _conn()
    try:
        row = conn.execute("SELECT * FROM mail_messages WHERE message_id = ?", (message_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def apply_draft(message_id: str) -> Dict[str, Any]:
    """The owner's press on a draft (or a retry of anything not applied)."""
    row = item(message_id)
    if row is None:
        raise KeyError(message_id)
    if row["status"] in ("applied", "ignored"):
        return public(row)
    found = json.loads(row["fields_json"] or "[]")
    status, result = _dispatch(row, found, confirmed=True)
    _set_status(message_id, status, result or "confirmed by the owner", found)
    return public(item(message_id) or row)


def ignore(message_id: str) -> Dict[str, Any]:
    row = item(message_id)
    if row is None:
        raise KeyError(message_id)
    _set_status(message_id, "ignored", "the owner said to leave it")
    return public(item(message_id) or row)


def reparse(message_id: str, ask: Optional[Callable[[str], list]] = None) -> Optional[Dict[str, Any]]:
    """Read a message again from its kept body (while it is kept)."""
    row = item(message_id)
    if row is None or not row.get("raw"):
        return None
    raw = row["raw"]
    html = raw if "<" in raw[:2000] else ""
    received = _parse_stamp(row["received_at"])
    return ingest({"id": message_id, "sender": row["sender"], "subject": row["subject"], "received": received,
                   "html": html, "text": "" if html else raw}, ask, reread=row)


def public(row: Dict[str, Any]) -> Dict[str, Any]:
    """A row as the owner's screen gets it: never the kept body."""
    return {"id": row["message_id"], "received_at": row["received_at"], "sender": row["sender"],
            "subject": row["subject"], "kind": row["kind"], "source": row["source"],
            "found": _found_in(row["fields_json"]), "status": row["status"], "result": row["result"]}


def items(status: str = "", limit: int = 50) -> List[Dict[str, Any]]:
    conn = _conn()
    try:
        sql, args = "SELECT * FROM mail_messages", ()
        if status:
            sql, args = sql + " WHERE status = ?", (status,)
        rows = conn.execute(sql + " ORDER BY received_at DESC LIMIT ?", args + (max(1, min(200, limit)),))
        return [public(dict(r)) for r in rows]
    finally:
        conn.close()


def counts() -> Dict[str, int]:
    conn = _conn()
    try:
        return {r[0]: r[1] for r in conn.execute("SELECT status, COUNT(*) FROM mail_messages GROUP BY status")}
    finally:
        conn.close()


_run_lock = threading.Lock()
last_run: Dict[str, Any] = {}


def run_once() -> str:
    """One pass: list the label, read what is new, hand it over, prune."""
    if not _run_lock.acquire(blocking=False):
        return "a Gmail check is already running"
    try:
        # Bodies are cleared by age first, so a run that then fails (an expired token, Gmail down)
        # or finds Gmail disconnected still clears them.
        cleared = prune()
        if account() is None:
            return "Gmail is not connected"
        label = label_name()
        ask = _model_ask()
        tally: Dict[str, int] = {}
        read: List[str] = []
        unread = 0
        with _client() as client:
            lid = label_id(client, label)
            # Oldest first: a booking and its change read in one pass must end on the change.
            for message_id in reversed(labeled_ids(client, lid, _known().__contains__)):
                try:
                    message = read_message(client, message_id, lid)
                    if message is None:
                        continue
                    status = ingest(message, ask)["status"]
                except TokenExpired:
                    raise
                except Exception as exc:              # noqa: BLE001 — one message must not stop the pass
                    # Not read, so the next run tries it again. The id and the error's type only.
                    log.warning("mail: skipped message %s: %s", message_id, type(exc).__name__)
                    unread += 1
                    continue
                read.append(message_id)
                tally[status] = tally.get(status, 0) + 1
        retried = retry(read)
        parts = ["{} {}".format(n, s) for s, n in sorted(tally.items())] or ["nothing new"]
        if unread:
            parts.append("{} could not be read (tried again next run)".format(unread))
        if retried:
            parts.append("{} applied on a retry".format(retried))
        if cleared:
            parts.append("{} kept bodies cleared".format(cleared))
        note = "label “{}”: {}".format(label, ", ".join(parts))
        last_run.clear()
        last_run.update(at=stamp(), ok=True, note=note)
        return note
    except Exception as exc:
        last_run.clear()
        last_run.update(at=stamp(), ok=False, note=str(exc)[:300])
        raise
    finally:
        _run_lock.release()


def run_job() -> str:
    """The scheduled pass. An expired token raises, so /schedules shows it red
    and the scheduler announces it once."""
    return run_once()


# ── Status ───────────────────────────────────────────────────────────────────

EXPIRED_MESSAGE = ("The Gmail connection has ended. While the Google project is in Testing, Google ends it "
                   "7 days after you connect; press Reconnect Gmail, or publish the project so it lasts "
                   "(docs/runbooks/gmail.md).")


def status() -> Dict[str, Any]:
    missing = missing_settings()
    row = account()
    label = label_name()
    out: Dict[str, Any] = {
        "enabled": enabled(), "configured": not missing, "missing": missing, "label": label,
        "testing": testing_mode(), "email": "", "connected_at": "", "expires_by": "",
        "last_run": dict(last_run) or None, "counts": counts(), "planned": PLANNED,
    }
    if missing and row is None:
        out["state"] = "not_configured"
        out["message"] = "Gmail isn't set up: {} (docs/runbooks/gmail.md).".format(", ".join(missing))
        return out
    if row is None:
        out["state"] = "not_connected"
        out["message"] = "Not connected. Connect Gmail lets the app read mail labeled “{}”, and nothing else.".format(label)
        return out
    out.update(email=row["email"], connected_at=row["connected_at"])
    if row["state"] == "expired":
        out["state"] = "expired"
        out["message"] = EXPIRED_MESSAGE
        return out
    out["state"] = "connected"
    message = "Connected{}. Reads only mail labeled “{}”.".format(" as " + row["email"] if row["email"] else "", label)
    connected = _parse_stamp(row["connected_at"])
    if testing_mode() and connected is not None:
        ends = connected + timedelta(days=TESTING_DAYS)
        out["expires_by"] = stamp(ends)
        local = ends.astimezone(mail_extract.local_zone())
        message += (" The Google project is in Testing, so Google ends this connection 7 days after connecting: "
                    "reconnect by {} {}.".format(local.strftime("%b"), local.day))
    if not enabled():
        message += " Checking is off until MAIL_ENABLED=true."
    out["message"] = message
    return out


# ── The schedule ─────────────────────────────────────────────────────────────

_scheduler = None


def start_scheduler():
    """Every 15 minutes while MAIL_ENABLED=true; nothing at all otherwise."""
    global _scheduler
    if _scheduler is not None:
        return _scheduler
    if not enabled():
        log.info("mail: MAIL_ENABLED is off")
        return None
    from core import schedules as coreschedules
    from core.scheduler import Scheduler

    scheduler = Scheduler(timezone=os.environ.get("TZ") or "America/New_York")
    coreschedules.register(scheduler)
    scheduler.add(JOB_ID, FEATURE, run_job, "interval",
                  description="every {} minutes: read new mail labeled “{}” and hand bookings and orders "
                              "to the sections".format(INTERVAL_MINUTES, label_name()),
                  minutes=INTERVAL_MINUTES)
    coreschedules.apply_saved(scheduler)
    scheduler.start()
    _scheduler = scheduler
    return scheduler


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        try:
            _scheduler.shutdown()
        except Exception:                             # noqa: BLE001
            log.exception("mail: the scheduler did not stop cleanly")
        try:
            from core import schedules as coreschedules

            coreschedules.unregister(_scheduler)
        except Exception:                             # noqa: BLE001
            pass
        _scheduler = None
