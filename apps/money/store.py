"""Plaid's answers into money.db: accounts, transactions, statements, holdings.

What Plaid owns (amount, dates, names, its category) is overwritten on every
sync. What you own (category you chose, private, shared, note, looked over) is
never touched by a sync, and carries across when a pending charge posts.

**A pending charge becomes a new transaction when it posts.** Plaid removes the
pending one and adds the posted one with `pending_transaction_id` pointing back
(and often a different amount: a restaurant's tip). Whatever was decided about
the pending charge is copied onto the posted one, or marking a pending charge
private would last only until it posted.
"""

from __future__ import annotations

import os
import re
import json
import sqlite3
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from typing import Any, Dict, Iterable, List, Optional, Tuple

# Decisions that belong to you and survive a pending charge posting. The work
# flag and trip (migration 035) and a refund's link to its purchase are yours
# too: a posted charge is never flagged or linked afresh once its category is
# inherited, so without them a pending hotel flagged for a trip fell off it.
YOURS = ("kind", "kind_source", "category", "category_source", "category_reason", "guess",
         "looked_at", "private", "private_label", "private_until", "private_source",
         "shown_again", "shared", "note", "partner_note", "own_name", "work", "work_trip_id", "refund_of")
# What only sorting guessed about a pending charge, not carried to the posted one (inherit).
CHOSEN = ("you", "rule", "plan")
SORTED = ("category", "category_source", "category_reason", "guess")

# A purchase's name as Money shows it (migration 018): its own name ("this
# purchase only"), else its shop's (shop_names, by key), else the bank's
# merchant name, else the bank's text. A private purchase's label is put
# over all of it by privacy.show; these columns are in privacy.REVEALING.
# SHOP_NAME is the shop's alone, for what lists a shop rather than one
# purchase (Top shops, a shop's sheet, a rule).
#
# A shop merged into another (migration 023, merges.py) counts as that one:
# SHOP_KEY is the key a purchase's shop counts as, and its name is that
# shop's (yours, else the name it had when merged). A merge with a shop kept
# private on either side doesn't count (privacy.private_keys, as SQL here),
# so a private shop is never named by its partner's name nor summed into it.
PRIVATE_KEYS = ("(SELECT merchant_key FROM private_shops UNION SELECT merchant_key FROM rules WHERE private = 1 "
                "UNION SELECT merchant_key FROM transactions WHERE private = 1 AND merchant_key != '')")


def merged_sql(column: str) -> str:
    """`FROM shop_merges m WHERE` the merge of the shop keyed by `column`
    that counts."""
    return ("FROM shop_merges m WHERE m.merchant_key = {0} AND m.merchant_key NOT IN {1} "
            "AND m.into_key NOT IN {1}").format(column, PRIVATE_KEYS)


def shop_key_sql(column: str) -> str:
    """The key the shop keyed by `column` (a column or a `?`) counts as."""
    return "COALESCE((SELECT m.into_key {0}), {1})".format(merged_sql(column), column)


SHOP_KEY = shop_key_sql("t.merchant_key")
SHOP_RENAME = ("COALESCE((SELECT sn.name FROM shop_names sn WHERE sn.merchant_key = " + SHOP_KEY + "), "
               "(SELECT NULLIF(m.name, '') " + merged_sql("t.merchant_key") + "))")
SHOP_NAME = "COALESCE({}, NULLIF(t.merchant_name, ''), t.name)".format(SHOP_RENAME)
SHOWN_NAME = "COALESCE(NULLIF(t.own_name, ''), {})".format(SHOP_NAME)
# A purchase named by you (by itself or by its shop), over `transactions t`: to the partner it reads by
# that name alone, never the bank's words (privacy.BANK_WORDS).
RENAMED = "(t.own_name != '' OR " + SHOP_RENAME + " IS NOT NULL)"
# Added to a select over `transactions t`.
NAME_COLUMNS = "{} AS shown_name, {} AS shop_rename".format(SHOWN_NAME, SHOP_RENAME)


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def who() -> str:
    """`me` or `partner`: whose request is making a change (an Undo batch records it, migration 039)."""
    from core import attribution
    return attribution.current_person()


def local_day(stamp: str) -> str:
    """A UTC timestamp as the day it was in New York (the server's TZ), the
    way the banks date things: 9pm on the 4th is the 4th, not the 5th."""
    if not stamp:
        return ""
    try:
        moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.astimezone(ZoneInfo(os.environ.get("TZ") or "America/New_York")).date().isoformat()
    except (ValueError, ZoneInfoNotFoundError):
        return stamp[:10]


# ── Merchants ─────────────────────────────────────────────────────────────────

_NOISE = re.compile(r"^(sq|tst|sp|pp|paypal|py|ic|dd|pos|ach|debit|purchase)\s*\*\s*", re.I)
_DIGITS = re.compile(r"[#*]?\d[\d\-#*/]*")
_SPACES = re.compile(r"[^a-z0-9&' ]+")


def clean_name(text: str) -> str:
    """'SQ *BLUE BOTTLE 0423 NEW YORK NY' -> 'blue bottle new york ny'. Only for
    the key when Plaid gives no merchant: the screens show Plaid's own name."""
    text = _NOISE.sub("", (text or "").strip())
    text = _DIGITS.sub(" ", text.lower())
    return " ".join(_SPACES.sub(" ", text).split())


# ── Payments to a person by app (Zelle, Venmo, Cash App) ─────────────────────
#
# Zelle has no API: a payment is a line on the bank account, labeled by Plaid
# TRANSFER_OUT_TRANSFER_OUT_FROM_APPS and named by the bank, with a reference
# that changes every time ("Zelle payment to Jordan Lee Conf# ab12cd34",
# "ZELLE TO LEE JORDAN ON 10/01 REF # WFCT0ABC1234", "Zelle Transfer Conf#
# 9x7k2; Jordan Lee"). Keyed by that name, each payment was its own "shop"
# and rent paid by Zelle never formed a rhythm. Keyed by app and payee
# ("p:zelle:jordan lee"), the payee is the shop: the same person every
# month is one stream, and two people paid by Zelle are two. Plaid's entity id
# is not used for these, since it can name the app itself ("Zelle"), which
# would make every Zelle payment one shop.

P2P_DETAILED = ("TRANSFER_OUT_TRANSFER_OUT_FROM_APPS", "TRANSFER_IN_TRANSFER_IN_FROM_APPS")
# (pattern in the bank's words, the app's own name, its key)
P2P_APPS = ((re.compile(r"\bzelle\b", re.I), "Zelle", "zelle"),
            (re.compile(r"\bvenmo\b", re.I), "Venmo", "venmo"),
            (re.compile(r"\b(?:cash\s*app|square\s*cash)\b", re.I), "Cash App", "cashapp"))
# A reference, with what follows it: "Conf# ab12cd34", "REF # WFCT0ABC1234",
# "Web ID: 3264681992", "Trans ID x9".
_P2P_REFERENCE = re.compile(
    r"\b(?:conf(?:irmation)?|ref(?:erence)?|trace|trans(?:action)?\s*id|web\s*id|id)\b\s*"
    r"(?:#|no\.?|num(?:ber)?)?\s*[:#]?\s*[a-z0-9-]*", re.I)
_P2P_DATE = re.compile(r"\b(?:on\s+)?\d{1,2}/\d{1,2}(?:/\d{2,4})?\b", re.I)
_P2P_MEMO = re.compile(r"\bfor\b.*$", re.I)
_P2P_FILLER = {"payment", "payments", "pmt", "transfer", "xfer", "sent", "send", "to", "from", "recurring",
               "des", "indn", "co", "ppd", "ccd", "web", "online", "mobile", "debit", "money", "request", "paid",
               "inst", "instant", "on", "zelle", "venmo", "cash", "app", "cashapp", "square", "sq", "pos", "ach",
               "p2p"}


def p2p(tx: Any) -> Optional[Tuple[str, str, str]]:
    """(the app's name, its key, the payee as the bank wrote it) for a payment
    to or from a person by Zelle, Venmo or Cash App; None for anything else,
    or when the bank's words name no payee ("VENMO PAYMENT 1023456789")."""
    def get(k: str) -> Any:
        try:
            return tx[k]
        except (KeyError, IndexError):
            return None

    name = get("name") or ""
    words = "{} {}".format(get("merchant_name") or "", name)
    app = next((a for a in P2P_APPS if a[0].search(words)), None)
    if app is None:
        return None
    text = _P2P_MEMO.sub(" ", _P2P_DATE.sub(" ", _P2P_REFERENCE.sub(" ", name)))
    for pattern, _label, _key in P2P_APPS:
        text = pattern.sub(" ", text)
    kept = [w for w in re.split(r"[^A-Za-z'&.-]+|\s+", " ".join(
        t for t in re.split(r"[\s;,*/|:]+", text) if t and not any(ch.isdigit() for ch in t)))
            if w.strip(".-'&") and w.strip(".-'&").lower() not in _P2P_FILLER]
    payee = " ".join(w.strip(".-") for w in kept).strip()
    if len(re.sub(r"[^A-Za-z]", "", payee)) < 2:
        return None
    if payee.isupper() or payee.islower():
        payee = " ".join(w[:1].upper() + w[1:].lower() for w in payee.split())
    return app[1], app[2], payee


def p2p_label(key: str) -> Optional[str]:
    """The app's name from a payee's key ("p:zelle:..." is Zelle), else None."""
    if not (key or "").startswith("p:"):
        return None
    slug = key.split(":", 2)[1]
    return next((label for _p, label, k in P2P_APPS if k == slug), None)


def app_only(tx: Any) -> Optional[str]:
    """The app's name when the bank's words name the app and nobody else
    ("Venmo", "VENMO PAYMENT 1023456789"): money moved to or from the app,
    to whom the bank doesn't say. None otherwise."""
    def get(k: str) -> Any:
        try:
            return tx[k]
        except (KeyError, IndexError):
            return None

    words = "{} {}".format(get("merchant_name") or "", get("name") or "")
    app = next((a for a in P2P_APPS if a[0].search(words)), None)
    if app is None or p2p(tx) is not None:
        return None
    return app[1]


def app_accounts(conn: sqlite3.Connection) -> Dict[str, str]:
    """Accounts held at a payment app and linked through Plaid (Venmo's
    "Personal Profile"), by id, with the app's name. Their own lines name the
    person paid ('Jordan Lee "🏠"'), not the app; and a checking line that
    names only the app is the app topping itself up from the bank."""
    out: Dict[str, str] = {}
    for r in conn.execute("SELECT a.id, l.institution_name FROM accounts a JOIN logins l ON l.id = a.login_id "
                          "WHERE l.status != 'removed'"):
        app = next((label for pattern, label, _k in P2P_APPS if pattern.search(r["institution_name"] or "")), None)
        if app:
            out[r["id"]] = app
    return out


def merchant_key(tx: Dict[str, Any]) -> str:
    """One stable key per shop: Plaid's entity id when it has one, so
    'Sweetgreen' stays one shop when the bank's wording changes. A payment to
    a person by app is keyed by app and payee (above)."""
    paid = p2p(tx)
    if paid:
        return "p:{}:{}".format(paid[1], paid[2].lower())
    if tx.get("merchant_entity_id"):
        return "e:" + str(tx["merchant_entity_id"])
    name = clean_name(tx.get("merchant_name") or "") or clean_name(tx.get("name") or "")
    return "n:" + name if name else ""


# ── Accounts ──────────────────────────────────────────────────────────────────

def role_for(type_: str, subtype: str) -> str:
    type_, subtype = (type_ or "").lower(), (subtype or "").lower()
    if type_ == "credit":
        return "card"
    if type_ == "investment":
        return "investment"
    if type_ == "loan":
        return "loan"
    if type_ == "depository":
        # Only real checking counts toward Safe to spend; a brokerage's cash
        # management account or a PayPal balance is money kept, not spent from.
        if subtype == "checking":
            return "checking"
        return "other" if subtype in ("paypal", "prepaid") else "savings"
    return "other"


# For `read_at` below: Plaid could not be asked when it last read the bank.
UNKNOWN = ""


def upsert_accounts(conn: sqlite3.Connection, login_id: int, accounts: Iterable[Dict[str, Any]],
                    read_at: Optional[str] = None) -> int:
    """`read_at`: when the bank was read for these balances (`plaid.last_read`). None, where the source
    doesn't say, is now. UNKNOWN leaves an account the date it has: a balance never looks newer than it is."""
    n = 0
    stamp = read_at or now()
    # A new account is its connection's owner's (migration 030): the partner's
    # when she linked the bank, else his. Set after the insert, so the writes
    # that keep `joint` in step (triggers on an update) run, and so this still
    # runs against a database from before there was an owner to set.
    try:
        found = conn.execute("SELECT owner FROM logins WHERE id = ?", (login_id,)).fetchone()
    except sqlite3.OperationalError:
        found = None
    owner = (found["owner"] if found is not None else None) or "me"
    for a in accounts:
        b = a.get("balances") or {}
        known = owner != "me" and conn.execute("SELECT 1 FROM accounts WHERE id = ?", (a["account_id"],)).fetchone()
        conn.execute(
            "INSERT INTO accounts (id, login_id, name, official_name, mask, type, subtype, current, "
            "available, credit_limit, currency, role, balance_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET name=excluded.name, official_name=excluded.official_name, "
            "mask=excluded.mask, type=excluded.type, subtype=excluded.subtype, current=excluded.current, "
            "available=excluded.available, credit_limit=excluded.credit_limit, currency=excluded.currency, "
            "balance_at=" + ("COALESCE(accounts.balance_at, excluded.balance_at)" if read_at == UNKNOWN
                             else "excluded.balance_at"),
            (a["account_id"], login_id, a.get("name") or "", a.get("official_name") or "",
             a.get("mask") or "", a.get("type") or "", a.get("subtype") or "",
             b.get("current"), b.get("available"), b.get("limit"),
             b.get("iso_currency_code") or "USD",
             role_for(a.get("type") or "", a.get("subtype") or ""), stamp))
        if a.get("persistent_account_id"):
            # The account's own id at the few banks where Plaid has one: the same after a new sign-in (relink.py).
            conn.execute("UPDATE accounts SET persistent_id = ? WHERE id = ?",
                         (a["persistent_account_id"], a["account_id"]))
        if owner != "me" and not known:
            conn.execute("UPDATE accounts SET owner = ? WHERE id = ?", (owner, a["account_id"]))
        n += 1
    return n


def snapshot_balances(conn: sqlite3.Connection, day: str) -> int:
    """Today's balance for every account, one row a day: the net worth line."""
    return conn.execute(
        "INSERT INTO balances (account_id, day, current, available) "
        "SELECT id, ?, current, available FROM accounts WHERE current IS NOT NULL "
        # Not a disconnected bank's: its last balance would repeat every day.
        "AND login_id IN (SELECT id FROM logins WHERE status != 'removed') "
        "ON CONFLICT(account_id, day) DO UPDATE SET current=excluded.current, "
        "available=excluded.available", (day,)).rowcount


# ── Transactions ──────────────────────────────────────────────────────────────

def _row(tx: Dict[str, Any]) -> Dict[str, Any]:
    pfc = tx.get("personal_finance_category") or {}
    loc = tx.get("location") or {}
    return {
        "id": tx["transaction_id"],
        "account_id": tx["account_id"],
        "amount": float(tx.get("amount") or 0),
        "currency": tx.get("iso_currency_code") or tx.get("unofficial_currency_code") or "USD",
        "date": tx.get("date") or "",
        "authorized_date": tx.get("authorized_date"),
        "datetime": tx.get("datetime"),
        "authorized_datetime": tx.get("authorized_datetime"),
        "name": tx.get("name") or "",
        "merchant_name": tx.get("merchant_name"),
        "merchant_entity_id": tx.get("merchant_entity_id"),
        "merchant_key": merchant_key(tx),
        "logo_url": tx.get("logo_url"),
        "website": tx.get("website"),
        "pfc_primary": pfc.get("primary"),
        "pfc_detailed": pfc.get("detailed"),
        "pfc_confidence": pfc.get("confidence_level"),
        "pfc_version": pfc.get("version"),          # "v1" or "v2" (migration 025)
        "transaction_code": tx.get("transaction_code"),
        "payment_channel": tx.get("payment_channel"),
        "mcc": tx.get("merchant_category_code"),
        "city": loc.get("city"),
        "region": loc.get("region"),
        "country": loc.get("country"),
        "lat": loc.get("lat"),
        "lon": loc.get("lon"),
        "pending": 1 if tx.get("pending") else 0,
        "pending_transaction_id": tx.get("pending_transaction_id"),
    }


PLAIDS = tuple(_row({"transaction_id": "", "account_id": ""}).keys())


def _plaids(conn: sqlite3.Connection) -> Tuple[str, ...]:
    """Plaid's fields this database has a column for: all of them once it is
    migrated, and fewer on one built at an earlier migration (the migration
    tests make those, and pfc_version and transaction_code came with 025)."""
    have = {r[1] for r in conn.execute("PRAGMA table_info(transactions)")}
    return tuple(k for k in PLAIDS if k in have)


def _original(conn: sqlite3.Connection, tx_id: str, tx: Dict[str, Any]) -> None:
    """The bank's own description (migration 023), when Plaid sent one: sync
    asks for it (plaid.Client.transactions_sync), so a purchase added or
    changed since carries it, and one from before keeps what it had."""
    if "original_description" in tx:
        conn.execute("UPDATE transactions SET original_description = ? WHERE id = ?",
                     (tx.get("original_description"), tx_id))


def upsert_transactions(conn: sqlite3.Connection, txs: Iterable[Dict[str, Any]]) -> List[str]:
    """Insert or refresh Plaid's fields. Returns the ids that are new."""
    new: List[str] = []
    stamp = now()
    plaids = _plaids(conn)
    # One set aside as a copy (relink.py) stays aside whatever the bank corrects on it.
    back = "copy" if any(r[1] == "copy" for r in conn.execute("PRAGMA table_info(transactions)")) else "0"
    for tx in txs:
        row = _row(tx)
        exists = conn.execute("SELECT 1 FROM transactions WHERE id = ?", (row["id"],)).fetchone()
        if exists:
            sets = ", ".join("{}=?".format(k) for k in plaids if k != "id")
            conn.execute("UPDATE transactions SET {}, removed={}, updated_at=? WHERE id=?".format(sets, back),
                         [row[k] for k in plaids if k != "id"] + [stamp, row["id"]])
            # A split purchase's lines keep their shares of a changed amount.
            from apps.money import splits

            splits.fit(conn, row["id"])
            _original(conn, row["id"], tx)
            continue
        cols = ", ".join(plaids)
        conn.execute("INSERT INTO transactions ({}, updated_at) VALUES ({}, ?)".format(
            cols, ", ".join("?" for _ in plaids)), [row[k] for k in plaids] + [stamp])
        _original(conn, row["id"], tx)
        new.append(row["id"])
        # A posted charge carries its pending charge's tags (inherit); any
        # other arrives with its shop's tags (migration 028), once: a sync
        # that only refreshes a purchase never adds one back.
        if not (row["pending_transaction_id"] and inherit(conn, row["id"], row["pending_transaction_id"])):
            from apps.money import tags

            tags.apply_shop_tags(conn, row["id"], row["merchant_key"])
    return new


def inherit(conn: sqlite3.Connection, posted_id: str, pending_id: str) -> bool:
    """Copy your decisions from a pending charge onto the charge it became."""
    # Only the columns this database has, as _plaids: the migration tests build
    # databases from before migration 035.
    have = {r[1] for r in conn.execute("PRAGMA table_info(transactions)")}
    yours = [k for k in YOURS if k in have]
    old = conn.execute("SELECT {} FROM transactions WHERE id = ?".format(", ".join(yours)),
                       (pending_id,)).fetchone()
    if old is None:
        return False
    from apps.money import splits, tags

    # A category nobody chose is not a decision: the posted charge often has the shop's real name and the
    # bank's surer label, so it is sorted from those (review, Dec 24). One you looked over or split is yours.
    if old["category_source"] not in CHOSEN and old["looked_at"] is None and not splits.is_split(conn, pending_id):
        yours = [k for k in yours if k not in SORTED]
    conn.execute("UPDATE transactions SET {} WHERE id = ?".format(
        ", ".join("{}=?".format(k) for k in yours)), [old[k] for k in yours] + [posted_id])
    conn.execute("UPDATE transactions SET removed = 1{} WHERE id = ?".format(", copy = 0" if "copy" in have else ""),
                 (pending_id,))
    splits.carry(conn, pending_id, posted_id)
    tags.carry(conn, pending_id, posted_id)
    # Anything that pointed at the pending charge now points at the posted one.
    conn.execute("UPDATE heads_up SET transaction_id = ? WHERE transaction_id = ?", (posted_id, pending_id))
    conn.execute("UPDATE transactions SET refund_of = ? WHERE refund_of = ?", (posted_id, pending_id))
    if "paired_with" in have:
        conn.execute("UPDATE transactions SET paired_with = (SELECT paired_with FROM transactions WHERE id = ?) "
                     "WHERE id = ?", (pending_id, posted_id))
        conn.execute("UPDATE transactions SET paired_with = ? WHERE paired_with = ?", (posted_id, pending_id))
    return True


def inherit_unlinked(conn: sqlite3.Connection, new: Iterable[str], removed: Iterable[str]) -> int:
    """Some banks take a pending charge back and post it without saying it is the same one, and what you
    decided about it was lost, a private one's shop named (review, Dec 24). A charge posted in the same
    answer that took one back, at the same shop on the same account, is that one when it can be no
    other: the same amount, or for a private one a little more (a tip)."""
    gone = [r for r in (conn.execute("SELECT * FROM transactions WHERE id = ? AND pending = 1", (i,)).fetchone()
                        for i in removed) if r is not None and conn.execute(
        "SELECT 1 FROM transactions WHERE pending_transaction_id = ?", (r["id"],)).fetchone() is None]
    posted = [r for r in (conn.execute("SELECT * FROM transactions WHERE id = ?", (i,)).fetchone() for i in new)
              if r is not None and not r["pending"] and not r["pending_transaction_id"]] if gone else []

    def same(p: Any, t: Any) -> bool:
        if p["account_id"] != t["account_id"] or not (p["name"] == t["name"] or (
                p["merchant_key"] and p["merchant_key"] == t["merchant_key"])):
            return False
        if not 0 <= (date.fromisoformat(t["date"]) - date.fromisoformat(p["date"])).days <= 10:
            return False
        return abs(p["amount"] - t["amount"]) < 0.005 or (
            bool(p["private"]) and 0 < p["amount"] < t["amount"] <= 1.5 * p["amount"])

    n = 0
    for p in gone:
        likes = [t for t in posted if same(p, t)]
        if len(likes) == 1 and sum(same(q, likes[0]) for q in gone) == 1:
            n += inherit(conn, likes[0]["id"], p["id"])
    return n


def rekey_p2p(conn: sqlite3.Connection) -> int:
    """Payments by Zelle, Venmo or Cash App stored before they were keyed by
    payee get that key now, so their history forms a rhythm too. Idempotent;
    runs with every sync (sync.run_all), before the detector. Returns how many
    changed."""
    changed = 0
    moved: Dict[str, set] = {}
    for row in conn.execute(
            "SELECT id, name, merchant_name, merchant_entity_id, merchant_key FROM transactions "
            "WHERE lower(name || ' ' || COALESCE(merchant_name, '')) LIKE '%zelle%' "
            "OR lower(name || ' ' || COALESCE(merchant_name, '')) LIKE '%venmo%' "
            "OR lower(name || ' ' || COALESCE(merchant_name, '')) LIKE '%cash%app%' "
            "OR lower(name || ' ' || COALESCE(merchant_name, '')) LIKE '%square cash%'").fetchall():
        key = merchant_key(dict(row))
        if key != row["merchant_key"]:
            conn.execute("UPDATE transactions SET merchant_key = ? WHERE id = ?", (key, row["id"]))
            moved.setdefault(row["merchant_key"], set()).add(key)
            changed += 1
    _carry_keys(conn, moved)
    return changed


# Tables that remember a shop by its key. When a payment's key changes (above),
# what was said about the old key must follow it, or a payee kept private
# would stop being kept private, and a rule would stop applying (review, Nov 6).
_KEYED = ("rules", "private_shops", "choices", "ai_answers", "shop_names", "shop_tags", "work_rules")


def _carry_keys(conn: sqlite3.Connection, moved: Dict[str, set]) -> None:
    for old, news in moved.items():
        if not old:
            continue
        for table in _KEYED:
            cols = [r[1] for r in conn.execute("PRAGMA table_info({})".format(table))
                    if r[1] not in ("id", "merchant_key")]
            if not cols:
                continue          # a table this database doesn't have yet
            if not conn.execute("SELECT 1 FROM {} WHERE merchant_key = ? LIMIT 1".format(table), (old,)).fetchone():
                continue
            for new in news:
                conn.execute("INSERT OR IGNORE INTO {t} (merchant_key, {c}) SELECT ?, {c} FROM {t} WHERE merchant_key = ?"
                             .format(t=table, c=", ".join(cols)), (new, old))
        # A stream the owner marked follows its payments when they all went one way.
        if len(news) == 1:
            conn.execute("UPDATE recurring SET merchant_key = ? WHERE merchant_key = ? AND source = 'you'",
                         (next(iter(news)), old))


def mark_removed(conn: sqlite3.Connection, removed: Iterable[Dict[str, Any]]) -> int:
    n = 0
    for r in removed:
        n += conn.execute("UPDATE transactions SET removed = 1, copy = 0, updated_at = ? WHERE id = ?",
                          (now(), r.get("transaction_id"))).rowcount
    return n


# ── Card statements ───────────────────────────────────────────────────────────

def upsert_statements(conn: sqlite3.Connection, credit: Iterable[Dict[str, Any]]) -> int:
    n = 0
    for c in credit:
        issued = c.get("last_statement_issue_date")
        if not issued:
            continue
        aprs = c.get("aprs") or []
        purchase = next((a for a in aprs if a.get("apr_type") == "purchase_apr"), aprs[0] if aprs else {})
        interest = sum(float(a.get("interest_charge_amount") or 0) for a in aprs)
        conn.execute(
            "INSERT INTO statements (account_id, issued, balance, due, minimum, last_payment_amount, "
            "last_payment_date, overdue, interest, apr) VALUES (?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(account_id, issued) DO UPDATE SET balance=excluded.balance, due=excluded.due, "
            "minimum=excluded.minimum, last_payment_amount=excluded.last_payment_amount, "
            "last_payment_date=excluded.last_payment_date, overdue=excluded.overdue, "
            "interest=excluded.interest, apr=excluded.apr",
            (c["account_id"], issued, c.get("last_statement_balance"), c.get("next_payment_due_date"),
             c.get("minimum_payment_amount"), c.get("last_payment_amount"), c.get("last_payment_date"),
             1 if c.get("is_overdue") else 0, interest, purchase.get("apr_percentage")))
        n += 1
    return n


# ── Loans (roadmap X11, migration 022) ───────────────────────────────────────

def _number(value: Any) -> Optional[float]:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def loan_row(kind: str, loan: Dict[str, Any]) -> Dict[str, Any]:
    """One of Liabilities' loans as a `loans` row. Each kind names its fields
    its own way (Plaid's reference, 2026-11-07); the migration lists them."""
    rate = loan.get("interest_rate") if isinstance(loan.get("interest_rate"), dict) else {}
    if kind == "student":
        percentage = loan.get("interest_rate_percentage")
    else:
        percentage = rate.get("percentage")
    minimum = {"mortgage": loan.get("next_monthly_payment"),
               "student": loan.get("minimum_payment_amount"),
               "loan": loan.get("next_payment_amount"),
               "line_of_credit": loan.get("minimum_payment_amount")
               if loan.get("minimum_payment_amount") is not None else loan.get("next_payment_amount")}[kind]
    payoff = loan.get("expected_payoff_date") if kind == "student" else loan.get("maturity_date")
    if kind == "student" and not payoff:
        payoff = (loan.get("loan_status") or {}).get("end_date")
    term = loan.get("loan_term") if kind == "mortgage" else None
    if kind == "loan" and loan.get("loan_term_months"):
        term = "{} months".format(int(loan["loan_term_months"]))
    name = loan.get("loan_type_description") if kind == "mortgage" else loan.get("loan_name")
    overdue = bool(loan.get("is_overdue")) or (_number(loan.get("past_due_amount")) or 0) > 0
    return {
        "account_id": loan["account_id"], "kind": kind, "kind_name": str(name or "")[:80],
        "rate": _number(percentage), "rate_type": (rate.get("type") or None) if kind != "student" else None,
        "minimum": _number(minimum), "due": loan.get("next_payment_due_date"), "payoff": payoff,
        "original": _number(loan.get("origination_principal_amount")), "term": str(term) if term else None,
        "last_payment_amount": _number(loan.get("last_payment_amount")),
        "last_payment_date": loan.get("last_payment_date"),
        "outstanding_interest": _number(loan.get("outstanding_interest_amount")),
        "overdue": 1 if overdue else 0,
    }


LOAN_KINDS = ("mortgage", "student", "loan", "line_of_credit")


def interest_year(paid: float, read_on: date, last_payment: Optional[str], before: Optional[float],
                  started: bool) -> Optional[int]:
    """Which calendar year a lender's year-to-date interest is for, or None when the reading can't say.

    A lender's figure can lag: in January it may still be last year's total. So the day it was read is not
    enough. `before` is the total kept for the year before, `started` whether this year has a reading.

      1. Nothing paid, or less than last year's total: the lender has started again, so it is this year's.
      2. Once this year has a reading, every reading after January is this year's too.
      3. The last payment was last year: whatever has been paid was paid then, so it is last year's (its
         final figure, often a little more than December's). A payment older than that says nothing.
      4. Otherwise, in January, or while the figure is still exactly last year's: it could be either, so it
         is not kept. Last year's total stays as it was, and a later reading settles it. (Lenders must
         send Form 1098 by January 31, so a different figure after that is taken as this year's.)"""
    year, january = read_on.year, read_on.month == 1
    if paid <= 0 or (before is not None and paid < before) or (started and not january):
        return year
    paid_in = int(last_payment[:4]) if last_payment and last_payment[:4].isdigit() else None
    if paid_in is not None and paid_in < year:
        return paid_in if paid_in == year - 1 else None
    if january or paid == before:
        return None
    return year


def keep_interest(conn: sqlite3.Connection, loan: Dict[str, Any], today: date) -> None:
    """A loan's `ytd_interest_paid` (mortgages and student loans; often null), kept under its year."""
    paid = _number(loan.get("ytd_interest_paid"))
    if paid is None:
        return
    kept = {r["year"]: r["paid"] for r in conn.execute(
        "SELECT year, paid FROM loan_interest WHERE account_id = ? AND year >= ?", (loan["account_id"], today.year - 1))}
    year = interest_year(paid, today, loan.get("last_payment_date"), kept.get(today.year - 1), today.year in kept)
    if year is not None:
        conn.execute("INSERT INTO loan_interest (account_id, year, paid, read_on) VALUES (?,?,?,?) "
                     "ON CONFLICT(account_id, year) DO UPDATE SET paid=excluded.paid, read_on=excluded.read_on",
                     (loan["account_id"], year, paid, today.isoformat()))


def upsert_loans(conn: sqlite3.Connection, liabilities: Dict[str, Any], today: Optional[date] = None) -> int:
    """Every loan in a /liabilities/get answer, today's terms over
    yesterday's. A loan whose account isn't kept (a hidden kind Plaid sent
    without its account) is passed over rather than failing the sync."""
    known = {r[0] for r in conn.execute("SELECT id FROM accounts")}
    stamp = now()
    n = 0
    for kind in LOAN_KINDS:
        for loan in liabilities.get(kind) or []:
            if not isinstance(loan, dict) or loan.get("account_id") not in known:
                continue
            row = loan_row(kind, loan)
            row["updated_at"] = stamp
            cols = list(row)
            conn.execute(
                "INSERT INTO loans ({}) VALUES ({}) ON CONFLICT(account_id) DO UPDATE SET {}".format(
                    ", ".join(cols), ",".join("?" * len(cols)),
                    ", ".join("{0}=excluded.{0}".format(c) for c in cols if c != "account_id")),
                [row[c] for c in cols])
            keep_interest(conn, loan, today or date.today())
            n += 1
    return n


# ── Investments ───────────────────────────────────────────────────────────────

def upsert_securities(conn: sqlite3.Connection, securities: Iterable[Dict[str, Any]]) -> None:
    for s in securities:
        conn.execute(
            "INSERT INTO securities (id, name, ticker, type, close_price, close_price_as_of) "
            "VALUES (?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name, "
            "ticker=excluded.ticker, type=excluded.type, close_price=excluded.close_price, "
            "close_price_as_of=excluded.close_price_as_of",
            (s["security_id"], s.get("name") or "", s.get("ticker_symbol"), s.get("type"),
             s.get("close_price"), s.get("close_price_as_of")))


def upsert_holdings(conn: sqlite3.Connection, day: str, holdings: Iterable[Dict[str, Any]]) -> int:
    n = 0
    for h in holdings:
        lots = h.get("tax_lots")
        conn.execute(
            "INSERT INTO holdings (account_id, security_id, day, quantity, price, price_as_of, value, "
            "cost_basis, tax_lots) VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(account_id, security_id, day) DO UPDATE "
            "SET quantity=excluded.quantity, price=excluded.price, price_as_of=excluded.price_as_of, "
            "value=excluded.value, cost_basis=excluded.cost_basis, tax_lots=excluded.tax_lots",
            (h["account_id"], h["security_id"], day, h.get("quantity"), h.get("institution_price"),
             h.get("institution_price_as_of"), h.get("institution_value"), h.get("cost_basis"),
             json.dumps(lots) if lots else None))
        n += 1
    return n


def close_out(conn: sqlite3.Connection, account_id: str, day: str) -> int:
    """An account that holds nothing on `day` (everything sold): what it held on its last day read, at
    zero, so its latest holdings are today's and not that stale position (review, Nov 15, F26). Nothing
    when it already has rows for the day."""
    if conn.execute("SELECT 1 FROM holdings WHERE account_id = ? AND day = ?", (account_id, day)).fetchone():
        return 0
    return conn.execute(
        "INSERT INTO holdings (account_id, security_id, day, quantity, price, value, cost_basis) "
        "SELECT account_id, security_id, ?, 0, price, 0, 0 FROM holdings WHERE account_id = ? AND day = "
        "(SELECT MAX(day) FROM holdings WHERE account_id = ? AND day < ?) AND COALESCE(quantity, 1) != 0",
        (day, account_id, account_id, day)).rowcount


def _traded_on(a: Dict[str, Any]) -> Optional[str]:
    """The New York day of Plaid's `transaction_datetime`, or None. Midnight
    exactly is a day with no time, kept as written. One after the posting date
    or weeks before it is not a trade date."""
    try:
        moment = datetime.fromisoformat(str(a.get("transaction_datetime") or "").replace("Z", "+00:00"))
        posted = date.fromisoformat(a.get("date") or "")
    except ValueError:
        return None
    if moment.tzinfo and moment.time() != datetime.min.time():
        moment = moment.astimezone(ZoneInfo("America/New_York"))
    return moment.date().isoformat() if 0 <= (posted - moment.date()).days <= 14 else None


def upsert_activity(conn: sqlite3.Connection, activity: Iterable[Dict[str, Any]]) -> int:
    n = 0
    for a in activity:
        conn.execute(
            "INSERT INTO investment_activity (id, account_id, security_id, date, name, type, subtype, "
            "quantity, amount, price, fees, traded_on) VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE "
            "SET date=excluded.date, name=excluded.name, type=excluded.type, subtype=excluded.subtype, "
            "quantity=excluded.quantity, amount=excluded.amount, price=excluded.price, fees=excluded.fees, "
            "traded_on=COALESCE(excluded.traded_on, traded_on)",
            (a["investment_transaction_id"], a["account_id"], a.get("security_id"), a.get("date") or "",
             a.get("name") or "", a.get("type") or "", a.get("subtype") or "", a.get("quantity"),
             a.get("amount"), a.get("price"), a.get("fees"), _traded_on(a)))
        n += 1
    return n


def drop_canceled_activity(conn: sqlite3.Connection, activity: List[Dict[str, Any]], start: str, end: str) -> int:
    """After every page of `activity` between two days was read: what is here in those days and no longer in
    the answer was canceled at the brokerage (or came under an earlier sign-in's ids), and left a sale that
    never happened. Per account, from the first day the answer has for it, so a brokerage that goes back
    less far than what is kept, or an account it left out, loses nothing."""
    ids: Dict[str, set] = {}
    first: Dict[str, str] = {}
    for a in activity:
        account, day = a["account_id"], a.get("date") or ""
        ids.setdefault(account, set()).add(a["investment_transaction_id"])
        first[account] = min(first.get(account, day), day)
    n = 0
    for account, kept in ids.items():
        gone = [r[0] for r in conn.execute("SELECT id FROM investment_activity WHERE account_id = ? AND date BETWEEN ? AND ?",
                                           (account, max(start, first[account]), end)) if r[0] not in kept]
        conn.executemany("DELETE FROM investment_activity WHERE id = ?", [(i,) for i in gone])
        n += len(gone)
    return n


def transaction(conn: sqlite3.Connection, tx_id: str) -> Optional[sqlite3.Row]:
    return conn.execute(
        "SELECT t.*, a.name AS account_name, a.mask AS account_mask, a.role AS account_role, "
        "a.joint AS account_joint, a.owner AS account_owner, c.name AS category_name, " + NAME_COLUMNS + ", "
        # Split into lines (roadmap X6): the sheet shows them in place of its category.
        "EXISTS (SELECT 1 FROM splits sp WHERE sp.transaction_id = t.id) AS split "
        "FROM transactions t JOIN accounts a ON a.id = t.account_id LEFT JOIN categories c ON c.id = t.category "
        "WHERE t.id = ?", (tx_id,)).fetchone()


def shop_rename(conn: sqlite3.Connection, key: str) -> Optional[str]:
    """The name you gave a shop, if any (migration 018)."""
    if not key:
        return None
    row = conn.execute("SELECT name FROM shop_names WHERE merchant_key = ?", (key,)).fetchone()
    return row[0] if row else None


def shop_key(conn: sqlite3.Connection, key: Optional[str]) -> Optional[str]:
    """The key a shop counts as: the one it is merged into, else its own."""
    if not key:
        return key
    try:
        return conn.execute("SELECT " + shop_key_sql("?"), (key, key)).fetchone()[0]
    except sqlite3.OperationalError:
        return key           # a database from before migration 023: nothing is merged


def shop_group(conn: sqlite3.Connection, key: str) -> List[str]:
    """Every key that counts as `key`'s shop: its own, then those merged into it."""
    if not key:
        return []
    try:
        return [key] + [r[0] for r in conn.execute(
            "SELECT m.merchant_key FROM shop_merges m WHERE m.into_key = ? AND m.merchant_key NOT IN {0} "
            "AND m.into_key NOT IN {0} ORDER BY m.merchant_key".format(PRIVATE_KEYS), (key,))]
    except sqlite3.OperationalError:
        return [key]         # before migration 023


def shop_shown_name(conn: sqlite3.Connection, key: str) -> Optional[str]:
    """A shop's name of yours as every purchase from it reads it, merges
    included (SHOP_RENAME for one key): for its recurring payments."""
    if not key:
        return None
    try:
        return conn.execute("SELECT COALESCE((SELECT sn.name FROM shop_names sn WHERE sn.merchant_key = {0}), "
                            "(SELECT NULLIF(m.name, '') {1}))".format(shop_key_sql("?"), merged_sql("?")),
                            (key, key, key)).fetchone()[0]
    except sqlite3.OperationalError:
        return shop_rename(conn, key)      # before migration 023
