"""HTTP surface for Money, mounted at /api/money by server/main.py.

Every answer that carries a transaction is built in `views.py` or passed
through `privacy.show` here; `tests/test_privacy.py` walks every GET route and
fails if a private purchase's shop appears in any of them.

Search takes its words in the request body, not the address: an address lands
in access logs, and a search for a private shop would put its name there.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import math
import sqlite3
import threading
from contextlib import contextmanager
from datetime import date, timedelta
from typing import Any, Dict, Generator, List, Optional

from fastapi import APIRouter, Body, HTTPException, Query, Request

from core import access, cooldown

from apps.money import (work, agent, batch, changes, checkin, coinbase, db, debts, freshness, goals, insights, left, merges, names, passkeys,
                        plaid, portfolio, privacy, recurring, relink, safe, shops, signals, sorting, splits, staking, store,
                        sync, tags, taxes, vault, views, who)

api_router = APIRouter()

ROLES = ("checking", "savings", "card", "investment", "loan", "other")


@contextmanager
def _conn(write: bool = False, include_work: bool = False) -> Generator[sqlite3.Connection]:
    # `include_work`: Spending's own totals count work expenses too (work.py, db.WORK_OK).
    conn = db.connect(include_work=include_work)
    try:
        yield conn
        if write:
            conn.commit()
    except LookupError as exc:
        conn.rollback()
        raise HTTPException(status_code=404, detail=str(exc).strip("'\""))
    except ValueError as exc:
        conn.rollback()
        raise HTTPException(status_code=400, detail=str(exc))
    except sqlite3.IntegrityError as exc:
        conn.rollback()
        raise HTTPException(status_code=400, detail="the database refused it: {}".format(exc))
    finally:
        conn.close()


def _tx_or_404(conn: sqlite3.Connection, tx_id: str) -> sqlite3.Row:
    row = store.transaction(conn, tx_id)
    if row is None:
        raise HTTPException(status_code=404, detail="no transaction {}".format(tx_id))
    return row


# ── The partner (2026-11-11) ──────────────────────────────────────────────────
#
# The gate (core/access.py PARTNER_RULES) says which routes she may call; what
# follows is what each of them must still hold for her. She sees every account
# and every purchase, but a private purchase is "A private purchase" with its
# amount to her (privacy.show), and no edit of hers reaches one.

def _partner() -> bool:
    return access.is_partner()


def _private_to_partner(row: Any) -> bool:
    """A private purchase, asked for by her: hers to see only as a label-less line."""
    return _partner() and bool(row["private"])


def _tx_for_partner(row: Any) -> None:
    """Refuse her a change to a private purchase: she cannot see what it is."""
    if _private_to_partner(row):
        raise HTTPException(status_code=403, detail="That purchase is private.")


def _rule_for_partner(conn: sqlite3.Connection, rule: Any) -> None:
    """A rule for a private shop (or marked private) is not hers to see or change."""
    if _partner() and (rule["private"] or rule["merchant_key"] in privacy.shops_named_apart(conn)):
        raise HTTPException(status_code=403, detail="That rule is not shared with you.")


def _not_private_for_partner(conn: sqlite3.Connection, ids: List[str]) -> List[str]:
    """`ids` as they are for the owner; without the private ones for her."""
    if not _partner() or not ids:
        return ids
    secret = set()
    for at in range(0, len(ids), 500):
        part = ids[at:at + 500]
        secret |= {r[0] for r in conn.execute(
            "SELECT id FROM transactions WHERE private = 1 AND id IN ({})".format(",".join("?" * len(part))), part)}
    return [i for i in ids if i not in secret]


def _login_is_hers(login: Any) -> bool:
    """The owner may change any connection; she only one she linked."""
    return not _partner() or (login["owner"] or "me") == "partner"


def _account_is_hers(conn: sqlite3.Connection, account_id: str) -> bool:
    """An account the partner may set Paid from on, or choose as one: on a connection she made,
    or one he marked hers or joint (owner `partner` or `both`)."""
    row = conn.execute("SELECT owner, " + db.HER_LOGINS + " AS hers FROM accounts WHERE id = ?",
                       (account_id,)).fetchone()
    return row is not None and (bool(row["hers"]) or (row["owner"] or "me") in ("partner", "both"))


def _plaid() -> plaid.Client:
    try:
        return plaid.Client()
    except plaid.NotConfigured as exc:
        raise HTTPException(status_code=503, detail="Plaid isn't set up: {}".format(exc))


def _plaid_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except plaid.PlaidError as exc:
        if exc.gone:
            # Signing in or choosing accounts on a connection that isn't there: say what does work.
            raise HTTPException(status_code=409, detail=plaid.gone_words("This bank"))
        raise HTTPException(status_code=502, detail="Plaid said: {}".format(exc))


# ── Connections ───────────────────────────────────────────────────────────────

@api_router.get("/status")
def status() -> Dict[str, Any]:
    problem = plaid.Config.from_env().problem()
    with _conn() as conn:
        logins = [dict(r, health=views.login_health(conn, r)) for r in conn.execute(
            "SELECT id, institution_name, kind, source, status, status_detail, synced_at, daily_at, read_at, "
            "status = 'error' AND gone AS gone, consent_expires, owner, investments FROM logins WHERE status != 'removed' ORDER BY id")]
        last = conn.execute("SELECT job, started_at, finished_at, ok, message FROM sync_runs "
                            "ORDER BY id DESC LIMIT 1").fetchone()
        partner = db.partner_name(conn)
    # Whether any bank is connected at all, and the newest sync of any: the first-run page and
    # the header's "Updated" (the newest reading of any bank) read these, since her `logins` lists only her own (review Nov 15).
        ending = relink.ending(conn, _partner())
    connected = bool(logins)
    # The banks "Updated" is not true of, by name: hers only for her, as `logins` is.
    today = date.today()
    for l in logins:
        # When the bank was read, where Plaid says; else when Money asked.
        l["gone"], l["read_at"] = bool(l["gone"]), l["read_at"] or l["synced_at"]
    behind = [{"name": l["institution_name"] or "A bank", "since": l["read_at"]} for l in logins
              if (not access.is_partner() or (l.get("owner") or "me") == "partner")
              and freshness.since(l["status"], l["read_at"], today, l["kind"] == "investments")]
    synced = max((l["read_at"] for l in logins if l["read_at"]), default=None)
    if access.is_partner():
        # His connections (which banks, whether each is healthy, when each syncs, what the last
        # sync said, which can name a bank's error) are his to manage; she sees the accounts
        # on her screens and her own connections here (security review F7).
        return {"plaid": {"ready": not problem, "problem": None, "env": None},
                "vault": {"ready": vault.configured()},
                "logins": [l for l in logins if (l.get("owner") or "me") == "partner"],
                "ending": ending, "last_run": None, "partner_name": partner, "connected": connected, "synced_at": synced,
                "behind": behind}
    return {"plaid": {"ready": not problem, "problem": problem, "env": plaid.Config.from_env().env},
            "vault": {"ready": vault.configured()},
            "logins": logins, "ending": ending, "last_run": dict(last) if last else None, "partner_name": partner,
            "connected": connected, "synced_at": synced, "behind": behind}


@api_router.post("/link/token")
def link_token(body: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    client = _plaid()
    login_id = body.get("login_id")
    if login_id:
        with _conn() as conn:
            login = conn.execute("SELECT * FROM logins WHERE id = ?", (login_id,)).fetchone()
            if login is None:
                raise HTTPException(status_code=404, detail="no login {}".format(login_id))
            if not _login_is_hers(login):
                raise HTTPException(status_code=403, detail="That connection is not yours to change.")
            if login["source"] == "coinbase":
                raise HTTPException(status_code=400, detail="Coinbase takes a new key, not a sign-in")
            try:
                token = vault.open_(login["token"], login["item_id"])
            except vault.VaultError as exc:
                raise HTTPException(status_code=409, detail=str(exc))
        # "Choose accounts" (#24): Plaid's account selection, and for a login
        # made as a bank, consent for holdings too, so a brokerage account
        # ticked there (Schwab's) brings its holdings. Consent bills nothing;
        # reading holdings does, and only once one is shared.
        choose = bool(body.get("choose_accounts"))
        add = ["investments"] if choose and login["kind"] == "bank" and not login["investments"] \
            and _may_hold_investments(login["id"], client, token) else []
        return _plaid_call(client.link_token, access_token=token, choose_accounts=choose, add_products=add)
    kind = body.get("kind") or "bank"
    if kind not in plaid.LINK_PRODUCTS:
        raise HTTPException(status_code=400, detail="kind must be bank or investments")
    return _plaid_call(client.link_token, kind=kind)


def _may_hold_investments(login_id: int, client: plaid.Client, token: str) -> bool:
    """Whether Choose accounts on a bank login asks consent for holdings too (review, Nov 15: it
    asked on every bank, Amex's and Chase's included, which may fail Plaid's window at a bank
    without investments). Yes when the login already shares an investment account, or when Plaid's
    /item/get (free) lists Investments among what this bank offers the login and it isn't
    consented already. A bank that doesn't say, or a failed call, is not asked."""
    with _conn() as conn:
        if conn.execute("SELECT 1 FROM accounts WHERE login_id = ? AND role = 'investment' AND hidden = 0",
                        (login_id,)).fetchone():
            return True
    try:
        item = client.item(token)
    except plaid.PlaidError:
        return False
    if "investments" in (item.get("consented_products") or ()):
        return False
    offered = set(item.get("available_products") or ()) | set(item.get("products") or ()) \
        | set(item.get("billed_products") or ())
    return "investments" in offered


def _first_sync() -> None:
    try:
        # Behind a sync already running, not skipped: a new bank's first purchases come from this.
        # As the app, as /sync runs hers: a thread that inherits who asked (a free-threaded build does)
        # would read the sync as her (review Nov 20, L3).
        with access.as_the_app():
            sync.run_all("transactions", wait=sync.LOCK_WAIT_SECONDS)
            sync.run_all("daily", wait=sync.LOCK_WAIT_SECONDS)
    except Exception:                              # noqa: BLE001 — the schedule tries again
        import logging

        logging.getLogger("money.routes").exception("money: first sync failed")


def _already_connected(conn: sqlite3.Connection, login: Any, client: plaid.Client) -> HTTPException:
    """A second sign-in to a bank that is connected and working. At some banks it signs the first one out
    (plaid.com/docs/link/oauth/), so the first is asked (/item/get, free): when it is, it says so now and
    Settings offers "Sign in again", rather than at the next scheduled sync."""
    signed_out = gone = False
    try:
        item = client.item(vault.open_(login["token"], login["item_id"]))
        signed_out = (item.get("error") or {}).get("error_code") in plaid.RECONNECT_CODES
    except plaid.PlaidError as exc:
        signed_out, gone = exc.needs_reconnect, exc.gone
    except vault.VaultError:
        pass
    if gone:
        words = plaid.gone_words(login["institution_name"])
        conn.execute("UPDATE logins SET status = 'error', status_detail = ?, gone = 1 WHERE id = ? "
                     "AND status != 'removed'", (words, login["id"]))
        conn.commit()
        return HTTPException(status_code=409, detail=words)
    if signed_out:
        conn.execute("UPDATE logins SET status = 'reconnect', status_detail = ? WHERE id = ? AND status != 'removed'",
                     ("{} needs you to sign in again".format(login["institution_name"] or "This bank"), login["id"]))
        conn.commit()
        return HTTPException(status_code=409, detail="That bank is already connected, and signing in a second time "
                             "signed the first one out. Press Sign in again on it in Settings.")
    return HTTPException(status_code=409, detail="That bank is already connected, so nothing was added. If it stops "
                                                 "updating, use Sign in again on it in Settings.")


NOT_ENDED = {
    "ended": "",
    "later": " Plaid could not be told to end the new connection, so Money keeps trying with every sync.",
    "unreadable": " End the new connection yourself at " + relink.PORTAL + ".",
}


def _undo_link(client: plaid.Client, item_id: str) -> str:
    """End a sign-in that could not be stored. What to add to the message: nothing when it is gone."""
    with _conn() as conn:
        return NOT_ENDED[relink.end(conn, client, item_id)]


@api_router.post("/link/exchange")
def link_exchange(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Store the bank Plaid's window has just signed in to. One connected before carries on where it was
    (relink.py). When Money can't tell, the answer is `ask` and nothing is connected: the same request with
    `choice` (one of its connections, or "new") says which.

    A sign-in Plaid has handed over is written down before anything else, and ended at Plaid if it can't
    be stored: one nobody recorded would be billed and out of reach."""
    public_token = (body.get("public_token") or "").strip()
    if not public_token:
        raise HTTPException(status_code=400, detail="public_token is required")
    if not vault.configured():
        raise HTTPException(status_code=503, detail="MONEY_TOKEN_KEY isn't set, so a bank can't be stored")
    kind = body.get("kind") or "bank"
    if kind not in plaid.LINK_PRODUCTS:
        raise HTTPException(status_code=400, detail="kind must be bank or investments")
    institution = body.get("institution") if isinstance(body.get("institution"), dict) else {}
    shared = body.get("accounts") if isinstance(body.get("accounts"), list) else []
    choice = body.get("choice")
    client = _plaid()
    # Whose connection it is: hers when she linked it, so its accounts are hers
    # (store.upsert_accounts) and she may disconnect it; his otherwise.
    owner = "partner" if _partner() else "me"
    with _conn() as conn:
        # Before the exchange, as Plaid advises for a duplicate: until then there is nothing to end.
        first = relink.plan(conn, institution, shared, owner, choice=choice)
        if first.action == "live":
            raise _already_connected(conn, first.login, client)
        if first.action == "refuse":
            raise HTTPException(status_code=409, detail=first.message)
        if first.action == "ask":
            return {"ok": False, "ask": {"message": first.message, "options": first.options}}
    got = _plaid_call(client.exchange, public_token)
    item_id = got["item_id"]
    with _conn() as conn:
        taken = conn.execute("SELECT * FROM logins WHERE item_id = ?", (item_id,)).fetchone()
        if taken is not None:
            # The same sign-in sent twice, not a new one: there is nothing to end, only its token to keep.
            if owner == "partner" and (taken["owner"] or "me") != "partner":
                # One of his: it would replace his token with hers.
                raise HTTPException(status_code=403, detail="That connection is not yours to change.")
            conn.execute("UPDATE logins SET token = ?, status = 'ok', status_detail = '' WHERE id = ?",
                         (vault.seal(got["access_token"], item_id), taken["id"]))
            relink.stored(conn, item_id)
            conn.commit()
            return {"ok": True, "login_id": taken["id"]}
    try:
        with _conn() as conn:
            relink.record(conn, got, institution, owner)
    except Exception:                              # noqa: BLE001 — whatever it was, the sign-in must not be left live
        try:
            client.remove(got["access_token"])
            after = ""
        except plaid.PlaidError:
            after = " Plaid could not be told to end the new connection either, and Money has no record of it: " \
                    "end it yourself at " + relink.PORTAL + "."
        raise HTTPException(status_code=500, detail="Money could not save the connection, so nothing was connected."
                                                    + after)
    try:
        login_id, answer, said = _store_link(client, got, institution, shared, kind, owner, choice)
    except HTTPException as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc.detail) + _undo_link(client, item_id))
    except plaid.PlaidError as exc:
        raise HTTPException(status_code=502, detail="Plaid said: {}. Nothing was connected; try again.{}".format(
            exc, _undo_link(client, item_id)))
    except Exception:                              # noqa: BLE001 — said, and the sign-in ended, whatever it was
        logging.getLogger("money.routes").exception("money: a new connection could not be stored")
        raise HTTPException(status_code=500, detail="Money could not save the connection, so nothing was connected "
                            "and your history is as it was." + _undo_link(client, item_id))
    if answer is not None:
        return answer
    # Two years of history takes a while to arrive; the first pull runs in the
    # background and the schedule carries on from there.
    threading.Thread(target=_first_sync, name="money-first-sync", daemon=True).start()
    return {"ok": True, "login_id": login_id, **said}


def _store_link(client: plaid.Client, got: Dict[str, str], institution: Dict[str, Any], shared: List[Any],
                kind: str, owner: str, choice: Any) -> Any:
    """(the connection's id, None, what to say), or (None, the question, {}). All of it or none, in one
    transaction."""
    item_id = got["item_id"]
    with _conn() as conn:
        if relink.at_this_bank(conn, institution, owner, item_id):
            # The accounts themselves: Link's list leaves out a bank's own lasting ids. Read before the
            # write below, so nothing waits on Plaid with the database held.
            shared = client.accounts(got["access_token"]) or shared
    with _conn(write=True) as conn:
        conn.execute("BEGIN IMMEDIATE")
        found = relink.plan(conn, institution, shared, owner, item_id, choice)
        if found.action == "live":
            conn.rollback()
            raise _already_connected(conn, found.login, client)
        if found.action == "refuse":
            raise HTTPException(status_code=409, detail=found.message)
        if found.action == "ask":
            # Kept as it is, unread, for the answer; ended at Plaid if none comes (relink.LINKING_MINUTES).
            return None, {"ok": False, "ask": {"message": found.message, "options": found.options}}, {}
        if found.action == "adopt":
            said = "Connected again. Its history, and what you did with it, carry on."
            if found.login["investments"]:
                said += " To bring its holdings again, use Choose accounts on it."
            return relink.adopt(conn, found, got, institution, kind, shared), None, {"message": said}
        login_id = conn.execute(
            "INSERT INTO logins (item_id, institution_id, institution_name, kind, token, owner) VALUES (?,?,?,?,?,?)",
            (item_id, institution.get("institution_id") or institution.get("id") or "",
             institution.get("name") or "", kind, vault.seal(got["access_token"], item_id), owner)).lastrowid
        relink.stored(conn, item_id)
        return login_id, None, {}


@api_router.get("/logins/{login_id}/matches")
def relink_questions(login_id: int) -> Dict[str, Any]:
    """After a bank is connected again: purchases it sent that may be ones already here. The owner's."""
    with _conn() as conn:
        return {"items": relink.questions(conn, login_id)}


@api_router.post("/logins/{login_id}/matches/{held_id}")
def relink_answer(login_id: int, held_id: int, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    if not isinstance(body.get("same"), bool):
        raise HTTPException(status_code=400, detail="same must be true or false")
    with _conn(write=True) as conn:
        relink.answer(conn, login_id, held_id, body["same"])
        return {"items": relink.questions(conn, login_id)}


@api_router.post("/ending/{ending_id}/done")
def ended_by_hand(ending_id: int) -> Dict[str, Any]:
    """The owner ended an old connection at Plaid himself: Money couldn't, and can't tell that he has."""
    with _conn(write=True) as conn:
        if conn.execute("DELETE FROM plaid_ending WHERE id = ? AND why = 'ended' AND unreadable = 1",
                        (ending_id,)).rowcount == 0:
            raise HTTPException(status_code=404, detail="no connection {} to end".format(ending_id))
    return {"ok": True}


# ── Ask Money and the subscription audit (agent.py) ─────────────────────────

@api_router.post("/ask")
def ask(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Start answering a question; the words in the body, never the address.
    Answers take several model calls, so this returns a job to poll.
    `thread`: the answer's id this follows up (agent.ask). `context`: the
    screen it was asked from, `category`, `month`, `shop_key` (agent.clean_context)."""
    question = body.get("question") if isinstance(body, dict) else None
    if not isinstance(question, str):
        raise HTTPException(status_code=400, detail="Ask something about your money.")
    thread = body.get("thread")
    try:
        return agent.ask(question, thread=thread if isinstance(thread, str) else None,
                         context=body.get("context") if isinstance(body.get("context"), dict) else None)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@api_router.get("/ask/{job_id}")
def ask_job(job_id: str) -> Dict[str, Any]:
    found = agent.job(job_id)
    if found is None:
        raise HTTPException(status_code=404, detail="That question has expired; ask it again.")
    return found


@api_router.get("/audit")
def audit_latest() -> Dict[str, Any]:
    with _conn() as conn:
        return agent.latest_audit(conn)


@api_router.post("/audit")
def audit_now() -> Dict[str, Any]:
    """One press: check the subscriptions now (it also runs on the 1st)."""
    from core import llm

    with _conn(write=True) as conn:
        try:
            return agent.audit(conn, date.today())
        except llm.ProviderError as exc:
            raise HTTPException(status_code=502, detail=str(exc))


@api_router.post("/coinbase")
def connect_coinbase(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """A view-only Coinbase key, pasted in Settings. Checked with Coinbase
    before it is kept: a key that can trade or move money is refused (400 with
    what to make instead). A new key for the same portfolio replaces the old."""
    if not vault.configured():
        raise HTTPException(status_code=503, detail="MONEY_TOKEN_KEY isn't set, so a key can't be stored")
    name, secret = body.get("name"), body.get("private_key")
    if not isinstance(name, str) or not isinstance(secret, str) or len(name) > 4000 or len(secret) > 8000:
        raise HTTPException(status_code=400, detail="Paste the key's name and its private key.")
    with _conn(write=True) as conn:
        try:
            login_id = coinbase.connect(conn, name, secret)
        except coinbase.CoinbaseError as exc:
            # The key was checked and refused, or Coinbase was down: say which.
            raise HTTPException(status_code=400 if exc.needs_key else 502, detail=str(exc))
    threading.Thread(target=_first_sync, name="money-coinbase-first-sync", daemon=True).start()
    return {"ok": True, "login_id": login_id}


@api_router.post("/logins/{login_id}/reconnected")
def reconnected(login_id: int, body: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """After update mode: the bank is signed in again; clear the flag and sync.

    After "Choose accounts" (`choose_accounts`), the accounts the login now
    shares are read from Plaid (/accounts/get, free) before answering, so a
    newly ticked account is there at once (`sync.choose_accounts`); its
    purchases follow on the sync started here. No new public token to
    exchange: update mode keeps the login's access token."""
    out: Dict[str, Any] = {"ok": True}
    with _conn(write=True) as conn:
        login = conn.execute("SELECT * FROM logins WHERE id = ? AND status != 'removed'", (login_id,)).fetchone()
        if login is not None and not _login_is_hers(login):
            raise HTTPException(status_code=403, detail="That connection is not yours to change.")
        if conn.execute("UPDATE logins SET status='ok', status_detail='' WHERE id=? AND status != 'removed'",
                        (login_id,)).rowcount == 0:
            raise HTTPException(status_code=404, detail="no login {}".format(login_id))
        conn.commit()
        if isinstance(body, dict) and body.get("choose_accounts") and login["source"] != "coinbase":
            try:
                out.update(sync.choose_accounts(conn, login, _plaid()))
            except (plaid.PlaidError, vault.VaultError) as exc:
                # Signed in all the same; the scheduled sync reads the accounts.
                out["accounts_error"] = str(exc)
    # A second reconnect of hers to the same login within a minute starts no second sync (review Nov 20,
    # L3): each thread can wait out the sync lock. Keyed by the login, not the shared "money-sync" pull
    # gap: a pull is what showed her Reconnect, and the sync a minute before could not read a login that
    # was signed out until now, so holding on it left the bank she just fixed empty until the next
    # scheduled sync (second review Nov 20, M1). `_first_sync` runs it as the app either way.
    if not (_partner() and cooldown.hold("money-resync-{}".format(login_id))):
        threading.Thread(target=_first_sync, name="money-resync", daemon=True).start()
    return out


@api_router.delete("/logins/{login_id}")
def remove_login(login_id: int) -> Dict[str, Any]:
    """Disconnects the bank at Plaid and stops syncing. Its history stays. `plaid`: whether Plaid has ended
    it ('ended'), will be asked again with every sync ('later'), or can only be told by the person, since
    the stored token won't open ('unreadable'); `message` says so. Disconnected here in any case."""
    with _conn(write=True) as conn:
        login = conn.execute("SELECT * FROM logins WHERE id = ?", (login_id,)).fetchone()
        if login is None:
            raise HTTPException(status_code=404, detail="no login {}".format(login_id))
        if not _login_is_hers(login):
            raise HTTPException(status_code=403, detail="That connection is not yours to change.")
        # A Coinbase key can only be deleted in Coinbase's portal; dropping it
        # here means Money no longer holds it.
        if login["source"] == "coinbase":
            conn.execute("UPDATE logins SET status='removed', token=X'' WHERE id=?", (login_id,))
            return {"ok": True}
        try:
            client = _plaid()
        except HTTPException:
            client = None
        done = relink.disconnect(conn, client, login)
        name = login["institution_name"] or "This bank"
    said = {"ended": "", "later": "{} is disconnected here, but Plaid could not be told yet. Money tries again with "
                                  "every sync.".format(name),
            "unreadable": "{} is disconnected here, but its key no longer opens, so Money can't end it at Plaid, where "
                          "it goes on being billed. End it yourself at {}.".format(name, relink.PORTAL)}
    return {"ok": True, "plaid": done, "message": said[done]}


@api_router.post("/sync")
def sync_now() -> Dict[str, Any]:
    """Every bank, now: what pulling down on Money asks. His always runs. Hers
    (2026-11-11: she pulls to refresh too) runs as the app and never changes
    whose anything is, and one that comes within a minute of another pull answers
    as a sync that has nothing new, so her screen re-reads what is already
    there and shows no error (core/cooldown.py). Nothing else about syncing is
    hers: not a schedule, not one bank's, not a connection of his."""
    if _partner():
        if cooldown.hold("money-sync"):
            return {"ok": True, "skipped": "synced a moment ago"}
        with access.as_the_app():
            done = sync.run_all("transactions")
        # Each bank by name with its counts or error is his (review, Nov 15, F18): hers is whether it ran.
        return {"ok": bool(done.get("ok"))}
    cooldown.note("money-sync")
    return sync.run_all("transactions")


@api_router.get("/accounts/{account_id}/balances")
def account_balances(account_id: str, today: Optional[str] = None) -> Dict[str, Any]:
    """An account's daily balances for its sheet (roadmap N13)."""
    with _conn() as conn:
        return views.account_balances(conn, account_id, today=_day(today))


@api_router.patch("/accounts/{account_id}")
def update_account(account_id: str, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    if _partner() and set(body) - {"paid_from", "paid_from_name"}:
        # Whose an account is, what it is and whether it shows are his: only Paid from is hers.
        raise HTTPException(status_code=403, detail="Only Paid from is yours to change on an account.")
    sets, args = [], []
    if "role" in body:
        if body["role"] not in ROLES:
            raise HTTPException(status_code=400, detail="role must be one of {}".format(", ".join(ROLES)))
        sets.append("role=?")
        args.append(body["role"])
    if "owner" in body:
        # Whose it is (migration 011). A trigger keeps `joint` in step, so
        # every privacy rule that reads it covers the partner's own accounts too.
        owner = body["owner"]
        if owner not in db.OWNERS:
            raise HTTPException(status_code=400, detail="owner must be one of {}".format(", ".join(db.OWNERS)))
        sets.append("owner=?")
        args.append(owner)
    if "same_account" in body:
        # An account linked by both people counts once (relink.py): his to say, or to take back.
        if not isinstance(body["same_account"], bool):
            raise HTTPException(status_code=400, detail="same_account must be true or false")
        with _conn(write=True) as conn:
            if conn.execute("SELECT 1 FROM accounts WHERE id = ?", (account_id,)).fetchone() is None:
                raise HTTPException(status_code=404, detail="no account {}".format(account_id))
            n = relink.count_once(conn, account_id) if body["same_account"] else relink.count_apart(conn, account_id)
        return {"ok": True, "purchases": n}
    if body.get("hidden") is False:
        with _conn() as conn:
            if conn.execute("SELECT 1 FROM accounts WHERE id = ? AND duplicate_of IS NOT NULL", (account_id,)).fetchone():
                raise HTTPException(status_code=400, detail="This account is linked twice and counted once. Say it is "
                                                            "a separate account first.")
    if "paid_from" in body or "paid_from_name" in body:
        # Which account pays this card (migration 029): another of his
        # accounts, or a bank's name for one that isn't connected. One or the
        # other, so setting either clears the other.
        source = body.get("paid_from") or None
        with _conn() as conn:
            subject = conn.execute("SELECT role FROM accounts WHERE id = ?", (account_id,)).fetchone()
            if _partner():
                # Her Paid from is on her own or a joint card, and names an account of hers or a
                # joint one: his card's Paid from decides whether its statement leaves his Safe to
                # spend (safe.card_counts), so it is his to say (review, Nov 15).
                if subject is None:
                    raise HTTPException(status_code=404, detail="no account {}".format(account_id))
                if not _account_is_hers(conn, account_id):
                    raise HTTPException(status_code=403, detail="That account is not yours to change.")
                if source and conn.execute("SELECT 1 FROM accounts WHERE id = ?", (source,)).fetchone() \
                        and not _account_is_hers(conn, source):
                    raise HTTPException(status_code=403, detail="That account is not yours to choose.")
            if subject is not None and subject["role"] not in ("card", "loan"):
                raise HTTPException(status_code=400, detail="only a card or a loan is paid from an account")
            if source:
                if source == account_id:
                    raise HTTPException(status_code=400, detail="a card is not paid from itself")
                found = conn.execute("SELECT role FROM accounts WHERE id = ? AND " + db.LIVE, (source,)).fetchone()
                if found is None:
                    raise HTTPException(status_code=400, detail="no account {}".format(source))
                if found["role"] in ("card", "loan"):
                    raise HTTPException(status_code=400, detail="pick the account that pays it, not another card or loan")
        # A linked account wins over a typed name; an empty body for both clears it.
        name = "" if source else " ".join(str(body.get("paid_from_name") or "").split())[:60]
        sets += ["paid_from=?", "paid_from_name=?"]
        args += [source, name]
    # The older joint switch, still accepted: on is both, off is the owner's
    # (the trigger sets owner). Owner wins when a body sends both.
    flags = ("hidden",) if "owner" in body else ("joint", "hidden")
    for flag in flags:
        if flag in body:
            sets.append("{}=?".format(flag))
            args.append(1 if body[flag] else 0)
    if not sets:
        raise HTTPException(status_code=400, detail="nothing to change")
    with _conn(write=True) as conn:
        if conn.execute("UPDATE accounts SET {} WHERE id=?".format(", ".join(sets)),
                        args + [account_id]).rowcount == 0:
            raise HTTPException(status_code=404, detail="no account {}".format(account_id))
        return views.account_row(conn.execute("SELECT a.*, l.owner AS login_owner FROM accounts a "
                                              "JOIN logins l ON l.id = a.login_id WHERE a.id = ?", (account_id,)).fetchone())


# ── Screens ───────────────────────────────────────────────────────────────────

def _period(month: Optional[str], day: date) -> str:
    """The month or run of months asked for ("2026-10", "2026-07..2026-09"), this
    month when none, or a 422: a run that ends before it starts or is longer
    than two years is not one."""
    period = month or day.strftime("%Y-%m")
    try:
        return views.period_ok(period)
    except ValueError:
        raise HTTPException(status_code=422, detail="period must be a month like 2026-10 or a run of up to "
                            "24 months like 2026-07..2026-09")


def _day(today: Optional[str]) -> date:
    """`?today=` answers as of another day, for the demo copy and tests, as
    trip's and Home's do; the screens never send it."""
    if not today:
        return date.today()
    try:
        return date.fromisoformat(today)
    except ValueError:
        raise HTTPException(status_code=400, detail="today must be a date like 2026-10-22")


@api_router.get("/overview")
def overview(today: Optional[str] = None) -> Dict[str, Any]:
    with _conn() as conn:
        return views.overview(conn, _day(today))


@api_router.get("/safe")
def safe_to_spend(today: Optional[str] = None) -> Dict[str, Any]:
    with _conn() as conn:
        return safe.compute(conn, _day(today))


@api_router.get("/left-to-spend")
def left_to_spend(today: Optional[str] = None) -> Dict[str, Any]:
    """This month's flexible number (roadmap X9): coming in, less bills still
    to come, spent so far and what budgets keep."""
    with _conn() as conn:
        return left.compute(conn, _day(today))


@api_router.get("/check-in")
def check_in(start: Optional[str] = None, end: Optional[str] = None, today: Optional[str] = None) -> Dict[str, Any]:
    """The weekly check-in's card, for the week from `start` to `end`, or the seven days ending
    today. The owner's (core/access.py)."""
    day = _day(today)
    with _conn() as conn:
        try:
            last = date.fromisoformat(end) if end else day
            return checkin.compute(conn, date.fromisoformat(start) if start else last - timedelta(days=6), last, day)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))


@api_router.get("/spending")
def spending(month: Optional[str] = Query(default=None, pattern=views.PERIOD_PATTERN),
             work: Optional[str] = Query(default=None, pattern="^include$"),
             today: Optional[str] = None) -> Dict[str, Any]:
    """`work=include`: count work expenses in Spending's own totals (they are left out otherwise)."""
    day = _day(today)
    with _conn(include_work=work == "include") as conn:
        return views.spending(conn, _period(month, day), day)


@api_router.get("/spending/category")
def spending_category(category: Optional[str] = Query(default=None, max_length=64),
                      month: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
                      work: Optional[str] = Query(default=None, pattern="^include$"),
                      today: Optional[str] = None) -> Dict[str, Any]:
    day = _day(today)
    with _conn(include_work=work == "include") as conn:
        return views.category_year(conn, category, month or day.strftime("%Y-%m"), day)


@api_router.get("/spending/category/purchases")
def spending_category_purchases(category: Optional[str] = Query(default=None, max_length=64),
                                month: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
                                only: Optional[str] = Query(default=None, alias="type", max_length=64),
                                limit: int = Query(default=15, ge=1, le=100),
                                work: Optional[str] = Query(default=None, pattern="^include$"),
                                today: Optional[str] = None) -> Dict[str, Any]:
    """A category's purchases in a month, for its sheet; `type` narrows a
    parent to one of its types, or to `own` (its purchases of no type)."""
    day = _day(today)
    with _conn(include_work=work == "include") as conn:
        try:
            return views.category_purchases(conn, category, month or day.strftime("%Y-%m"), only, limit)
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err))


@api_router.get("/shops/{shop_key}")
def shop(shop_key: str, month: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
         today: Optional[str] = None) -> Dict[str, Any]:
    """One shop's sheet (roadmap N15): a private shop's is not there (404)."""
    day = _day(today)
    with _conn() as conn:
        key = privacy.key_from_her(conn, shop_key)
        if key is None:
            raise HTTPException(status_code=404, detail="no such shop")   # never echo the key
        return views.shop_detail(conn, key, month or day.strftime("%Y-%m"), day)


@api_router.get("/spending/shops")
def spending_shops(month: Optional[str] = Query(default=None, pattern=views.PERIOD_PATTERN),
                   work: Optional[str] = Query(default=None, pattern="^include$"),
                   today: Optional[str] = None) -> Dict[str, Any]:
    day = _day(today)
    with _conn(include_work=work == "include") as conn:
        return {"items": views.shops(conn, _period(month, day), "all", limit=10, today=day)}


@api_router.get("/spending/days")
def spending_days(month: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
                  work: Optional[str] = Query(default=None, pattern="^include$"),
                  today: Optional[str] = None) -> Dict[str, Any]:
    day = _day(today)
    with _conn(include_work=work == "include") as conn:
        return views.days(conn, month or day.strftime("%Y-%m"), day)


@api_router.get("/spending/flow")
def spending_flow(month: Optional[str] = Query(default=None, pattern=views.PERIOD_PATTERN),
                  today: Optional[str] = None) -> Dict[str, Any]:
    day = _day(today)
    with _conn() as conn:
        return views.flow(conn, _period(month, day), day)


@api_router.get("/cashflow")
def cashflow(month: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
             today: Optional[str] = None) -> Dict[str, Any]:
    day = _day(today)
    with _conn() as conn:
        return insights.cashflow(conn, month or day.strftime("%Y-%m"), day)


@api_router.get("/forecast")
def forecast(days: int = Query(default=insights.FORECAST_DAYS, ge=7, le=180),
             today: Optional[str] = None) -> Dict[str, Any]:
    with _conn() as conn:
        return insights.forecast(conn, _day(today), days)


@api_router.get("/yearly")
def yearly(today: Optional[str] = None) -> Dict[str, Any]:
    with _conn() as conn:
        return insights.yearly(conn, _day(today))


@api_router.get("/month-review")
def month_review(month: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
                 today: Optional[str] = None) -> Dict[str, Any]:
    """Last month by default: the review is of a month that's over."""
    day = _day(today)
    first = date(day.year, day.month, 1)
    with _conn(write=True) as conn:
        insights.remember_trip(conn)
        return insights.month_review(conn, month or (first - timedelta(days=1)).strftime("%Y-%m"), day)


@api_router.get("/month-review/months")
def review_months(today: Optional[str] = None) -> Dict[str, Any]:
    """The archive of month reviews: each month that's over, with what was spent."""
    with _conn() as conn:
        return insights.review_months(conn, _day(today))


@api_router.get("/trips")
def trips() -> Dict[str, Any]:
    with _conn(write=True) as conn:
        insights.remember_trip(conn)
        return insights.trips(conn)


@api_router.post("/trips")
def add_trip(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    try:
        start, end = str(body.get("start") or ""), str(body.get("end") or "")
        with _conn(write=True) as conn:
            return insights.add_trip(conn, str(body.get("name") or ""), start, end)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err) or "start and end must be dates")


@api_router.delete("/trips/{trip_id}")
def delete_trip(trip_id: int) -> Dict[str, Any]:
    """Off the asker's own list (insights.remove_trip): she removes only a trip she added."""
    with _conn(write=True) as conn:
        insights.remove_trip(conn, trip_id)
    return {"ok": True}


# ── Goals (roadmap X10) ───────────────────────────────────────────────────────
# Read only toward the bank: a goal reads a linked account's balance or the
# amounts you note. Nothing here moves money, and nothing is sent to Claude.

@api_router.get("/goals")
def goal_list(today: Optional[str] = None) -> Dict[str, Any]:
    """Every goal with where it stands, and the accounts one can be funded by."""
    with _conn() as conn:
        return goals.every(conn, _day(today))


@api_router.post("/goals")
def add_goal(body: Dict[str, Any] = Body(...), today: Optional[str] = None) -> Dict[str, Any]:
    with _conn(write=True) as conn:
        return goals.create(conn, body, _day(today))


@api_router.patch("/goals/{goal_id}")
def edit_goal(goal_id: int, body: Dict[str, Any] = Body(...), today: Optional[str] = None) -> Dict[str, Any]:
    """`goal`, and `undo` (its fields before) for POST /goals/{id}/undo."""
    with _conn(write=True) as conn:
        return goals.edit(conn, goal_id, body, _day(today))


@api_router.post("/goals/{goal_id}/undo")
def undo_goal_edit(goal_id: int, body: Dict[str, Any] = Body(...), today: Optional[str] = None) -> Dict[str, Any]:
    with _conn(write=True) as conn:
        return goals.undo(conn, goal_id, body.get("undo"), _day(today))


@api_router.delete("/goals/{goal_id}")
def remove_goal(goal_id: int) -> Dict[str, Any]:
    """Off the list; POST /goals/{id}/restore puts it back (Undo)."""
    with _conn(write=True) as conn:
        goals.remove(conn, goal_id)
    return {"ok": True}


@api_router.post("/goals/{goal_id}/restore")
def restore_goal(goal_id: int, today: Optional[str] = None) -> Dict[str, Any]:
    with _conn(write=True) as conn:
        return goals.restore(conn, goal_id, _day(today))


@api_router.post("/goals/{goal_id}/amounts")
def note_goal_amount(goal_id: int, body: Dict[str, Any] = Body(...), today: Optional[str] = None) -> Dict[str, Any]:
    """An amount you put aside (negative: took back). `amount_id` undoes it."""
    with _conn(write=True) as conn:
        return goals.note(conn, goal_id, body.get("amount"), body.get("day"), _day(today))


@api_router.delete("/goals/{goal_id}/amounts/{amount_id}")
def unnote_goal_amount(goal_id: int, amount_id: int, today: Optional[str] = None) -> Dict[str, Any]:
    with _conn(write=True) as conn:
        return goals.unnote(conn, goal_id, amount_id, _day(today))


def _her_shop(conn: sqlite3.Connection, filters: Dict[str, Any]) -> Dict[str, Any]:
    """A shop filter the partner sent, as the shop it means (privacy.key_from_her): a renamed shop's
    alias is that shop, and a key made of its bank words is no shop, so it matches nothing."""
    if filters.get("shop") and _partner():
        filters["shop"] = privacy.key_from_her(conn, filters["shop"]) or "\x00no shop"
    return filters


def _activity(conn, **filters) -> Dict[str, Any]:
    _her_shop(conn, filters)
    try:
        return views.activity(conn, **filters)
    except ValueError as err:
        raise HTTPException(status_code=422, detail="Not a date, amount or position: {}".format(err))


@api_router.get("/activity")
def activity(before: Optional[str] = None, account: Optional[str] = None, category: Optional[str] = None,
             kind: Optional[str] = None,
             start: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
             end: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
             least: Optional[float] = Query(default=None, ge=0), most: Optional[float] = Query(default=None, ge=0),
             flag: Optional[str] = None, shop: Optional[str] = None,
             owner: Optional[str] = Query(default=None, pattern="^(me|partner|both)$"),
             tag: Optional[int] = Query(default=None, ge=1),
             work: Optional[str] = Query(default=None, pattern="^(only|hide)$"),
             work_trip: Optional[int] = Query(default=None, ge=1),
             sort: str = Query(default="newest", pattern="^(newest|oldest|largest|smallest)$"),
             limit: int = Query(default=100, ge=1, le=500)) -> Dict[str, Any]:
    """Filters in the address; words never are (POST /search takes them). A
    tag by its id, so its words stay out of the address too. `work`: only the
    work expenses (`only`) or none (`hide`, what Spending's totals count)."""
    with _conn() as conn:
        return _activity(conn, limit=limit, before=before, account=account, category=category, kind=kind,
                         start=start, end=end, least=least, most=most, flag=flag, shop=shop, owner=owner,
                         tag=tag, sort=sort, work=work, work_trip=work_trip)


@api_router.get("/review")
def review() -> Dict[str, Any]:
    """To look over: a page of Need you with its count and `need_next`,
    Sorted for you, and `auto`, the latest night's quiet accept (a count,
    for its Undo). No `auto` for the partner: a night's accept is the app's, and
    its Undo isn't hers (review Nov 20, L2)."""
    with _conn() as conn:
        return dict(views.review(conn), auto=None if _partner() else batch.latest_auto(conn))


@api_router.get("/review/need")
def review_need(before: Optional[str] = None,
                limit: int = Query(default=views.NEED_PAGE, ge=1, le=500)) -> Dict[str, Any]:
    """The next page of Need you: `before` is the `need_next` (or `next`) of
    the page before. Every one is in reach, however many there are."""
    with _conn() as conn:
        return views.need_you(conn, before=before, limit=limit)


@api_router.post("/review/auto/undo")
def undo_auto(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Undo a night's quiet accept: those purchases need you again, unless
    you have looked at one since. Never the partner's: a night's accept
    covers his private purchases too, and no edit of hers reaches one
    (review Nov 20, L2; as `_hers_to_undo`, the app's own aren't hers)."""
    if _partner():
        raise HTTPException(status_code=403, detail="That is not yours to undo.")
    with _conn(write=True) as conn:
        if batch.kind_of(conn, body.get("id")) != "auto_accept":
            raise HTTPException(status_code=400, detail="that isn't a night's accept")
        return batch.undo(conn, body.get("id"))


@api_router.post("/review/accept")
def accept(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Accept purchases as they stand. With `shops`, also their shops' earlier
    purchases in the same category, and a rule for what comes next (batch.accept_shops)."""
    ids = [str(i) for i in body.get("ids") or []]
    with _conn(write=True) as conn:
        ids = _not_private_for_partner(conn, ids)
    if body.get("shops") and ids:
        with _conn(write=True) as conn:
            done = batch.accept_shops(conn, ids)
            who.noted(conn, "purchase", done["ids"])
            who.noted(conn, "rule", done["rules"])
            return done
    with _conn(write=True) as conn:
        n = 0
        # The guesses among them, so Undo puts them back under Need you
        # rather than Sorted for you (the owner's waves, 2026-11-06).
        guessed = []
        for tx_id in ids:
            row = conn.execute("SELECT guess FROM transactions WHERE id=? AND looked_at IS NULL", (tx_id,)).fetchone()
            if row is None:
                continue
            n += conn.execute("UPDATE transactions SET looked_at=?, guess=0 WHERE id=? AND looked_at IS NULL",
                              (store.now(), tx_id)).rowcount
            if row["guess"]:
                guessed.append(tx_id)
            who.noted(conn, "purchase", [tx_id])
    return {"accepted": n, "guessed": guessed}


SEARCH_FILTERS = ("before", "account", "category", "kind", "start", "end", "flag", "shop", "owner", "tag", "work",
                  "work_trip")


def _filters_from(body: Dict[str, Any]) -> Dict[str, Any]:
    filters: Dict[str, Any] = {k: str(body[k]) for k in SEARCH_FILTERS if body.get(k) not in (None, "")}
    for k in ("least", "most"):
        if body.get(k) not in (None, ""):
            try:
                filters[k] = abs(float(body[k]))
            except (TypeError, ValueError):
                raise HTTPException(status_code=422, detail="{} is not an amount".format(k))
    return filters


@api_router.post("/review/accept-all")
def accept_all(body: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """"Mark all looked over" (the owner's 2,748, 2026-11-06): every purchase
    still to look over in the list as filtered, the same filters and words as
    POST /search. Returns their ids, for Undo."""
    filters = _filters_from(body)
    filters.pop("before", None)
    q = str(body.get("q") or "")[:100]
    with _conn(write=True) as conn:
        _her_shop(conn, filters)
        try:
            where, args = views.activity_where(q=q, review=True, **filters)
        except ValueError as err:
            raise HTTPException(status_code=422, detail="Not a date, amount or position: {}".format(err))
        ids = [r[0] for r in conn.execute(
            "SELECT t.id FROM transactions t JOIN accounts a ON a.id = t.account_id "
            "LEFT JOIN categories c ON c.id = t.category WHERE " + where +
            (" AND t.private = 0" if _partner() else ""), args).fetchall()]
        now = store.now()
        conn.executemany("UPDATE transactions SET looked_at=? WHERE id=? AND looked_at IS NULL",
                         [(now, i) for i in ids])
        # Who looked them over (who.py): "Mark all looked over" by her is hers.
        who.noted(conn, "purchase", ids)
    return {"accepted": len(ids), "ids": ids}


@api_router.post("/review/unaccept")
def unaccept(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Undo for "Mark all looked over" and Accept: those purchases are new
    again, and the ones that were Claude's guesses (`guessed`, as Accept
    returned them) are guesses again."""
    ids = [str(i) for i in body.get("ids") or []]
    with _conn(write=True) as conn:
        ids = _not_private_for_partner(conn, ids)
    guessed = {str(i) for i in body.get("guessed") or []} & set(ids)
    with _conn(write=True) as conn:
        n = sum(conn.execute("UPDATE transactions SET looked_at=NULL WHERE id=?", (i,)).rowcount for i in ids)
        for i in guessed:
            conn.execute("UPDATE transactions SET guess=1 WHERE id=? AND looked_at IS NULL", (i,))
        # The shops Accept remembered (`rules`, as it answered): only those
        # still as it made them, none you have changed to another category since.
        hers = who.by_partner(conn, "rule") if _partner() else set()
        for rule_id in body.get("rules") or []:
            if _partner():
                # Hers to take back only a rule she made, and never one for a shop kept private
                # (review, Nov 15, F19): ids are small integers.
                rule = conn.execute("SELECT * FROM rules WHERE id = ?", (rule_id,)).fetchone()
                if rule is None or str(rule["id"]) not in hers or rule["private"] \
                        or rule["merchant_key"] in privacy.shops_named_apart(conn):
                    continue
            conn.execute("DELETE FROM rules WHERE id = ? AND flag = 0 AND private = 0 AND amount_min IS NULL "
                         "AND amount_max IS NULL AND account_id IS NULL", (rule_id,))
    return {"restored": n}


@api_router.post("/search")
def search(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Activity with words: the same filters, sort and pages as GET /activity,
    in the body so the words stay out of every address and log."""
    filters = _filters_from(body)
    sort = str(body.get("sort") or "newest")
    try:
        limit = min(500, max(1, int(body.get("limit") or 100)))
    except (TypeError, ValueError):
        limit = 100
    with _conn() as conn:
        return _activity(conn, q=str(body.get("q") or "")[:100], sort=sort, limit=limit, **filters)


@api_router.post("/activity/export")
def export_activity(body: Dict[str, Any] = Body(default={}), today: Optional[str] = None) -> Dict[str, Any]:
    """Activity's list as filtered, every page of it, as a CSV (roadmap
    X15). By POST with the same body as /search, so words never reach an
    address (P6). Answers JSON (`filename`, `csv`, `count`) that the screen
    saves as a file; every row has been through the privacy gate (P1)."""
    filters = _filters_from(body)
    filters.pop("before", None)
    sort = str(body.get("sort") or "newest")
    q = str(body.get("q") or "")[:100]
    with _conn() as conn:
        try:
            rows = views.export_rows(conn, sort=sort, q=q, **filters)
        except ValueError as err:
            raise HTTPException(status_code=422, detail="Not a date, amount or position: {}".format(err))
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(views.EXPORT_COLUMNS)
    writer.writerows(rows)
    return {"filename": "money-activity-{}.csv".format(_day(today).isoformat()), "csv": out.getvalue(),
            "count": len(rows), "most": views.EXPORT_MOST}


@api_router.get("/recurring")
def recurring_list() -> Dict[str, Any]:
    with _conn() as conn:
        return views.recurring_list(conn)


@api_router.get("/recurring/calendar")
def recurring_calendar(month: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
                       today: Optional[str] = None) -> Dict[str, Any]:
    """A month of bills, subscriptions, paychecks and card dues, with what
    happened to each (roadmap N18). Declared before /recurring/{stream_id}."""
    day = _day(today)
    with _conn() as conn:
        return views.bills_calendar(conn, month or day.strftime("%Y-%m"), day)


@api_router.get("/recurring/{stream_id}")
def recurring_detail(stream_id: int) -> Dict[str, Any]:
    """A recurring payment's sheet: its charges and price history (N14)."""
    with _conn() as conn:
        return views.stream_detail(conn, stream_id)


def _shown_stream(conn: sqlite3.Connection, stream_id: int) -> None:
    """A stream Recurring lists: a private shop's is not there (404)."""
    row = conn.execute("SELECT * FROM recurring WHERE id = ?", (stream_id,)).fetchone()
    if row is None or privacy.StreamsApart(conn).hides(row):
        raise HTTPException(status_code=404, detail="no recurring payment {}".format(stream_id))


@api_router.post("/recurring/{stream_id}/edit")
def recurring_edit(stream_id: int, body: Dict[str, Any] = Body(...), today: Optional[str] = None) -> Dict[str, Any]:
    """Change a recurring payment from its sheet (roadmap N14): `cadence`,
    `kind`, and optionally `amount_min`, `amount_max`, `day_window`. Answers
    with the sheet as it is now, and `undo`."""
    with _conn(write=True) as conn:
        _shown_stream(conn, stream_id)
        undo = recurring.edit_with_undo(
            conn, stream_id, str(body.get("cadence") or ""), str(body.get("kind") or "subscription"), _day(today),
            body.get("amount_min"), body.get("amount_max"), body.get("day_window"))
        return {"ok": True, "undo": undo, "detail": views.stream_detail(conn, undo["stream_id"])}


@api_router.post("/recurring/{stream_id}/edit/undo")
def recurring_edit_undo(stream_id: int, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """The sheet's Undo: the stream exactly as it was (`recurring.undo_mark`)."""
    with _conn(write=True) as conn:
        _shown_stream(conn, stream_id)
        try:
            other = int(body.get("stream_id"))
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="nothing to undo")
        # The stream the undo changes is shown too, and its charge is at the path's stream's shop and
        # account (the edit marks the path stream's latest charge): never a hidden stream or a
        # private purchase picked by id (review, Nov 15, F4).
        _shown_stream(conn, other)
        path = conn.execute("SELECT merchant_key, account_id FROM recurring WHERE id = ?", (stream_id,)).fetchone()
        tx = conn.execute("SELECT * FROM transactions WHERE id = ? AND merchant_key = ? AND account_id = ?",
                          (str(body.get("tx_id") or ""), path["merchant_key"], path["account_id"])).fetchone()
        if tx is None:
            raise HTTPException(status_code=400, detail="nothing to undo")
        _tx_for_partner(tx)
        recurring.undo_mark(conn, tx, body)
        return {"ok": True, "detail": views.stream_detail(conn, stream_id)}


@api_router.patch("/recurring/{stream_id}")
def recurring_answer(stream_id: int, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    with _conn(write=True) as conn:
        if _partner():
            # Hers only on a stream Recurring shows her: a private shop's bill is his (review, Nov 15).
            # His own Undo from a private purchase's sheet answers its stream, so he is not held to it.
            _shown_stream(conn, stream_id)
        recurring.answer(conn, stream_id, str(body.get("answer") or ""))
    return {"ok": True}


@api_router.post("/recurring/{stream_id}/bill")
def recurring_bill(stream_id: int, body: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """"Count it as a bill", from Recurring's notice of a repeating Zelle,
    Venmo or Cash App payment (2026-11-06): the stream becomes a
    bill in the category chosen, its payments and later ones with it. The
    answer carries `undo`, for /bill/undo."""
    with _conn(write=True) as conn:
        stream = conn.execute("SELECT * FROM recurring WHERE id = ?", (stream_id,)).fetchone()
        if stream is None:
            raise HTTPException(status_code=404, detail="no recurring payment {}".format(stream_id))
        category = str(body.get("category") or recurring.suggested_category(conn, stream))
        undo = recurring.count_as_bill(conn, stream_id, category)
        return {"ok": True, "undo": undo}


@api_router.post("/recurring/{stream_id}/bill/undo")
def recurring_bill_undo(stream_id: int, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """The notice's Undo: the `undo` that "Count it as a bill" answered with."""
    with _conn(write=True) as conn:
        recurring.undo_bill(conn, stream_id, body)
    return {"ok": True}


@api_router.post("/recurring/{stream_id}/together")
def recurring_together(stream_id: int) -> Dict[str, Any]:
    """"Count as one payment", from Recurring: a bill paid in parts ($1,500
    and $900 to the partner for rent) becomes the whole. Carries `undo`."""
    with _conn(write=True) as conn:
        return {"ok": True, "undo": recurring.count_together(conn, stream_id)}


@api_router.post("/recurring/{stream_id}/together/undo")
def recurring_together_undo(stream_id: int, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    with _conn(write=True) as conn:
        recurring.undo_together(conn, stream_id, body)
    return {"ok": True}


@api_router.get("/net-worth/days")
def net_worth_history(days: Optional[int] = Query(default=None, ge=1, le=3650),
                      today: Optional[str] = None) -> Dict[str, Any]:
    """Net worth each day, split by kind and by whose (roadmap N16)."""
    with _conn() as conn:
        return views.net_worth_history(conn, days, _day(today))


@api_router.get("/who-paid")
def who_paid(month: Optional[str] = Query(default=None, pattern=views.PERIOD_PATTERN),
             today: Optional[str] = None) -> Dict[str, Any]:
    """A month's purchases by whose account they went on: mine, the partner's,
    joint (views.who_paid), and the twelve months to it."""
    day = _day(today)
    with _conn() as conn:
        return views.who_paid(conn, _period(month, day), day)


@api_router.get("/who-saved")
def who_saved(month: Optional[str] = Query(default=None, pattern=views.PERIOD_PATTERN),
              today: Optional[str] = None) -> Dict[str, Any]:
    """A month's transfers into savings and investments by whose account the
    money left, and the twelve months to it (views.who_saved)."""
    day = _day(today)
    with _conn() as conn:
        return views.who_saved(conn, _period(month, day), day)


@api_router.get("/with-partner")
def with_partner(month: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
                 today: Optional[str] = None) -> Dict[str, Any]:
    """A month with the partner (roadmap N19): bills paid to a person, against what
    went, and what was shared, halved when "Split shared purchases" is on."""
    day = _day(today)
    with _conn() as conn:
        return views.with_partner(conn, month or day.strftime("%Y-%m"), day)



@api_router.get("/cards")
def cards() -> Dict[str, Any]:
    with _conn() as conn:
        return {"items": views.cards(conn)}


@api_router.get("/debts")
def debt_list(today: Optional[str] = None) -> Dict[str, Any]:
    """Every card and loan with its rate and payment, for Debts and the
    payoff planner (roadmap X11, debts.py). Read-only; kept data only."""
    with _conn() as conn:
        return debts.debts(conn, _day(today))


@api_router.get("/holdings")
def holdings() -> Dict[str, Any]:
    with _conn() as conn:
        return views.holdings(conn)


@api_router.get("/holdings/summary")
def holdings_summary(today: Optional[str] = None) -> Dict[str, Any]:
    """Investments, version 2 (roadmap X12, portfolio.py): allocation, the
    day change, income by month, realized and unrealized gains, and the
    portfolio against the S&P 500. Only what is kept: nothing is asked of
    Finnhub, Plaid or Coinbase here. Before `/holdings/{security_id}`, which
    would otherwise take "summary" for a security."""
    with _conn() as conn:
        return portfolio.summary(conn, _day(today))


@api_router.get("/staking")
def staking_ledger(today: Optional[str] = None) -> Dict[str, Any]:
    """Coinbase's staking and other rewards per coin, month and year, valued
    when received and now (roadmap X13, staking.py). The 1099-DA leaves
    these out. Kept data only; nothing is asked of Coinbase here."""
    with _conn() as conn:
        return staking.ledger(conn, _day(today))


@api_router.get("/holdings/{security_id}")
def holding(security_id: str) -> Dict[str, Any]:
    """One security's detail: cost, gain, share, accounts and activity."""
    with _conn() as conn:
        detail = views.holding(conn, security_id, date.today(), activity_days=sync.ACTIVITY_DAYS)
        # Plaid's raw lots give way to lots as rows (taxes.py, roadmap N21):
        # the broker's, else first in, first out from the activity, labeled
        # so; for the partner, only those in her own and joint accounts.
        detail.pop("lots", None)
        detail["tax_lots"] = taxes.holding_lots(conn, security_id, date.today(), partner=_partner())
        return detail


def _tax_year(year: Optional[int], today: Optional[str]) -> Dict[str, Any]:
    with _conn() as conn:
        return taxes.tax_year(conn, year, _day(today), partner=_partner())


@api_router.get("/taxes")
def tax_year(year: Optional[int] = Query(default=None, ge=2000, le=2100), today: Optional[str] = None) -> Dict[str, Any]:
    """A tax year (roadmap L3, taxes.py): sales by short and long term,
    assumed first in, first out, possible wash sales flagged, and dividends,
    interest (banks' too) and Coinbase's rewards. Estimates; the 1099s are the record.
    Not on the partner's allow-list (core/access.py)."""
    return _tax_year(year, today)


@api_router.get("/taxes/8949")
def tax_year_8949(year: Optional[int] = Query(default=None, ge=2000, le=2100),
                  today: Optional[str] = None) -> Dict[str, Any]:
    """The year's sales as a Form 8949-style CSV, answered as JSON
    (`filename`, `csv`, `count`) for the screen to save, as Activity's export is."""
    answer = _tax_year(year, today)
    return {"filename": "money-8949-estimate-{}.csv".format(answer["year"]), "csv": taxes.csv_8949(answer),
            "count": len(answer["sales"])}


@api_router.get("/net-worth")
def net_worth() -> Dict[str, Any]:
    with _conn() as conn:
        return views.net_worth(conn)


@api_router.get("/signals")
def signal_items() -> Dict[str, Any]:
    with _conn() as conn:
        return {"items": signals.items(conn)}


# ── One purchase ──────────────────────────────────────────────────────────────

@api_router.get("/transactions/{tx_id}")
def transaction(tx_id: str) -> Dict[str, Any]:
    with _conn() as conn:
        return privacy.show(_tx_or_404(conn, tx_id))


@api_router.get("/transactions/{tx_id}/unlocked")
def transaction_unlocked(tx_id: str, request: Request) -> Dict[str, Any]:
    """The whole private purchase. Face ID guards it (decided Nov 1, on by
    default): while it is on, only a request carrying a fresh unlock
    (passkeys.py) gets an answer. 423, never 401: a 401 is the app's "Sign in
    again" banner, and nothing here is about signing in."""
    with _conn() as conn:
        row = _tx_or_404(conn, tx_id)
        if row["private"] and not passkeys.open_to(conn, request.headers.get(passkeys.HEADER)):
            raise HTTPException(status_code=423, detail="Face ID first")
        return privacy.unlocked(row)


@api_router.patch("/transactions/{tx_id}")
def update_transaction(tx_id: str, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    with _conn(write=True) as conn:
        row = _tx_or_404(conn, tx_id)
        _tx_for_partner(row)
        offer = None
        undo = None
        if "category" in body:
            category = body["category"]
            if category is not None and not conn.execute("SELECT 1 FROM categories WHERE id = ?",
                                                         (category,)).fetchone():
                raise HTTPException(status_code=400, detail="no category {}".format(category))
            # What it was, for /transactions/batch/undo: a PATCH back made a guess "You chose it",
            # looked over, and told the sorter twice (review Nov 15).
            before = {k: row[k] for k in ("category", "category_source", "category_reason", "guess",
                                          "looked_at", "updated_at")}
            before.update(id=tx_id, to=category)
            conn.execute("UPDATE transactions SET category=?, category_source='you', category_reason='You chose it', "
                         "guess=0, looked_at=COALESCE(looked_at, ?), updated_at=? WHERE id=?",
                         (category, store.now(), store.now(), tx_id))
            if category and not row["private"]:
                sorting.record_choice(conn, row["merchant_key"], category)
                before["choice"] = row["merchant_key"]
                offer = sorting.rule_offer(conn, row["merchant_key"], category)
            undo = batch._record(conn, "category", [before], 1)
        if "kind" in body:
            if body["kind"] not in ("spend", "income", "transfer", "card_payment", "saving", "refund"):
                raise HTTPException(status_code=400, detail="unknown kind {}".format(body["kind"]))
            conn.execute("UPDATE transactions SET kind=?, kind_source='you' WHERE id=?", (body["kind"], tx_id))
        if "note" in body:
            # Each person's own note (migration 036): `note` is the asker's, so hers never writes over his.
            column = "partner_note" if _partner() else "note"
            conn.execute("UPDATE transactions SET {}=? WHERE id=?".format(column), (str(body["note"] or "")[:500], tx_id))
        if "shared" in body:
            conn.execute("UPDATE transactions SET shared=? WHERE id=?", (1 if body["shared"] else 0, tx_id))
        if "looked" in body:
            conn.execute("UPDATE transactions SET looked_at=? WHERE id=?",
                         (store.now() if body["looked"] else None, tx_id))
        if any(k in body for k in ("category", "kind", "looked")):
            who.noted(conn, "purchase", [tx_id])
        result = privacy.show(store.transaction(conn, tx_id))
    # The offer names the shop, so it never comes back for a private purchase.
    if offer and _partner():
        if (row["own_name"] or "").strip():
            # Renamed by itself, the purchase is no shop's to her (views.shops): an offer would tie
            # it to the shop the bank named (review Nov 20, M1).
            offer = None
        else:
            # Her name for the shop and her key to it, never the bank's words (privacy._as_renamed).
            # Her "Make the rule" sends the purchase's id, so the alias is only for reading.
            with _conn() as conn:
                offer = dict(offer, merchant_key=privacy.key_for_her(conn, offer["merchant_key"]),
                             shop=result.get("shown_name") or result.get("name"))
    elif offer:
        offer = dict(offer, shop=row["shop_rename"] or row["merchant_name"] or row["name"])
    return {"transaction": result, "offer_rule": offer, "undo": undo}


@api_router.get("/transactions/{tx_id}/split")
def transaction_split(tx_id: str) -> Dict[str, Any]:
    """A purchase's lines (roadmap X6), as its sheet shows them: a private
    one's without their notes, as its own note is never sent (P1)."""
    with _conn() as conn:
        row = _tx_or_404(conn, tx_id)
        if _private_to_partner(row):
            # Its lines would say what it was bought for.
            return {"id": row["id"], "amount": round(float(row["amount"]), 2), "private": True, "split": False,
                    "lines": []}
        return splits.shown(conn, row)


@api_router.put("/transactions/{tx_id}/split")
def split_transaction(tx_id: str, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Split a purchase into `lines` ({amount, category, note, shared}, the
    amount in dollars of the purchase), which must add up to it; no lines
    makes it one purchase again. Answers the lines, the purchase and `undo`
    for /transactions/{tx_id}/split/undo."""
    lines = body.get("lines")
    if lines is not None and not isinstance(lines, list):
        raise HTTPException(status_code=400, detail="lines is a list")
    with _conn(write=True) as conn:
        _tx_for_partner(_tx_or_404(conn, tx_id))
        answer = splits.set_lines(conn, tx_id, lines or [])
        return dict(answer, transaction=privacy.show(store.transaction(conn, tx_id)))


@api_router.post("/transactions/{tx_id}/split/undo")
def split_undo(tx_id: str, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Undo a split: the lines it had before (none: one purchase again),
    unless they have changed since."""
    with _conn(write=True) as conn:
        if batch.kind_of(conn, body.get("undo")) != "split":
            raise HTTPException(status_code=400, detail="that isn't a split")
        _tx_for_partner(_tx_or_404(conn, tx_id))
        rows = json.loads(conn.execute("SELECT rows FROM undo_batches WHERE id = ?",
                                       (body.get("undo"),)).fetchone()["rows"] or "[]")
        if any(str(r.get("id")) != tx_id for r in rows):
            # The path's purchase is the one checked above, so the split undone must be its own.
            raise HTTPException(status_code=400, detail="that undo is for another purchase")
        if _partner() and not _hers_to_undo(conn, body.get("undo")):
            raise HTTPException(status_code=403, detail="That is not yours to undo.")
        done = batch.undo(conn, body.get("undo"))
        row = _tx_or_404(conn, tx_id)
        return dict(splits.shown(conn, row), restored=done["restored"], transaction=privacy.show(row))


def _face_id_for(conn: sqlite3.Connection, row: sqlite3.Row, request: Request) -> None:
    """Changing a private purchase's privacy can show its shop (now, or on a
    date moved into the past), so it takes the same Face ID as looking."""
    if row["private"] and not passkeys.open_to(conn, request.headers.get(passkeys.HEADER)):
        raise HTTPException(status_code=423, detail="Face ID first")


@api_router.post("/transactions/{tx_id}/private")
def make_private(tx_id: str, request: Request, body: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    with _conn(write=True) as conn:
        _face_id_for(conn, _tx_or_404(conn, tx_id), request)
        privacy.make_private(conn, tx_id, str(body.get("label") or ""), body.get("until") or None)
        return privacy.show(store.transaction(conn, tx_id))


@api_router.get("/transactions/{tx_id}/shop-private")
def transaction_shop_private(tx_id: str) -> Dict[str, Any]:
    """Whether this purchase's shop is kept private now (the private list or
    a private rule), so its sheet offers "Stop keeping the shop private"
    only then: yes or no, never which shop."""
    with _conn() as conn:
        return {"kept": shops.kept_private_shop(conn, tx_id)}


@api_router.delete("/transactions/{tx_id}/private")
def make_public(tx_id: str, request: Request) -> Dict[str, Any]:
    with _conn(write=True) as conn:
        _face_id_for(conn, _tx_or_404(conn, tx_id), request)
        privacy.make_public(conn, tx_id)
        return privacy.show(store.transaction(conn, tx_id))


# ── Names (roadmap X5: "overwrite the name of a vendor", Nov 7) ─────

@api_router.post("/transactions/{tx_id}/name")
def rename_purchase(tx_id: str, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """A name for this purchase's shop (`scope` 'shop', every purchase from
    it, now and later) or for this purchase only ('this'). An empty name
    takes the name back. Never for a private purchase (names.py)."""
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="send a name")
    with _conn(write=True) as conn:
        done = names.rename(conn, tx_id, body.get("name"), str(body.get("scope") or "shop"))
        return {"transaction": privacy.show(store.transaction(conn, tx_id)), "undo": done["undo"]}


@api_router.post("/transactions/{tx_id}/name/undo")
def undo_rename(tx_id: str, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Puts back the names a rename found (its `undo`)."""
    with _conn(write=True) as conn:
        names.undo(conn, tx_id, body)
        return {"transaction": privacy.show(store.transaction(conn, tx_id))}


@api_router.get("/shop-names")
def shop_names() -> Dict[str, Any]:
    """Settings' renamed shops: yours beside the bank's. A shop kept private
    is only counted (`hidden`)."""
    with _conn() as conn:
        return names.listing(conn)


@api_router.post("/shop-names")
def put_shop_name(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """A shop's name by its key: Settings' Undo after an edit or a remove."""
    with _conn(write=True) as conn:
        return names.put(conn, body.get("merchant_key"), body.get("name"))


@api_router.patch("/shop-names/{name_id}")
def edit_shop_name(name_id: int, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    with _conn(write=True) as conn:
        return names.edit(conn, name_id, body.get("name"))


@api_router.delete("/shop-names/{name_id}")
def remove_shop_name(name_id: int) -> Dict[str, Any]:
    """Back to the bank's name, for every purchase from the shop."""
    with _conn(write=True) as conn:
        return names.remove(conn, name_id)


# ── Merged shops (roadmap X5: "rename and merge duplicate merchants") ────────

@api_router.get("/shop-merges")
def shop_merges() -> Dict[str, Any]:
    """Settings' merged shops. A merge with a shop kept private is only
    counted (`hidden`)."""
    with _conn() as conn:
        return merges.listing(conn)


@api_router.post("/shop-merges")
def merge_shops(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """`merchant_key`'s purchases count as `into`'s shop (merges.py). Never a
    shop kept private (404, the key never echoed)."""
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="send merchant_key and into")
    with _conn(write=True) as conn:
        return merges.merge(conn, body.get("merchant_key"), body.get("into"))


@api_router.post("/shop-merges/unmerge")
def unmerge_shop(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    with _conn(write=True) as conn:
        return merges.unmerge(conn, body.get("merchant_key") if isinstance(body, dict) else None)


@api_router.post("/shop-merges/undo")
def undo_shop_merge(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Puts back the merges a merge or an unmerge changed (its `undo`)."""
    with _conn(write=True) as conn:
        return merges.put_back(conn, body.get("before") if isinstance(body, dict) else None)


@api_router.post("/shops/find")
def find_shops(body: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """Shops to merge with, by words in the body (never the address: P6),
    leaving out `not`. Never a shop kept private."""
    body = body if isinstance(body, dict) else {}
    with _conn() as conn:
        return merges.find(conn, body.get("q"), str(body.get("not") or "") or None)


# ── A selection (Activity's Select: the owner's waves, 2026-11-07) ─────────────

# What she may undo: the kinds of change she may make (the gate and the routes
# refuse her the rest), so a guessed id never undoes one of his.
PARTNER_UNDOES = ("category", "not_recurring", "tag", "untag", "split", "shop_tag", "shop_tag_stop", "rule")
BATCH_ACTIONS = ("category", "not_recurring", "rule", "private", "tag", "untag", "looked", "rename")


def _picked_ids(conn: sqlite3.Connection, body: Dict[str, Any]) -> Any:
    """The purchases a selection means, as _selected_ids reads them, without any
    private purchase when she asks: her picks never reach one."""
    ids = _selected_ids(conn, body)
    if not _partner() or not ids:
        return ids
    ids = [str(i) for i in ids]
    secret = set()
    for at in range(0, len(ids), 500):
        part = ids[at:at + 500]
        secret |= {r[0] for r in conn.execute(
            "SELECT id FROM transactions WHERE private = 1 AND id IN ({})".format(",".join("?" * len(part))), part)}
    kept = [i for i in ids if i not in secret]
    if not kept:
        raise HTTPException(status_code=400, detail="Nothing matches")
    return kept


def _selected_ids(conn: sqlite3.Connection, body: Dict[str, Any]) -> Any:
    """The purchases a selection means: `ids`, or (2026-11-09, "search for
    everything from a vendor and create a rule or rename or tag") `match`,
    Activity's whole list as filtered, the same filters and words as POST
    /search, read here so the words never reach an address (P6)."""
    match = body.get("match") if isinstance(body, dict) else None
    if not isinstance(match, dict):
        return body.get("ids") if isinstance(body, dict) else None
    filters = _her_shop(conn, _filters_from(match))
    filters.pop("before", None)
    q = str(match.get("q") or "")[:100]
    if not filters and not q.strip():
        # No filter and no words is every purchase (review, Nov 15, F16): refused, as no ids is.
        raise HTTPException(status_code=400, detail="pick at least one purchase")
    try:
        where, args = views.activity_where(q=q, **filters)
    except ValueError as err:
        raise HTTPException(status_code=422, detail="Not a date, amount or position: {}".format(err))
    ids = [r[0] for r in conn.execute(
        "SELECT t.id FROM transactions t JOIN accounts a ON a.id = t.account_id "
        "LEFT JOIN categories c ON c.id = t.category WHERE " + where + " ORDER BY t.date DESC, t.id DESC LIMIT ?",
        args + [batch.MOST + 1]).fetchall()]
    if not ids:
        raise HTTPException(status_code=400, detail="Nothing matches")
    if len(ids) > batch.MOST:
        raise HTTPException(status_code=400, detail="More than {:,} match. Narrow the search first.".format(batch.MOST))
    return ids


@api_router.post("/transactions/batch/preview")
def batch_preview(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """What the picked purchases' actions would touch, in numbers: whether
    they share a shop, what a rule to `category` would move, how many
    recurring payments they are charges of, how many are new, and the tags
    on them. Never a private shop's name: `shop` (its key and name, to open
    or rename it) only when they share one that nothing private is at."""
    with _conn() as conn:
        return batch.preview(conn, _picked_ids(conn, body), body.get("category") or None)


@api_router.post("/transactions/batch")
def batch_action(request: Request, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """One action on every picked purchase, in one transaction: `category`
    (with `category`), `not_recurring`, `rule` (with `category`; they must
    share a shop), `tag` or `untag` (with `tag`, its words: roadmap X7) or
    `private` (with `label`, `until`; Face ID first; with `every`, the
    shop they share goes on the private list, every purchase from it now and
    later), `looked` (looked over; Undo is /review/unaccept with its `ids`
    and `guessed`) or `rename` (with `name`: the shop they share, every
    purchase from it). `ids`, or `match` for Activity's whole list as
    filtered (_picked_ids). The answer carries `undo` for
    /transactions/batch/undo (a rename's for /transactions/{id}/name/undo)."""
    action = body.get("action")
    if action not in BATCH_ACTIONS:
        raise HTTPException(status_code=400, detail="action must be one of {}".format(", ".join(BATCH_ACTIONS)))
    if _partner() and action in ("private", "rename"):
        # Privacy and a shop's name are his.
        raise HTTPException(status_code=403, detail="That is not yours to change.")
    with _conn(write=True) as conn:
        ids = _picked_ids(conn, body)
        if action in ("category", "looked"):
            who.noted(conn, "purchase", [r["id"] for r in batch.picked(conn, ids)])
        if action == "category":
            return batch.set_category(conn, ids, body.get("category") or None)
        if action == "not_recurring":
            return batch.not_recurring(conn, ids)
        if action == "tag":
            return tags.tag_many(conn, batch.picked(conn, ids), body.get("tag"))
        if action == "untag":
            return tags.untag_many(conn, batch.picked(conn, ids), body.get("tag"))
        if action == "looked":
            return batch.looked(conn, ids)
        if action in ("rule", "rename") or (action == "private" and body.get("every")):
            rows = batch.picked(conn, ids)
            if not batch.one_shop(conn, rows):
                raise HTTPException(status_code=400, detail="That needs purchases from one shop")
            first = store.transaction(conn, rows[0]["id"])
            if action == "rule":
                return _rule_from(conn, first, {"category": body.get("category")})
            if action == "rename":
                if any(r["private"] for r in rows):
                    raise HTTPException(status_code=400, detail="A private purchase shows only its private name")
                done = names.rename(conn, first["id"], body.get("name"), "shop")
                return {"renamed": len(rows), "undo": {"transaction_id": first["id"], "before": done["undo"]}}
        # Private: the same Face ID as unlocking one, asked before anything is hidden.
        if not passkeys.open_to(conn, request.headers.get(passkeys.HEADER)):
            raise HTTPException(status_code=423, detail="Face ID first")
        if body.get("every"):
            return shops.keep_private(conn, first, str(body.get("label") or "")[:80], whole=True)
        return batch.make_private(conn, ids, str(body.get("label") or ""), body.get("until") or None)


def _hers_to_undo(conn: sqlite3.Connection, batch_id: Any) -> bool:
    """Whether an Undo batch is one she made (migration 039): his, and the app's own, are not hers."""
    row = conn.execute("SELECT who FROM undo_batches WHERE id = ?", (batch_id,)).fetchone()
    return row is not None and row["who"] == "partner"


@api_router.post("/transactions/batch/undo")
def batch_undo(request: Request, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Undo for an action on a selection: what each was, put back, leaving
    anything changed since. Making them ordinary again shows their shops, so
    a private batch's Undo takes Face ID like "Make it ordinary"."""
    with _conn(write=True) as conn:
        kind = batch.kind_of(conn, body.get("undo"))
        if _partner() and (kind not in PARTNER_UNDOES or not _hers_to_undo(conn, body.get("undo"))):
            # Never one of his privacy changes or a rename, and never any change of his: batch ids are
            # sequential, so she could name one (review, Nov 15, F5).
            raise HTTPException(status_code=403, detail="That is not yours to undo.")
        if _partner() and kind == "rule" and "name_rules" in str(conn.execute(
                "SELECT rows FROM undo_batches WHERE id = ?", (body.get("undo"),)).fetchone()[0]):
            raise HTTPException(status_code=403, detail="That is not yours to undo.")
        if kind == "auto_accept":
            raise HTTPException(status_code=400, detail="that is a night's accept: /review/auto/undo")
        # A shop's private list entry, undone, shows its purchases again too.
        if kind in ("private", "private_shop") and not passkeys.open_to(conn, request.headers.get(passkeys.HEADER)):
            raise HTTPException(status_code=423, detail="Face ID first")
        return batch.undo(conn, body.get("undo"))


# ── Tags (roadmap X7) ─────────────────────────────────────────────────────────

def _tag_for_partner(conn: sqlite3.Connection, tag_id: int) -> None:
    """A tag only private purchases have is not in her list, so it is no tag at all: the answer an id
    nothing has gets. One on ordinary purchases too is hers to change on those (tags._rename_hers)."""
    if _partner() and tags._only_on_private(conn, tag_id):
        raise LookupError("no tag {}".format(tag_id))


@api_router.get("/tags")
def tag_list() -> Dict[str, Any]:
    """Every tag with how many purchases have it, and the suggested ones not
    made yet. His words, so the app shows them; Claude is never sent one."""
    with _conn() as conn:
        return tags.every(conn)


@api_router.patch("/tags/{tag_id}")
def rename_tag(tag_id: int, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """A new `name` everywhere; another tag's name makes the two one."""
    with _conn(write=True) as conn:
        _tag_for_partner(conn, tag_id)
        return tags.rename(conn, tag_id, body.get("name"))


@api_router.delete("/tags/{tag_id}")
def delete_tag(tag_id: int) -> Dict[str, Any]:
    """Off every purchase and out of the list; `undo` (for
    /transactions/batch/undo) puts it back on all of them."""
    with _conn(write=True) as conn:
        _tag_for_partner(conn, tag_id)
        return tags.remove(conn, tag_id)


@api_router.get("/transactions/{tx_id}/tags")
def transaction_tags(tx_id: str) -> Dict[str, Any]:
    with _conn() as conn:
        _tx_or_404(conn, tx_id)
        return tags.on_purchase(conn, tx_id)           # a private purchase's tags are not hers (tags.of)


@api_router.put("/transactions/{tx_id}/tags")
def set_transaction_tags(tx_id: str, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """The purchase's tags become `names`; the sheet's Undo sends the ones before."""
    names = body.get("names")
    if not isinstance(names, list):
        raise HTTPException(status_code=400, detail="names is a list")
    with _conn(write=True) as conn:
        _tx_for_partner(_tx_or_404(conn, tx_id))
        return tags.set_for(conn, tx_id, names)


@api_router.post("/shops/tag")
def tag_shop(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """One tag on every purchase from a shop (`shop`, its key, in the body),
    and with `future` (true unless sent false) on every one that comes later
    (migration 028; 2026-11-09: "If I tag a shop, I want future purchases
    tagged the same"). Never a private shop: its purchases aren't found by
    it. `undo` (for /transactions/batch/undo) takes the tag off those it
    tagged and stops the rule it made."""
    if not isinstance(body, dict) or not body.get("shop"):
        raise HTTPException(status_code=400, detail="say which shop")
    with _conn(write=True) as conn:
        key = privacy.key_from_her(conn, str(body["shop"]))
        if key is None:
            raise HTTPException(status_code=404, detail="no such shop")
        hidden = privacy.shops_named_apart(conn)
        if key in hidden or (store.shop_key(conn, key) or key) in hidden:
            raise HTTPException(status_code=404, detail="no such shop")   # never echo the key
        # The shop as she sent it: `_her_shop` turns her alias into the shop once. The key already
        # resolved here is a renamed shop's bank-words key, which to her is no shop (review Nov 20, L1).
        rows = batch.picked(conn, _picked_ids(conn, {"match": {"shop": str(body["shop"])}}))
        if _partner():
            rows = [r for r in rows if not r["private"]]      # her tag never reaches his private purchase
        return tags.tag_shop(conn, key, rows, body.get("tag"), body.get("future", True) is not False)


@api_router.delete("/shop-tags/{rule_id}")
def stop_shop_tag(rule_id: int) -> Dict[str, Any]:
    """Later purchases from the shop no longer get the tag; those that have
    it keep it. `undo` puts the rule back."""
    with _conn(write=True) as conn:
        if _partner():
            # A private shop's tag rule is not hers to see, so not hers to stop by id (review, Nov 15, F20).
            row = conn.execute("SELECT merchant_key FROM shop_tags WHERE id = ?", (rule_id,)).fetchone()
            if row is not None and row["merchant_key"] in privacy.shops_named_apart(conn):
                raise HTTPException(status_code=404, detail="no shop tag {}".format(rule_id))
        return tags.stop_shop_tag(conn, rule_id)


@api_router.get("/labels")
def labels() -> Dict[str, Any]:
    """Your recent labels for private purchases, offered one tap away."""
    with _conn() as conn:
        rows = conn.execute("SELECT private_label, MAX(updated_at) AS at FROM transactions "
                            "WHERE private_label != '' GROUP BY private_label ORDER BY at DESC LIMIT 8").fetchall()
    return {"items": [r["private_label"] for r in rows]}


# ── Categories, rules, privacy lists, settings ────────────────────────────────

# Each parent, then its subcategories, in the parent's place.
CATEGORY_ORDER = ("ORDER BY COALESCE((SELECT p.sort FROM categories p WHERE p.id = c.parent), c.sort), "
                  "c.parent IS NOT NULL, c.sort, c.name")


def _category_out(row: Any) -> Dict[str, Any]:
    """A category as the screens get it: to her, its stored carry is the one without his private
    purchases (Neon review, Nov 22, #21)."""
    d = dict(row)
    shared = d.pop("rollover_carry_shared", None)
    if _partner() and "rollover_carry" in d:
        d["rollover_carry"] = shared or 0.0
    return d


@api_router.get("/categories")
def category_list() -> Dict[str, Any]:
    """Every category, each parent followed by its subcategories. A
    subcategory carries `parent`; a top-level one lists its `children`."""
    with _conn() as conn:
        items = [_category_out(r) for r in conn.execute("SELECT c.* FROM categories c " + CATEGORY_ORDER)]
    for item in items:
        if item["parent"] is None:
            item["children"] = [c["id"] for c in items if c["parent"] == item["id"]]
    return {"items": items}


def _slug(name: str) -> str:
    out = "".join(ch if ch.isalnum() else "_" for ch in name.lower())
    return "_".join(part for part in out.split("_") if part)[:32] or "type"


@api_router.post("/categories")
def create_category(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """A subcategory under a top-level category (Settings' "Add a type"): its
    id comes from its name, its kind from its parent. One level only.
    Without `parent`, a new top-level spending category (roadmap N23: the
    thirteen were all there was), last in the list."""
    name = str(body.get("name") or "").strip()[:40]
    parent_id = body.get("parent")
    if not name:
        raise HTTPException(status_code=400, detail="a category needs a name")
    if not parent_id:
        with _conn(write=True) as conn:
            if conn.execute("SELECT 1 FROM categories WHERE parent IS NULL AND lower(name) = lower(?)",
                            (name,)).fetchone():
                raise HTTPException(status_code=400, detail="there is already a category called {}".format(name))
            base = _slug(name)
            new_id, n = base, 2
            while conn.execute("SELECT 1 FROM categories WHERE id = ?", (new_id,)).fetchone():
                new_id, n = "{}_{}".format(base, n), n + 1
            sort = conn.execute("SELECT MAX(sort) FROM categories").fetchone()[0] or 0
            conn.execute("INSERT INTO categories (id, name, kind, sort, parent) VALUES (?, ?, 'spend', ?, NULL)",
                         (new_id, name, sort + 1))
            who.noted(conn, "category", [new_id])
            return _category_out(conn.execute("SELECT * FROM categories WHERE id = ?", (new_id,)).fetchone())
    with _conn(write=True) as conn:
        parent = conn.execute("SELECT * FROM categories WHERE id = ?", (str(parent_id),)).fetchone()
        if parent is None:
            raise HTTPException(status_code=400, detail="no category {}".format(parent_id))
        if parent["parent"] is not None:
            raise HTTPException(status_code=400, detail="subcategories go one level deep, and {} is already "
                                                        "one".format(parent["name"]))
        if conn.execute("SELECT 1 FROM categories WHERE parent = ? AND lower(name) = lower(?)",
                        (parent["id"], name)).fetchone():
            raise HTTPException(status_code=400, detail="{} already has {}".format(parent["name"], name))
        base = _slug(name)
        new_id, n = base, 2
        while conn.execute("SELECT 1 FROM categories WHERE id = ?", (new_id,)).fetchone():
            new_id, n = "{}_{}".format(base, n), n + 1
        sort = conn.execute("SELECT MAX(sort) FROM categories WHERE parent = ?", (parent["id"],)).fetchone()[0]
        conn.execute("INSERT INTO categories (id, name, kind, sort, parent) VALUES (?, ?, ?, ?, ?)",
                     (new_id, name, parent["kind"], (sort if sort is not None else parent["sort"]) + 1, parent["id"]))
        who.noted(conn, "category", [new_id])
        return _category_out(conn.execute("SELECT * FROM categories WHERE id = ?", (new_id,)).fetchone())


@api_router.patch("/categories/{category_id}")
def update_category(category_id: str, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    sets, args = [], []
    if "name" in body:
        name = str(body["name"] or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="a category needs a name")
        sets.append("name=?")
        args.append(name[:40])
    if "target" in body:
        target = body["target"]
        if target is not None and (not isinstance(target, (int, float)) or target < 0):
            raise HTTPException(status_code=400, detail="target must be a positive number or empty")
        sets.append("target=?")
        args.append(target)
    if "hidden" in body:
        sets.append("hidden=?")
        args.append(1 if body["hidden"] else 0)
    this_month = date.today().strftime("%Y-%m")
    if "rollover" in body:
        # Rolling over starts with this month: what came before isn't carried.
        on = bool(body["rollover"])
        sets += ["rollover=?", "rollover_since=?", "rollover_carry=?", "rollover_carry_shared=?"]
        args += [1 if on else 0, this_month if on else None, 0, 0]
    if not sets:
        raise HTTPException(status_code=400, detail="nothing to change")
    with _conn(write=True) as conn:
        before = conn.execute("SELECT * FROM categories WHERE id = ?", (category_id,)).fetchone()
        if before is not None and before["parent"] and (
                ("target" in body and body["target"] is not None) or body.get("rollover")):
            # A subcategory counts in its parent, whose target covers it.
            raise HTTPException(status_code=400, detail="{} counts in the category it belongs to: set the "
                                                        "target there".format(before["name"]))
        if (before is not None and "target" in body and "rollover" not in body and before["rollover"]
                and before["target"] != body["target"]):
            # A new target counts from this month: fold in what the old one
            # carried until now, so it never rewrites the months before.
            # Both carries, whoever changed it: his with his private purchases, the shared one without
            # (Neon review, Nov 22, #21: her edit stored hers as his, and his stored his for her).
            with access.as_the_app():
                carry = insights.carried(before, this_month, insights.MonthlySpend(conn))
            shared = insights.carried(before, this_month, insights.MonthlySpend(conn, private=False))
            sets += ["rollover_since=?", "rollover_carry=?", "rollover_carry_shared=?"]
            args += [this_month, carry or 0.0, shared or 0.0]
        if conn.execute("UPDATE categories SET {} WHERE id=?".format(", ".join(sets)),
                        args + [category_id]).rowcount == 0:
            raise HTTPException(status_code=404, detail="no category {}".format(category_id))
        who.noted(conn, "category", [category_id])
        return _category_out(conn.execute("SELECT * FROM categories WHERE id = ?", (category_id,)).fetchone())


def _levels(conn: sqlite3.Connection) -> Dict[Optional[str], List[str]]:
    """Every category's id by level, in the order the screens show them: the
    top-level ones under None, each one's subcategories under its id."""
    out: Dict[Optional[str], List[str]] = {None: []}
    for r in conn.execute("SELECT id, parent FROM categories ORDER BY sort, name"):
        out.setdefault(r["parent"], []).append(r["id"])
    return out


def reorder_categories(conn: sqlite3.Connection, parent: Optional[str], ids: List[str]) -> List[str]:
    """Puts one level's categories in the order of `ids` (the top level when
    `parent` is None, else that category's subcategories). Those not listed
    keep their places among the rest; the listed ones take the places the
    listed ones held. Every `sort` is then written afresh so that a plain
    ORDER BY sort reads as the tree: each top-level category a hundred apart
    (more, with very many subcategories), its subcategories just after it.
    Returns the level's order as it was, for Undo."""
    levels = _levels(conn)
    if parent is not None and parent not in levels[None]:
        raise ValueError("no top-level category {}".format(parent))
    level = levels.get(parent, [])
    if not ids or len(set(ids)) != len(ids) or any(i not in level for i in ids):
        raise ValueError("send the ids of one level's categories, each once")
    before = list(level)
    places = [n for n, i in enumerate(level) if i in set(ids)]
    for n, i in zip(places, ids):
        level[n] = i
    levels[parent] = level
    gap = 100 * (1 + max([len(v) for k, v in levels.items() if k is not None] + [0]) // 99)
    for n, top in enumerate(levels[None]):
        base = (n + 1) * gap
        conn.execute("UPDATE categories SET sort = ? WHERE id = ?", (base, top))
        for m, child in enumerate(levels.get(top, [])):
            conn.execute("UPDATE categories SET sort = ? WHERE id = ?", (base + m + 1, child))
    return before


@api_router.post("/categories/order")
def order_categories(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Settings › Categories' order (a drag, or Move up and Move down):
    `ids`, one level's categories in the order you want them, the top-level
    ones or, with `parent`, one category's subcategories. Every list of
    categories follows it (GET /categories, Spending's, Claude's prompt).
    Returns the categories as GET /categories does, and `undo`: the same
    call with the order before."""
    if not isinstance(body, dict) or not isinstance(body.get("ids"), list):
        raise HTTPException(status_code=400, detail="send ids, in order")
    parent = body.get("parent") or None
    ids = [str(i) for i in body["ids"]]
    with _conn(write=True) as conn:
        before = reorder_categories(conn, None if parent is None else str(parent), ids)
    return dict(category_list(), undo={"parent": parent, "ids": before})


def _key_from(conn: sqlite3.Connection, body: Dict[str, Any]) -> sqlite3.Row:
    tx_id = body.get("transaction_id")
    if not tx_id:
        raise HTTPException(status_code=400, detail="transaction_id is required")
    row = _tx_or_404(conn, str(tx_id))
    if not row["merchant_key"]:
        raise HTTPException(status_code=400, detail="that purchase has no shop to make a rule for")
    _tx_for_partner(row)
    if _partner() and (row["own_name"] or "").strip():
        # Renamed by itself, the purchase is no shop's to her (privacy._as_renamed gives her no key to
        # it): a rule from it is the shop the bank named, by its name in Rules (Neon review, Nov 22).
        raise HTTPException(status_code=403, detail="That purchase's shop isn't shown to you.")
    if _partner() and "private" in body:
        # Either way: `"private": false` would clear a private rule's privacy (review, Nov 15, F8).
        raise HTTPException(status_code=403, detail="Privacy is not yours to change.")
    if _partner() and _kept_private_shop(conn, row):
        # An ordinary purchase at a shop he keeps private (one he showed again): its rule, its
        # preview and a new rule for the shop are his (Neon review, Nov 22, #8).
        raise HTTPException(status_code=403, detail="That rule is not shared with you.")
    return row


def _kept_private_shop(conn: sqlite3.Connection, row: Any) -> bool:
    """Whether the purchase's shop, or the one it is merged into, is kept private as a whole."""
    kept = privacy.kept_private_keys(conn)
    return bool(row["merchant_key"]) and (row["merchant_key"] in kept
                                          or store.shop_key(conn, row["merchant_key"]) in kept)


# A rule's conditions and when it was made: blanked on a rule hidden from the partner.
RULE_CONDITIONS = ("amount_min", "amount_max", "account_id", "flag", "created_at", "updated_at")


@api_router.get("/rules")
def rules(request: Request) -> Dict[str, Any]:
    with _conn() as conn:
        rows = conn.execute("SELECT r.*, c.name AS category_name FROM rules r "
                            "LEFT JOIN categories c ON c.id = r.category ORDER BY r.created_at DESC").fetchall()
    items = []
    with _conn() as conn:
        hidden = privacy.shops_named_apart(conn)
        renamed = {r[0]: r[1] for r in conn.execute("SELECT merchant_key, name FROM shop_names")}
        hers = who.by_partner(conn, "rule")
        # Read once for every rule, not once (and a connection) per rule (review, Nov 15).
        apart = privacy.renamed_keys(conn) if _partner() else set()
        shown_names = ({r["merchant_key"]: store.shop_shown_name(conn, r["merchant_key"])
                        for r in rows if r["merchant_key"] and not (r["private"] or r["merchant_key"] in hidden)}
                       if _partner() else {})
    for r in rows:
        d = dict(r)
        # Who changed it last (who.py): "partner" for a rule she made or changed, else "me".
        d["by"] = "partner" if str(r["id"]) in hers else "me"
        if d["private"] or d["merchant_key"] in hidden:
            # The key can be the shop's cleaned name ("n:catbird"), so a
            # private rule goes out by its id and label only.
            d["label"] = privacy.FALLBACK if _partner() else (d["private_label"] or privacy.FALLBACK)
            if _partner():
                d["private_label"] = privacy.FALLBACK       # his word for it is not hers
                d["category"] = d["category_name"] = None   # nor what it is sorted to
                # Nor its conditions or when he made it (review, Nov 15, F21).
                for k in RULE_CONDITIONS:
                    if k in d:
                        d[k] = None
            d["merchant_key"] = None
        elif d["merchant_key"] in renamed:
            # A name you gave the shop since (migration 018).
            d["label"] = renamed[d["merchant_key"]]
        if _partner() and d["merchant_key"]:
            # A shop he renamed or merged reads by that name to her, its key never the bank's words.
            d["label"] = shown_names.get(d["merchant_key"]) or d["label"]
            d["merchant_key"] = privacy.key_for_her(None, d["merchant_key"], apart)
        items.append(d)
    with _conn() as conn:
        # How many purchases each has sorted where they are now: a number,
        # never which (2026-11-09: each rule says what it covers).
        # A private shop's count says how much it is used: only behind Face ID.
        open_ = passkeys.open_to(conn, request.headers.get(passkeys.HEADER)) and not _partner()
        for d, r in zip(items, rows):
            secret = r["private"] or r["merchant_key"] in hidden
            # Hers without his private purchases, as the shop's sheet counts them for her: the
            # difference would be how many (Neon review, Nov 22).
            d["covers"] = (shops.covers_shop(conn, r["merchant_key"], r["category"], private=not _partner())
                           if open_ or not secret else None)
        names = []
        for r in conn.execute("SELECT n.id, n.pattern, n.category, n.flag, n.amount_min, n.amount_max, n.account_id, "
                              "c.name AS category_name FROM name_rules n "
                              "LEFT JOIN categories c ON c.id = n.category ORDER BY n.created_at DESC").fetchall():
            d = dict(r)
            d["covers"] = shops.covers_words(conn, d["pattern"])
            if _hides_private(conn, d["pattern"]):
                d["pattern"] = None
                if _partner():
                    d["category"] = d["category_name"] = None
            elif _partner() and privacy.names_renamed(conn, d["pattern"]):
                d["pattern"] = None      # the bank's words for a purchase he renamed
            if _partner() and d["pattern"] is None:
                # Words hidden from her: how many it covers and its conditions would say where they
                # match (review, Nov 15, F21).
                d["covers"] = None
                for k in RULE_CONDITIONS:
                    if k in d:
                        d[k] = None
            names.append(d)
    return {"items": items, "names": names}


@api_router.post("/rules")
def make_rule(request: Request, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """A rule for a purchase's shop, from that purchase. Turning a private
    rule's privacy off shows the shop, so it takes Face ID first (as POST
    /private-shops/stop does)."""
    with _conn(write=True) as conn:
        row = _key_from(conn, body)
        if "private" in body and not body["private"]:
            key = row["merchant_key"] if row["private"] else store.shop_key(conn, row["merchant_key"])
            was = conn.execute("SELECT private FROM rules WHERE merchant_key IN (?, ?)",
                               (key, row["merchant_key"])).fetchall()
            if any(r["private"] for r in was) and not passkeys.open_to(conn, request.headers.get(passkeys.HEADER)):
                raise HTTPException(status_code=423, detail="Face ID first")
        return _rule_from(conn, row, body)


def _rule_from(conn: sqlite3.Connection, row: sqlite3.Row, body: Dict[str, Any]) -> Dict[str, Any]:
    """POST /rules, and "Make a rule from these" on a selection that shares a
    shop: the rule for `row`'s shop, to body's category, moving earlier
    purchases you didn't sort by hand."""
    category = body.get("category")
    if category is not None and not conn.execute("SELECT 1 FROM categories WHERE id = ?",
                                                 (category,)).fetchone():
        raise HTTPException(status_code=400, detail="no category {}".format(category))
    label = privacy.label_for(dict(row)) if row["private"] else (row["shop_rename"] or row["merchant_name"] or row["name"])
    # A shop merged into another (merges.py) has the one shop's rule; a
    # private rule stays the shop's own, as merges never cover a private one.
    key = row["merchant_key"] if row["private"] or body.get("private") else store.shop_key(conn, row["merchant_key"])
    # A category rule says nothing about privacy unless it's asked to: a
    # shop already private by rule stays private (review, 2026-11-06; it
    # used to be switched off by any later category rule).
    existing = conn.execute("SELECT merchant_key, label, private, private_label FROM rules WHERE merchant_key = ?",
                            (key,)).fetchone()
    if existing is not None:
        # A private rule, or one for a shop kept private, is not hers to change from an ordinary
        # purchase at its shop, as PATCH /rules/{id} refuses it (review, Nov 15, F8).
        _rule_for_partner(conn, existing)
    if existing and existing["label"] and not row["private"]:
        # A rule keeps the name it has: a payee's ("Jordan Lee", from
        # Recurring's "Count it as a bill"), not this payment's bank line
        # with its confirmation number.
        label = existing["label"]
    private = bool(body["private"]) if "private" in body else bool(existing and existing["private"])
    private_label = (str(body.get("private_label") or "") if "private" in body
                     else (existing["private_label"] if existing else ""))
    changed, undo = shops.shop_rule(conn, key, category, label=label,
                                    private=private, private_label=private_label,
                                    apply_to_past=body.get("apply_to_past", True) is not False,
                                    conditions=_conditions(conn, body), only=_only_ids(body))
    rule = conn.execute("SELECT id FROM rules WHERE merchant_key = ?", (key,)).fetchone()
    if rule:
        who.noted(conn, "rule", [rule["id"]])
    # `undo` (for /transactions/batch/undo): the rule as it was, and what it moved.
    return {"ok": True, "changed": changed, "id": rule["id"] if rule else None, "undo": undo}


@api_router.get("/transactions/{tx_id}/rule")
def transaction_rule(tx_id: str) -> Dict[str, Any]:
    """The rule its shop has, if any: an id and a category, never the shop."""
    with _conn() as conn:
        row = _tx_or_404(conn, tx_id)
        if _private_to_partner(row) or (_partner() and _kept_private_shop(conn, row)):
            return {"rule": None}
        # The one shop's, when its shop is merged into another (merges.py).
        found = sorting.rule_for(conn, row["merchant_key"]) if row["merchant_key"] else None
        rule = conn.execute("SELECT r.id, r.category, c.name AS category_name FROM rules r "
                            "LEFT JOIN categories c ON c.id = r.category WHERE r.id = ?",
                            (found["id"],)).fetchone() if found else None
    return {"rule": dict(rule) if rule and rule["category"] else None}


REPEAT_FIELDS = ("id", "cadence", "kind", "next_date", "status", "answer", "average", "last_amount", "variable",
                 "source", "amount_min", "amount_max", "day_window")


def _repeats(conn: sqlite3.Connection, row: sqlite3.Row) -> Dict[str, Any]:
    """Whether this purchase is a charge of a recurring stream, the shop's
    other streams on its account (Amazon Prime beside an ordinary order),
    how often one like it seems to come, and each cadence's usual window in
    days. Never the shop's name: a private purchase's sheet asks too."""
    stream = recurring.belongs(conn, row)
    apart = privacy.StreamsApart(conn) if _partner() else None
    others = [s for s in recurring.at_shop(conn, row) if (stream is None or s["id"] != stream["id"])
              and not (apart and apart.hides(s))]
    return {"stream": {f: stream[f] for f in REPEAT_FIELDS} if stream else None,
            "others": [{f: s[f] for f in REPEAT_FIELDS} for s in others],
            "suggested": recurring.suggest_for(conn, row),
            "windows": recurring.windows()}


def _streams_hidden_from_partner(conn: sqlite3.Connection, row: Any) -> bool:
    """Her, on a charge of a stream her Recurring omits (`privacy.StreamsApart`): its average and last
    amount are made of every charge, the private one too, so its purchase sheet shows none and
    changes none (Neon review, Nov 22, #7)."""
    stream = recurring.belongs(conn, row) if _partner() else None
    return stream is not None and privacy.StreamsApart(conn).hides(stream)


def _repeats_for_partner(conn: sqlite3.Connection, row: Any) -> None:
    if _streams_hidden_from_partner(conn, row):
        raise HTTPException(status_code=404, detail="this purchase isn't a recurring charge")


@api_router.get("/transactions/{tx_id}/repeats")
def transaction_repeats(tx_id: str) -> Dict[str, Any]:
    with _conn() as conn:
        row = _tx_or_404(conn, tx_id)
        if _private_to_partner(row) or _streams_hidden_from_partner(conn, row):
            return {"stream": None, "others": [], "suggested": None, "windows": recurring.windows()}
        return _repeats(conn, row)


@api_router.post("/transactions/{tx_id}/repeats")
def mark_repeats(tx_id: str, body: Dict[str, Any] = Body(...), today: Optional[str] = None) -> Dict[str, Any]:
    """"This repeats", from a purchase (2026-11-06): its shop joins
    Recurring as often as you say, as a subscription or a bill. A shop can
    have several (gameplan item 15): one more starts unless this purchase is
    already a charge of one, and each may have an amount range
    (`amount_min`, `amount_max`) and a number of days early or late
    (`day_window`) that its charges come within."""
    with _conn(write=True) as conn:
        row = _tx_or_404(conn, tx_id)
        _tx_for_partner(row)
        _repeats_for_partner(conn, row)
        undo = recurring.mark_with_undo(
            conn, row, str(body.get("cadence") or ""), str(body.get("kind") or "subscription"), _day(today),
            body.get("amount_min"), body.get("amount_max"), body.get("day_window"))
        return dict(_repeats(conn, row), undo=undo)


@api_router.post("/transactions/{tx_id}/repeats/undo")
def undo_repeats(tx_id: str, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """The sheet's Undo of "This repeats": the `undo` its answer carried,
    sent back. A stream the tap made goes; one it changed is put back
    exactly as it was (a found one you had called not recurring stays so)."""
    with _conn(write=True) as conn:
        row = _tx_or_404(conn, tx_id)
        _tx_for_partner(row)
        _repeats_for_partner(conn, row)
        if _partner():
            # Her Undo changes only a stream her Recurring shows (review, Nov 15, F3/F4: the snapshot is
            # the client's).
            try:
                _shown_stream(conn, int(body.get("stream_id")))
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="nothing to undo")
        recurring.undo_mark(conn, row, body)
        return _repeats(conn, row)


@api_router.delete("/transactions/{tx_id}/repeats")
def unmark_repeats(tx_id: str, forget: bool = False) -> Dict[str, Any]:
    """Not recurring after all: the same answer as Recurring's own button.
    `forget` drops the row, as if never marked, and the detector finds it
    again on the next sync if it recurs. (The sheet's Undo of "This repeats"
    is /repeats/undo, which puts back what was there.)"""
    with _conn(write=True) as conn:
        row = _tx_or_404(conn, tx_id)
        _tx_for_partner(row)
        _repeats_for_partner(conn, row)
        stream = recurring.belongs(conn, row)
        if stream is None:
            raise HTTPException(status_code=404, detail="this purchase isn't a recurring charge")
        if forget:
            conn.execute("DELETE FROM recurring WHERE id = ?", (stream["id"],))
        else:
            recurring.answer(conn, stream["id"], "not_one")
        return _repeats(conn, row)


@api_router.patch("/rules/{rule_id}")
def update_rule(rule_id: int, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """A shop's rule changed from Settings: its category, its conditions (an
    amount range, an account) and whether it flags what it sorts (roadmap
    X8). Earlier purchases you didn't sort by hand move with it unless
    apply_to_past is false, and only the ones in `only` when it is sent
    (the preview's ticks)."""
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="send the rule's changes")
    with _conn(write=True) as conn:
        rule = conn.execute("SELECT * FROM rules WHERE id = ?", (rule_id,)).fetchone()
        if rule is None:
            raise HTTPException(status_code=404, detail="no rule {}".format(rule_id))
        _rule_for_partner(conn, rule)
        category = body.get("category", rule["category"])
        if not conn.execute("SELECT 1 FROM categories WHERE id = ?", (category,)).fetchone():
            raise HTTPException(status_code=400, detail="no category {}".format(category))
        changed, undo = shops.shop_rule(conn, rule["merchant_key"], category, label=rule["label"],
                                        private=bool(rule["private"]), private_label=rule["private_label"],
                                        apply_to_past=body.get("apply_to_past", True) is not False,
                                        conditions=_conditions(conn, body), only=_only_ids(body))
        who.noted(conn, "rule", [rule_id])
    return {"ok": True, "changed": changed, "undo": undo}


@api_router.post("/rules/preview")
def rule_preview(request: Request, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Before a shop's rule moves anything already here (roadmap X8): the
    purchases it would move, each as Money's screens name it (a private one
    by its label), for a preview with a tick on each. For a new rule from
    `transaction_id`, or a changed one by `rule_id`; with the category and
    conditions it would have. By POST, as the shop is in what it answers."""
    with _conn() as conn:
        if body.get("rule_id") is not None:
            rule = conn.execute("SELECT * FROM rules WHERE id = ?", (body.get("rule_id"),)).fetchone()
            if rule is None:
                raise HTTPException(status_code=404, detail="no rule {}".format(body.get("rule_id")))
            _rule_for_partner(conn, rule)
            key, existing = rule["merchant_key"], rule
            category = body.get("category", rule["category"])
        else:
            row = _key_from(conn, body)
            key = row["merchant_key"] if row["private"] else store.shop_key(conn, row["merchant_key"])
            existing = conn.execute("SELECT * FROM rules WHERE merchant_key = ?", (key,)).fetchone()
            category = body.get("category")
            # What it lists is the shop's other purchases, by name: the same look at where a private
            # one was as opening it, so the same Face ID (review, Dec 24).
            _face_id_for(conn, row, request)
        conds = sorting._settings(existing, _conditions(conn, body))
        return sorting.rule_preview(conn, key, category, conds)


def _conditions(conn: sqlite3.Connection, body: Dict[str, Any]) -> Dict[str, Any]:
    """A rule's amount range, account and flag from a request (sorting.clean_conditions), the account checked."""
    try:
        conds = sorting.clean_conditions(body if isinstance(body, dict) else {})
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))
    if conds.get("account_id") and not conn.execute("SELECT 1 FROM accounts WHERE id = ?",
                                                    (conds["account_id"],)).fetchone():
        raise HTTPException(status_code=400, detail="no account {}".format(conds["account_id"]))
    return conds


def _only_ids(body: Dict[str, Any]) -> Optional[List[str]]:
    """The purchases already here to move, as the preview's ticks left them; None is all."""
    only = body.get("only") if isinstance(body, dict) else None
    if only is None:
        return None
    if not isinstance(only, list):
        raise HTTPException(status_code=400, detail="only is a list of purchases")
    return [str(i) for i in only][:5000]


@api_router.delete("/rules/{rule_id}")
def delete_rule(rule_id: int) -> Dict[str, Any]:
    """Stop a shop's rule, with `undo`. A private rule keeps hiding its
    shop: only its category goes (shops.stop_rule)."""
    with _conn(write=True) as conn:
        found = conn.execute("SELECT * FROM rules WHERE id = ?", (rule_id,)).fetchone()
        if found is not None:
            _rule_for_partner(conn, found)
            who.noted(conn, "rule", [rule_id])
        return shops.stop_rule(conn, "rules", rule_id)


# ── Names containing… (rules on the bank's words, 2026-11-06) ─────────

def _pattern_from(body: Dict[str, Any]) -> str:
    pattern = sorting.clean_pattern(body.get("pattern"))
    if len(pattern) < sorting.NAME_RULE_MIN:
        raise HTTPException(status_code=400, detail="At least {} letters, so the rule can't catch everything"
                            .format(sorting.NAME_RULE_MIN))
    if len(pattern) > 60:
        raise HTTPException(status_code=400, detail="At most 60 letters")
    return pattern


def _category_or_400(conn: sqlite3.Connection, category: Any) -> str:
    if not category or not conn.execute("SELECT 1 FROM categories WHERE id = ?", (category,)).fetchone():
        raise HTTPException(status_code=400, detail="no category {}".format(category))
    return str(category)


def _hides_private(conn: sqlite3.Connection, pattern: str) -> bool:
    """Words that match a private purchase's name would name it: they never
    leave the server, here or in Settings (privacy.names_private, which Ask
    Money's proposals ask too)."""
    return privacy.names_private(conn, pattern)


def _refuse_private(conn: sqlite3.Connection, body: Dict[str, Any]) -> None:
    tx_id = body.get("transaction_id")
    if tx_id and _tx_or_404(conn, str(tx_id))["private"]:
        # The sheet never offers it; the words would be the private shop's.
        raise HTTPException(status_code=400, detail="A private purchase can only have a rule for its shop")


@api_router.post("/name-rules/preview")
def name_rule_preview(request: Request, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """How many purchases the words find, and how many would move, with
    those that would move (`items`, roadmap X8's preview with a tick on
    each). For new words, or a rule changed by `rule_id` (its own words and
    category unless others are sent). In the body, not the address: they
    are a shop's name."""
    with _conn() as conn:
        _refuse_private(conn, body)
        existing = None
        pattern, category = sorting.clean_pattern(body.get("pattern")), body.get("category")
        if body.get("rule_id") is not None:
            existing = conn.execute("SELECT * FROM name_rules WHERE id = ?", (body.get("rule_id"),)).fetchone()
            if existing is None:
                raise HTTPException(status_code=404, detail="no rule {}".format(body.get("rule_id")))
            pattern = existing["pattern"]
            category = body.get("category", existing["category"])
        conds = sorting._settings(existing, _conditions(conn, body))
        seen = passkeys.open_to(conn, request.headers.get(passkeys.HEADER))
        out = dict(sorting.name_rule_preview(conn, pattern, category, private=seen))
        out.update(sorting.name_rule_items(conn, pattern, category, conds, private=seen))
        return out


@api_router.post("/name-rules")
def make_name_rule(request: Request, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    pattern = _pattern_from(body)
    with _conn(write=True) as conn:
        _refuse_private(conn, body)
        category = _category_or_400(conn, body.get("category"))
        try:
            rule_id, changed, undo = shops.name_rule(conn, pattern, category,
                                                     apply_to_past=body.get("apply_to_past", True) is not False,
                                                     conditions=_conditions(conn, body), only=_only_ids(body),
                                                     count_private=passkeys.open_to(
                                                         conn, request.headers.get(passkeys.HEADER)))
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err))
    return {"ok": True, "id": rule_id, "changed": changed, "undo": undo}


@api_router.patch("/name-rules/{rule_id}")
def update_name_rule(rule_id: int, request: Request, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    with _conn(write=True) as conn:
        rule = conn.execute("SELECT * FROM name_rules WHERE id = ?", (rule_id,)).fetchone()
        if rule is None:
            raise HTTPException(status_code=404, detail="no rule {}".format(rule_id))
        category = _category_or_400(conn, body.get("category", rule["category"]))
        _, changed, undo = shops.name_rule(conn, rule["pattern"], category,
                                           apply_to_past=body.get("apply_to_past", True) is not False,
                                           conditions=_conditions(conn, body), only=_only_ids(body),
                                           count_private=passkeys.open_to(
                                               conn, request.headers.get(passkeys.HEADER)))
    return {"ok": True, "changed": changed, "undo": undo}


@api_router.delete("/name-rules/{rule_id}")
def delete_name_rule(rule_id: int) -> Dict[str, Any]:
    """Stop a "names containing" rule, with `undo`."""
    with _conn(write=True) as conn:
        return shops.stop_rule(conn, "name_rules", rule_id)


@api_router.get("/heads-up")
def heads_up_list() -> Dict[str, Any]:
    with _conn() as conn:
        rows = conn.execute("SELECT h.*, a.name AS account_name, a.mask AS account_mask FROM heads_up h "
                            "LEFT JOIN accounts a ON a.id = h.account_id ORDER BY h.created_at DESC").fetchall()
    return {"items": [dict(r) for r in rows]}


@api_router.post("/heads-up")
def heads_up(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """"Something private coming": about this much, on this card, within these days."""
    try:
        amount = float(body.get("amount"))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="amount must be a number")
    try:
        days = int(body.get("days") or 7)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="days must be a whole number")   # was a 500 (F28)
    if not math.isfinite(amount) or amount <= 0 or not 1 <= days <= 60:
        raise HTTPException(status_code=400, detail="amount must be above 0 and days 1 to 60")
    today = date.today()
    with _conn(write=True) as conn:
        cur = conn.execute(
            "INSERT INTO heads_up (account_id, amount, opens, closes, label, category, show_after) "
            "VALUES (?,?,?,?,?,?,?)",
            (body.get("account_id") or None, amount, today.isoformat(),
             (today + timedelta(days=days)).isoformat(), str(body.get("label") or "")[:80],
             body.get("category") or None, body.get("show_after") or None))
        return dict(conn.execute("SELECT * FROM heads_up WHERE id = ?", (cur.lastrowid,)).fetchone())


@api_router.delete("/heads-up/{heads_up_id}")
def delete_heads_up(heads_up_id: int) -> Dict[str, Any]:
    with _conn(write=True) as conn:
        if conn.execute("DELETE FROM heads_up WHERE id = ?", (heads_up_id,)).rowcount == 0:
            raise HTTPException(status_code=404, detail="no heads-up {}".format(heads_up_id))
    return {"ok": True}


@api_router.get("/private-shops")
def private_shops(request: Request) -> Dict[str, Any]:
    """Shops kept private: your private list and private rules. Shown by
    shop name: this list is the one place you see them named, behind the
    same Face ID as an unlocked purchase; locked, only how many."""
    with _conn() as conn:
        return shops.kept_private(conn, passkeys.open_to(conn, request.headers.get(passkeys.HEADER)))


@api_router.post("/private-shops/stop")
def stop_private_shop(request: Request, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """"Stop keeping it private" (2026-11-09): the shop, by `merchant_key`,
    a private rule's `rule_id` or one of its purchases' `transaction_id`
    (in the body, never the address: a key can be the shop's name), is no
    longer kept private. `ordinary` (true unless sent false) also shows its
    purchases private only because of the shop; those made private one at a
    time stay private. It shows the shop, so it takes Face ID first; `undo`
    (for /transactions/batch/undo) keeps it private again."""
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="say which shop")
    with _conn(write=True) as conn:
        if not passkeys.open_to(conn, request.headers.get(passkeys.HEADER)):
            raise HTTPException(status_code=423, detail="Face ID first")
        return shops.stop_private(conn, shops.key_of(conn, body), body.get("ordinary", True) is not False)


@api_router.get("/changes")
def your_changes(request: Request, today: Optional[str] = None) -> Dict[str, Any]:
    """Settings' "Your changes" (2026-11-08): everything you've changed,
    grouped, with counts (changes.py). Read-only. Private shops are named
    only behind the same Face ID as /private-shops; a private purchase is its
    label, never its shop, unless that Face ID opened this request; a shop
    kept private is never named in any other group, only counted."""
    with _conn() as conn:
        open_ = passkeys.open_to(conn, request.headers.get(passkeys.HEADER))
        return changes.listing(conn, open_, _day(today))


@api_router.post("/private-shops")
def add_private_shop(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Every purchase from this purchase's shop private, now and later;
    everything already there becomes private too. `undo` (for
    /transactions/batch/undo, behind Face ID) shows them again."""
    with _conn(write=True) as conn:
        return shops.keep_private(conn, _key_from(conn, body), str(body.get("label") or "")[:80])


@api_router.get("/settings")
def get_settings() -> Dict[str, Any]:
    with _conn() as conn:
        return db.settings_for(conn, access.is_partner())


# The largest cushion Settings takes: far past any checking balance, short of a number that is not one.
CUSHION_MOST = 10_000_000


@api_router.patch("/settings")
def patch_settings(request: Request, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    partner = access.is_partner()
    if partner:
        # Hers to change: her own cushion and payday, by the names his use (db.PARTNER_OWN). Every
        # other setting is his (security review F6), and a body naming one changes nothing.
        theirs = [k for k in body if k not in db.PARTNER_OWN]
        if theirs:
            raise HTTPException(status_code=403, detail="Those settings are not yours to change.")
    with _conn(write=True) as conn:
        # Turning Face ID off is the one setting that would undo it for whoever
        # holds the phone, so with a passkey made it takes a check first.
        if (body.get("face_id") == "off" and passkeys.guarded(conn) and passkeys.count(conn)
                and not passkeys.valid(conn, request.headers.get(passkeys.HEADER))):
            raise HTTPException(status_code=423, detail="Face ID first")
        for key, value in body.items():
            if key == "cushion":
                try:
                    # "nan", "inf" and "1e999" are floats too, and broke Safe to spend (review, Nov 15).
                    if not math.isfinite(float(value)) or not 0 <= float(value) <= CUSHION_MOST:
                        raise ValueError
                except (TypeError, ValueError):
                    raise HTTPException(status_code=400, detail="cushion must be a number from 0 to {:,}".format(
                        CUSHION_MOST))
            if key in ("face_id", "claude_joint", "set_aside_yearly", "auto_accept", "split_shared") \
                    and value not in ("on", "off"):
                raise HTTPException(status_code=400, detail="{} must be on or off".format(key))
            if key == "partner_name":
                try:
                    value = db.clean_partner_name(value)
                except ValueError as exc:
                    raise HTTPException(status_code=400, detail=str(exc))
            if key == "payday" and value != "auto":
                try:
                    date.fromisoformat(str(value))
                except ValueError:
                    raise HTTPException(status_code=400, detail="payday must be auto or a date")
            if key in ("partner_cushion", "partner_payday") and not partner:
                # Hers alone: he has his own cushion and payday.
                raise HTTPException(status_code=403, detail="That is {}’s own setting.".format(db.partner_name(conn)))
            db.set_setting(conn, db.PARTNER_OWN[key] if partner else key, value)
        return db.settings_for(conn, partner)


# ── Face ID ───────────────────────────────────────────────────────────────────

@api_router.get("/face-id")
def face_id() -> Dict[str, Any]:
    with _conn() as conn:
        return {"on": passkeys.guarded(conn), "devices": passkeys.devices(conn),
                "unlock_seconds": passkeys.UNLOCK_SECONDS}


def _face_id_call(conn: sqlite3.Connection, fn, *args, **kwargs) -> Dict[str, Any]:
    """A failed check still uses up its challenge, so it is committed before
    the refusal goes out."""
    try:
        return fn(conn, *args, **kwargs)
    except passkeys.Locked as exc:
        raise HTTPException(status_code=423, detail=str(exc))
    except passkeys.Refused as exc:
        conn.commit()
        raise HTTPException(status_code=400, detail=str(exc))


@api_router.post("/face-id/begin")
def face_id_begin(request: Request, body: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """Asked before the tap, so the tap can go straight to Face ID: Safari
    wants the passkey call to come from the tap itself, not after a fetch."""
    with _conn(write=True) as conn:
        answer = _face_id_call(conn, passkeys.begin, request.headers.get("origin"), add=bool(body.get("add")))
        # Which devices have it, so a device without one is told before the
        # tap, not by iOS's "Scan QR code" sheet (2026-11-09).
        if answer.get("mode") in ("unlock", "elsewhere"):
            answer["devices"] = [{k: d[k] for k in ("name", "created_at", "backed_up")}
                                 for d in passkeys.devices(conn)]
        return answer


@api_router.post("/face-id/register")
def face_id_register(request: Request, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    with _conn(write=True) as conn:
        return _face_id_call(conn, passkeys.register, request.headers.get("origin"), body.get("credential") or {},
                             token=request.headers.get(passkeys.HEADER),
                             user_agent=request.headers.get("user-agent"))


@api_router.post("/face-id/unlock")
def face_id_unlock(request: Request, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    with _conn(write=True) as conn:
        return _face_id_call(conn, passkeys.unlock, request.headers.get("origin"), body.get("credential") or {})


@api_router.delete("/face-id/devices/{passkey_id}")
def face_id_remove(passkey_id: str, request: Request) -> Dict[str, Any]:
    with _conn(write=True) as conn:
        _face_id_call(conn, passkeys.remove, passkey_id, request.headers.get(passkeys.HEADER))
    return {"ok": True}


# ── Work expenses (work.py; the owner, 2026-11-12) ────────────────────────────
# The owner flags, groups and suggests; the partner reads the totals (PARTNER_RULES).

def _work_ids(body: Dict[str, Any]) -> List[str]:
    ids = body.get("ids")
    if not isinstance(ids, list) or not ids:
        raise HTTPException(status_code=400, detail="Pick the purchases first")
    return [str(i) for i in ids]


@api_router.get("/work")
def work_summary() -> Dict[str, Any]:
    """The Work expenses tile: every trip with its total, status and what is owed to the owner,
    what is flagged but on no trip, and the 'always work' shops."""
    with _conn() as conn:
        return dict(work.summary(conn), rules=work.rules(conn))


@api_router.get("/work/chart")
def work_chart(months: int = Query(default=12, ge=1, le=24), today: Optional[str] = None) -> Dict[str, Any]:
    """Per month: personal spending (Spending's own rule) and work expenses, the work ones by trip."""
    end = _day(today).replace(day=1)
    firsts = [views._shift_month(end, -back) for back in range(months - 1, -1, -1)]
    with _conn() as conn:
        return {"months": work.by_month(conn, firsts)}


@api_router.get("/work/trips")
def work_trips() -> Dict[str, Any]:
    with _conn() as conn:
        return {"items": work.trips(conn)}


@api_router.post("/work/trips")
def work_trip_add(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    with _conn(write=True) as conn:
        return work.create_trip(conn, body.get("name"), body.get("start"), body.get("end"), city=body.get("city", ""),
                                country=body.get("country", ""), lat=body.get("lat"), lon=body.get("lon"),
                                source=body.get("source", "manual"), event_ids=body.get("event_ids") or [],
                                notes=body.get("notes", ""))


@api_router.patch("/work/trips/{trip_id}")
def work_trip_edit(trip_id: int, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    allowed = {k: body[k] for k in ("name", "start", "end", "city", "country", "lat", "lon", "notes") if k in body}
    with _conn(write=True) as conn:
        return work.update_trip(conn, trip_id, **allowed)


@api_router.delete("/work/trips/{trip_id}")
def work_trip_remove(trip_id: int) -> Dict[str, Any]:
    with _conn(write=True) as conn:
        return work.remove_trip(conn, trip_id)


@api_router.post("/work/trips/{trip_id}/status")
def work_trip_status(trip_id: int, body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """open, submitted, or reimbursed (with `amount`, what came back)."""
    amount = body.get("amount")
    try:
        amount = None if amount in (None, "") else float(amount)
        if amount is not None and not math.isfinite(amount):
            raise ValueError("not finite")
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail="amount is not a number")
    with _conn(write=True) as conn:
        return work.set_status(conn, trip_id, str(body.get("status") or ""), amount)


@api_router.get("/work/trips/{trip_id}/suggest")
def work_trip_suggest(trip_id: int) -> Dict[str, Any]:
    """Purchases that look like part of the trip, with why. Nothing is flagged."""
    with _conn() as conn:
        return work.suggest(conn, trip_id)


@api_router.post("/work/flag")
def work_flag(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Flag (`on` true, the default) or unflag purchases as work expenses, optionally onto a trip."""
    on = body.get("on", True) is not False
    trip_id = body.get("trip_id")
    with _conn(write=True) as conn:
        return work.flag(conn, _work_ids(body), on, int(trip_id) if trip_id not in (None, "") else None)


@api_router.post("/work/attach")
def work_attach(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    trip_id = body.get("trip_id")
    with _conn(write=True) as conn:
        return work.attach(conn, _work_ids(body), int(trip_id) if trip_id not in (None, "") else None)


@api_router.post("/work/undo")
def work_undo(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    with _conn(write=True) as conn:
        return work.undo(conn, body.get("undo"))


@api_router.post("/work/rules/preview")
def work_rule_preview(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """The shop's past purchases an 'always work' rule would flag, to tick (a POST: the shop key stays out of an address)."""
    with _conn() as conn:
        return work.rule_preview(conn, str(body.get("merchant_key") or "")[:200])


@api_router.post("/work/rules")
def work_rule_add(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """'Always work' for a shop. `ids` (the past ones ticked in its preview) are flagged now."""
    with _conn(write=True) as conn:
        made = work.add_rule(conn, str(body.get("merchant_key") or ""), str(body.get("label") or ""))
        flagged = work.flag(conn, _work_ids(body), True) if body.get("ids") else None
        return dict(made, flagged=flagged)


@api_router.delete("/work/rules")
def work_rule_remove(body: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """`merchant_key` in the body: a shop key can be the shop's name, and stays out of addresses and
    logs (review, Nov 15, F28)."""
    key = body.get("merchant_key") if isinstance(body, dict) else None
    if not isinstance(key, str) or not key or len(key) > 200:
        raise HTTPException(status_code=400, detail="merchant_key is required")
    with _conn(write=True) as conn:
        return work.remove_rule(conn, key)


@api_router.post("/work/calendar/suggest")
def work_calendar_suggest(body: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """Trips found in calendar events, to confirm. With `events` (Google-style, as pasted or posted)
    they are read as given; otherwise the calendars Date Night reads are read for `start` to `end`
    (the last 400 days by default). Only suggests: POST /work/trips makes one."""
    events = body.get("events")
    with _conn() as conn:
        if isinstance(events, list):
            return {"source": "events", "items": work.new_trip_suggestions(conn, events)}
        today = date.today()
        try:
            first = date.fromisoformat(str(body.get("start") or (today - timedelta(days=400)).isoformat()))
            last = date.fromisoformat(str(body.get("end") or (today + timedelta(days=60)).isoformat()))
        except ValueError:
            raise HTTPException(status_code=422, detail="start and end must be dates like 2026-11-03")
        try:
            found = work.calendar_events(first, last)
        except work.CalendarUnavailable as err:
            raise HTTPException(status_code=503, detail=str(err))
        return {"source": "calendar", "items": work.new_trip_suggestions(conn, found)}
