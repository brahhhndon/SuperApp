"""Asking Plaid what changed, on a schedule (`jobs.py`) and on Refresh.

Two passes:

  * **transactions**, four times a day: `/transactions/sync` from each login's
    cursor, then sorting, then the recurring detector. The cursor is saved only
    after everything it brought is stored, so a crash mid-way re-reads the
    same changes rather than skipping them.
  * **daily**, at 5:05am: today's balance for the net worth line, card
    statements (Liabilities) and Robinhood's holdings and activity; then
    Finnhub's quote for each stock held and SPY (`market.py`), when
    `FINNHUB_API_KEY` is set.

Both ask Plaid first whether the bank is still signed in (/item/get, free), and
when Plaid last read it: that dates its balances, not when Money asked.
A login Plaid says needs signing in again is marked `reconnect`, which Needs
you shows the same day; one that no longer exists there is marked `gone`. Nothing is retried in a loop: the next scheduled run
tries again.

A Coinbase connection (`coinbase.py`) is read on both passes, without Plaid:
its balance, holdings and any wallet that changed. A Coinbase key that was
refused, or can now do more than look, is marked `reconnect` for a new key.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from apps.money import coinbase, db, market, plaid, privacy, recurring, relink, sorting, store, vault

log = logging.getLogger("money.sync")

# One sync at a time: the scheduler and a Refresh tap must not interleave on
# one cursor.
_lock = threading.Lock()

ACTIVITY_DAYS = 730


def logins(conn: sqlite3.Connection) -> List[sqlite3.Row]:
    return conn.execute("SELECT * FROM logins WHERE status != 'removed' ORDER BY id").fetchall()


def _token(login: sqlite3.Row) -> str:
    return vault.open_(login["token"], login["item_id"])


def _start(conn: sqlite3.Connection, login_id: Optional[int], job: str) -> int:
    cur = conn.execute("INSERT INTO sync_runs (login_id, job, started_at) VALUES (?, ?, ?)",
                       (login_id, job, store.now()))
    conn.commit()
    return cur.lastrowid


def _finish(conn: sqlite3.Connection, run_id: int, ok: bool, message: str = "", **counts: int) -> None:
    conn.execute("UPDATE sync_runs SET finished_at=?, ok=?, message=?, added=?, modified=?, removed=? WHERE id=?",
                 (store.now(), 1 if ok else 0, message[:500], counts.get("added", 0),
                  counts.get("modified", 0), counts.get("removed", 0), run_id))
    conn.commit()


def _failed(conn: sqlite3.Connection, login: sqlite3.Row, exc: Exception) -> str:
    gone = isinstance(exc, plaid.PlaidError) and exc.gone
    if gone:
        status, detail = "error", plaid.gone_words(login["institution_name"])
    elif isinstance(exc, plaid.PlaidError) and exc.needs_reconnect:
        status, detail = "reconnect", "{} needs you to sign in again".format(login["institution_name"] or "This bank")
    elif isinstance(exc, coinbase.CoinbaseError) and exc.needs_key:
        status, detail = "reconnect", str(exc)
    elif isinstance(exc, vault.VaultError):
        status, detail = "reconnect", str(exc)
    else:
        status, detail = "error", str(exc)
    # Not one disconnected, or connected again, while this ran: that is a different sign-in.
    conn.execute("UPDATE logins SET status=?, status_detail=?, gone=? WHERE id=? AND item_id=? AND status != 'removed'",
                 (status, detail[:300], 1 if gone else 0, login["id"], login["item_id"]))
    conn.commit()
    return detail


def _for_the_run(detail: str, exc: Exception) -> str:
    """What the run's row keeps: the words, with Plaid's reference where the words left it out."""
    reference = getattr(exc, "reference", "")
    return detail if not reference or reference in detail else detail + plaid.referred(reference)


def _lost(exc: plaid.PlaidError) -> bool:
    """Plaid no longer reads this bank: signed out there, or the connection is gone."""
    return exc.needs_reconnect or exc.gone


def _read_for(answer: Dict[str, Any], product: str) -> Optional[str]:
    """`store.upsert_accounts`' `read_at` from /item/get's answer, `{}` when it could not be asked."""
    return plaid.last_read(answer, product) if answer else store.UNKNOWN


def _note_read(conn: sqlite3.Connection, login: sqlite3.Row, answer: Dict[str, Any]) -> None:
    """When the bank was last read, on its login: a brokerage's by its holdings."""
    if answer:
        conn.execute("UPDATE logins SET read_at=? WHERE id=? AND item_id=?",
                     (plaid.last_read(answer, "investments" if login["kind"] == "investments" else "transactions"),
                      login["id"], login["item_id"]))


def sync_transactions(conn: sqlite3.Connection, login: sqlite3.Row, client: plaid.Client,
                      claude: bool = True) -> Dict[str, Any]:
    run = _start(conn, login["id"], "transactions")
    try:
        token = _token(login)
        # A signed-out bank can answer "nothing new", which would date its old balances today.
        answer: Dict[str, Any] = {}
        try:
            answer = client.signed_in(token)
        except plaid.PlaidError as exc:
            if _lost(exc):
                raise
        result = client.transactions_sync(token, login["cursor"])
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT 1 FROM logins WHERE id = ? AND item_id = ? AND status != 'removed'",
                        (login["id"], login["item_id"])).fetchone() is None:
            # Disconnected or connected again while Plaid answered: these are the old sign-in's.
            _finish(conn, run, True, "the connection changed while it was being read")
            return {"ok": True, "added": 0, "modified": 0, "removed": 0}
        # A bank connected again keeps its old ids and history (relink.py): Plaid's new ids become ours
        # here, and what it re-sends is matched to what is here before anything is stored.
        ids = relink.Ids(conn)
        gone = ids.transactions(result["removed"])
        matching = relink.matching(login)
        added, modified, ours = relink.settle(conn, login, ids.transactions(result["added"]),
                                              ids.transactions(result["modified"]), gone, result.get("status") or "")
        store.upsert_accounts(conn, login["id"], ids.rows(result["accounts"]), _read_for(answer, "transactions"))
        _note_read(conn, login, answer)
        corrected = [t["transaction_id"] for t in modified]
        shops_were = sorting.shop_keys(conn, corrected + [t["transaction_id"] for t in ours])
        store.upsert_transactions(conn, ours)
        # A correction to one never seen is new too: it was stored and never sorted, or kept private.
        new = store.upsert_transactions(conn, added) + store.upsert_transactions(conn, modified)
        if matching:
            relink.hide_alike(conn, login, new)
        removed = store.mark_removed(conn, gone)
        store.inherit_unlinked(conn, new, [r.get("transaction_id") for r in gone])
        new = relink.mark_copies(conn, login, new)
        # Plaid corrects a transaction (a merchant name, its category) as a
        # modification. Anything only Plaid or nobody had sorted is sorted
        # again with what Plaid now says; yours, a rule's or Claude's stays.
        fresh = set(new)
        again = sorting.unsort_for_resort(conn, [i for i in corrected if i not in fresh])
        report = sorting.sort_new(conn, new + again, claude=False)
        report["private"] += sorting.hide_corrected(conn, shops_were)
        conn.execute("UPDATE logins SET cursor=?, synced_at=?, status='ok', status_detail='' WHERE id=?",
                     (result["next_cursor"], store.now(), login["id"]))
        conn.commit()
    except Exception as exc:                       # noqa: BLE001 — recorded on the login and the run
        conn.rollback()
        detail = _failed(conn, login, exc)
        _finish(conn, run, False, _for_the_run(detail, exc))
        log.warning("money: %s did not sync: %s", login["institution_name"], detail)
        return {"ok": False, "message": detail}
    # Claude after the commit: a slow or failed model call must not hold the
    # bank's data back, and its guesses are additive.
    if claude and (new or again):
        try:
            report["claude"] = sorting.ask_claude(conn, sorting.unsure(conn, new + again))
            conn.commit()
        except Exception:                          # noqa: BLE001 — Plaid's guesses stand
            conn.rollback()
            log.exception("money: Claude's sorting pass failed")
    _finish(conn, run, True, result.get("status") or "", added=len(new),
            modified=len(result["modified"]), removed=removed)
    return {"ok": True, "added": len(new), "modified": len(result["modified"]), "removed": removed,
            "status": result.get("status"), **report}


def sync_daily(conn: sqlite3.Connection, login: sqlite3.Row, client: plaid.Client,
               today: Optional[date] = None) -> Dict[str, Any]:
    """Statements, holdings and investment activity for one login. Each part
    is tried on its own: a bank without Liabilities still gets its holdings."""
    today = today or date.today()
    run = _start(conn, login["id"], "daily")
    out: Dict[str, Any] = {"ok": True}
    try:
        token = _token(login)
    except vault.VaultError as exc:
        detail = _failed(conn, login, exc)
        _finish(conn, run, False, detail)
        return {"ok": False, "message": detail}
    answer: Dict[str, Any] = {}                    # /item/get's, read below before any part runs
    parts = []
    if login["kind"] == "bank":
        parts.append(("statements", lambda: _statements(conn, login, client, token, today,
                                                        _read_for(answer, "transactions"))))
    # Holdings only for a login connected as a brokerage. Not for a bank
    # login that holds investment accounts (review, Nov 7): without consent
    # Plaid answers ACCESS_NOT_GRANTED, which reads as "sign in again", and
    # the first call starts Investments billing. Settings' connection health
    # warns about such a login and points to Connect a brokerage instead.
    # The exception: a bank login given Investments consent through Choose
    # accounts that shares an investment account (`logins.investments`, #24).
    # Only while it still shares an investment account he hasn't hidden (review, Nov 15): a hidden
    # one is his "not this", and reading its holdings starts Investments billing.
    consented = login["kind"] == "bank" and _flag(login, "investments") and _shows_investments(conn, login["id"])
    if login["kind"] == "investments" or consented:
        parts.append(("holdings", lambda: _holdings(conn, login, client, token, today,
                                                    _read_for(answer, "investments"))))
    try:
        answer = client.signed_in(token)
        item = answer["item"]
        _note_read(conn, login, answer)
        # Null is an answer too: consent that doesn't run out, as after a renewal
        # with no end date. Read as "nothing new", the old date stayed and the
        # bank kept asking to be renewed. Only an answer without the field is
        # left alone.
        if "consent_expiration_time" in item:
            conn.execute("UPDATE logins SET consent_expires=? WHERE id=?",
                         (item["consent_expiration_time"] or None, login["id"]))
        conn.commit()                             # not held across the calls below
    except plaid.PlaidError as exc:
        if _lost(exc):
            detail = _failed(conn, login, exc)
            _finish(conn, run, False, _for_the_run(detail, exc))
            return {"ok": False, "message": detail}
        if _outage(exc):
            out["ok"] = False
            out["item"] = "skipped: {}".format(exc.code)
    for name, part in parts:
        try:
            out[name] = part()
            conn.commit()
        except plaid.PlaidError as exc:
            conn.rollback()
            if _outage(exc):
                # Plaid or the bank was down, not "this bank lacks the part": the run failed and says so.
                out[name] = "skipped: {}".format(exc.code)
                out["ok"] = False
                continue
            if name == "holdings" and consented and exc.code in CONSENT_CODES:
                # Consent for holdings was refused or lapsed: the bank's
                # purchases are fine, so the login isn't "sign in again".
                # Nor is it consented any more: the flag goes, so the daily run
                # stops asking and Choose accounts asks for Investments again (BRIEF, Nov 15).
                conn.execute("UPDATE logins SET investments = 0 WHERE id = ?", (login["id"],))
                conn.commit()
                out[name] = "skipped: {}".format(exc.code)
                continue
            if _lost(exc):
                detail = _failed(conn, login, exc)
                _finish(conn, run, False, _for_the_run(detail, exc))
                return {"ok": False, "message": detail}
            # PRODUCTS_NOT_SUPPORTED and the like: this bank lacks the part.
            out[name] = "skipped: {}".format(exc.code)
    said = "; ".join("{}: {}".format(k, v) for k, v in out.items() if k != "ok")
    if out["ok"]:
        conn.execute("UPDATE logins SET daily_at=? WHERE id=?", (store.now(), login["id"]))
        conn.commit()
    else:
        out["message"] = said
    _finish(conn, run, out["ok"], said)
    return out


def _outage(exc: plaid.PlaidError) -> bool:
    """Plaid's error is a failure to answer, not an answer about this bank."""
    return exc.code == "NETWORK" or exc.status >= 500 \
        or exc.kind in ("API_ERROR", "INSTITUTION_ERROR", "RATE_LIMIT_EXCEEDED")


# What Plaid answers when a product wasn't consented on a login.
CONSENT_CODES = frozenset({"ACCESS_NOT_GRANTED", "ADDITIONAL_CONSENT_REQUIRED", "PRODUCTS_NOT_SUPPORTED",
                           "NO_INVESTMENT_ACCOUNTS"})


def _shows_investments(conn: sqlite3.Connection, login_id: int) -> bool:
    """Whether a login shares an investment account that is shown: not hidden, not unticked."""
    return conn.execute("SELECT 1 FROM accounts WHERE login_id = ? AND role = 'investment' AND hidden = 0 "
                        "AND unshared_at IS NULL", (login_id,)).fetchone() is not None


def _flag(login: Any, key: str) -> bool:
    try:
        return bool(login[key])
    except (IndexError, KeyError):
        return False


def choose_accounts(conn: sqlite3.Connection, login: sqlite3.Row, client: plaid.Client) -> Dict[str, Any]:
    """After "Choose accounts" (Plaid's update mode with account selection,
    #24): the accounts the login shares now, from /accounts/get. A newly
    ticked one is added; one unticked is hidden with its history kept, as
    Plaid's docs advise for accounts no longer shared (`unshared_at`, so
    ticking it again shows it again; one he hid himself stays hidden). A
    login made as a bank that now shares an investment account is marked
    `investments`, so the daily run reads its holdings. Commits."""
    token = _token(login)
    accounts = relink.Ids(conn).rows(client.accounts(token))
    shared = [a["account_id"] for a in accounts if a.get("account_id")]
    if not shared:
        # Plaid answering no accounts is not him unticking all of them.
        return {"accounts": 0, "added": 0, "unshared": 0}
    known = {r["id"] for r in conn.execute("SELECT id FROM accounts WHERE login_id = ?", (login["id"],))}
    try:
        read_at = _read_for(client.signed_in(token),
                            "investments" if login["kind"] == "investments" else "transactions")
    except plaid.PlaidError:
        read_at = store.UNKNOWN                    # the accounts are here all the same
    store.upsert_accounts(conn, login["id"], accounts, read_at)
    marks = ",".join("?" * len(shared))
    stamp = store.now()
    back = conn.execute("UPDATE accounts SET hidden = 0, unshared_at = NULL WHERE login_id = ? AND id IN ({}) "
                        "AND unshared_at IS NOT NULL".format(marks), [login["id"]] + shared).rowcount
    gone = conn.execute("UPDATE accounts SET hidden = 1, unshared_at = ? WHERE login_id = ? AND id NOT IN ({}) "
                        "AND unshared_at IS NULL AND hidden = 0".format(marks), [stamp, login["id"]] + shared).rowcount
    invests = login["kind"] == "bank" and _shows_investments(conn, login["id"])
    if login["kind"] == "bank":
        conn.execute("UPDATE logins SET investments = ? WHERE id = ?", (1 if invests else 0, login["id"]))
    conn.commit()
    return {"accounts": len(shared), "added": len(set(shared) - known), "unshared": gone, "shown_again": back,
            "investments": bool(invests)}


def _statements(conn, login, client, token, today: Optional[date] = None, read_at: Optional[str] = None) -> int:
    """Card statements, and the loans in the same answer (roadmap X11: a
    mortgage, student, auto or personal loan, or a line of credit, kept
    rather than dropped). Counts both."""
    data = client.liabilities(token)
    ids = relink.Ids(conn)
    data = {kind: ids.rows(rows) for kind, rows in data.items()}
    store.upsert_accounts(conn, login["id"], data["accounts"], read_at)
    return store.upsert_statements(conn, data["credit"]) + store.upsert_loans(conn, data, today)


def _holdings(conn, login, client, token, today: date, read_at: Optional[str] = None) -> int:
    data = client.holdings(token)
    ids = relink.Ids(conn)
    data = dict(data, accounts=ids.rows(data["accounts"]), holdings=ids.rows(data["holdings"]))
    store.upsert_accounts(conn, login["id"], data["accounts"], read_at)
    store.upsert_securities(conn, data["securities"])
    n = store.upsert_holdings(conn, today.isoformat(), data["holdings"])
    holding = {h.get("account_id") for h in data["holdings"]}
    for a in data["accounts"]:
        # A brokerage account sold out: Plaid lists it with no holdings (store.close_out).
        if a.get("account_id") and a["account_id"] not in holding and (a.get("type") or "") == "investment":
            store.close_out(conn, a["account_id"], today.isoformat())
    start = (today - timedelta(days=ACTIVITY_DAYS)).isoformat()
    latest = conn.execute("SELECT MAX(date) FROM investment_activity a JOIN accounts c ON c.id = a.account_id "
                          "WHERE c.login_id = ?", (login["id"],)).fetchone()[0]
    # An account that holds something with no activity read yet (one newly ticked in Choose accounts
    # on a login that already has history) needs its whole history, not the login's last two weeks,
    # or its lots and realized gains never have their buys (Neon review, finding 35).
    unread = [a for a in holding if a and conn.execute(
        "SELECT 1 FROM investment_activity WHERE account_id = ? LIMIT 1", (a,)).fetchone() is None]
    if latest and not unread:
        start = (date.fromisoformat(latest) - timedelta(days=14)).isoformat()
    # Kept before the slow part: two years of activity can take a minute, and a write left open that long
    # refuses every save made meanwhile ("database is locked").
    conn.commit()
    activity = client.investment_activity(token, start, today.isoformat())
    rows = ids.rows(activity["activity"])
    store.upsert_securities(conn, activity["securities"])
    store.upsert_activity(conn, rows)
    if activity.get("complete"):
        store.drop_canceled_activity(conn, rows, start, today.isoformat())
    return n


# ── Every login ───────────────────────────────────────────────────────────────

def sync_coinbase(conn: sqlite3.Connection, login: sqlite3.Row, today: Optional[date] = None,
                  transport=None) -> Dict[str, Any]:
    run = _start(conn, login["id"], "coinbase")
    try:
        out = coinbase.sync(conn, login, today, transport=transport)
        conn.execute("UPDATE logins SET synced_at=?, daily_at=?, status='ok', status_detail='' WHERE id=?",
                     (store.now(), store.now(), login["id"]))
        conn.commit()
    except Exception as exc:                       # noqa: BLE001 — recorded on the login and the run
        conn.rollback()
        detail = _failed(conn, login, exc)
        _finish(conn, run, False, detail)
        log.warning("money: Coinbase did not sync: %s", detail)
        return {"ok": False, "message": detail}
    _finish(conn, run, True, "{} holdings, {} wallets read".format(out["holdings"], out["wallets_read"]),
            added=out["activity"])
    return out


def _client() -> Optional[plaid.Client]:
    try:
        return plaid.Client()
    except plaid.NotConfigured as exc:
        log.info("money: not syncing, %s", exc)
        return None


# How long a scheduled run (or the first sync after linking) waits for one already running: the 5:05
# daily pull behind a 5:00 sync that takes more than five minutes (review, Nov 15, F15).
LOCK_WAIT_SECONDS = 20 * 60
BUSY = "a sync is already running"


def run_all(job: str = "transactions", client: Optional[plaid.Client] = None,
            today: Optional[date] = None, wait: float = 0) -> Dict[str, Any]:
    """`wait`: seconds to wait for a sync already running; 0 (a button) answers at once that one is."""
    if not (_lock.acquire(timeout=wait) if wait > 0 else _lock.acquire(blocking=False)):
        return {"ok": True, "skipped": BUSY}
    try:
        conn = db.connect()
        try:
            every = logins(conn)
            plaids = [l for l in every if l["source"] != "coinbase"]
            if plaids or conn.execute("SELECT 1 FROM plaid_ending LIMIT 1").fetchone():
                client = client or _client()
            if client is None and len(plaids) == len(every):
                return {"ok": True, "skipped": "Plaid is not configured"}
            results = {}
            for login in every:
                key = login["institution_name"] or str(login["id"])
                if key in results:
                    # Two logins at one bank (his and hers at Chase): each is its own result, or the
                    # second's ok hides the first's failure from the job (Neon review, finding 32).
                    key = "{} #{}".format(key, login["id"])
                if login["source"] == "coinbase":
                    results[key] = sync_coinbase(conn, login, today)
                elif client is None:
                    results[key] = {"ok": True, "skipped": "Plaid is not configured"}
                elif job == "transactions":
                    results[key] = sync_transactions(conn, login, client)
                else:
                    results[key] = sync_daily(conn, login, client, today)
            # A connection Plaid was never told to end is still billed: told again until it is.
            relink.end_waiting(conn, client)
            if job == "transactions":
                # Zelle and the like keyed by payee before the detector looks.
                store.rekey_p2p(conn)
                sorting.repair_kinds(conn)
                sorting.refine_subcategories(conn)
                recurring.detect(conn, today or date.today())
                sorting.link_recent(conn, today or date.today())
            else:
                store.snapshot_balances(conn, (today or date.today()).isoformat())
                privacy.reveal_due(conn, today or date.today())
            conn.commit()
            out = {"ok": all(r.get("ok") for r in results.values()), "logins": results}
            if job != "transactions":
                out["market"] = _market(conn, today)
            return out
        finally:
            conn.close()
    finally:
        _lock.release()


def _market(conn: sqlite3.Connection, today: Optional[date]) -> Dict[str, Any]:
    """Finnhub's quotes for what is held (market.py), after the holdings are
    in. Never fails the daily job: a quote is extra, the bank's data isn't."""
    try:
        return market.fetch_daily(conn, today)
    except Exception as exc:                       # noqa: BLE001 — logged by type only, never the key
        conn.rollback()
        log.warning("money: market quotes skipped (%s)", type(exc).__name__)
        return {"ok": False, "message": "market quotes skipped ({})".format(type(exc).__name__)}


def _not_skipped(result: Dict[str, Any], job: str) -> None:
    """A scheduled run that never ran is a failure, not a success the log hides: it waited for the run
    before it and that one is still going."""
    if result.get("skipped") == BUSY:
        raise RuntimeError("money {}: skipped, {} after {} minutes".format(job, BUSY, LOCK_WAIT_SECONDS // 60))


def run_transactions_job() -> str:
    """Raises when a login failed, so the scheduler records a failure."""
    result = run_all("transactions", wait=LOCK_WAIT_SECONDS)
    _not_skipped(result, "sync")
    if not result.get("ok"):
        raise RuntimeError("money sync: {}".format(
            {k: v.get("message") for k, v in result.get("logins", {}).items() if not v.get("ok")}))
    return result.get("skipped") or "synced {} login(s)".format(len(result.get("logins", {})))


def run_daily_job() -> str:
    result = run_all("daily", wait=LOCK_WAIT_SECONDS)
    _not_skipped(result, "daily")
    if not result.get("ok"):
        raise RuntimeError("money daily: {}".format(
            {k: v.get("message") for k, v in result.get("logins", {}).items() if not v.get("ok")}))
    return result.get("skipped") or "daily pull for {} login(s)".format(len(result.get("logins", {})))
