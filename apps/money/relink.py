"""One bank account, however many times it is connected (migration 045).

**Connected again.** Plaid gives a new sign-in at a bank new account and transaction ids, and never
says they are the old ones, so a bank disconnected and connected again brought its whole history in a
second time. Here the old connection takes the new sign-in: its row, accounts and purchases keep their
own ids, so categories, notes, tags, splits, privacy, plans, rules, goals, balances and every Undo still
point at them, and Plaid's new ids are kept beside ours (`plaid_accounts`, `plaid_transactions`). `Ids`
turns Plaid's into ours where its answers come in; nothing past sync.py sees Plaid's.

  * `plan` decides, for a sign-in's bank and accounts: new, already connected, the old connection come
    back, or a question for the person. Only ever about connections of the person who is signing in.
  * `adopt` does it, in one transaction with everything it touches.
  * `settle` matches what the bank re-sends, as it arrives, for as long as one of ours has not come back:
    Plaid calls the history complete with only the last 30 days in (its Sandbox, Jan 1, 2027), and sends
    the rest later. A purchase is ours when the account, day, amount and name agree. One that only might
    be ours is **held**: it counts nowhere, ours stays, and the person says which it is (`answer`). So
    nothing counts twice, and nothing is merged on a guess.

**At Plaid.** A sign-in is written down (`plaid_ending`) the moment Plaid hands it over, and crossed off
in the transaction that stores the bank. If anything fails between, it is ended at Plaid, and if that
fails too it is tried again with every sync: a connection nobody recorded would bill and be unreachable.
A disconnected one waits in the same table until Plaid says it is gone.

**One account linked by both people.** The second is a copy (`accounts.duplicate_of`): its purchases are
kept as copies, in no total for either, and its balance isn't counted. Marked only when it is certain
(`_certain`), and only on an account new since migration 045; ones from before are suggested to the
owner in Settings. If the first is disconnected, the copy counts from where the first stopped.

`python -m apps.money.relink` says what in the database looks doubled or misfiled, by counts, and
changes nothing.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

from apps.money import db, plaid, store, vault

log = logging.getLogger("money.relink")

# How long a sign-in may wait for its question to be answered before it is ended at Plaid: longer than
# the 30 minutes its public token lasts.
LINKING_MINUTES = 40
# A charge ours had as pending that the bank doesn't list never posted. It goes once the bank has sent the
# days around it and calls that complete, or after the first of these; after the second in any case.
SETTLED_AFTER_DAYS = 3
GONE_AFTER_DAYS = 14
NEAR_DAYS = 5
PENDING_DAYS = 10
PORTAL = "my.plaid.com"


# ── Plaid's ids and ours ──────────────────────────────────────────────────────

class Ids:
    """Plaid's answers with our ids in them."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._accounts = {r[0]: r[1] for r in conn.execute("SELECT plaid_id, account_id FROM plaid_accounts")}

    def rows(self, rows: Optional[Iterable[Dict[str, Any]]]) -> List[Dict[str, Any]]:
        """Anything Plaid keys by `account_id`: accounts, statements, loans, holdings, activity."""
        return [dict(r, account_id=self._accounts[r["account_id"]]) if r.get("account_id") in self._accounts else r
                for r in rows or []]

    def transactions(self, rows: Optional[Iterable[Dict[str, Any]]]) -> List[Dict[str, Any]]:
        out = []
        for r in self.rows(rows):
            r = dict(r)
            for key in ("transaction_id", "pending_transaction_id"):
                if r.get(key):
                    r[key] = self._transaction(r[key])
            out.append(r)
        return out

    def _transaction(self, plaid_id: str) -> str:
        row = self._conn.execute("SELECT transaction_id FROM plaid_transactions WHERE plaid_id = ?",
                                 (plaid_id,)).fetchone()
        return row[0] if row else plaid_id


# ── Is it the same account ────────────────────────────────────────────────────

def _words(value: Any) -> str:
    return " ".join(str(value or "").split()).lower()


def _get(row: Any, key: str) -> Any:
    try:
        return row[key]
    except (IndexError, KeyError):
        return None


def _alike(ours: Any, theirs: Dict[str, Any]) -> str:
    """'same', 'near' (worth asking) or ''. `theirs` as Plaid or Link describes an account; a type Link
    didn't send is not held against it, since the full account is read before anything is stored."""
    a, b = _get(ours, "persistent_id"), theirs.get("persistent_account_id")
    if a and b:
        return "same" if a == b else ""
    mask, other = str(ours["mask"] or ""), str(theirs.get("mask") or "")
    typed = all(not theirs.get(k) or not ours[k] or _words(theirs[k]) == _words(ours[k]) for k in ("type", "subtype"))
    named = bool({_words(ours["name"]), _words(ours["official_name"])} - {""}
                 & {_words(theirs.get("name")), _words(theirs.get("official_name"))})
    if mask and mask == other:
        return "same" if typed and named else "near" if typed or named else ""
    # A card sent again has a new number; a bank may give none.
    return "near" if typed and named else ""


@dataclass
class Match:
    pairs: Dict[str, str] = field(default_factory=dict)    # Plaid's account id -> ours
    near: Dict[str, str] = field(default_factory=dict)
    unclear: bool = False                                  # two could be the one


def _key(theirs: Dict[str, Any], at: int) -> str:
    return str(theirs.get("account_id") or theirs.get("id") or "#{}".format(at))


def match_accounts(ours: List[Any], theirs: List[Dict[str, Any]]) -> Match:
    out = Match()
    left, new = list(ours), {_key(t, i): t for i, t in enumerate(theirs)}
    for how, found in (("same", out.pairs), ("near", out.near)):
        likes = {k: [o["id"] for o in left if _alike(o, t) == how] for k, t in new.items()}
        wanted = Counter(o for ids in likes.values() for o in ids)
        for k, ids in likes.items():
            if len(ids) == 1 and wanted[ids[0]] == 1:
                found[k] = ids[0]
            elif ids:
                out.unclear = True
        left = [o for o in left if o["id"] not in found.values()]
        new = {k: t for k, t in new.items() if k not in found}
    return out


# ── What a sign-in is ─────────────────────────────────────────────────────────

@dataclass
class Plan:
    action: str                                            # 'new', 'live', 'adopt', 'ask' or 'refuse'
    login: Any = None
    pairs: Dict[str, str] = field(default_factory=dict)
    message: str = ""
    options: List[Dict[str, Any]] = field(default_factory=list)


def opens(login: Any) -> bool:
    try:
        vault.open_(login["token"], login["item_id"])
    except vault.VaultError:
        return False
    return True


def _bank(institution: Dict[str, Any]) -> Tuple[str, str]:
    return (str(institution.get("institution_id") or institution.get("id") or ""), _words(institution.get("name")))


def _at_bank(login: Any, bank: Tuple[str, str]) -> bool:
    return bool(bank[0] and login["institution_id"] == bank[0]) or \
        bool(bank[1] and _words(login["institution_name"]) == bank[1])


def at_this_bank(conn: sqlite3.Connection, institution: Dict[str, Any], owner: str, item_id: str = "") -> List[Any]:
    """The person's own other connections at a bank, ended ones too."""
    bank = _bank(institution)
    return [l for l in conn.execute("SELECT * FROM logins WHERE source != 'coinbase' AND COALESCE(owner, 'me') = ? "
                                    "AND item_id != ? ORDER BY id", (owner, item_id)) if _at_bank(l, bank)]


def _option(conn: sqlite3.Connection, login: Any) -> Dict[str, Any]:
    seen = conn.execute("SELECT COUNT(*) AS n, MAX(t.date) AS last FROM transactions t JOIN accounts a "
                        "ON a.id = t.account_id WHERE a.login_id = ? AND t.removed = 0", (login["id"],)).fetchone()
    return {"login_id": login["id"], "name": login["institution_name"] or "This bank",
            "accounts": [{"name": a["name"], "mask": a["mask"]} for a in conn.execute(
                "SELECT name, mask FROM accounts WHERE login_id = ? ORDER BY name", (login["id"],))],
            "purchases": seen["n"], "last": seen["last"]}


def plan(conn: sqlite3.Connection, institution: Dict[str, Any], accounts: List[Dict[str, Any]], owner: str,
         item_id: str = "", choice: Any = None) -> Plan:
    """What a sign-in to `institution` sharing `accounts` is. `choice`: the person's answer to 'ask', a
    connection's id or "new"."""
    accounts = [a for a in accounts or [] if isinstance(a, dict)]
    bank = _bank(institution)
    gone: List[Tuple[Any, Match]] = []
    for login in at_this_bank(conn, institution, owner, item_id):
        m = match_accounts(conn.execute("SELECT * FROM accounts WHERE login_id = ? ORDER BY rowid",
                                        (login["id"],)).fetchall(), accounts)
        if login["status"] != "removed" and opens(login):
            if m.pairs:
                return Plan("live", login)
        elif m.pairs or m.near or m.unclear:
            gone.append((login, m))
    if not gone or choice == "new":
        return Plan("new")
    if choice is not None:
        found = next(((l, m) for l, m in gone if str(l["id"]) == str(choice)), None)
        if found is None:
            return Plan("refuse", message="That connection isn't one of this bank's. Nothing was connected.")
        login, m = found
        if m.unclear or not (m.pairs or m.near):
            return Plan("refuse", message="Two accounts at this bank look alike, so Money can't tell which is which, "
                        "and joining the wrong two would mix their purchases. Nothing was connected. Share one of "
                        "them at a time, or connect it as a separate bank.")
        return Plan("adopt", login, dict(m.pairs, **m.near))
    if len(gone) == 1 and gone[0][1].pairs and not gone[0][1].near and not gone[0][1].unclear \
            and bank[0] and gone[0][0]["institution_id"] == bank[0]:
        return Plan("adopt", gone[0][0], gone[0][1].pairs)
    return Plan("ask", options=[_option(conn, l) for l, _m in gone],
                message="This looks like a bank you connected before, but Money can't be sure. Carrying on keeps "
                        "one history. As a separate bank, anything already here counts twice.")


# ── A sign-in, written down before anything can fail ──────────────────────────

def record(conn: sqlite3.Connection, got: Dict[str, str], institution: Dict[str, Any], owner: str) -> None:
    """A sign-in Plaid has just handed over. Commits."""
    conn.execute("INSERT INTO plaid_ending (item_id, token, institution_name, owner, why, added_at) "
                 "VALUES (?,?,?,?,'linking',?) ON CONFLICT(item_id) DO UPDATE SET token = excluded.token, "
                 "added_at = excluded.added_at",
                 (got["item_id"], vault.seal(got["access_token"], got["item_id"]), institution.get("name") or "",
                  owner, store.now()))
    conn.commit()


def stored(conn: sqlite3.Connection, item_id: str) -> None:
    """The sign-in is a bank's now: nothing to end. In the transaction that stores it."""
    conn.execute("DELETE FROM plaid_ending WHERE item_id = ?", (item_id,))


def end_item(conn: sqlite3.Connection, client: Any, row: Any) -> str:
    """End one connection at Plaid: 'ended', 'later' (tried again with every sync) or 'unreadable' (its
    token won't open, so only the person can, at Plaid). Commits; holds no lock while Plaid answers."""
    try:
        token = vault.open_(row["token"], row["item_id"])
    except vault.VaultError:
        conn.execute("UPDATE plaid_ending SET unreadable = 1 WHERE item_id = ?", (row["item_id"],))
        conn.commit()
        return "unreadable"
    try:
        if client is None:
            return "later"
        client.remove(token)
    except plaid.PlaidError as exc:
        if exc.code != "ITEM_NOT_FOUND":
            conn.execute("UPDATE plaid_ending SET why = 'ended', unreadable = 0 WHERE item_id = ?", (row["item_id"],))
            conn.commit()
            log.warning("money: Plaid has not ended a connection yet (%s)", exc.code)
            return "later"
    conn.execute("DELETE FROM plaid_ending WHERE item_id = ?", (row["item_id"],))
    conn.commit()
    return "ended"


def end(conn: sqlite3.Connection, client: Any, item_id: str) -> str:
    row = conn.execute("SELECT * FROM plaid_ending WHERE item_id = ?", (item_id,)).fetchone()
    return end_item(conn, client, row) if row is not None else "ended"


def end_waiting(conn: sqlite3.Connection, client: Any) -> int:
    """Every connection still to be ended at Plaid, tried again (sync.run_all). One being connected right
    now is left alone until its question could no longer be answered."""
    before = (datetime.now(timezone.utc) - timedelta(minutes=LINKING_MINUTES)).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = conn.execute("SELECT * FROM plaid_ending WHERE why = 'ended' OR added_at < ? ORDER BY id",
                        (before,)).fetchall()
    return sum(end_item(conn, client, r) == "ended" for r in rows)


def ending(conn: sqlite3.Connection, partner: bool) -> List[Dict[str, Any]]:
    """What Settings says of connections Plaid still has: hers to her, all of them to him."""
    return [{"id": r["id"], "name": r["institution_name"] or "A bank", "unreadable": bool(r["unreadable"])}
            for r in conn.execute("SELECT * FROM plaid_ending WHERE why = 'ended' ORDER BY id")
            if not partner or r["owner"] == "partner"]


def disconnect(conn: sqlite3.Connection, client: Any, login: Any) -> str:
    """Stop using a connection, and have Plaid end it: as `end_item`. Its token goes to the table of ones
    to end in the same transaction, so it is never lost while Plaid still has the connection. Commits."""
    if login["status"] == "removed":
        return "ended"
    conn.execute("INSERT INTO plaid_ending (item_id, token, institution_name, owner, why, added_at) "
                 "VALUES (?,?,?,?,'ended',?) ON CONFLICT(item_id) DO UPDATE SET why = 'ended', token = excluded.token",
                 (login["item_id"], login["token"], login["institution_name"], login["owner"] or "me", store.now()))
    conn.execute("UPDATE logins SET status = 'removed', token = X'' WHERE id = ?", (login["id"],))
    forget(conn, login["id"])
    copies_count_again(conn, login["id"])
    conn.commit()
    return end(conn, client, login["item_id"])


def forget(conn: sqlite3.Connection, login_id: int) -> None:
    """Stop matching a connection's history. What was held stays out, as the ones it might be are here."""
    conn.execute("DELETE FROM relink_waiting WHERE login_id = ?", (login_id,))
    conn.execute("DELETE FROM relink_held WHERE login_id = ?", (login_id,))


# ── The old connection takes the new sign-in ──────────────────────────────────

def adopt(conn: sqlite3.Connection, found: Plan, got: Dict[str, str], institution: Dict[str, Any], kind: str,
          accounts: List[Dict[str, Any]]) -> int:
    """`found.login` carries on under a new sign-in. The caller holds the transaction and commits."""
    login = found.login
    lid = login["id"]
    stamp = store.now()
    if login["status"] != "removed" and login["token"]:
        # Its token won't open (`plan`), so Plaid can't be told to end the sign-in it replaces.
        conn.execute("INSERT INTO plaid_ending (item_id, token, institution_name, owner, why, added_at, unreadable) "
                     "VALUES (?,?,?,?,'ended',?,1) ON CONFLICT(item_id) DO NOTHING",
                     (login["item_id"], login["token"], login["institution_name"], login["owner"] or "me", stamp))
    # The new sign-in has its own consent and its own place in the bank's changes: from the beginning.
    conn.execute("UPDATE logins SET item_id = ?, token = ?, kind = ?, institution_id = ?, institution_name = ?, "
                 "cursor = '', status = 'ok', status_detail = '', consent_expires = NULL, read_at = NULL, "
                 "investments = 0, "
                 "relinked = ? WHERE id = ?",
                 (got["item_id"], vault.seal(got["access_token"], got["item_id"]), kind,
                  _bank(institution)[0] or login["institution_id"], institution.get("name") or login["institution_name"],
                  json.dumps({"at": stamp, "matched": 0, "done": False}), lid))
    forget(conn, lid)
    ours = sorted(set(found.pairs.values()))
    marks = ",".join("?" * len(ours))
    conn.execute("DELETE FROM plaid_accounts WHERE account_id IN ({})".format(marks), ours)
    conn.executemany("INSERT INTO plaid_accounts (plaid_id, account_id) VALUES (?, ?)",
                     [(p, o) for p, o in found.pairs.items() if p != o])
    conn.execute("INSERT INTO relink_waiting (transaction_id, login_id) SELECT id, ? FROM transactions "
                 "WHERE account_id IN ({}) AND (removed = 0 OR copy = 1)".format(marks), [lid] + ours)
    # As after Choose accounts (sync.choose_accounts): one not shared this time is put away, one back is shown.
    conn.execute("UPDATE accounts SET hidden = 0, unshared_at = NULL WHERE id IN ({}) AND unshared_at IS NOT NULL"
                 .format(marks), ours)
    conn.execute("UPDATE accounts SET hidden = 1, unshared_at = ? WHERE login_id = ? AND id NOT IN ({}) "
                 "AND unshared_at IS NULL AND hidden = 0".format(marks), [stamp, lid] + ours)
    # The other person may have linked it meanwhile: looked at again as it syncs.
    conn.execute("UPDATE accounts SET duplicate_settled = 0 WHERE duplicate_of IS NULL AND id IN ({})".format(marks), ours)
    store.upsert_accounts(conn, lid, Ids(conn).rows(accounts))
    stored(conn, got["item_id"])
    return lid


# ── Matching what the bank sends again ────────────────────────────────────────

def _cents(amount: Any) -> int:
    return int(round(float(amount or 0) * 100))


def _apart(a: Any, b: Any) -> int:
    try:
        return (date.fromisoformat(str(b)[:10]) - date.fromisoformat(str(a)[:10])).days
    except ValueError:
        return 10 ** 6


def _named(ours: Any, theirs: Dict[str, Any]) -> bool:
    if _words(ours["name"]) and _words(ours["name"]) == _words(theirs.get("name")):
        return True
    return bool(ours["merchant_key"]) and ours["merchant_key"] == store.merchant_key(theirs)


def _made(o: Any) -> Optional[str]:
    """The day ours was made, when that is known: a pending charge is dated the day it was made."""
    return o["authorized_date"] or (o["date"] if o["pending"] else None)


def _same_day_made(o: Any, t: Dict[str, Any]) -> bool:
    return bool(t.get("authorized_date")) and t["authorized_date"] == _made(o)


def _posted_since(o: Any, t: Dict[str, Any]) -> bool:
    """The same purchase posted on another day: the day it was made says so. Without that day a charge ours
    had as pending could be the next one at the same shop, so it is asked about."""
    return _cents(o["amount"]) == _cents(t.get("amount")) and _named(o, t) and _same_day_made(o, t)


def _near(o: Any, t: Dict[str, Any]) -> bool:
    """Too alike to count both, not alike enough to join."""
    ours, theirs, days = _cents(o["amount"]), _cents(t.get("amount")), _apart(o["date"], t.get("date"))
    if ours == theirs and abs(days) <= NEAR_DAYS:
        return True
    close = ours * theirs > 0 and abs(ours - theirs) <= 0.5 * abs(ours)     # a tip, a corrected amount
    return (close or ours == theirs) and _named(o, t) and (
        abs(days) <= 1 or (bool(o["pending"]) and 0 <= days <= PENDING_DAYS))


def _nearest(ours: Iterable[Any], t: Dict[str, Any], refused: Iterable[str] = ()) -> List[Any]:
    """Those of ours a purchase might be, the likeliest first, less the ones the person said it is not."""
    return sorted((o for o in ours if o["account_id"] == t["account_id"] and o["id"] not in refused and _near(o, t)),
                  key=lambda o: (not _named(o, t), not _same_day_made(o, t), abs(_apart(o["date"], t.get("date")))))


def _waiting(conn: sqlite3.Connection, login_id: int) -> List[Any]:
    return conn.execute("SELECT t.* FROM relink_waiting w JOIN transactions t ON t.id = w.transaction_id "
                        "WHERE w.login_id = ? AND (t.removed = 0 OR t.copy = 1) ORDER BY t.date, t.rowid",
                        (login_id,)).fetchall()


def _let_go(conn: sqlite3.Connection, login: Any) -> None:
    """One of ours still pending that the bank no longer lists never posted, and goes, unless a question is
    about it or the bank has not sent its days yet. Anything else it hasn't sent keeps waiting: it comes
    later, or is older than the bank goes back, and then it waits for good and costs nothing."""
    state = _state(login)
    sent, days = state.get("from") or {}, _apart(state.get("at") or store.now(), store.now())
    if not sent or not (state.get("complete") or days >= SETTLED_AFTER_DAYS):
        return
    asks = [(json.loads(r["payload"]), json.loads(r["refused"])) for r in conn.execute(
        "SELECT payload, refused FROM relink_held WHERE login_id = ?", (login["id"],))]
    gone = [o["id"] for o in _waiting(conn, login["id"])
            if o["pending"] and (o["date"] > sent.get(o["account_id"], "9999") or days >= GONE_AFTER_DAYS)
            and not any(_nearest([o], t, no) for t, no in asks)]
    conn.executemany("UPDATE transactions SET removed = 1, copy = 0, updated_at = ? WHERE id = ?",
                     [(store.now(), i) for i in gone])
    conn.executemany("DELETE FROM relink_waiting WHERE transaction_id = ?", [(i,) for i in gone])


def _state(login: Any) -> Dict[str, Any]:
    try:
        return json.loads(_get(login, "relinked") or "{}")
    except ValueError:
        return {}


def _take(conn: sqlite3.Connection, tx_id: str, theirs: Dict[str, Any]) -> Dict[str, Any]:
    """Ours, as the bank names it now: the row the store refreshes, its decisions untouched."""
    conn.execute("INSERT OR REPLACE INTO plaid_transactions (plaid_id, transaction_id) VALUES (?, ?)",
                 (theirs["transaction_id"], tx_id))
    conn.execute("DELETE FROM relink_waiting WHERE transaction_id = ?", (tx_id,))
    return dict(theirs, transaction_id=tx_id)


def settle(conn: sqlite3.Connection, login: Any, added: List[Dict[str, Any]], modified: List[Dict[str, Any]],
           removed: List[Dict[str, Any]], status: str = "") -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]],
                                                                     List[Dict[str, Any]]]:
    """A sync's rows (our ids in them) for a bank connected again: (added, modified, ours found again).
    Those that may or may not be one of ours are held back. Any other bank's pass straight through."""
    state, active = _state(login), matching(login)
    held = {r["plaid_id"]: r for r in conn.execute("SELECT * FROM relink_held WHERE login_id = ?", (login["id"],))}
    if not active and not held:
        return added, modified, []
    for r in removed:
        if held.pop(r.get("transaction_id"), None) is not None:
            conn.execute("DELETE FROM relink_held WHERE plaid_id = ?", (r["transaction_id"],))

    def here(tx_id: Any) -> bool:
        return bool(tx_id) and conn.execute("SELECT 1 FROM transactions WHERE id = ?", (tx_id,)).fetchone() is not None

    adopted = {r[0] for r in conn.execute("SELECT DISTINCT t.account_id FROM relink_waiting w JOIN transactions t "
                                          "ON t.id = w.transaction_id WHERE w.login_id = ?", (login["id"],))}
    asks: Dict[str, Dict[str, Any]] = {k: json.loads(r["payload"]) for k, r in held.items()} if active else {}
    plain: Tuple[List[Dict[str, Any]], List[Dict[str, Any]]] = ([], [])
    for at, rows in enumerate((added, modified)):
        for t in rows:
            tx_id = t["transaction_id"]
            if tx_id in held and not active:
                conn.execute("UPDATE relink_held SET payload = ? WHERE plaid_id = ?", (json.dumps(t), tx_id))
            elif active and not here(tx_id) and not here(t.get("pending_transaction_id")) \
                    and (t["account_id"] in adopted or tx_id in held):
                asks[tx_id] = t
            else:
                plain[at].append(t)
    if not active:
        return plain[0], plain[1], []

    waiting: Dict[str, Dict[str, Any]] = {}
    by_day: Dict[Tuple[str, str, int], List[Any]] = {}
    for o in _waiting(conn, login["id"]):
        waiting.setdefault(o["account_id"], {})[o["id"]] = o
        by_day.setdefault((o["account_id"], o["date"], _cents(o["amount"])), []).append(o)
    claimed: List[Dict[str, Any]] = []

    def claim(tx_id: str, ours: Any) -> None:
        del waiting[ours["account_id"]][ours["id"]]
        claimed.append(_take(conn, ours["id"], asks.pop(tx_id)))

    # Same day, same amount, same name: two alike in all of it are two of ours, in either order.
    # One of ours still pending is dated the day it was made, not posted: that day has to agree.
    exact = (lambda o, t: _named(o, t) and _same_day_made(o, t),
             lambda o, t: _words(o["name"]) == _words(t.get("name")) and not o["pending"],
             lambda o, t: _named(o, t) and not o["pending"])
    for says in exact:
        for tx_id, t in list(asks.items()):
            ours = next((o for o in by_day.get((t["account_id"], t.get("date") or "", _cents(t.get("amount"))), [])
                         if o["id"] in waiting[o["account_id"]] and says(o, t)), None)
            if ours is not None:
                claim(tx_id, ours)
    # Posted since, or posted a day apart: only when it can be no other.
    likes = {k: [o["id"] for o in waiting.get(t["account_id"], {}).values() if _posted_since(o, t)]
             for k, t in asks.items()}
    wanted = Counter(i for ids in likes.values() for i in ids)
    for tx_id, ids in likes.items():
        if len(ids) == 1 and wanted[ids[0]] == 1:
            claim(tx_id, waiting[asks[tx_id]["account_id"]][ids[0]])

    conn.execute("DELETE FROM relink_held WHERE login_id = ?", (login["id"],))
    for tx_id, t in asks.items():
        refused = held[tx_id]["refused"] if tx_id in held else "[]"
        near = _nearest(waiting.get(t["account_id"], {}).values(), t, json.loads(refused))
        if near:
            conn.execute("INSERT INTO relink_held (plaid_id, login_id, transaction_id, payload, refused) "
                         "VALUES (?,?,?,?,?)", (tx_id, login["id"], near[0]["id"], json.dumps(t), refused))
        else:
            plain[0].append(t)
    state["matched"] = int(state.get("matched") or 0) + len(claimed)
    sent = state.setdefault("from", {})
    for t in added:
        if t.get("date"):
            sent[t["account_id"]] = min(t["date"], sent.get(t["account_id"], t["date"]))
    state["complete"] = bool(state.get("complete")) or status == "HISTORICAL_UPDATE_COMPLETE"
    _let_go(conn, {"id": login["id"], "relinked": json.dumps(state)})
    # Done when each of ours is found, never because Plaid says so: what comes after that is new.
    state["done"] = conn.execute("SELECT 1 FROM relink_waiting WHERE login_id = ?", (login["id"],)).fetchone() is None
    conn.execute("UPDATE logins SET relinked = ? WHERE id = ?", (json.dumps(state), login["id"]))
    return plain[0], plain[1], claimed


def matching(login: Any) -> bool:
    """Whether a bank connected again may still send purchases that are here already."""
    state = _state(login)
    return bool(state) and not state.get("done")


def hide_alike(conn: sqlite3.Connection, login: Any, ids: Iterable[str]) -> None:
    """A purchase newly here while a bank connected again re-sends its history that could be one kept
    private, but wasn't matched to it, is private as it lands: it would name the shop beside the line
    that hides it. Not one made since: that is no part of the history."""
    at = _state(login).get("at") or store.now()
    for tx_id in ids:
        t = conn.execute("SELECT * FROM transactions WHERE id = ?", (tx_id,)).fetchone()
        if t is None or t["private"] or _apart(at, t["date"]) > NEAR_DAYS:
            continue
        like = conn.execute(
            "SELECT * FROM transactions WHERE account_id = ? AND id != ? AND private = 1 AND (removed = 0 OR copy = 1) "
            "AND ABS(julianday(date) - julianday(?)) <= ? AND (ABS(amount - ?) < 0.005 OR (merchant_key = ? "
            "AND merchant_key != '' AND id IN (SELECT transaction_id FROM relink_waiting UNION SELECT transaction_id "
            "FROM relink_held))) LIMIT 1", (t["account_id"], tx_id, t["date"], NEAR_DAYS, t["amount"],
                                            t["merchant_key"])).fetchone()
        if like is not None:
            conn.execute("UPDATE transactions SET private = 1, private_label = ?, private_until = ?, private_source = ? "
                         "WHERE id = ?", (like["private_label"], like["private_until"], like["private_source"], tx_id))


def questions(conn: sqlite3.Connection, login_id: int) -> List[Dict[str, Any]]:
    """The purchases a bank connected again sent that may be ones already here, each beside the one it
    might be. One that might be a private purchase shows neither shop."""
    from apps.money import privacy

    out = []
    for r in conn.execute("SELECT * FROM relink_held WHERE login_id = ? ORDER BY id", (login_id,)).fetchall():
        ours, theirs = privacy.show(store.transaction(conn, r["transaction_id"])), json.loads(r["payload"])
        name = ours["name"] if ours["private"] else theirs.get("merchant_name") or theirs.get("name") or ""
        out.append({"id": r["id"], "date": theirs.get("date"), "amount": theirs.get("amount"), "name": name,
                    "ours": {"date": ours["date"], "amount": ours["amount"],
                             "name": ours.get("shown_name") or ours["name"], "private": ours["private"]}})
    return out


def answer(conn: sqlite3.Connection, login_id: int, held_id: int, same: bool) -> None:
    """The person's word on one of `questions`: it is the one already here, or it isn't, and then the next
    one it might be is asked about, or it is a purchase of its own."""
    from apps.money import sorting

    row = conn.execute("SELECT * FROM relink_held WHERE id = ? AND login_id = ?", (held_id, login_id)).fetchone()
    if row is None:
        raise LookupError("that purchase has been answered already")
    login = conn.execute("SELECT * FROM logins WHERE id = ?", (login_id,)).fetchone()
    theirs, refused = json.loads(row["payload"]), json.loads(row["refused"])
    if same:
        before = sorting.shop_keys(conn, [row["transaction_id"]])
        conn.execute("DELETE FROM relink_held WHERE id = ?", (held_id,))
        store.upsert_transactions(conn, [_take(conn, row["transaction_id"], theirs)])
        sorting.hide_corrected(conn, before)
        # It can only be one: any other that might have been it is asked about the next, or is its own.
        again = conn.execute("SELECT * FROM relink_held WHERE transaction_id = ?", (row["transaction_id"],)).fetchall()
    else:
        conn.execute("UPDATE relink_held SET refused = ? WHERE id = ?",
                     (json.dumps(refused + [row["transaction_id"]]), held_id))
        again = conn.execute("SELECT * FROM relink_held WHERE id = ?", (held_id,)).fetchall()
    own = []
    for r in again:
        t = json.loads(r["payload"])
        near = _nearest(_waiting(conn, login_id), t, json.loads(r["refused"]))
        if near:
            conn.execute("UPDATE relink_held SET transaction_id = ? WHERE id = ?", (near[0]["id"], r["id"]))
        else:
            conn.execute("DELETE FROM relink_held WHERE id = ?", (r["id"],))
            own.append(t)
    _land(conn, login, own)
    _let_go(conn, login)


def _land(conn: sqlite3.Connection, login: Any, txs: List[Dict[str, Any]]) -> None:
    from apps.money import sorting

    new = store.upsert_transactions(conn, txs)
    hide_alike(conn, login, new)
    sorting.sort_new(conn, mark_copies(conn, login, new), claude=False)


# ── One account linked by both people ─────────────────────────────────────────

def _bought(conn: sqlite3.Connection, account_id: str) -> List[Any]:
    return conn.execute("SELECT id, date, amount, pending FROM transactions WHERE account_id = ? "
                        "AND (removed = 0 OR copy = 1) ORDER BY date, rowid", (account_id,)).fetchall()


def _day_and_amount(r: Any) -> Tuple[str, int]:
    return r["date"], _cents(r["amount"])


def _certain(conn: sqlite3.Connection, a: Any, b: Any) -> bool:
    """Whether two accounts that look the same (`_alike`) are: Plaid's own lasting id says so, or their
    purchases agree day by day, or both hold the same balance to the cent. A name and four digits alone
    could be two people's."""
    if a["persistent_id"] and b["persistent_id"]:
        return a["persistent_id"] == b["persistent_id"]
    mine, theirs = ([r for r in _bought(conn, x["id"]) if not r["pending"]] for x in (a, b))
    if mine and theirs:
        lo, hi = max(mine[0]["date"], theirs[0]["date"]), min(mine[-1]["date"], theirs[-1]["date"])
        one, two = (Counter(_day_and_amount(r) for r in rows if lo <= r["date"] <= hi) for rows in (mine, theirs))
        both, most = sum((one & two).values()), max(sum(one.values()), sum(two.values()))
        if most >= 3:
            return both >= 3 and both >= 0.8 * most
    return b["login_status"] != "removed" and a["current"] is not None and b["current"] is not None \
        and abs(float(a["current"])) >= 1 and _cents(a["current"]) == _cents(b["current"])


_WITH_LOGIN = ("SELECT a.*, a.rowid AS added, l.institution_id, l.institution_name, l.status AS login_status, "
               "COALESCE(l.owner, 'me') AS login_owner FROM accounts a JOIN logins l ON l.id = a.login_id "
               "WHERE l.source != 'coinbase' AND a.duplicate_of IS NULL ")


def _twins(conn: sqlite3.Connection, account: Any) -> List[Any]:
    """The other person's accounts that look like this one, one still connected first."""
    as_plaid = {"mask": account["mask"], "type": account["type"], "subtype": account["subtype"],
                "name": account["name"], "official_name": account["official_name"],
                "persistent_account_id": account["persistent_id"]}
    return [o for o in conn.execute(_WITH_LOGIN + "AND l.institution_id = ? AND l.institution_id != '' "
                                    "AND COALESCE(l.owner, 'me') != ? ORDER BY l.status = 'removed', a.rowid",
                                    (account["institution_id"], account["login_owner"]))
            if _alike(o, as_plaid) == "same"]


def _set_aside(conn: sqlite3.Connection, ids: Iterable[str]) -> None:
    conn.executemany("UPDATE transactions SET removed = 1, copy = 1 WHERE id = ? AND removed = 0", [(i,) for i in ids])


def _in_both(conn: sqlite3.Connection, copy_id: str, first_id: str) -> List[str]:
    """The copy's purchases that the first account has too."""
    have = Counter(_day_and_amount(r) for r in _bought(conn, first_id))
    out = []
    for r in _bought(conn, copy_id):
        if have[_day_and_amount(r)] > 0:
            have[_day_and_amount(r)] -= 1
            out.append(r["id"])
    return out


def _mark(conn: sqlite3.Connection, account: Any, first: Any) -> None:
    conn.execute("UPDATE accounts SET duplicate_of = ?, duplicate_hid = CASE hidden WHEN 0 THEN 1 ELSE 0 END, "
                 "hidden = 1 WHERE id = ?", (first["id"], account["id"]))


def mark_copies(conn: sqlite3.Connection, login: Any, new: List[str]) -> List[str]:
    """Purchases just stored for a connection, less those on an account the other person linked first:
    these are set aside before anything reads them. Returns the ones that count."""
    aside = set()
    for a in conn.execute("SELECT * FROM (" + _WITH_LOGIN + ") WHERE login_id = ? AND duplicate_settled = 0",
                          (login["id"],)).fetchall():
        first = next((o for o in _twins(conn, a) if _certain(conn, a, o)), None)
        if first is None:
            continue
        if first["login_status"] == "removed":
            # Theirs has ended: this one carries on, less what theirs already has.
            aside |= set(_in_both(conn, a["id"], first["id"])) & set(new)
        else:
            _mark(conn, a, first)
            earlier = set(_in_both(conn, a["id"], first["id"])) - set(new)
            _set_aside(conn, earlier)
    copies = {r[0] for r in conn.execute("SELECT id FROM accounts WHERE login_id = ? AND duplicate_of IS NOT NULL",
                                         (login["id"],))}
    if copies:
        aside |= {i for i in new if conn.execute("SELECT account_id FROM transactions WHERE id = ?",
                                                 (i,)).fetchone()[0] in copies}
    _set_aside(conn, aside)
    return [i for i in new if i not in aside]


def copies_count_again(conn: sqlite3.Connection, login_id: int) -> None:
    """A connection has ended whose accounts the other person linked too: theirs count from where these
    stopped. What both have stays counted once, on the account that had it first."""
    from apps.money import sorting

    for c in conn.execute("SELECT c.id, c.duplicate_of FROM accounts c JOIN accounts a ON a.id = c.duplicate_of "
                          "WHERE a.login_id = ?", (login_id,)).fetchall():
        both = set(_in_both(conn, c["id"], c["duplicate_of"]))
        last = conn.execute("SELECT MAX(date) FROM transactions WHERE account_id = ? AND removed = 0",
                            (c["duplicate_of"],)).fetchone()[0] or ""
        since = (date.fromisoformat(last) - timedelta(days=PENDING_DAYS)).isoformat() if last else ""
        fresh = [r["id"] for r in _bought(conn, c["id"]) if r["id"] not in both and r["date"] >= since]
        # Pending on both: the copy's will post, so it takes the decisions and counts.
        for old in [r for r in _bought(conn, c["duplicate_of"]) if r["pending"]]:
            twin = next((r["id"] for r in _bought(conn, c["id"]) if r["id"] in both
                         and _day_and_amount(r) == _day_and_amount(old)), None)
            if twin:
                both.discard(twin)
                store.inherit(conn, twin, old["id"])
                fresh.append(twin)
        _uncopy(conn, c["id"], fresh)
        sorting.sort_new(conn, fresh, claude=False)


def _uncopy(conn: sqlite3.Connection, account_id: str, ids: List[str]) -> None:
    conn.executemany("UPDATE transactions SET removed = 0, copy = 0 WHERE id = ? AND copy = 1", [(i,) for i in ids])
    conn.execute("UPDATE accounts SET hidden = CASE duplicate_hid WHEN 1 THEN 0 ELSE hidden END, duplicate_hid = 0, "
                 "duplicate_of = NULL WHERE id = ?", (account_id,))


def suggested(conn: sqlite3.Connection) -> Dict[str, Any]:
    """Accounts from before migration 045 that look like the other person's, by id, each with the one it
    looks like: for the owner, who decides."""
    out: Dict[str, Any] = {}
    for a in conn.execute("SELECT * FROM (" + _WITH_LOGIN + ") WHERE login_status != 'removed' "
                          "AND duplicate_settled != 2").fetchall():
        first = next((o for o in _twins(conn, a) if o["login_status"] != "removed" and o["added"] < a["added"]
                      and o["duplicate_settled"] != 2), None)
        if first is not None:
            out[a["id"]] = first
    return out


def count_once(conn: sqlite3.Connection, account_id: str) -> int:
    """The owner says a suggested account is the other one: it stops counting, and so does each of its
    purchases that the other has. Returns how many. One the other doesn't have still counts."""
    first = suggested(conn).get(account_id)
    if first is None:
        raise ValueError("Money has no other account that looks like this one")
    ids = _in_both(conn, account_id, first["id"])
    _mark(conn, {"id": account_id}, first)
    _set_aside(conn, ids)
    return len(ids)


def count_apart(conn: sqlite3.Connection, account_id: str) -> int:
    """The owner says they are two accounts: everything on it counts again, and it isn't asked again."""
    from apps.money import sorting

    ids = [r[0] for r in conn.execute("SELECT id FROM transactions WHERE account_id = ? AND copy = 1", (account_id,))]
    _uncopy(conn, account_id, ids)
    conn.execute("UPDATE accounts SET duplicate_settled = 2 WHERE id = ?", (account_id,))
    sorting.sort_new(conn, ids, claude=False)
    return len(ids)


# ── What is here already ──────────────────────────────────────────────────────

def report(conn: sqlite3.Connection) -> List[str]:
    """What looks doubled in a database from before this, by counts only. Changes nothing."""
    from apps.money import sorting

    lines = []
    for account_id, first in suggested(conn).items():
        n = len(_in_both(conn, account_id, first["id"]))
        lines.append("Linked by both people at {}: {} purchases are in twice. Settings, Accounts: Count it once."
                     .format(first["institution_name"] or "a bank", n))
    ended = conn.execute(_WITH_LOGIN + "AND l.status = 'removed' ORDER BY a.rowid").fetchall()
    for now in conn.execute(_WITH_LOGIN + "AND l.status != 'removed' ORDER BY a.rowid").fetchall():
        for old in ended:
            if old["login_owner"] == now["login_owner"] and old["institution_id"] == now["institution_id"] \
                    and _alike(old, dict(now, persistent_account_id=now["persistent_id"])) == "same":
                n = len(_in_both(conn, now["id"], old["id"]))
                if n:
                    lines.append("Connected again at {} before this fix: {} purchases are in twice. Not repaired: "
                                 "which copy holds your changes is yours to say.".format(
                                     now["institution_name"] or "a bank", n))
    refunds = sorting.misfiled_refunds(conn)
    if refunds:
        lines.append("Refunds to checking or savings filed as income: {}, ${:,.2f} in all. "
                     "`--refunds` files them as refunds.".format(len(refunds), -sum(r["amount"] for r in refunds)))
    return lines or ["Nothing looks doubled or misfiled."]


def main(args: List[str]) -> int:
    from apps.money import sorting

    conn = db.connect()
    try:
        for line in report(conn):
            print(line)
        if "--refunds" in args:
            print("Filed as refunds: {}".format(sorting.refile_refunds(conn)))
            conn.commit()
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    import sys

    raise SystemExit(main(sys.argv[1:]))
