"""Web Push to the installed app on a phone, from any section.

The one thing an installed PWA on an iPhone can do that a tab cannot: receive
a notification while closed (iOS 16.4+, Home Screen only). The trip's morning
digest and its deadlines were reaching the phone only as calendar alerts;
this is the direct line.

**What lives here** — in its own small SQLite file (`PUSH_DB_PATH`), like the
schedules store and for the same reason: a phone's subscription belongs to no
section.

  * the VAPID key pair, made once on first use and kept — a new pair would
    orphan every subscription made against the old public key;
  * the subscriptions, one per browser that turned alerts on, keyed by the
    push service's endpoint;
  * a record of one-off messages already sent (`once`), so a job that runs
    every few minutes says "Em in an hour" once;
  * each subscription's preferences (phase 2.8; display-and-settings.md):
    which kinds of message it wants. A message sent with a `kind` skips the
    phones that switched that kind off; one without (a failing job, a test)
    goes to every phone. Needs you, pushed (server/needs_push.py) keeps its
    own record of what each phone has had in the same file.

**Each subscription belongs to a person** (2026-11-11: the owner's partner
signs in too): `owner` or `partner`, as the gate said when the phone turned
alerts on. A phone is the owner's until a partner's request says otherwise, so
every subscription made before this is his. A message goes to the owner's
phones as it always did; to the partner's only if it is a kind she is meant to
have (PARTNER_KINDS: cook timers, the trip, a table's release), never the
Needs-you groups or the morning brief, and never a message with no kind (a
failing job, a test), which is the owner's alone. She reads and changes only
her own phones' preferences and removes only her own subscriptions.

The file is the app user's alone (0600, `_make_private`): it holds the
private key, which is never logged, printed or sent; only the public half
leaves, in `status()`, for the browser's `pushManager.subscribe`.

**What it never does** is raise into a caller: a notifier that can break the
thing it reports on is worse than none. A push service answering 404 or 410
means the phone unsubscribed, and that subscription is dropped on the spot.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

log = logging.getLogger("core.push")

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(os.path.dirname(HERE), "data", "push.db")
TTL = 6 * 60 * 60                 # a missed alert is stale after this; not a day later
# How long the push service keeps an alert about one moment for a phone it can't
# reach, in seconds. An iPhone shortcut can sound an alarm when one arrives, so
# one kept six hours rang for a release or a timer long over (Dec 25 2026). The
# early release push is worthless once books open; the last call a few minutes
# after; a timer after the same grace a restart gives it (core/cook_timers.py,
# which counts it from the timer's end).
MOMENT_TTL = {"release-t15": 15 * 60, "release-t2": 5 * 60, "timer": 15 * 60}
_lock = threading.Lock()

# What a phone can switch off, its choices and the default (display-and-settings.md).
PREFS = {
    "brief": (("on", "off"), "on"),                 # the morning brief, one a day
    "releases": (("both", "t2", "off"), "both"),    # table releases: T-15 and T-2, T-2 only, or none
    "timers": (("on", "off"), "on"),                # cook timers
    "trip": (("on", "off"), "on"),                  # trip days: the digest, stops, reconfirmations
    "follows": (("on", "off"), "on"),               # NYC Today: a show announced by an artist or venue you follow
    # Needs you, pushed (roadmap X4; server/needs_push.py): a new item in the
    # bell, once, by what it is about. Each group is one switch.
    "needs_bills": (("on", "off"), "on"),           # a card payment due, checking running short
    "needs_charges": (("on", "off"), "on"),         # twice, a fee, larger than usual, went up, after cancelling
    "needs_recurring": (("on", "off"), "on"),       # a new subscription, a repeating app payment, the audit
    "needs_pace": (("on", "off"), "on"),            # a category spending ahead of the month
    "needs_banks": (("on", "off"), "on"),           # a bank to sign in to again, a sync that failed
    "needs_sync": (("on", "off"), "on"),            # Notion: a conflict, an edit that did not arrive
    # When Needs-you alerts wait for morning, in the server's zone (New York).
    # Only those: a table release or a cook timer at 11pm still rings.
    "quiet": (("22-8", "21-7", "23-7", "off"), "22-8"),
}
# release-t15 is the early release alarm and release-t2 the last call, both
# sent by dining's push_due_alarms (PUSH_LEAD_MINUTES, LAST_CALL_MINUTES).
NEEDS_GROUPS = ("bills", "charges", "recurring", "pace", "banks", "sync")
KINDS = ("brief", "release-t15", "release-t2", "timer", "trip", "follows") + tuple("needs-" + g for g in NEEDS_GROUPS)

OWNER, PARTNER = "owner", "partner"
# What the partner's phones are sent: a cook timer, the trip, a table's release.
PARTNER_KINDS = ("release-t15", "release-t2", "timer", "trip")


def _person(person: Optional[str]) -> str:
    """The person a subscription or a request is for; anything but the partner is the owner."""
    return PARTNER if person == PARTNER else OWNER


def _path() -> str:
    return os.environ.get("PUSH_DB_PATH") or DEFAULT_DB_PATH


_private_files: set = set()


def _make_private(target: str) -> None:
    """The store holds the VAPID private key: readable by the app's own user
    and nobody else (0600), made so before SQLite first writes to it, and a
    store made before this rule tightened once. A chmod the filesystem refuses
    is said in the log and does not stop a push."""
    if target in _private_files:
        return
    try:
        if not os.path.exists(target):
            os.close(os.open(target, os.O_CREAT | os.O_WRONLY, 0o600))
        if os.stat(target).st_mode & 0o077:
            os.chmod(target, 0o600)
        _private_files.add(target)
    except OSError as exc:
        log.warning("push: could not make the key store private to the app (%s)", type(exc).__name__)


def _connect() -> sqlite3.Connection:
    target = _path()
    os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
    _make_private(target)
    conn = sqlite3.connect(target, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS vapid (
            id          INTEGER PRIMARY KEY CHECK (id = 1),
            private_pem TEXT NOT NULL,
            public_key  TEXT NOT NULL,
            created_at  TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS subscriptions (
            endpoint    TEXT PRIMARY KEY,
            body        TEXT NOT NULL,              -- the PushSubscription JSON, as the browser gave it
            label       TEXT,                       -- the browser's own description of itself
            created_at  TEXT NOT NULL,
            last_ok     TEXT,
            failures    INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS once (
            key         TEXT PRIMARY KEY,
            sent_at     TEXT NOT NULL
        );
    """)
    # Added in phase 2.8: a store made before it has no prefs column.
    columns = {r["name"] for r in conn.execute("PRAGMA table_info(subscriptions)")}
    if "prefs" not in columns:
        conn.execute("ALTER TABLE subscriptions ADD COLUMN prefs TEXT")
        conn.commit()
    # Added 2026-10-28: the app's own address as that phone sees it, for
    # Declarative Web Push's `navigate`, which must be a whole URL.
    if "origin" not in columns:
        conn.execute("ALTER TABLE subscriptions ADD COLUMN origin TEXT")
        conn.commit()
    # Added 2026-11-11: whose phone it is. Every subscription made before is the owner's.
    if "person" not in columns:
        conn.execute("ALTER TABLE subscriptions ADD COLUMN person TEXT NOT NULL DEFAULT 'owner'")
        conn.commit()
    return conn


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


# ── Keys and the contact ─────────────────────────────────────────────────────

def keys() -> Dict[str, str]:
    """The VAPID pair, made on first call and kept for good."""
    with _lock:
        conn = _connect()
        try:
            row = conn.execute("SELECT private_pem, public_key FROM vapid WHERE id = 1").fetchone()
            if row:
                return {"private_pem": row["private_pem"], "public_key": row["public_key"]}
            from cryptography.hazmat.primitives import serialization
            from py_vapid import Vapid

            v = Vapid()
            v.generate_keys()
            pem = v.private_pem().decode("ascii")
            raw = v.public_key.public_bytes(serialization.Encoding.X962,
                                            serialization.PublicFormat.UncompressedPoint)
            public = _b64url(raw)
            conn.execute("INSERT INTO vapid (id, private_pem, public_key, created_at) VALUES (1, ?, ?, ?)",
                         (pem, public, _now()))
            conn.commit()
            log.info("push: made a VAPID key pair")
            return {"private_pem": pem, "public_key": public}
        finally:
            conn.close()


def contact() -> Optional[str]:
    """The `sub` claim the push services require: PUSH_CONTACT, or the first
    Access email as a mailto:, or nothing — in which case push is off."""
    given = (os.environ.get("PUSH_CONTACT") or "").strip()
    if given:
        return given if "://" in given or given.startswith("mailto:") else "mailto:" + given
    emails = (os.environ.get("CF_ACCESS_ALLOWED_EMAILS") or "").replace(";", ",")
    first = next((e.strip() for e in emails.split(",") if e.strip()), "")
    return "mailto:" + first if first else None


def configured() -> bool:
    return contact() is not None


# ── Subscriptions ────────────────────────────────────────────────────────────

_ORIGIN = re.compile(r"^https?://[A-Za-z0-9.-]+(:[0-9]{1,5})?$")

# Where a browser's push service lives. A subscription's endpoint is where the
# server POSTs a signed message, so one naming any other host made the server a
# client of whatever the request said, including hosts only it can reach (review
# Nov 15, core F7). Safari/iOS, Chrome/Android/Edge, Firefox, and Windows' WNS.
PUSH_HOSTS: Tuple[str, ...] = ("push.apple.com", "fcm.googleapis.com", "updates.push.services.mozilla.com",
                               "notify.windows.com", "android.googleapis.com")
# Phones per person. Each dead one costs up to 10s on every alert.
MAX_SUBSCRIPTIONS = 10
ONCE_DAYS = 90


def push_host_ok(endpoint: str) -> bool:
    """An https endpoint on a known push service's host (or under it)."""
    try:
        parts = urlsplit(endpoint)
    except ValueError:
        return False
    host = (parts.hostname or "").lower().rstrip(".")
    return parts.scheme == "https" and any(host == h or host.endswith("." + h) for h in PUSH_HOSTS)


def subscribe(subscription: Dict[str, Any], label: str = "", origin: Optional[str] = None,
              person: Optional[str] = None) -> Dict[str, Any]:
    """Keep a browser's PushSubscription. The shape is the browser's own:
    `{endpoint, keys: {p256dh, auth}}`; anything else is refused. `origin` is
    the app's address as the browser sent it (the request's Origin), kept
    only when it is a plain scheme and host."""
    endpoint = subscription.get("endpoint") if isinstance(subscription, dict) else None
    keys_ = (subscription.get("keys") or {}) if isinstance(subscription, dict) else {}
    if not (isinstance(endpoint, str) and endpoint.startswith("https://")
            and isinstance(keys_.get("p256dh"), str) and isinstance(keys_.get("auth"), str)):
        raise ValueError("a push subscription has an https endpoint and p256dh and auth keys")
    if not push_host_ok(endpoint):
        raise ValueError("that is not a browser's push service")
    conn = _connect()
    try:
        origin = origin if isinstance(origin, str) and _ORIGIN.match(origin) else None
        mine = _person(person)
        # An endpoint already kept for the other person is not taken over: it is a phone's
        # secret address, so one that arrives from the wrong person is refused.
        held = conn.execute("SELECT person FROM subscriptions WHERE endpoint = ?", (endpoint,)).fetchone()
        if held is not None and held["person"] != mine:
            raise ValueError("that phone's alerts belong to someone else")
        if held is None and _count(conn, mine) >= MAX_SUBSCRIPTIONS:
            raise ValueError("alerts are on for {} devices already: turn one off first".format(MAX_SUBSCRIPTIONS))
        conn.execute("INSERT INTO subscriptions (endpoint, body, label, created_at, origin, person) "
                     "VALUES (?, ?, ?, ?, ?, ?) "
                     "ON CONFLICT(endpoint) DO UPDATE SET body = excluded.body, label = excluded.label, failures = 0, "
                     "origin = COALESCE(excluded.origin, subscriptions.origin)",
                     (endpoint, json.dumps(subscription), (label or "")[:200], _now(), origin, mine))
        conn.commit()
        return {"endpoint": endpoint, "subscriptions": _count(conn, mine)}
    finally:
        conn.close()


def unsubscribe(endpoint: str, person: Optional[str] = None) -> Dict[str, Any]:
    """Drop a phone. The partner drops only her own; the owner (`person` unset
    or owner) may drop any, as before."""
    conn = _connect()
    try:
        if person == PARTNER:
            removed = conn.execute("DELETE FROM subscriptions WHERE endpoint = ? AND person = ?",
                                   (endpoint, PARTNER)).rowcount
        else:
            removed = conn.execute("DELETE FROM subscriptions WHERE endpoint = ?", (endpoint,)).rowcount
        conn.commit()
        return {"removed": removed, "subscriptions": _count(conn, _person(person))}
    finally:
        conn.close()


def _prefs_of(raw: Optional[str]) -> Dict[str, str]:
    try:
        kept = json.loads(raw) if raw else {}
    except ValueError:
        kept = {}
    kept = kept if isinstance(kept, dict) else {}
    return {name: kept.get(name) if kept.get(name) in choices else default
            for name, (choices, default) in PREFS.items()}


def prefs_of(raw: Optional[str]) -> Dict[str, str]:
    """A subscription's stored preferences, every one filled in."""
    return _prefs_of(raw)


def wants(prefs: Dict[str, str], kind: Optional[str]) -> bool:
    """Whether a phone with these preferences takes a message of this kind."""
    if kind is None:
        return True
    prefs = {**_prefs_of(None), **(prefs or {})}
    if kind == "brief":
        return prefs["brief"] == "on"
    if kind == "release-t15":
        return prefs["releases"] == "both"
    if kind == "release-t2":
        return prefs["releases"] in ("both", "t2")
    if kind == "timer":
        return prefs["timers"] == "on"
    if kind == "trip":
        return prefs["trip"] == "on"
    if kind == "follows":
        return prefs["follows"] == "on"
    if kind.startswith("needs-") and kind[6:] in NEEDS_GROUPS:
        return prefs["needs_" + kind[6:]] == "on"
    raise ValueError("unknown kind of message: {}".format(kind))


def get_prefs(endpoint: str, person: Optional[str] = None) -> Optional[Dict[str, str]]:
    """This phone's preferences, every one filled in; None if it has not subscribed
    (or, for the partner, if it is not hers)."""
    conn = _connect()
    try:
        row = conn.execute("SELECT prefs, person FROM subscriptions WHERE endpoint = ?", (endpoint,)).fetchone()
        if row is None or (person == PARTNER and row["person"] != PARTNER):
            return None
        return _prefs_of(row["prefs"])
    finally:
        conn.close()


def set_prefs(endpoint: str, changes: Dict[str, Any], person: Optional[str] = None) -> Optional[Dict[str, str]]:
    """Change some of a phone's preferences. A name or value it does not know
    is refused whole, so a typo never half-applies."""
    for name, value in (changes or {}).items():
        if name not in PREFS or value not in PREFS[name][0]:
            raise ValueError("{} cannot be {!r}".format(name, value))
    conn = _connect()
    try:
        row = conn.execute("SELECT prefs, person FROM subscriptions WHERE endpoint = ?", (endpoint,)).fetchone()
        if not row or (person == PARTNER and row["person"] != PARTNER):
            return None
        merged = {**_prefs_of(row["prefs"]), **(changes or {})}
        conn.execute("UPDATE subscriptions SET prefs = ? WHERE endpoint = ?", (json.dumps(merged), endpoint))
        conn.commit()
        return merged
    finally:
        conn.close()


def _count(conn, person: Optional[str] = None) -> int:
    """Phones with alerts on: all of them, or one person's."""
    if person is None:
        return conn.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0]
    return conn.execute("SELECT COUNT(*) FROM subscriptions WHERE person = ?", (person,)).fetchone()[0]


def any_phones() -> bool:
    """Whether a phone has alerts on — without creating the store to ask.
    notify.configured() asks on every send from every section, and a test
    suite with no PUSH_DB_PATH must not grow a push.db in the repo for it."""
    if not os.path.isfile(_path()):
        return False
    try:
        conn = _connect()
        try:
            return _count(conn) > 0
        finally:
            conn.close()
    except Exception:                                 # noqa: BLE001
        return False


def subscriptions(person: Optional[str] = None) -> List[Dict[str, Any]]:
    """Every phone, or (with `person`) one person's, oldest first."""
    conn = _connect()
    try:
        where, args = ("", ()) if person is None else (" WHERE person = ?", (person,))
        return [dict(r) for r in conn.execute(
            "SELECT endpoint, label, created_at, last_ok, failures, person FROM subscriptions" + where +
            " ORDER BY created_at", args)]
    finally:
        conn.close()


def status(person: Optional[str] = None) -> Dict[str, Any]:
    """What the alerts screen shows. The partner's is her phones only, and not the
    contact the push services are given (the owner's address)."""
    mine = PARTNER if person == PARTNER else None
    subs = subscriptions(mine)
    out = {"configured": configured(), "subscriptions": len(subs),
           "phones": [{"label": s["label"], "since": s["created_at"], "last_ok": s["last_ok"]} for s in subs],
           "public_key": keys()["public_key"] if configured() else None}
    if mine is None:
        out["contact"] = contact()
    return out


# ── Sending ──────────────────────────────────────────────────────────────────

TRIES = 2                # to one phone, for one message
RETRY_PAUSE = 2.0        # seconds between them
MAX_PARALLEL = 10


def _already(conn, key: str) -> bool:
    return conn.execute("SELECT 1 FROM once WHERE key = ?", (key,)).fetchone() is not None


def send(title: str, body: str, *, url: str = "/", tag: Optional[str] = None,
         once: Optional[str] = None, ttl: Optional[int] = None, endpoint: Optional[str] = None,
         kind: Optional[str] = None, person: Optional[str] = None) -> Dict[str, Any]:
    """One message to every phone it is meant for (or to `endpoint` alone). Never raises.

    `kind` (one of KINDS) leaves out the phones that switched it off. A kind
    in MOMENT_TTL is asked for at once (`Urgency: high`) and is dropped, not
    delivered late; `ttl` (seconds) is that kind's, or TTL, unless given.

    Whose phones: the owner's always; the partner's only for a kind in
    PARTNER_KINDS. A message with no kind is the owner's alone, whoever's phone
    `endpoint` names, unless `person` says it is for that person (a test she asks
    for, to her own phone, or a Needs-you push from her own bell,
    server/needs_push.py): then it goes to that person's phones and no one else's.

    `once` names a message that must go out one time only — the alerts job
    runs every few minutes and must not say "Em in an hour" at 20:30, 20:35
    and 20:40. Returns how it went: sent, failed, gone (unsubscribed and
    dropped), or skipped (already sent, or nothing to send to).
    """
    sub = contact()
    if not sub:
        return {"skipped": "push is not configured: no contact for the push service"}
    if ttl is None:
        ttl = MOMENT_TTL.get(kind or "", TTL)
    try:
        return _send(sub, title, body, url=url, tag=tag, once=once, ttl=ttl, endpoint=endpoint,
                     kind=kind, person=person)
    except Exception as exc:                          # noqa: BLE001 — "Never raises" (review Nov 15, F8)
        log.warning("push: could not send (%s: %s)", type(exc).__name__, exc)
        return {"failed": 1, "error": type(exc).__name__}


def _send(sub: str, title: str, body: str, *, url: str, tag: Optional[str], once: Optional[str], ttl: int,
          endpoint: Optional[str], kind: Optional[str], person: Optional[str]) -> Dict[str, Any]:
    """`send`'s work. The database is never held while the network is used: the
    phones are read and `once` is claimed in one short transaction, the pushes
    go out with no connection open, and the outcomes are written in another.
    A write held across the sends (10s each) made a concurrent send, subscribe
    or prefs write fail with "database is locked" (review Nov 15, core F8)."""
    conn = _connect()
    try:
        # Every `once` key names a dated thing (a stop, a timer, a brief, a flight);
        # one past ONCE_DAYS is never asked about again (review Nov 15, core F2).
        conn.execute("DELETE FROM once WHERE sent_at < ?", (
            (datetime.now(timezone.utc) - timedelta(days=ONCE_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ"),))
        if once:
            # Claimed before sending, atomically, so two sends with one key cannot
            # both go out; released below if nothing was delivered.
            claimed = conn.execute("INSERT OR IGNORE INTO once (key, sent_at) VALUES (?, ?)", (once, _now())).rowcount
            conn.commit()
            if not claimed:
                return {"skipped": "already sent"}
        rows = conn.execute("SELECT endpoint, body, prefs, origin, person FROM subscriptions" + (" WHERE endpoint = ?" if endpoint else ""),
                            (endpoint,) if endpoint else ()).fetchall()
    finally:
        conn.close()

    def release() -> None:
        if once:
            c = _connect()
            try:
                c.execute("DELETE FROM once WHERE key = ?", (once,))
                c.commit()
            finally:
                c.close()

    if not rows:
        release()
        return {"skipped": "no phone has turned alerts on"}
    if kind not in (None, *KINDS):
        log.warning("push: unknown kind %r, sent to every phone", kind)
        kind = None
    if person is not None:
        rows = [r for r in rows if r["person"] == _person(person)]
    else:
        rows = [r for r in rows if r["person"] != PARTNER or kind in PARTNER_KINDS]
    if not rows:
        release()
        return {"skipped": "no phone of the person this is for has alerts on"}
    rows = [r for r in rows if wants(_prefs_of(r["prefs"]), kind)]
    if not rows:
        release()
        return {"skipped": "every phone has switched this kind of alert off"}
    pair = keys()
    result = {"sent": 0, "failed": 0, "gone": 0}
    badge = _badge()

    def deliver(row) -> Tuple[str, str]:
        # The icon's count is the owner's Needs-you count: never put on her phone.
        payload = message(title, body, url=url, tag=tag, origin=row["origin"],
                          badge=None if row["person"] == PARTNER else badge)
        outcome = "failed"
        for attempt in range(TRIES):
            if attempt:
                time.sleep(RETRY_PAUSE)
            outcome = _push(json.loads(row["body"]), payload, pair["private_pem"], sub, ttl, kind in MOMENT_TTL)
            if outcome != "failed":
                break
        return row["endpoint"], outcome

    # All phones at once, each with its own second try: one after another, a phone whose
    # service hung for 10s held "opens in 2 min" from the next one, and a phone that
    # failed was never told, because `once` was spent on the one that worked.
    with ThreadPoolExecutor(max_workers=min(len(rows), MAX_PARALLEL), thread_name_prefix="push") as pool:
        outcomes = list(pool.map(deliver, rows))
    for _, outcome in outcomes:
        result[{"ok": "sent", "gone": "gone"}.get(outcome, "failed")] += 1
    conn = _connect()
    try:
        for target, outcome in outcomes:
            if outcome == "ok":
                conn.execute("UPDATE subscriptions SET last_ok = ?, failures = 0 WHERE endpoint = ?", (_now(), target))
            elif outcome == "gone":
                conn.execute("DELETE FROM subscriptions WHERE endpoint = ?", (target,))
            else:
                conn.execute("UPDATE subscriptions SET failures = failures + 1 WHERE endpoint = ?", (target,))
        if once and not result["sent"]:
            conn.execute("DELETE FROM once WHERE key = ?", (once,))
        conn.commit()
    finally:
        conn.close()
    return result


# What the Home Screen icon's badge should say, from the server's side
# (server/attention.py's "now" count), registered at startup by server/main.py
# so core never imports the server. None until then, and in the tests.
_badge_source: Optional[Callable[[], Optional[int]]] = None


def set_badge_source(source: Optional[Callable[[], Optional[int]]]) -> None:
    global _badge_source
    _badge_source = source


def _badge() -> Optional[int]:
    if _badge_source is None:
        return None
    try:
        value = _badge_source()
        return max(0, int(value)) if value is not None else None
    except Exception:                              # a badge is a nicety; a push is not
        log.warning("push: the badge count failed", exc_info=True)
        return None


def message(title: str, body: str, *, url: str = "/", tag: Optional[str] = None,
            origin: Optional[str] = None, badge: Optional[int] = None) -> str:
    """One push's JSON. With the phone's origin known, it is a Declarative Web
    Push message (WebKit, iOS 18.4+: "web_push": 8030), which the phone shows
    by itself without running the service worker, with no silent-push
    penalty. The service worker gets a declarative message only when it says
    `"mutable": true` (Push API, "declarative push message"), which this does
    not, so on those phones the payload alone has to be right. The old flat
    fields ride along for a phone or browser without declarative push, whose
    service worker does run and draws the same thing.

    `badge`, when known, is the Home Screen icon's count as the message
    leaves, as `app_badge`: a string at the TOP level, beside `web_push`.
    WebKit moved it there from inside `notification` (bug 293457, shipped in
    Safari 26 per bug 297907), so the nested copy sent from Oct 29 was ignored
    on iOS 26 and later. No nested copy is kept: it only ever worked on 18.4 to
    18.x, and bug 297907 reports it crashing Safari 18.6 on macOS. The same
    top-level field is what the service worker reads (web/public/sw.js) when
    it does run, and it sets the icon with setAppBadge."""
    title, body, tag = title[:120], body[:600], tag or "super-app"
    flat = {"title": title, "body": body, "url": url, "tag": tag}
    if badge is not None:
        flat["app_badge"] = str(badge)
    if not origin or not url.startswith("/") or url.startswith("//"):
        return json.dumps(flat)
    notification = {"title": title or "Super App", "body": body, "navigate": origin + url,
                    "tag": tag, "silent": False, "lang": "en-US", "dir": "ltr"}
    return json.dumps({"web_push": 8030, "notification": notification, **flat})


def _push(subscription: Dict[str, Any], payload: str, private_pem: str, sub: str, ttl: int,
          urgent: bool = False) -> str:
    """One delivery: "ok", "gone" (404/410 — the phone unsubscribed), or "failed"."""
    try:
        from py_vapid import Vapid
        from pywebpush import WebPushException, webpush
    except ImportError as exc:                     # pragma: no cover — the image installs it
        log.warning("push: pywebpush is not installed (%s)", exc)
        return "failed"
    if not push_host_ok(subscription.get("endpoint") or ""):
        # Kept from before the host check (`subscribe`): never POSTed to, and dropped.
        log.warning("push: a subscription names a host that is no push service; dropped")
        return "gone"
    try:
        parts = urlsplit(subscription["endpoint"])
        claims = {"sub": sub, "aud": "{}://{}".format(parts.scheme, parts.netloc),
                  "exp": int(time.time()) + 12 * 3600}
        headers = Vapid.from_pem(private_pem.encode("ascii")).sign(claims)
        if urgent:
            headers["Urgency"] = "high"
        webpush(subscription_info=subscription, data=payload, headers=headers, ttl=ttl, timeout=10)
        return "ok"
    except WebPushException as exc:
        status_code = getattr(exc, "response", None) is not None and exc.response.status_code
        if status_code in (404, 410):
            log.info("push: a phone unsubscribed (%s)", status_code)
            return "gone"
        log.warning("push: the push service refused (%s)", exc)
        return "failed"
    except Exception as exc:                        # noqa: BLE001 — a notifier never raises
        log.warning("push: could not send (%s: %s)", type(exc).__name__, exc)
        return "failed"
