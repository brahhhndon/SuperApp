"""Needs you, pushed (roadmap X4): a new item in the bell reaches the phone once.

The bell (server/attention.py) already says what wants the owner; Money is
the main voice in it (apps/money/signals.py). This sends each new item there
to every phone that has alerts on, one time, as Web Push through the existing
store and sender (core/push.py). Nothing new is opened to the internet: the
push services are reached outbound, as the trip's and the releases' pushes
already are.

**What a push says.** A lock screen is read by whoever holds the phone, so a
push names a kind of thing and when, never what the bell's item says: never a
shop, a payee, an account, a person or an amount. "A charge went up", "Card
payment due Friday". The words come from the item's kind alone (`WORDS`), not
its title or detail, so a new item can't leak by its title; a kind not in the
table is not pushed at all (a test keeps signals.py's kinds and this table in
step). Private purchases never raise an item to begin with (signals.py), and
nothing here reaches Claude. The link opens the item's place in the app with
the bell open, without the shop filter Activity's link carries.

**When.** Every ten minutes (server/brief.py's scheduler, with the brief),
so within ten minutes of a sync. An item goes to a phone:

  * once: what was sent to which phone is kept (`needs_sent`), and an item
    keeps its id while it stays in the bell, so a sync finding it again, or
    a snooze ending, never sends it twice;
  * only if new: the first run after this arrived marks what is already in
    the bell as seen and sends nothing, and a phone hears only of items that
    appeared after it turned alerts on;
  * only while it is still in the bell: one dismissed, settled or answered
    before its push went (overnight, say) is never sent;
  * at once if it is due today or now (a card due, a double charge, a bank to
    sign in to again); the rest, the bell's "for your information", together
    in the first run of each morning (the push budget in
    docs/specs/needs-you.md: everything not urgent batched);
  * not in quiet hours (default 10pm to 8am New York): held, then sent in the
    first run after they end, together with anything else held, as one push;
  * only for the kinds that phone wants (core/push.py PREFS, needs_*);
  * only from its own person's bell (review, Nov 13, §8.2): a phone the
    partner turned alerts on for hears what is in her bell (her own bank to
    sign in to again, her card due), never his, and his phones never hear hers.

Read-only like the rest of Money: a push only points; it moves nothing.
"""

from __future__ import annotations

import hashlib
import logging
import os
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

from core import push

log = logging.getLogger("server.needs_push")

EVERY_MINUTES = 10
# An item first seen longer ago than this is not news: a phone turned on, or
# a kind switched back on, doesn't bring back yesterday's list.
FRESH_HOURS = 36
# Without quiet hours, when the morning's batch goes.
MORNING_HOUR = 8
URGENT = ("now", "today")
KEEP_DAYS = 90
# What Activity's link carries that names a shop: left off the push's link.
DROP_PARAMS = ("shop", "shopname")


def zone():
    name = os.environ.get("TZ") or "America/New_York"
    try:
        return ZoneInfo(name)
    except Exception:                                 # noqa: BLE001 — a bad TZ falls back, as trip/when.py does
        return ZoneInfo("America/New_York")


# ── What each kind of item is, and what its push may say ─────────────────────

# Money's kinds (signals.py: the part of the id after "money:") by group.
MONEY_GROUPS = {
    "card-due": "bills", "short": "bills",
    "double": "charges", "fee": "charges", "large": "charges", "price-up": "charges", "cancelled": "charges",
    "maybe-sub": "recurring", "p2p-bill": "recurring", "in-parts": "recurring", "audit": "recurring",
    "pace": "pace",
    "reconnect": "banks", "sync-error": "banks", "no-accounts": "banks", "consent": "banks",
}
# The Notion sync's (attention.py: the id's first part).
SYNC_KINDS = ("conflict", "edit", "source", "note")

WORDS = {
    "double": "A charge may have gone through twice",
    "fee": "A bank fee was charged",
    "large": "A larger purchase than usual",
    "price-up": "A charge went up",
    "cancelled": "A cancelled subscription charged again",
    "maybe-sub": "Looks like a new subscription",
    "p2p-bill": "A repeating app payment to sort out",
    "in-parts": "A bill paid in parts to sort out",
    "audit": "The subscription check has a suggestion",
    "reconnect": "A connection needs you to sign in again",
    "sync-error": "A bank did not sync",
    "no-accounts": "A connection shared no accounts",
    "consent": "A bank connection runs out soon",
    "conflict": "An edit changed in the app and in Notion",
    "edit": "An edit did not reach Notion",
    "source": "A Notion database cannot be read",
    "note": "A Notion sync needs a decision",
}
# The kinds whose id names a thing and not an occasion ("this bank"), so the same
# id comes back when the same thing happens again. Kept for KEEP_DAYS, its record
# made the second time silent: a bank that asked for a sign-in in March and again in
# May was pushed in March only. One that has left the bell for this long is over, and
# the next is news. A day, because a sync that fails now and then clears itself by noon.
COMES_BACK = ("money:reconnect:", "money:sync-error:", "money:no-accounts:", "source:")
OVER_HOURS = 24
# Trip deadlines and table releases push on their own (apps/trip/alerts.py,
# dining's drop alarms), and a failing job through the scheduler's notifier:
# sending them here too would say each thing twice. Captures waiting are a
# list to file, not news.


def kind_of(item: Dict[str, Any]) -> Tuple[str, str]:
    """(source, kind): ("money", "card-due"), ("sync", "conflict"), or ("", "")."""
    parts = str(item.get("id") or "").split(":")
    if parts[0] == "money" and len(parts) > 1:
        return "money", parts[1]
    if parts[0] in SYNC_KINDS and len(parts) > 1:
        return "sync", parts[0]
    return "", ""


def group_of(item: Dict[str, Any]) -> Optional[str]:
    """Which switch an item answers to (core.push.NEEDS_GROUPS), or None when
    it is never pushed from here."""
    source, kind = kind_of(item)
    if source == "money":
        return MONEY_GROUPS.get(kind)
    if source == "sync":
        return "sync"
    return None


def _when(day: date, today: date) -> str:
    if day == today:
        return "today"
    if day == today + timedelta(days=1):
        return "tomorrow"
    if today < day <= today + timedelta(days=6):
        return day.strftime("%A")
    return "{} {}".format(day.strftime("%b"), day.day)


def _card_due(account_id: str, issued: str) -> Optional[date]:
    """The statement's due date, from Money's own table: the item's id names
    the statement, its title (which names the card) is never read."""
    from apps.money import db as money_db

    conn = money_db.connect()
    try:
        row = conn.execute("SELECT due FROM statements WHERE account_id = ? AND issued = ?",
                           (account_id, issued)).fetchone()
        return date.fromisoformat(row["due"][:10]) if row and row["due"] else None
    finally:
        conn.close()


def words(item: Dict[str, Any], today: date) -> Optional[str]:
    """What the lock screen says about one item, from its kind alone; None
    for a kind that is not pushed."""
    source, kind = kind_of(item)
    if not source or (source == "money" and kind not in MONEY_GROUPS):
        return None
    rest = str(item["id"]).split(":")[2:]
    if kind == "card-due":
        due = None
        if len(rest) >= 2:
            try:
                due = _card_due(":".join(rest[:-1]), rest[-1])
            except Exception:                         # noqa: BLE001 — the words, never the push, give way
                log.warning("needs push: a card's due date could not be read", exc_info=True)
        if due is None:
            return "A card payment is due soon"
        return "A card payment is past due" if due < today else "Card payment due {}".format(_when(due, today))
    if kind == "short":
        try:
            low = date.fromisoformat(rest[0])
        except (IndexError, ValueError):
            return "Checking may run short before payday"
        return "Checking may run short by {}".format(_when(low, today))
    if kind == "pace":
        return "A category went over for the month" if rest[-1:] == ["over"] else \
            "A category is nearly spent for the month"
    return WORDS.get(kind)


def link(item: Dict[str, Any]) -> str:
    """The item's own place in the app (its first `href`), without a shop in
    the address, and with `needs=1`, which opens the bell there (Bell.jsx)
    so the item's buttons are one tap away."""
    href = next((a["href"] for a in item.get("actions") or []
                 if isinstance(a, dict) and isinstance(a.get("href"), str)), None)
    if not href or not href.startswith("/") or href.startswith("//"):
        href = "/"
    parts = urlsplit(href)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k not in DROP_PARAMS and k != "needs"]
    query.append(("needs", "1"))
    return urlunsplit(("", "", parts.path or "/", urlencode(query), parts.fragment))


def message(due: Sequence[Dict[str, Any]], today: date) -> Dict[str, str]:
    """One push for what is due to one phone: an item on its own, or several
    (after quiet hours) as the first and a count."""
    said = [w for w in (words(i, today) for i in due) if w]
    money_only = all(kind_of(i)[0] == "money" for i in due)
    title = "Money" if money_only else "Notion sync" if all(kind_of(i)[0] == "sync" for i in due) else "Super App"
    if len(due) == 1:
        return {"title": title, "body": said[0] if said else "Something needs you", "url": link(due[0]),
                "tag": "needs-" + hashlib.sha1(str(due[0]["id"]).encode("utf-8")).hexdigest()[:12]}
    more = len(due) - 1
    body = "{}, and {} more".format(said[0], more) if said else "{} things need you".format(len(due))
    url = "/money?needs=1#overview" if money_only else "/?needs=1"
    return {"title": title, "body": body, "url": url, "tag": "needs"}


def morning(choice: Optional[str]) -> int:
    """The hour quiet hours end, which is when the morning's batch goes."""
    try:
        return int(str(choice).split("-")[1])
    except (IndexError, ValueError):
        return MORNING_HOUR


def quiet(choice: Optional[str], now: datetime) -> bool:
    """Whether `now` (in the server's zone) is in these quiet hours ("22-8")."""
    if not choice or choice == "off":
        return False
    try:
        start, end = (int(x) for x in choice.split("-"))
    except ValueError:
        return False
    hour = now.hour
    if start > end:                                   # across midnight, as every choice is
        return hour >= start or hour < end
    return start <= hour < end


# ── The run ──────────────────────────────────────────────────────────────────

def _tables(conn) -> None:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS needs_state (
            key         TEXT PRIMARY KEY,
            value       TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS needs_seen (
            item_id     TEXT PRIMARY KEY,
            first_seen  TEXT NOT NULL            -- '' for what was in the bell before pushes began
        );
        CREATE TABLE IF NOT EXISTS needs_sent (
            endpoint    TEXT NOT NULL,
            item_id     TEXT NOT NULL,
            sent_at     TEXT NOT NULL,
            PRIMARY KEY (endpoint, item_id)
        );
    """)


def _stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _forget_over(conn, here: set, unread: set, now: datetime) -> None:
    """Drop the record of a COMES_BACK item that has been out of the bell for OVER_HOURS. `here`: every id
    in either bell now. `unread`: the bell's sources that could not be read, whose items may well still be there."""
    known = {r[0] for r in conn.execute("SELECT item_id FROM needs_seen")
             if r[0].startswith(COMES_BACK) and ("money" if r[0].startswith("money:") else "mirror") not in unread}
    since = {r[0][len("gone:"):]: r[1] for r in conn.execute("SELECT key, value FROM needs_state WHERE key LIKE 'gone:%'")}
    over = _stamp(now - timedelta(hours=OVER_HOURS))
    for item_id in known:
        if item_id in here:
            conn.execute("DELETE FROM needs_state WHERE key = ?", ("gone:" + item_id,))
        elif item_id not in since:
            conn.execute("INSERT INTO needs_state (key, value) VALUES (?, ?)", ("gone:" + item_id, _stamp(now)))
        elif since[item_id] <= over:
            conn.execute("DELETE FROM needs_seen WHERE item_id = ?", (item_id,))
            conn.execute("DELETE FROM needs_sent WHERE item_id = ?", (item_id,))
            conn.execute("DELETE FROM needs_state WHERE key = ?", ("gone:" + item_id,))


def _due(phone: Dict[str, Any], prefs: Dict[str, str], pushable: List[Dict[str, Any]],
         seen: Dict[str, str], had: set, fresh_from: str) -> List[Dict[str, Any]]:
    """What this phone hasn't had: new since it turned alerts on (and within
    FRESH_HOURS), of a kind it wants."""
    since = max(phone["created_at"] or "", fresh_from)
    return [i for i in pushable
            if seen.get(i["id"]) and seen[i["id"]] >= since
            and push.wants(prefs, "needs-" + str(group_of(i)))
            and (phone["endpoint"], i["id"]) not in had]


def _bell(person: str = push.OWNER) -> Tuple[List[Dict[str, Any]], List[str]]:
    """This person's items, and the sources that could not be read for them."""
    from server import attention

    found = attention.collect(fresh=True, person=person) or {}
    return list(found.get("items") or []), list(found.get("unread_sources") or [])


def run(now: Optional[datetime] = None, items: Any = None,
        send: Optional[Callable[..., Dict[str, Any]]] = None) -> Dict[str, Any]:
    """One pass: note what is new in each person's bell, and send each phone what
    it hasn't had from its own person's. `items` (tests): the owner's bell as a
    list, or each person's as {person: list}. Returns counts; never raises for
    one phone's failure."""
    if not push.configured():
        return {"skipped": "push is not configured"}
    now = (now or datetime.now(zone())).astimezone(zone())
    stamp = _stamp(now)
    send = send or push.send
    unread: set = set()
    if items is None:
        read = {person: _bell(person) for person in (push.OWNER, push.PARTNER)}
        bells = {person: found for person, (found, _) in read.items()}
        unread = {name for _, failed in read.values() for name in failed}
    elif isinstance(items, dict):
        bells = {person: list(items.get(person) or []) for person in (push.OWNER, push.PARTNER)}
    else:
        bells = {push.OWNER: list(items), push.PARTNER: []}
    pushable_of = {person: [i for i in bell if group_of(i) and words(i, now.date())] for person, bell in bells.items()}
    pushable = list({i["id"]: i for bell in pushable_of.values() for i in bell}.values())
    conn = push._connect()
    try:
        _tables(conn)
        started = conn.execute("SELECT value FROM needs_state WHERE key = 'started'").fetchone()
        _forget_over(conn, {i["id"] for bell in bells.values() for i in bell}, unread, now)
        seen = {r["item_id"]: r["first_seen"] for r in conn.execute("SELECT item_id, first_seen FROM needs_seen")}
        for i in pushable:
            if i["id"] not in seen:
                seen[i["id"]] = stamp if started else ""
                conn.execute("INSERT INTO needs_seen (item_id, first_seen) VALUES (?, ?)", (i["id"], seen[i["id"]]))
        if not started:
            conn.execute("INSERT INTO needs_state (key, value) VALUES ('started', ?)", (stamp,))
            conn.commit()
            return {"baseline": len(pushable)}
        conn.commit()
        phones = [dict(r) for r in conn.execute("SELECT endpoint, prefs, created_at, person FROM subscriptions")]
        had = {(r["endpoint"], r["item_id"]) for r in conn.execute("SELECT endpoint, item_id FROM needs_sent")}
        batched = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM needs_state WHERE key LIKE 'morning:%'")}
    finally:
        conn.close()

    fresh_from = _stamp(now - timedelta(hours=FRESH_HOURS))
    out = {"sent": 0, "held": 0, "failed": 0, "gone": 0}
    delivered: List[Tuple[str, str]] = []
    mornings: List[str] = []
    today = now.date().isoformat()
    for phone in phones:
        prefs = push.prefs_of(phone["prefs"])
        theirs = pushable_of[push.PARTNER if phone.get("person") == push.PARTNER else push.OWNER]
        if quiet(prefs.get("quiet"), now):
            out["held"] += len(_due(phone, prefs, theirs, seen, had, fresh_from))
            continue
        # The morning's run is the first one each day after quiet hours end:
        # what could wait goes then, with whatever is urgent at that moment.
        key = "morning:" + hashlib.sha1(phone["endpoint"].encode("utf-8")).hexdigest()[:16]
        morning_run = now.hour >= morning(prefs.get("quiet")) and batched.get(key) != today
        due = _due(phone, prefs, theirs, seen, had, fresh_from)
        if not morning_run:
            waiting = [i for i in due if i.get("level") not in URGENT]
            out["held"] += len(waiting)
            due = [i for i in due if i.get("level") in URGENT]
        if not due:
            if morning_run:
                mornings.append(key)
            continue
        due.sort(key=lambda i: i.get("level") not in URGENT)      # the urgent one leads the words
        msg = message(due, now.date())
        kind = "needs-" + str(group_of(due[0])) if len(due) == 1 else None
        # `person=`: whose bell this came from, which is whose phone it goes to. Without
        # it push.send treats a Needs-you kind as the owner's alone and drops a partner's
        # phone, so her pushes never went and counted as failed every run (review Nov 15).
        person = push.PARTNER if phone.get("person") == push.PARTNER else push.OWNER
        result = send(msg["title"], msg["body"], url=msg["url"], tag=msg["tag"], endpoint=phone["endpoint"],
                      kind=kind, person=person)
        if result.get("sent"):
            out["sent"] += len(due)
            delivered.extend((phone["endpoint"], i["id"]) for i in due)
            if morning_run:
                mornings.append(key)
        elif result.get("gone"):
            out["gone"] += 1
        else:
            out["failed"] += 1                    # tried again next run, the morning's batch with it

    conn = push._connect()
    try:
        _tables(conn)
        conn.executemany("INSERT OR IGNORE INTO needs_sent (endpoint, item_id, sent_at) VALUES (?, ?, ?)",
                         [(e, i, stamp) for e, i in delivered])
        conn.executemany("INSERT INTO needs_state (key, value) VALUES (?, ?) "
                         "ON CONFLICT(key) DO UPDATE SET value = excluded.value", [(k, today) for k in mornings])
        # A phone that turned alerts off, or that its push service says is
        # gone (core/push.py drops it on a 404 or 410), takes its record along.
        conn.execute("DELETE FROM needs_sent WHERE endpoint NOT IN (SELECT endpoint FROM subscriptions)")
        live = ["morning:" + hashlib.sha1(r[0].encode("utf-8")).hexdigest()[:16]
                for r in conn.execute("SELECT endpoint FROM subscriptions")]
        conn.execute("DELETE FROM needs_state WHERE key LIKE 'morning:%' AND key NOT IN ({})".format(
            ",".join("?" * len(live)) or "''"), live)
        old = _stamp(now - timedelta(days=KEEP_DAYS))
        current = [i["id"] for i in pushable]
        conn.execute("DELETE FROM needs_sent WHERE sent_at < ?", (old,))
        conn.execute("DELETE FROM needs_seen WHERE first_seen < ? AND item_id NOT IN ({})".format(
            ",".join("?" * len(current)) or "''"), (old, *current))
        conn.commit()
    finally:
        conn.close()
    return out


def run_job() -> str:
    """The scheduled half, for /schedules."""
    result = run()
    if "skipped" in result:
        return result["skipped"]
    if "baseline" in result:
        return "started: {} item(s) already in the bell, not sent".format(result["baseline"])
    return "sent {sent}, held for quiet hours {held}, failed {failed}, phones gone {gone}".format(**result)
