"""What Money asks of you, as Needs-you items (server/attention.py's shape).

No new pushes: Today items show in the bell and on Today, FYI items only in
the bell. Every threshold here is a starting point the weekly review tunes.

Private purchases never appear: they go through `privacy.outside`, and a
signal about one (a double charge, a large purchase) is simply not raised.
Purchases on an account that isn't only the owner's (joint, or the partner's: the
`joint` column, kept in step with `owner`) are named by account, not shop, in
these items, since they may be someone else's. The partner's own card is not his to
pay, so it raises no "is due".

**The partner's own list** (review, Nov 13, §8.2): when she asks, the list is
hers alone (`PARTNER_SOURCES`): a connection she made that needs her to sign in
again, her own card due, and her own checking running short of her cushion
(safe.compute answers to the asker). Nothing of his reaches it, and a
connection of hers never reaches his: each list reads only its own person's
logins (`_logins_of`).
"""

from __future__ import annotations

import calendar
import hashlib
import sqlite3
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Sequence, Union
from urllib.parse import urlencode

from apps.money import categories, db, privacy, recurring, safe, store
from core import access

SECTION = "money"
DOUBLE_WINDOW_MINUTES = 10
# Without times (most banks give a date only), two coffees at the same price
# on one day are ordinary; two identical charges this size are worth a look.
DOUBLE_SAME_DAY_FLOOR = 20.0
LARGE_TIMES, LARGE_FLOOR, FIRST_LARGE = 3, 200.0, 300.0
CARD_DUE_DAYS = 2
CARD_LATE_DAYS = 14
RECENT_DAYS = 7
RECONNECT_AHEAD_DAYS = 14
# Pace: from the 5th, with at least 3 days left, once 85% of a category's room
# (at least $50) is gone and that's more than 10 points ahead of the calendar.
PACE_FROM_DAY, PACE_DAYS_LEFT, PACE_SHARE, PACE_AHEAD, PACE_MIN_ROOM = 5, 3, 0.85, 0.10, 50.0
PRICE_RECENT_DAYS = 14


def _item(id: str, level: str, title: str, detail: str = "", href: str = "/money",
          more: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    # An action with an `op` carries the item's id: the bell sends the
    # action's own id (store/attention.js `act`), not the item's.
    return {"id": "money:" + id, "level": level, "section": SECTION, "title": title, "detail": detail,
            "actions": [{"label": "Open", "href": href}] + [dict(a, id="money:" + id) for a in (more or [])],
            "at": None}


# Where Open goes. Money's screens are tabs in the address's hash
# ("/money#activity"); "/money/activity" matched Money's route and changed
# nothing, so Open did nothing (2026-11-06: "clicking 'open' does
# nothing").
def _tab(tab: str) -> str:
    return "/money#" + tab


def _day(iso: str) -> str:
    """"Sun Nov 1", as the app writes a day."""
    d = date.fromisoformat(iso[:10])
    return "{} {} {}".format(d.strftime("%a"), d.strftime("%b"), d.day)


def _days(row: Any) -> List[str]:
    return [d[:10] for d in (row["authorized_date"], row["date"]) if d]


def _purchases(rows: Union[Any, Sequence[Any]]) -> str:
    """Activity filtered to the days of these purchases, at that shop: Open
    shows them, ready to look over. Activity filters on the posted date, and
    a purchase authorized on the 31st may post on the 2nd, so the days run
    from the earliest of either date to the latest, over every purchase in
    the item. On an account that isn't only the owner's, or for a payment to a
    person, nobody is named in these items, so the link is by account."""
    rows = list(rows) if isinstance(rows, (list, tuple)) else [rows]
    row = rows[0]
    days = [d for r in rows for d in _days(r)]
    params = {"from": min(days), "to": max(days)}
    if row["account_joint"] or row.get("to_person") or not row["merchant_key"]:
        params["account"] = row["account_id"]
    else:
        params["shop"] = row["merchant_key"]
        params["shopname"] = row.get("shop_rename") or row["merchant_name"] or row["name"]
    return "/money?" + urlencode(params) + "#activity"


def _shop(row: Any) -> str:
    """What an item calls a purchase: the shop, or the account when the shop
    can't be named here (a joint account's, or a payment to a person: the
    payee is someone, not a shop, and Needs you is seen by others). Those
    two hold even for a payee or shop you renamed: they are asked first.
    Otherwise the name it shows by in Money (yours, its shop's, the bank's)."""
    if row.get("to_person"):
        return "A payment on {}".format(row["account_name"])
    if row["account_joint"]:
        return "A charge on {}".format(row["account_name"])
    return row.get("shown_name") or row["merchant_name"] or row["name"]


def _to_person(row: Dict[str, Any], apps: Dict[str, str]) -> bool:
    """A payment to a person (Zelle, Venmo, Cash App): by the bank's words,
    its payee key, or a linked payment app's own account."""
    return bool(store.p2p(row) or (row.get("merchant_key") or "").startswith("p:") or row["account_id"] in apps)


def _recent(conn: sqlite3.Connection, today: date) -> List[Dict[str, Any]]:
    since = (today - timedelta(days=RECENT_DAYS)).isoformat()
    rows = conn.execute(
        "SELECT t.*, a.name AS account_name, a.joint AS account_joint, " + store.NAME_COLUMNS +
        " FROM transactions t JOIN accounts a ON a.id = t.account_id WHERE t.removed = 0 AND t.date >= ?",
        (since,)).fetchall()
    kept, _ = privacy.outside(rows)
    apps = store.app_accounts(conn)
    for t in kept:
        t["to_person"] = _to_person(t, apps)
    return kept


def _logins_of() -> str:
    """The connections whose health goes to the asker's list: hers for her, every other one for him."""
    return "owner = 'partner'" if access.is_partner() else "owner != 'partner'"


def reconnects(conn: sqlite3.Connection, today: date) -> List[Dict[str, Any]]:
    out = []
    soon = (today + timedelta(days=RECONNECT_AHEAD_DAYS)).isoformat()
    for l in conn.execute("SELECT * FROM logins WHERE status != 'removed' AND " + _logins_of()):
        name = l["institution_name"] or "A bank"
        if l["status"] == "reconnect":
            ask = "{} needs a new key" if l["source"] == "coinbase" else "{} needs you to sign in again"
            out.append(_item("reconnect:{}".format(l["id"]), "today", ask.format(name),
                             "Money has not heard from it since {}.".format((l["read_at"] or l["synced_at"] or "it connected")[:10]),
                             # A bank's Sign in is first on Overview, and far down Settings; a key is pasted in Settings.
                             _tab("settings" if l["source"] == "coinbase" else "overview")))
        elif l["status"] == "error" and l["gone"]:
            out.append(_item("gone:{}".format(l["id"]), "today", "{} is no longer connected".format(name),
                             "Plaid no longer has the connection. Disconnect it, then connect it again. "
                             "Its history stays.", _tab("settings")))
        elif l["status"] == "error":
            out.append(_item("sync-error:{}".format(l["id"]), "fyi", "{} did not sync".format(name),
                             l["status_detail"], _tab("settings")))
        elif l["synced_at"] and l["source"] == "plaid" and not conn.execute(
                "SELECT 1 FROM accounts WHERE login_id = ? LIMIT 1", (l["id"],)).fetchone():
            # Connected and syncing, with nothing to show: Charles Schwab
            # joined as a bank (Transactions), and a brokerage account has no
            # transactions to share, so no account came (2026-11-06:
            # "I'm also connected to Charles Schwab but don't see it").
            # Choose accounts (#24) ticks them on this same login, so no
            # second connection uses up another of Plaid's.
            hint = ("Connected for investments, with no accounts shared. In Settings, use Choose accounts "
                    "and tick them." if l["kind"] == "investments" else
                    "A brokerage shares its accounts as investments: in Settings, use Choose accounts on it "
                    "and tick them.")
            out.append(_item("no-accounts:{}".format(l["id"]), "today", "{} shared no accounts".format(name),
                             hint, _tab("settings")))
        elif l["consent_expires"] and l["consent_expires"][:10] <= soon:
            out.append(_item("consent:{}".format(l["id"]), "fyi", "Renew {}'s connection".format(name),
                             "It runs out on {}.".format(l["consent_expires"][:10]), _tab("settings")))
    return out


def card_due(conn: sqlite3.Connection, today: date) -> List[Dict[str, Any]]:
    out = []
    partner = access.is_partner()
    for c in conn.execute(
            "SELECT s.*, a.name AS account_name FROM statements s JOIN accounts a ON a.id = s.account_id "
            "WHERE a.hidden = 0 AND a." + db.LIVE + " AND a." + safe.whose(partner) + " AND s.issued = (SELECT MAX(issued) "
            "FROM statements WHERE account_id = s.account_id)"):
        if not c["due"] or not c["balance"]:
            continue
        due = date.fromisoformat(c["due"])
        # Due soon, or late and still unpaid: Overview's card said "was due"
        # and the bell didn't, until they read one list (Nov 7).
        if not (today - timedelta(days=CARD_LATE_DAYS) <= due <= today + timedelta(days=CARD_DUE_DAYS)):
            continue
        paid = safe._paid_since(conn, c["account_id"], c["issued"])
        left = float(c["balance"]) - paid
        if left > 0.005:
            when = "today" if due == today else due.strftime("%a %b %-d")
            title = ("{} was due {}" if due < today else "{} is due {}").format(c["account_name"], when)
            # "I paid it" is the bell's action, which is his (her bell has no actions: core/access.py).
            out.append(_item("card-due:{}:{}".format(c["account_id"], c["issued"]), "today", title,
                             ("${:,.2f} left to pay, after ${:,.2f} since the statement.".format(left, paid) if paid > 0.005
                              else "${:,.2f} left to pay, and no payment since the statement.".format(left)),
                             _tab("overview"),
                             more=[] if partner else [{"label": "I paid it", "op": "money-dismiss"}]))
    return out


def short_before_payday(conn: sqlite3.Connection, today: date) -> List[Dict[str, Any]]:
    s = safe.compute(conn, today)
    if not s["connected"] or s["short"] <= 0:
        return []
    low = date.fromisoformat(s["low"]["date"])
    # Hers apart from his (a dismissal of one is not of the other); the date stays first for the push's words.
    whose = ":partner" if s.get("whose") == "partner" else ""
    return [_item("short:{}{}".format(s["low"]["date"], whose), "today",
                  "${:,.0f} short on {}".format(s["short"], low.strftime("%a %b %-d")),
                  "Checking dips below your cushion before payday.", "/money")]


def cancelled_charging(conn: sqlite3.Connection, today: date) -> List[Dict[str, Any]]:
    out = []
    said = set()
    recent = _recent(conn, today)
    # Needs you is seen by others: a shop with any private purchase is never
    # named here, as the other signals already do (review, Nov 6).
    private = privacy.private_keys(conn)
    for r in conn.execute("SELECT * FROM recurring WHERE answer = 'cancelled' AND answered_at IS NOT NULL"):
        if r["merchant_key"] in private:
            continue
        for t in recent:
            if t["id"] in said:
                continue
            # Its own charge, not any purchase at the shop: cancelling Prime
            # says nothing about the next order from Amazon.
            if t["merchant_key"] == r["merchant_key"] and t["amount"] > 0 \
                    and recurring.in_band(r, t["amount"]) and t["date"] > store.local_day(r["answered_at"]):
                said.add(t["id"])
                out.append(_item("cancelled:{}:{}".format(r["id"], t["id"]), "today",
                                 "{} charged after you cancelled".format(r["name"]),
                                 "${:,.2f} on {}.".format(t["amount"], _day(t["date"])), _purchases(t),
                                 more=[{"label": "It's still active", "op": "money-still-active"}]))
    return out


def double_charges(conn: sqlite3.Connection, today: date) -> List[Dict[str, Any]]:
    """The same charge at the same shop on one account, close in time. Every
    copy of one charge is one item ("Uber 3 times?"), not one per pair: three
    $3 Ubers were three identical alerts (2026-11-06). Open shows
    them in Activity; "Not a mistake" marks them looked over, which settles
    the item."""
    out = []
    recent = [t for t in _recent(conn, today) if not t["pending"] and t["amount"] > 0 and t["merchant_key"]]
    # Copies of one charge, joined: a pair that links two groups found
    # apart makes them one, so no purchase is in two items.
    home: Dict[str, int] = {}
    groups: Dict[int, List[Dict[str, Any]]] = {}
    for i, a in enumerate(recent):
        for b in recent[i + 1:]:
            if (a["merchant_key"], a["account_id"], round(a["amount"], 2)) != \
                    (b["merchant_key"], b["account_id"], round(b["amount"], 2)):
                continue
            if not _close_in_time(a, b):
                continue
            ga, gb = home.get(a["id"]), home.get(b["id"])
            if ga is None and gb is None:
                key = len(groups)
                groups[key] = [a, b]
                home[a["id"]] = home[b["id"]] = key
            elif ga is None or gb is None or ga != gb:
                if ga is None:
                    ga, gb = gb, ga
                keep = groups[ga]
                for t in [a, b] + (groups.pop(gb) if gb is not None and gb != ga else []):
                    if all(t["id"] != k["id"] for k in keep):
                        keep.append(t)
                    home[t["id"]] = ga
    for g in groups.values():
        if all(t["looked_at"] for t in g):
            continue
        g.sort(key=lambda t: t["id"])
        first = g[0]
        times = "twice" if len(g) == 2 else "{} times".format(len(g))
        out.append(_item("double:" + ":".join(t["id"] for t in g), "today", "{} {}?".format(_shop(first), times),
                         "${:,.2f} {} on {}.".format(first["amount"], times, _day(first["authorized_date"] or first["date"])),
                         _purchases(g), more=[{"label": "Not a mistake", "op": "money-looked"}]))
    return out


# ── Acting from the bell ─────────────────────────────────────────────────────
#
# 2026-11-06: "How can I approve the charges or dive deeper if
# there's actually an issue?" Every Money item that can be settled says how,
# beside Open: each `op` here is a button on the item (POST
# /api/attention/act, server/main.py), and the item's own id says what it is
# about, so nothing else is trusted. An answer that changes Money (a stream
# kept, a bill counted) ends the item where it was raised; one that changes
# nothing else (a price rise expected, a card paid elsewhere) is kept in
# `dismissed`.

SNOOZE_DAYS = 7

# Which ops each kind of item takes: an op on another kind is refused.
OPS = {
    "money-looked": ("double", "large", "fee"),
    "money-sub-yes": ("maybe-sub",),
    "money-sub-no": ("maybe-sub",),
    "money-still-active": ("cancelled",),
    "money-bill": ("p2p-bill",),
    "money-not-bill": ("p2p-bill",),
    "money-together": ("in-parts",),
    "money-dismiss": ("price-up", "card-due", "audit"),
    "money-snooze": ("pace",),
}


def act(op: str, item_id: str, today: Optional[date] = None) -> Dict[str, Any]:
    """Do one item's action; returns what changed. Raises ValueError for an
    op the item doesn't take (or a malformed id), or for an item the bell
    isn't showing now (a well-formed id names any purchase or stream, so
    only one Money raised is acted on), LookupError for a stream that isn't
    there."""
    today = today or date.today()
    parts = item_id.split(":")
    kind = parts[1] if len(parts) > 2 and parts[0] == "money" else ""
    if kind not in OPS.get(op, ()):
        raise ValueError("{} can't be done to that item".format(op))
    rest = parts[2:]
    conn = db.connect()
    try:
        if item_id not in {i["id"] for i in items(conn, today)}:
            raise ValueError("that item isn't one Money is showing")
        if op == "money-looked":
            ids = rest if kind == "double" else rest[:1]
            if kind == "double" and len(ids) < 2:
                raise ValueError("a double charge names two purchases")
            done = {"looked": sum(conn.execute(
                "UPDATE transactions SET looked_at = ? WHERE id = ? AND looked_at IS NULL",
                (store.now(), i)).rowcount for i in ids)}
        elif op in ("money-sub-yes", "money-sub-no"):
            sid = _stream(rest)
            before = _answer_before(conn, sid)
            recurring.answer(conn, sid, "yes" if op == "money-sub-yes" else "not_one")
            done = {"answer": "yes" if op == "money-sub-yes" else "not_one",
                    "said": "Kept as a subscription" if op == "money-sub-yes" else "Marked not a subscription",
                    "undo": {"of": "answer", "stream_id": sid, "before": before}}
        elif op == "money-still-active":
            # Charged after "I cancelled it": it wasn't cancelled after all.
            # Kept as a subscription again, and the charge looked over.
            sid = _stream(rest)
            before = _answer_before(conn, sid)
            recurring.answer(conn, sid, "yes")
            if len(rest) > 1:
                conn.execute("UPDATE transactions SET looked_at = ? WHERE id = ? AND looked_at IS NULL",
                             (store.now(), rest[1]))
            # Undo puts the answer back; the charge stays looked over.
            done = {"answer": "yes", "said": "Kept as a subscription again",
                    "undo": {"of": "answer", "stream_id": sid, "before": before}}
        elif op == "money-bill":
            sid = _stream(rest)
            stream = conn.execute("SELECT * FROM recurring WHERE id = ?", (sid,)).fetchone()
            if stream is None:
                raise LookupError("no recurring payment {}".format(sid))
            category = recurring.suggested_category(conn, stream)
            before = recurring.count_as_bill(conn, sid, category)
            named = conn.execute("SELECT name FROM categories WHERE id = ?", (category,)).fetchone()
            done = {"bill": category, "said": "Counted as a bill ({})".format(named["name"] if named else category),
                    "undo": {"of": "bill", "stream_id": sid, "before": before}}
        elif op == "money-not-bill":
            sid = _stream(rest)
            before = _answer_before(conn, sid)
            recurring.answer(conn, sid, "not_one")
            done = {"answer": "not_one", "said": "Marked not a bill",
                    "undo": {"of": "answer", "stream_id": sid, "before": before}}
        elif op == "money-together":
            sid = _stream(rest)
            before = recurring.count_together(conn, sid)
            done = {"together": True, "said": "Counted as one payment",
                    "undo": {"of": "together", "stream_id": sid, "before": before}}
        else:
            until = (today + timedelta(days=SNOOZE_DAYS)).isoformat() if op == "money-snooze" else None
            conn.execute("INSERT INTO dismissed (item_id, until, at) VALUES (?,?,?) "
                         "ON CONFLICT(item_id) DO UPDATE SET until = excluded.until, at = excluded.at",
                         (item_id, until, store.now()))
            done = {"dismissed": item_id, "until": until}
        conn.commit()
        return done
    finally:
        conn.close()


def _answer_before(conn, stream_id: int) -> str:
    row = conn.execute("SELECT answer FROM recurring WHERE id = ?", (stream_id,)).fetchone()
    if row is None:
        raise LookupError("no recurring payment {}".format(stream_id))
    return row["answer"] or ""


# The bell's Undo (review, Nov 13, his "everything reversible"): what `act`
# answered as `undo`, sent back through POST /api/attention/act as op
# money-undo. Each kind goes through the same undo the Recurring screen uses
# (recurring.undo_bill, undo_together, answer), which checks that what it is
# given is for that stream, so nothing else in the body is trusted.
UNDO_KINDS = ("bill", "together", "answer")


def undo(payload: Any) -> Dict[str, Any]:
    """Undo one of `act`'s answers. ValueError for a malformed undo,
    LookupError for a stream that is gone."""
    if not isinstance(payload, dict) or payload.get("of") not in UNDO_KINDS:
        raise ValueError("nothing to undo")
    try:
        sid = int(payload.get("stream_id"))
    except (TypeError, ValueError):
        raise ValueError("nothing to undo")
    before = payload.get("before")
    conn = db.connect()
    try:
        if payload["of"] == "bill":
            recurring.undo_bill(conn, sid, before)
        elif payload["of"] == "together":
            recurring.undo_together(conn, sid, before)
        else:
            if not isinstance(before, str):
                raise ValueError("the answer as it was is missing from the undo")
            recurring.answer(conn, sid, before)
        conn.commit()
        return {"undone": payload["of"], "stream_id": sid}
    finally:
        conn.close()


def settle(item_id: str, today: Optional[date] = None) -> int:
    """"Not a mistake", as it was first written (PR #139): act's looked."""
    kind = item_id.split(":")[1] if item_id.count(":") >= 2 else ""
    if kind not in ("double", "large"):
        raise ValueError("not a Money item that can be settled here")
    return act("money-looked", item_id, today)["looked"]


def _stream(rest: List[str]) -> int:
    try:
        return int(rest[0])
    except (IndexError, ValueError):
        raise ValueError("that item names no recurring payment")


def _dismissed(conn: sqlite3.Connection, today: date) -> set:
    return {r["item_id"] for r in conn.execute(
        "SELECT item_id FROM dismissed WHERE until IS NULL OR until > ?", (today.isoformat(),))}


def _close_in_time(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    """Within ten minutes when both have a time; the same day when not, since
    most banks give only a date."""
    from datetime import datetime

    ta, tb = a.get("authorized_datetime") or a.get("datetime"), b.get("authorized_datetime") or b.get("datetime")
    if ta and tb:
        try:
            fa = datetime.fromisoformat(ta.replace("Z", "+00:00"))
            fb = datetime.fromisoformat(tb.replace("Z", "+00:00"))
            return abs((fa - fb).total_seconds()) <= DOUBLE_WINDOW_MINUTES * 60
        except ValueError:
            pass
    same_day = (a.get("authorized_date") or a["date"]) == (b.get("authorized_date") or b["date"])
    return same_day and a["amount"] >= DOUBLE_SAME_DAY_FLOOR


def fees(conn: sqlite3.Connection, today: date) -> List[Dict[str, Any]]:
    out = []
    for t in _recent(conn, today):
        code = t.get("transaction_code")
        if t["amount"] > 0 and categories.is_fee(t["pfc_detailed"], code) and not t["looked_at"]:
            out.append(_item("fee:{}".format(t["id"]), "today",
                             "{} charged on {}".format(categories.fee_name(t["pfc_detailed"], code), t["account_name"]),
                             "${:,.2f} on {}.".format(t["amount"], _day(t["date"])), _purchases(t),
                             more=[{"label": "Looked over", "op": "money-looked"}]))
    return out


def new_subscriptions(conn: sqlite3.Connection, today: date) -> List[Dict[str, Any]]:
    private = privacy.private_keys(conn)
    out = []
    for r in conn.execute("SELECT * FROM recurring WHERE status = 'early' AND answer = '' AND direction = 'out' "
                          "AND kind = 'subscription'"):
        if r["merchant_key"] in private:
            continue
        out.append(_item("maybe-sub:{}".format(r["id"]), "fyi", "{}, ${:,.2f} a {}?".format(
            r["name"], r["last_amount"], {"monthly": "month", "yearly": "year", "weekly": "week"}.get(
                r["cadence"], r["cadence"])), "Looks like a new subscription.", _tab("recurring"),
            # Short enough for two side by side on a phone (Nov 24): the title asks the question.
            more=[{"label": "Yes, it is", "op": "money-sub-yes"}, {"label": "No, it isn't", "op": "money-sub-no"}]))
    return out


def large(conn: sqlite3.Connection, today: date) -> List[Dict[str, Any]]:
    out = []
    for t in _recent(conn, today):
        if t["amount"] <= 0 or t["kind"] != "spend" or t["looked_at"]:
            continue
        typical = conn.execute(
            "SELECT AVG(amount), COUNT(*) FROM transactions WHERE merchant_key = ? AND id != ? AND amount > 0 "
            "AND removed = 0", (t["merchant_key"], t["id"])).fetchone()
        avg, n = typical[0], typical[1]
        if (n and avg and t["amount"] > LARGE_TIMES * avg and t["amount"] > LARGE_FLOOR) or \
                (not n and t["amount"] > FIRST_LARGE):
            out.append(_item("large:{}".format(t["id"]), "fyi", "{}: ${:,.2f}".format(_shop(t), t["amount"]),
                             "Larger than usual there." if n else "A first purchase there.", _purchases(t),
                             more=[{"label": "Not a mistake", "op": "money-looked"}]))
    return out


def _room(conn: sqlite3.Connection, today: date) -> List[Dict[str, Any]]:
    """Each spending category's room this month: its target (with what rolled
    over), else a usual whole month. Spent counts only what isn't private:
    this list leaves Money, and a private purchase must not move it."""
    from apps.money import insights, views

    first = date(today.year, today.month, 1)
    month = today.strftime("%Y-%m")
    usual = views.usual(conn, first, private=False)
    # By top-level category: a subcategory's purchases count in its parent.
    spent = views.spend_by_category(conn, first, today, private=False)
    out = []
    # Without private purchases, as this month's spent is: the carry must not
    # move with one either.
    spend = insights.MonthlySpend(conn, private=False)
    for c in conn.execute("SELECT * FROM categories WHERE kind = 'spend' AND hidden = 0 AND parent IS NULL "
                          "ORDER BY sort"):
        if c["target"] is not None:
            carry = insights.carried(c, month, spend) or 0.0
            room, against = float(c["target"]) + carry, "target"
        elif usual.get(c["id"]):
            room, against = float(usual[c["id"]]), "usual"
        else:
            continue
        out.append({"id": c["id"], "name": c["name"], "room": room, "against": against,
                    "spent": round(spent.get(c["id"], 0.0), 2)})
    return out


def pace(conn: sqlite3.Connection, today: date) -> List[Dict[str, Any]]:
    """A category spending faster than the month: most of its room gone with
    a good part of the month left (PocketGuard's pace, Capital One's alerts).
    It says so once at 85% and again if it goes over."""
    days_in = calendar.monthrange(today.year, today.month)[1]
    left = days_in - today.day
    if today.day < PACE_FROM_DAY or left < PACE_DAYS_LEFT:
        return []
    through = today.day / days_in
    out = []
    for c in _room(conn, today):
        if c["room"] < PACE_MIN_ROOM or c["spent"] <= 0:
            continue
        used = c["spent"] / c["room"]
        if used < PACE_SHARE or used <= through + PACE_AHEAD:
            continue
        over = used >= 1
        word = "your target" if c["against"] == "target" else "a usual month"
        if over:
            title = "{}: ${:,.0f} over {}, {} days left".format(c["name"], c["spent"] - c["room"], word, left)
        else:
            title = "{}: ${:,.0f} of ${:,.0f} spent, {} days left".format(c["name"], c["spent"], c["room"], left)
        detail = "{}% of {} (${:,.0f}), {}% of the way through the month.".format(
            round(used * 100), word, c["room"], round(through * 100))
        out.append(_item("pace:{}:{}:{}".format(today.strftime("%Y-%m"), c["id"], "over" if over else "near"),
                         "fyi", title, detail, _tab("spending"),
                         more=[{"label": "Snooze a week", "op": "money-snooze"}]))
    return out


def price_rises(conn: sqlite3.Connection, today: date) -> List[Dict[str, Any]]:
    """A subscription or bill that went up in the last two weeks."""
    since = (today - timedelta(days=PRICE_RECENT_DAYS)).isoformat()
    private = privacy.private_keys(conn)
    out = []
    for r in conn.execute("SELECT * FROM recurring WHERE direction = 'out' AND kind IN ('subscription', 'bill') "
                          "AND price_changed_on >= ? AND previous_amount IS NOT NULL AND last_amount > previous_amount "
                          "AND answer NOT IN ('not_one', 'cancelled')", (since,)):
        if r["merchant_key"] in private:
            continue
        per = {"monthly": "a month", "yearly": "a year", "weekly": "a week"}.get(r["cadence"], r["cadence"])
        out.append(_item("price-up:{}:{}".format(r["id"], r["price_changed_on"]), "fyi",
                         "{} went up: ${:,.2f} to ${:,.2f} {}".format(r["name"], r["previous_amount"],
                                                                       r["last_amount"], per),
                         "${:,.2f} more {}, from {}.".format(r["last_amount"] - r["previous_amount"], per,
                                                           r["price_changed_on"]), _tab("recurring"),
                         more=[{"label": "Expected", "op": "money-dismiss"}]))
    return out


def p2p_bills(conn: sqlite3.Connection, today: date) -> List[Dict[str, Any]]:
    """A payment by Zelle, Venmo or Cash App that repeats, not answered yet:
    rent paid that way is filed as a transfer until you count it as a bill
    (Recurring's notice, recurring.count_as_bill). Once per stream: its id
    is the item's, and answering it either way ends it.

    The payee is never named here. Needs you is seen by others, and a payee
    is a person, not a shop: what the owner pays someone, and to whom, is
    theirs as much as his. Recurring, on Money's own screen, names them."""
    from apps.money import views

    out = []
    for s in views.p2p_streams(conn):
        if s["answer"]:
            continue
        app = s["app"] or "app"
        every = {"monthly": "every month", "weekly": "every week", "biweekly": "every 2 weeks",
                 "semimonthly": "twice a month", "yearly": "every year"}.get(s["cadence"], s["cadence"])
        amount = "{}${:,.0f}".format("about " if s["variable"] else "", s["amount"])
        if s["suggested"] == "rent":
            title = "Rent by {}? {} goes out {}".format(app, amount, every)
        else:
            title = "{} repeats {}: {}".format("A {} payment".format(s["app"]) if s["app"] else "A payment by app",
                                               every, amount)
        out.append(_item("p2p-bill:{}".format(s["id"]), "fyi", title,
                         "Money files it as a transfer. Is it a bill?",
                         _tab("recurring"),
                         more=[{"label": "It's a bill", "op": "money-bill"}, {"label": "Not a bill", "op": "money-not-bill"}]))
    return out


def bills_in_parts(conn: sqlite3.Connection, today: date) -> List[Dict[str, Any]]:
    """A bill of yours that is one part of a payment in parts (rent sent as
    $1,500 and $900): counted alone, it is half the bill. Never names the
    payee, as p2p_bills doesn't."""
    from apps.money import views

    out = []
    for s in views.parts_offers(conn):
        title = "A {} paid in {} parts: {} each time".format(
            "bill" if s["kind"] == "bill" else "subscription", len(s["parts"]),
            " + ".join("${:,.0f}".format(p) for p in s["parts"]))
        out.append(_item("in-parts:{}".format(s["id"]), "fyi", title,
                         "Money counts only one part. Count them as one ${:,.0f} payment."
                         .format(s["total"]), _tab("recurring"),
                         more=[{"label": "Count as one", "op": "money-together"}]))
    return out


def audit_findings(conn: sqlite3.Connection, today: date) -> List[Dict[str, Any]]:
    """This month's subscription audit (agent.py): what Claude noticed, as
    suggestions. Never a private shop's (latest_audit drops those)."""
    from apps.money import agent

    found = agent.latest_audit(conn)
    if found["month"] != today.strftime("%Y-%m"):
        return []
    out = []
    for f in found["findings"]:
        detail = f.get("why") or ""
        if f.get("monthly_saving"):
            detail = "{} About ${:,.0f} a month.".format(detail, f["monthly_saving"]).strip()
        out.append(_item("audit:{}:{}".format(found["month"], audit_key(f["title"])), "fyi",
                         "Subscriptions: {}".format(f["title"]),
                         detail, _tab("recurring"), more=[{"label": "Done", "op": "money-dismiss"}]))
    return out


def audit_key(title: Any) -> str:
    """A finding's id within its month, by its title: by position, "Done" on
    the second finding dismissed whichever came second after a re-run."""
    return hashlib.sha1(str(title or "").encode("utf-8")).hexdigest()[:8]


SOURCES = (reconnects, card_due, short_before_payday, cancelled_charging, double_charges, fees,
           new_subscriptions, price_rises, large, pace, p2p_bills, bills_in_parts, audit_findings)


# Hers: what is about her own connections and accounts. The rest read purchases across every account
# (and his subscriptions, his audit), so they stay his.
PARTNER_SOURCES = (reconnects, card_due, short_before_payday)


def items(conn: sqlite3.Connection, today: Optional[date] = None) -> List[Dict[str, Any]]:
    """The asker's list: his, or (for her) hers alone."""
    today = today or date.today()
    gone = _dismissed(conn, today)
    out: List[Dict[str, Any]] = []
    for source in (PARTNER_SOURCES if access.is_partner() else SOURCES):
        out.extend(i for i in source(conn, today) if i["id"] not in gone)
    return out
