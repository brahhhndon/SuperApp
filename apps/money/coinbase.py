"""Coinbase, read with a view-only API key, beside Plaid.

Plaid's connect window refuses Coinbase ("Institution Not Supported" on
2026-11-05), so Money reads it directly, the way Monarch does. Coinbase's
OAuth is for approved partners only, so the key is the way in: one made by
the owner in Coinbase's developer portal, pasted into Settings, and sealed by the
vault like a Plaid token (never in `.env`, a log line or a backup).

**View only, checked every time.** Coinbase answers which permissions a key
has (`/api/v3/brokerage/key_permissions`). A key that can trade or move money
is refused when it is pasted, and a sync that finds one stops before reading
anything, so Money never holds a key that could do more than look. Only GETs
are made: nothing here can place an order or send a coin.

**Signing.** Each request carries a fresh ES256 JWT, two minutes long, naming
the method, host and path it is for. Coinbase's App APIs take ECDSA keys only;
an Ed25519 key is refused with a message that says which to make instead.

What is read:
  * the key's portfolio (`/api/v3/brokerage/portfolios/{uuid}`): its total in
    dollars, which is the account's balance in net worth, and each position
    with its value and cost basis, which are the holdings;
  * the wallets (`/v2/accounts`), for each currency's name and when it last
    changed;
  * each changed wallet's history (`/v2/accounts/{id}/transactions`): buys,
    sells, sends, rewards and bank transfers, kept as investment activity.

Field names follow Coinbase's reference, checked on 2026-11-05:
docs.cdp.coinbase.com/coinbase-app/authentication-authorization/api-key-authentication,
/api-reference/advanced-trade-api/rest-api/data-api/get-api-key-permissions,
/api-reference/advanced-trade-api/rest-api/portfolios/get-portfolio-breakdown,
/coinbase-app/track-apis/accounts and /coinbase-app/track-apis/transactions.
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import re
import secrets
import sqlite3
import time
from dataclasses import dataclass
from datetime import date
from typing import Any, Callable, Dict, Iterator, List, Optional
from urllib.parse import urlsplit

import httpx
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from apps.money import store, vault

log = logging.getLogger("money.coinbase")

HOST = "api.coinbase.com"
TIMEOUT = 30.0
JWT_SECONDS = 120
PAGE = 100
# A wallet's history is read a page at a time, newest first; this many pages
# at most per wallet per sync, so a runaway listing cannot hold the sync.
MAX_PAGES = 50
INSTITUTION = "Coinbase"

_NAME = re.compile(r"^[A-Za-z0-9/_\-.:]{8,200}$")


class CoinbaseError(RuntimeError):
    """Coinbase said no, or could not be reached. Never carries the key.

    `needs_key`: the key itself was refused (revoked, deleted, or no longer
    view-only), so a new one is the fix, not waiting for the next sync."""

    def __init__(self, message: str, status: int = 0, needs_key: bool = False) -> None:
        super().__init__(message)
        self.status = status
        self.needs_key = needs_key


# ── The key ───────────────────────────────────────────────────────────────────

def _looks_ed25519(text: str) -> bool:
    """Coinbase gives an Ed25519 secret as base64 of 64 bytes (seed and
    public key)."""
    try:
        return len(base64.b64decode(text.strip(), validate=True)) in (32, 64)
    except (binascii.Error, ValueError):
        return False


@dataclass(frozen=True)
class Key:
    name: str
    private_key: str

    def __repr__(self) -> str:                    # never show the private key
        return "Key(name={!r}, private_key_set={})".format(self.name, bool(self.private_key))

    @classmethod
    def parse(cls, name: str, secret: str) -> "Key":
        """The two parts as pasted. Accepts the downloaded JSON file's text in
        either box, and a private key whose newlines arrive as `\\n`."""
        name, secret = (name or "").strip(), (secret or "").strip()
        for text in (secret, name):
            if text.startswith("{"):
                try:
                    blob = json.loads(text)
                except ValueError:
                    raise ValueError("That looks like the key file but isn't whole. Paste all of it.") from None
                name = str(blob.get("name") or blob.get("id") or name).strip()
                secret = str(blob.get("privateKey") or blob.get("private_key") or "").strip()
                break
        secret = secret.replace("\\n", "\n")
        if not name:
            raise ValueError("Paste the key's name (it starts organizations/…).")
        if not _NAME.match(name):
            raise ValueError("The key name should look like organizations/…/apiKeys/…, with no spaces.")
        if not secret:
            raise ValueError("Paste the private key.")
        if "BEGIN" not in secret:
            if _looks_ed25519(secret):
                raise ValueError("That private key is an Ed25519 key, which Coinbase's account API doesn't "
                                 "take. Make a new key and choose ECDSA under Advanced settings.")
            raise ValueError("That doesn't look like the private key. Paste everything from "
                             "-----BEGIN EC PRIVATE KEY----- to the -----END line.")
        try:
            loaded = serialization.load_pem_private_key(secret.encode("utf-8"), password=None)
        except (ValueError, TypeError):
            raise ValueError("That private key didn't read. Paste everything from -----BEGIN to the "
                             "-----END line.") from None
        if not isinstance(loaded, ec.EllipticCurvePrivateKey) or not isinstance(loaded.curve, ec.SECP256R1):
            raise ValueError("That private key isn't an ECDSA key. Make a new key and choose ECDSA "
                             "under Advanced settings.")
        if not secret.endswith("\n"):
            secret += "\n"
        return cls(name=name, private_key=secret)

    def dumps(self) -> str:
        return json.dumps({"name": self.name, "private_key": self.private_key})

    @classmethod
    def loads(cls, text: str) -> "Key":
        blob = json.loads(text)
        return cls(name=blob["name"], private_key=blob["private_key"])


def token_for(key: Key, method: str, path: str, now: Optional[float] = None, signer: Any = None) -> str:
    """A JWT for one request, as Coinbase's example builds it: ES256, the key's
    name as `kid` and `sub`, a random nonce, and `uri` = "GET host/path"."""
    now = int(now if now is not None else time.time())
    if signer is None:
        signer = serialization.load_pem_private_key(key.private_key.encode("utf-8"), password=None)
    claims = {"sub": key.name, "iss": "cdp", "nbf": now, "exp": now + JWT_SECONDS,
              "uri": "{} {}{}".format(method.upper(), HOST, path)}
    return jwt.encode(claims, signer, algorithm="ES256",
                      headers={"kid": key.name, "nonce": secrets.token_hex()})


# ── The client ────────────────────────────────────────────────────────────────

class Client:
    def __init__(self, key: Key, transport: Optional[httpx.BaseTransport] = None) -> None:
        self.key = key
        self._signer = serialization.load_pem_private_key(key.private_key.encode("utf-8"), password=None)
        self._http = httpx.Client(base_url="https://" + HOST, timeout=TIMEOUT, transport=transport)

    def close(self) -> None:
        self._http.close()

    def _get(self, target: str) -> Dict[str, Any]:
        path = urlsplit(target).path
        headers = {"Authorization": "Bearer " + token_for(self.key, "GET", path, signer=self._signer)}
        try:
            response = self._http.get(target, headers=headers)
        except httpx.HTTPError as exc:
            raise CoinbaseError("could not reach Coinbase ({})".format(type(exc).__name__)) from None
        try:
            data = response.json()
        except ValueError:
            data = {}
        if response.status_code >= 400:
            said = ""
            if isinstance(data, dict):
                errors = data.get("errors")
                if isinstance(errors, list) and errors and isinstance(errors[0], dict):
                    said = str(errors[0].get("message") or errors[0].get("id") or "")
                said = said or str(data.get("message") or data.get("error") or "")
            if response.status_code == 401:
                raise CoinbaseError("Coinbase didn't accept the key{}".format(": " + said if said else ""),
                                    status=401, needs_key=True)
            if response.status_code == 403:
                raise CoinbaseError("Coinbase says the key can't read this{}".format(": " + said if said else ""),
                                    status=403, needs_key=True)
            raise CoinbaseError("Coinbase answered {}{}".format(response.status_code,
                                                                 ": " + said if said else ""),
                                status=response.status_code)
        return data if isinstance(data, dict) else {}

    def _pages(self, first: str, limit: int = MAX_PAGES) -> Iterator[List[Dict[str, Any]]]:
        """Each page of a /v2 listing, following `pagination.next_uri`."""
        target: Optional[str] = first
        self.left_at: Optional[str] = None
        for _ in range(limit):
            if not target:
                return
            data = self._get(target)
            nxt = (data.get("pagination") or {}).get("next_uri")
            target = nxt if isinstance(nxt, str) and nxt.startswith("/v2/") else None
            # Where a listing longer than `limit` pages stopped: Coinbase's own next page.
            self.left_at = target
            yield [d for d in data.get("data") or [] if isinstance(d, dict)]

    def permissions(self) -> Dict[str, Any]:
        return self._get("/api/v3/brokerage/key_permissions")

    def portfolio(self, uuid: str) -> Dict[str, Any]:
        if not re.match(r"^[A-Za-z0-9\-]{1,64}$", uuid or ""):
            raise CoinbaseError("Coinbase gave no portfolio for this key")
        return self._get("/api/v3/brokerage/portfolios/{}?currency=USD".format(uuid)).get("breakdown") or {}

    def wallets(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for page in self._pages("/v2/accounts?limit={}".format(PAGE)):
            out.extend(page)
        return out

    def transactions(self, wallet_id: str, enough: Callable[[List[Dict[str, Any]]], bool],
                     resume: Optional[str] = None) -> List[Dict[str, Any]]:
        """A wallet's history, newest first, stopping after the page where
        `enough` says the rest is already known. `resume`: where an earlier
        read was cut off at MAX_PAGES, read on from after the new ones.
        `self.resume_at[wallet_id]` is where this read was cut off, or None."""
        if not hasattr(self, "resume_at"):
            self.resume_at: Dict[str, Optional[str]] = {}
        if not re.match(r"^[A-Za-z0-9\-]{1,64}$", wallet_id or ""):
            return []
        base = "/v2/accounts/{}/transactions".format(wallet_id)
        out: List[Dict[str, Any]] = []
        left: Optional[str] = None
        for page in self._pages("{}?limit={}".format(base, PAGE)):
            out.extend(page)
            left = self.left_at
            if enough(page):
                left = None
                break
        if left is None and resume and resume.startswith(base + "?"):
            # The new ones read: on into the older history the last read did not reach.
            for page in self._pages(resume):
                out.extend(page)
                left = self.left_at
        self.resume_at[wallet_id] = left
        return out


def view_only(perms: Dict[str, Any]) -> str:
    """'' when the key may only look; otherwise why it is refused."""
    if not perms.get("can_view"):
        return "This key can't view your account. Make one with View turned on."
    able = [w for w, flag in (("trade", "can_trade"), ("move money", "can_transfer")) if perms.get(flag)]
    if able:
        return ("This key can {}, so Money won't use it. Make a key with only View turned on, "
                "then paste that one.".format(" and ".join(able)))
    return ""


# ── Into money.db ─────────────────────────────────────────────────────────────

def _num(value: Any) -> Optional[float]:
    if isinstance(value, dict):
        value = value.get("value", value.get("amount"))
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def account_id(portfolio_uuid: str) -> str:
    return "coinbase:" + portfolio_uuid


def security_id(code: str) -> str:
    return "coinbase:" + code.upper()


# Coinbase's types as Plaid's investment types (buy, sell, cash, fee,
# transfer), so the Investments screen reads one vocabulary. The Coinbase type
# is kept as the subtype.
_BUYS = {"buy"}
_SELLS = {"sell"}
_CASH = {"fiat_deposit", "fiat_withdrawal", "earn_payout", "incentives_rewards_payout",
         "incentives_shared_clawback", "subscription_rebate", "clawback"}
_FEES = {"subscription"}
# A trade between dollars and a coin is listed in both wallets. The coin's side
# is kept; the dollar wallet's copy would count it twice.
_BOTH_SIDES = {"buy", "sell", "advanced_trade_fill", "retail_simple_dust"}
_KEEP = {"completed", "pending", "waiting_for_clearing", "waiting_for_signature"}


def _words(kind: str, amount: float, coin: str, tx: Dict[str, Any]) -> str:
    names = {
        "buy": "Bought {}", "sell": "Sold {}", "staking_transfer": "Staked {}",
        "unstaking_transfer": "Unstaked {}", "fiat_deposit": "Moved in from the bank",
        "fiat_withdrawal": "Moved out to the bank", "earn_payout": "{} reward",
        "incentives_rewards_payout": "{} reward", "subscription": "Coinbase One",
        "wrap_asset": "Wrapped {}", "unwrap_asset": "Unwrapped {}",
    }
    if kind == "advanced_trade_fill":
        return ("Bought {}" if amount > 0 else "Sold {}").format(coin)
    if kind == "trade":
        return ("Converted to {}" if amount > 0 else "Converted from {}").format(coin)
    if kind in ("send", "receive", "transfer", "request", "tx"):
        return ("Received {}" if amount > 0 else "Sent {}").format(coin)
    if kind in names:
        return names[kind].format(coin)
    return str(tx.get("description") or kind.replace("_", " ").capitalize() or "Coinbase")


def _plaid_type(kind: str, amount: float, tx: Dict[str, Any]) -> str:
    if kind in ("advanced_trade_fill", "trade"):
        # By the wallet's own direction, not the order's side: a BUY of BTC with USDC is coin arriving
        # in the BTC wallet and USDC leaving the USDC wallet (review, Nov 15, F13).
        return "buy" if amount > 0 else "sell"
    if kind in _BUYS:
        return "buy"
    if kind in _SELLS:
        return "sell"
    if kind in _CASH:
        return "cash"
    if kind in _FEES:
        return "fee"
    return "transfer"


# Coinbase's UTC timestamps as New York days, as Plaid's dates are.
local_day = store.local_day


def activity_row(tx: Dict[str, Any], account: str, wallet: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """One Coinbase transaction as an `investment_activity` row, or None when
    it is the dollar wallet's copy of a trade.

    Signs as Plaid's: `quantity` is the coin, positive when it arrived, and
    `amount` its value in dollars at the time with the same sign (a buy is
    positive, a sale negative). In the dollar wallet there is no coin, and
    `amount` is the cash, negative when it arrived (Plaid's "cash credited")."""
    currency = wallet.get("currency") or {}
    code = str(currency.get("code") or (tx.get("amount") or {}).get("currency") or "").upper()
    fiat = currency.get("type") == "fiat"
    kind = str(tx.get("type") or "tx")
    if fiat and kind in _BOTH_SIDES:
        return None
    quantity = _num(tx.get("amount")) or 0.0
    native = tx.get("native_amount") or {}
    value = _num(native) if str(native.get("currency") or "USD").upper() == "USD" else None
    if fiat:
        cash = value if value is not None else (quantity if code == "USD" else None)
        value = -cash if cash is not None else None
    coin = str(currency.get("name") or code or "crypto")
    when = local_day(str(tx.get("created_at") or ""))
    price = abs(value / quantity) if value is not None and quantity and not fiat else None
    commission = _num((tx.get("advanced_trade_fill") or {}).get("commission"))
    return {
        "investment_transaction_id": "coinbase:" + str(tx.get("id")),
        "account_id": account,
        "security_id": None if fiat else security_id(code),
        "date": when,
        "name": _words(kind, quantity, coin, tx),
        "type": _plaid_type(kind, quantity, tx),
        "subtype": kind,
        "quantity": None if fiat else quantity,
        "amount": round(value, 2) if value is not None else None,
        "price": round(price, 8) if price else None,
        "fees": commission,
    }


def _securities(conn: sqlite3.Connection, codes: Dict[str, Dict[str, Any]], today: date,
                prices: Dict[str, float]) -> None:
    store.upsert_securities(conn, [{
        "security_id": security_id(code), "name": c.get("name") or code, "ticker_symbol": code,
        "type": "cash" if c.get("type") == "fiat" else "cryptocurrency",
        "close_price": prices.get(code), "close_price_as_of": today.isoformat() if code in prices else None,
    } for code, c in codes.items()])


def _wallet_row(w: Dict[str, Any]) -> Dict[str, Any]:
    currency = w.get("currency") or {}
    return {"id": str(w.get("id") or ""), "currency": str(currency.get("code") or ""),
            "name": str(w.get("name") or ""), "kind": str(currency.get("type") or w.get("type") or ""),
            "balance": _num(w.get("balance")),
            "updated_at": str(w.get("updated_at") or w.get("created_at") or "")}


def sync(conn: sqlite3.Connection, login: sqlite3.Row, today: Optional[date] = None,
         transport: Optional[httpx.BaseTransport] = None) -> Dict[str, Any]:
    """Balance, holdings and new activity for one Coinbase connection. Raises
    CoinbaseError or VaultError; the caller records it on the login.

    Everything is read from Coinbase first and written after, in one short
    transaction: a first sync reads every wallet (hundreds of requests), and
    holding SQLite's write lock across them would make every other write in
    Money wait and fail ("database is locked")."""
    today = today or date.today()
    key = Key.loads(vault.open_(login["token"], login["item_id"]))
    client = Client(key, transport=transport)
    try:
        perms = client.permissions()
        refused = view_only(perms)
        if refused:
            raise CoinbaseError(refused, needs_key=True)
        breakdown = client.portfolio(str(perms.get("portfolio_uuid") or ""))
        wallets = [w for w in client.wallets() if w.get("id")]

        # Only wallets that changed since their history was read (reads here
        # take no write lock).
        known = {r["id"]: r["read_for"] for r in conn.execute(
            "SELECT id, read_for FROM coinbase_wallets WHERE login_id = ?", (login["id"],))}
        resume = {r["id"]: r["resume_uri"] for r in conn.execute(
            "SELECT id, resume_uri FROM coinbase_wallets WHERE login_id = ? AND resume_uri IS NOT NULL",
            (login["id"],))}

        def enough_for(fiat: bool) -> Callable[[List[Dict[str, Any]]], bool]:
            def enough(page: List[Dict[str, Any]]) -> bool:
                """Stop once a whole page is already here and settled. What _store never keeps
                counts as here: a cancelled, failed or expired one, and the dollar wallet's copy
                of a trade (activity_row). Otherwise a dollar wallet with trades on every page
                was never "here", read MAX_PAGES on each sync and never resumed past them (Neon
                review, finding 34)."""
                if not page:
                    return True
                for tx in page:
                    status = tx.get("status")
                    if status not in _KEEP:
                        continue
                    if status != "completed":
                        return False
                    if fiat and str(tx.get("type") or "") in _BOTH_SIDES:
                        continue
                    if conn.execute("SELECT 1 FROM investment_activity WHERE id = ?",
                                    ("coinbase:" + str(tx.get("id")),)).fetchone() is None:
                        return False
                return True
            return enough

        histories: Dict[str, List[Dict[str, Any]]] = {}
        for w in wallets:
            row = _wallet_row(w)
            if row["updated_at"] and known.get(row["id"]) == row["updated_at"]:
                continue
            fiat = (w.get("currency") or {}).get("type") == "fiat"
            histories[row["id"]] = client.transactions(row["id"], enough_for(fiat), resume.get(row["id"]))
    finally:
        client.close()
    return _store(conn, login, today, perms, breakdown, wallets, histories, getattr(client, "resume_at", {}))


def _store(conn: sqlite3.Connection, login: sqlite3.Row, today: date, perms: Dict[str, Any],
           breakdown: Dict[str, Any], wallets: List[Dict[str, Any]],
           histories: Dict[str, List[Dict[str, Any]]],
           resume_at: Optional[Dict[str, Optional[str]]] = None) -> Dict[str, Any]:
    """`resume_at`: for a wallet whose history ran past MAX_PAGES, where it stopped. It is not marked
    read, and the next run reads on from there (review, Nov 15, F26)."""
    resume_at = resume_at or {}
    portfolio = breakdown.get("portfolio") or {}
    account = account_id(str(portfolio.get("uuid") or perms.get("portfolio_uuid")))
    total = _num((breakdown.get("portfolio_balances") or {}).get("total_balance"))
    label = str(portfolio.get("name") or "")
    store.upsert_accounts(conn, login["id"], [{
        "account_id": account,
        "name": INSTITUTION if label.lower() in ("", "default") else "{} · {}".format(INSTITUTION, label),
        "official_name": label, "mask": "", "type": "investment", "subtype": "crypto exchange",
        "balances": {"current": round(total, 2) if total is not None else None, "available": None,
                     "limit": None, "iso_currency_code": "USD"},
    }])

    names: Dict[str, Dict[str, Any]] = {}
    for w in wallets:
        c = w.get("currency") or {}
        if c.get("code"):
            names[str(c["code"]).upper()] = c

    # Holdings: each position with something in it. Today's rows are
    # rewritten whole, so a coin sold out today leaves the list today.
    held: List[Dict[str, Any]] = []
    prices: Dict[str, float] = {}
    for p in breakdown.get("spot_positions") or []:
        code = str(p.get("asset") or "").upper()
        quantity = _num(p.get("total_balance_crypto"))
        value = _num(p.get("total_balance_fiat"))
        if not code or not quantity or value is None or abs(value) < 0.005:
            continue
        names.setdefault(code, {"code": code, "name": code, "type": "fiat" if p.get("is_cash") else "crypto"})
        prices[code] = value / quantity
        basis = None if p.get("is_cash") else _num(p.get("cost_basis"))
        held.append({"account_id": account, "security_id": security_id(code), "quantity": quantity,
                     "institution_price": round(prices[code], 8),
                     "institution_price_as_of": today.isoformat(), "institution_value": round(value, 2),
                     "cost_basis": round(basis, 2) if basis is not None else None})

    stamp = store.now()
    read = 0
    rows: List[Dict[str, Any]] = []
    for w in wallets:
        wallet = _wallet_row(w)
        conn.execute(
            "INSERT INTO coinbase_wallets (id, login_id, currency, name, kind, balance, updated_at) "
            "VALUES (?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET login_id=excluded.login_id, "
            "currency=excluded.currency, name=excluded.name, kind=excluded.kind, balance=excluded.balance, "
            "updated_at=excluded.updated_at",
            (wallet["id"], login["id"], wallet["currency"], wallet["name"], wallet["kind"],
             wallet["balance"], wallet["updated_at"]))
        if wallet["id"] not in histories:
            continue
        unsettled = False
        for tx in histories[wallet["id"]]:
            if tx.get("status") not in _KEEP:
                # Cancelled, failed or expired: if it was kept while pending,
                # it goes now.
                conn.execute("DELETE FROM investment_activity WHERE id = ?", ("coinbase:" + str(tx.get("id")),))
                continue
            unsettled = unsettled or tx.get("status") != "completed"
            row = activity_row(tx, account, w)
            if row and row["date"]:
                rows.append(row)
        # Something still pending is read again next time, whether or not the
        # wallet's updated_at moves: a cancelled send may not move it.
        left = resume_at.get(wallet["id"])
        conn.execute("UPDATE coinbase_wallets SET read_for = ?, read_at = ?, resume_uri = ? WHERE id = ?",
                     (None if unsettled or left else wallet["updated_at"], stamp, left, wallet["id"]))

    # Securities only for what is held or appears in history, not every
    # currency Coinbase lists.
    used = {h["security_id"] for h in held} | {r["security_id"] for r in rows if r["security_id"]}
    _securities(conn, {code: c for code, c in names.items() if security_id(code) in used}, today, prices)
    conn.execute("DELETE FROM holdings WHERE account_id = ? AND day = ?", (account, today.isoformat()))
    store.upsert_holdings(conn, today.isoformat(), held)
    if not held:
        store.close_out(conn, account, today.isoformat())
    read = store.upsert_activity(conn, rows)
    return {"ok": True, "holdings": len(held), "wallets_read": len(histories), "activity": read,
            "balance": round(total, 2) if total is not None else None}


def connect(conn: sqlite3.Connection, name: str, secret: str,
            transport: Optional[httpx.BaseTransport] = None) -> int:
    """Checks a pasted key and keeps it. Raises ValueError with what to fix,
    or CoinbaseError when Coinbase refused it or couldn't be reached."""
    key = Key.parse(name, secret)
    client = Client(key, transport=transport)
    try:
        perms = client.permissions()
    finally:
        client.close()
    refused = view_only(perms)
    if refused:
        raise ValueError(refused)
    portfolio = str(perms.get("portfolio_uuid") or "")
    if not portfolio:
        raise ValueError("Coinbase didn't say which portfolio this key reads. Make the key again "
                         "and pick a portfolio.")
    item_id = "coinbase:" + portfolio
    conn.execute(
        "INSERT INTO logins (item_id, institution_id, institution_name, kind, source, token) "
        "VALUES (?, 'coinbase', ?, 'investments', 'coinbase', ?) "
        "ON CONFLICT(item_id) DO UPDATE SET token=excluded.token, source='coinbase', status='ok', "
        "status_detail=''",
        (item_id, INSTITUTION, vault.seal(key.dumps(), item_id)))
    return conn.execute("SELECT id FROM logins WHERE item_id = ?", (item_id,)).fetchone()[0]
