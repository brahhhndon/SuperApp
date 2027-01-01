"""Plaid, the only way bank data reaches the server.

A small client on `httpx`, the way `core/notion.py` is, rather than Plaid's SDK:
it is a few JSON POSTs, and the SDK would be a new dependency for them.

**Read-only by construction.** Only read products are called: Transactions,
Liabilities, Investments and balances. Nothing here can move money, and Auth
(account and routing numbers) and Identity are never asked for, since Money
uses neither.

**Polled, never called back.** Plaid's webhooks would need a public path
through the tunnel and Cloudflare Access; the scheduler asks instead
(`jobs.py`), so no `webhook` is ever sent to Plaid.

Field names follow Plaid's API reference, checked on 2026-11-01:
plaid.com/docs/api/products/transactions/, /liabilities/, /investments/ and
/docs/api/link/.

The secret is sent in the request body as Plaid's examples do, and never
appears in an exception, a log line or a repr: a `PlaidError` carries Plaid's
own error code, message and reference number (`request_id`, which Plaid's support
asks for and which is safe to keep), nothing of the request.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence

import httpx

log = logging.getLogger("money.plaid")

HOSTS = {
    "sandbox": "https://sandbox.plaid.com",
    "production": "https://production.plaid.com",
}
API_VERSION = "2020-09-14"
TIMEOUT = 30.0

# The app's name in Plaid's connect window (at most 30 characters).
CLIENT_NAME = "SuperApp"
# Plaid asks for a stable id for the person connecting, and asks that it not be
# an email address. There is one person.
CLIENT_USER_ID = "superapp-owner"
# Two years, the most Plaid gives, asked for when each bank first connects; it
# cannot be widened afterwards.
DAYS_REQUESTED = 730
# Personal finance categories v2 (roadmap X18). A request option on the
# Transactions product Money already has, not a new product: "existing
# customers should set options.personal_finance_category_version to v2 in the
# /transactions/sync ... request" (plaid.com/docs/transactions/pfc-migration/).
# Teams enabled after Dec 3, 2025 get v2 either way. Plaid does not re-send
# what it already sent, so older purchases keep their v1 labels until Plaid
# modifies them; categories.from_plaid reads both.
PFC_VERSION = "v2"

# Per kind of login, what is required and what is taken where a bank has it.
# A product in `products` hides every bank that lacks it from the connect
# window, so only Transactions is required for a bank: Liabilities (card
# statements) comes along where the bank supports it. Robinhood is linked once,
# asking for investments and transactions together, because what it shares is
# fixed at connect time.
LINK_PRODUCTS = {
    "bank": {"products": ["transactions"], "required_if_supported_products": ["liabilities"]},
    "investments": {"products": ["investments"], "optional_products": ["transactions"]},
}

# Read products update mode may ask consent for on an existing login.
CONSENTABLE = frozenset({"investments", "liabilities", "transactions"})

# The kinds of debt in a /liabilities/get answer (Plaid's Liabilities
# reference, checked 2026-11-07): cards, then the loans X11 keeps.
LIABILITY_KINDS = ("credit", "mortgage", "student", "loan", "line_of_credit")

# Plaid's codes that mean "sign in to the bank again".
RECONNECT_CODES = frozenset({
    "ITEM_LOGIN_REQUIRED", "PENDING_EXPIRATION", "PENDING_DISCONNECT",
    "ACCESS_NOT_GRANTED", "INSUFFICIENT_CREDENTIALS", "INVALID_UPDATED_USERNAME",
    "USER_PERMISSION_REVOKED",
})
# Those an item's own `error` can carry that mean Plaid no longer reads the bank. Not the two
# warnings that a sign-in will run out (it still works), nor consent for one product.
SIGNED_OUT_CODES = RECONNECT_CODES - {"PENDING_EXPIRATION", "PENDING_DISCONNECT", "ACCESS_NOT_GRANTED"}
# The connection no longer exists at Plaid: ended there, or by the person at my.plaid.com
# (plaid.com/docs/errors/item/). No sign-in mends it; the bank has to be connected again.
GONE_CODES = frozenset({"ITEM_NOT_FOUND"})


class PlaidError(RuntimeError):
    """Plaid said no. `code` is Plaid's `error_code`, `kind` its `error_type`, `reference` its `request_id`."""

    def __init__(self, code: str, message: str, kind: str = "", status: int = 0, reference: str = "") -> None:
        # The message cut, never the reference: what this becomes on screen is cut at 300.
        super().__init__("{}: {}{}".format(code or "PLAID_ERROR", message[:200], referred(reference)))
        self.code = code
        self.kind = kind
        self.status = status
        self.reference = reference

    @property
    def gone(self) -> bool:
        return self.code in GONE_CODES

    @property
    def needs_reconnect(self) -> bool:
        return self.code in RECONNECT_CODES


def referred(reference: str) -> str:
    return " (Plaid reference {})".format(reference) if reference else ""


def gone_words(name: str) -> str:
    return "{} is no longer connected at Plaid. In Settings, disconnect it, then connect it again. " \
           "Its history stays.".format(name or "This bank")


class NotConfigured(RuntimeError):
    """PLAID_CLIENT_ID, PLAID_SECRET or PLAID_ENV is missing or wrong."""


@dataclass(frozen=True)
class Config:
    client_id: str
    secret: str
    env: str
    redirect_uri: str = ""

    def __repr__(self) -> str:                    # never show the secret
        return "Config(env={!r}, client_id_set={}, secret_set={})".format(
            self.env, bool(self.client_id), bool(self.secret))

    @classmethod
    def from_env(cls) -> "Config":
        env = (os.environ.get("PLAID_ENV") or "").strip().lower()
        return cls(
            client_id=(os.environ.get("PLAID_CLIENT_ID") or "").strip(),
            secret=(os.environ.get("PLAID_SECRET") or "").strip(),
            env=env,
            # Only needed for a bank's sign-in on the phone; a desktop browser
            # opens the bank in a pop-up and needs none. Must be HTTPS and
            # registered in Plaid's dashboard.
            redirect_uri=(os.environ.get("PLAID_REDIRECT_URI") or "").strip(),
        )

    def problem(self) -> str:
        """Why this cannot be used, or '' when it can."""
        if not self.client_id or not self.secret:
            return "PLAID_CLIENT_ID and PLAID_SECRET are not both set"
        if self.env not in HOSTS:
            return "PLAID_ENV must be one of {}".format(", ".join(sorted(HOSTS)))
        return ""


def last_read(answer: Dict[str, Any], product: str) -> Optional[str]:
    """When Plaid last read the bank for `product` ("transactions" or "investments"), from /item/get's
    answer: `status.<product>.last_successful_update`, which moves on every successful read whether or not
    anything was new (plaid.com/docs/api/items/, checked 2027-01-01). The other product's when this one
    isn't told; None when neither is. In the form `store.now()` writes, since these are compared as text."""
    status = answer.get("status") or {}
    for name in (product, "investments" if product == "transactions" else "transactions"):
        said = (status.get(name) or {}).get("last_successful_update")
        try:
            at = datetime.fromisoformat(str(said or "").replace("Z", "+00:00"))
        except ValueError:
            continue
        if at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
        return min(at, datetime.now(timezone.utc)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return None


class Client:
    def __init__(self, config: Optional[Config] = None,
                 transport: Optional[httpx.BaseTransport] = None) -> None:
        self.config = config or Config.from_env()
        problem = self.config.problem()
        if problem:
            raise NotConfigured(problem)
        self._http = httpx.Client(base_url=HOSTS[self.config.env], timeout=TIMEOUT,
                                  transport=transport,
                                  headers={"Plaid-Version": API_VERSION})

    def close(self) -> None:
        self._http.close()

    def _post(self, path: str, body: Dict[str, Any]) -> Dict[str, Any]:
        payload = dict(body, client_id=self.config.client_id, secret=self.config.secret)
        try:
            response = self._http.post(path, json=payload)
        except httpx.HTTPError as exc:
            # The exception's text can include the URL, never the body.
            raise PlaidError("NETWORK", "could not reach Plaid ({})".format(type(exc).__name__)) from None
        try:
            data = response.json()
        except ValueError:
            data = {}
        if response.status_code >= 400:
            refused = PlaidError(str(data.get("error_code") or response.status_code),
                                 str(data.get("error_message") or "Plaid answered {}".format(response.status_code)),
                                 kind=str(data.get("error_type") or ""), status=response.status_code,
                                 reference=str(data.get("request_id") or ""))
            # Every refusal, here: some are handled without a word (a bank that lacks a product).
            log.warning("money: Plaid refused %s: %s%s", path, refused.code, referred(refused.reference))
            raise refused
        return data

    # ── Link ──────────────────────────────────────────────────────────────────

    def link_token(self, kind: str = "bank", access_token: str = "", choose_accounts: bool = False,
                   add_products: Sequence[str] = ()) -> Dict[str, Any]:
        """A token for Plaid's connect window. With `access_token`, update mode:
        signing in to a bank again without making a new login.

        `choose_accounts` (update mode only) is Plaid's account selection:
        "update": {"account_selection_enabled": true} lets the person tick
        accounts the login doesn't share yet (Schwab's brokerage accounts on a
        login made as a bank) or untick ones it does. `add_products` asks
        consent for more products on the existing login, which update mode
        takes as `additional_consented_products`, never `products`
        (plaid.com/docs/link/update-mode/, checked 2026-11-14). Consent alone
        bills nothing; the first call for the product does."""
        body: Dict[str, Any] = {
            "client_name": CLIENT_NAME,
            "language": "en",
            "country_codes": ["US"],
            "user": {"client_user_id": CLIENT_USER_ID},
        }
        if access_token:
            body["access_token"] = access_token
            if choose_accounts:
                body["update"] = {"account_selection_enabled": True}
            if add_products:
                unknown = sorted(set(add_products) - CONSENTABLE)
                if unknown:
                    raise ValueError("can't ask consent for {}".format(", ".join(unknown)))
                body["additional_consented_products"] = sorted(set(add_products))
        else:
            if kind not in LINK_PRODUCTS:
                raise ValueError("kind must be one of {}".format(", ".join(sorted(LINK_PRODUCTS))))
            body.update(LINK_PRODUCTS[kind])
            body["transactions"] = {"days_requested": DAYS_REQUESTED}
        if self.config.redirect_uri:
            body["redirect_uri"] = self.config.redirect_uri
        data = self._post("/link/token/create", body)
        return {"link_token": data["link_token"], "expiration": data.get("expiration")}

    def exchange(self, public_token: str) -> Dict[str, str]:
        data = self._post("/item/public_token/exchange", {"public_token": public_token})
        return {"access_token": data["access_token"], "item_id": data["item_id"]}

    def item(self, access_token: str) -> Dict[str, Any]:
        return self._post("/item/get", {"access_token": access_token}).get("item") or {}

    def signed_in(self, access_token: str) -> Dict[str, Any]:
        """/item/get's answer (`item`, and `status` for `last_read`), or PlaidError when the bank is signed
        out. It answers either way and says so in the item's `error` (plaid.com/docs/api/items/), while the
        other calls can still answer with what Plaid had."""
        answer = self._post("/item/get", {"access_token": access_token})
        answer["item"] = answer.get("item") or {}
        error = answer["item"].get("error") or {}
        if error.get("error_code") in SIGNED_OUT_CODES | GONE_CODES:
            raise PlaidError(error["error_code"], str(error.get("error_message") or ""), str(error.get("error_type") or ""),
                             reference=str(answer.get("request_id") or ""))
        return answer

    def remove(self, access_token: str) -> None:
        self._post("/item/remove", {"access_token": access_token})

    # ── Data ──────────────────────────────────────────────────────────────────

    def accounts(self, access_token: str) -> List[Dict[str, Any]]:
        """Accounts with the balances Plaid last saw. Free to call; `balances`
        asks the bank now and may be billed."""
        return self._post("/accounts/get", {"access_token": access_token}).get("accounts") or []

    def balances(self, access_token: str) -> List[Dict[str, Any]]:
        return self._post("/accounts/balance/get", {"access_token": access_token}).get("accounts") or []

    def transactions_sync(self, access_token: str, cursor: str,
                          on_page: Optional[Callable[[Dict[str, Any]], None]] = None) -> Dict[str, Any]:
        """Every change since `cursor`, all pages, as one result.

        If Plaid's data changes while the pages are being read, it answers
        TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION, and its documentation says
        the whole loop must restart from the first page's cursor rather than
        retrying the one request. That is what this does, a few times.
        """
        for _attempt in range(3):
            added: List[Dict[str, Any]] = []
            modified: List[Dict[str, Any]] = []
            removed: List[Dict[str, Any]] = []
            # Each page lists only the accounts its own rows are on: kept across pages, the latest of each.
            accounts: Dict[str, Dict[str, Any]] = {}
            status = ""
            page_cursor = cursor
            try:
                while True:
                    # The bank's own description as well (roadmap X5: Activity's
                    # "Show the bank's text"): a request option, no new product.
                    # Purchases already here get it only when Plaid next sends them.
                    body: Dict[str, Any] = {"access_token": access_token, "count": 500,
                                            "options": {"include_original_description": True,
                                                        "personal_finance_category_version": PFC_VERSION}}
                    if page_cursor:
                        body["cursor"] = page_cursor
                    page = self._post("/transactions/sync", body)
                    added.extend(page.get("added") or [])
                    modified.extend(page.get("modified") or [])
                    removed.extend(page.get("removed") or [])
                    accounts.update((a.get("account_id"), a) for a in page.get("accounts") or [])
                    status = page.get("transactions_update_status") or status
                    page_cursor = page.get("next_cursor") or page_cursor
                    if on_page:
                        on_page(page)
                    if not page.get("has_more"):
                        break
            except PlaidError as exc:
                if exc.code == "TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION":
                    log.info("money: Plaid's data moved mid-sync; starting the pages again")
                    continue
                raise
            return {"added": added, "modified": modified, "removed": removed,
                    "accounts": list(accounts.values()), "next_cursor": page_cursor, "status": status}
        raise PlaidError("TRANSACTIONS_SYNC_MUTATION_DURING_PAGINATION",
                         "Plaid's data kept changing while it was being read; the next sync will try again")

    def recurring(self, access_token: str) -> Dict[str, Any]:
        data = self._post("/transactions/recurring/get", {"access_token": access_token})
        return {"inflow": data.get("inflow_streams") or [], "outflow": data.get("outflow_streams") or []}

    def refresh(self, access_token: str) -> None:
        """Ask the bank now. A separately billed add-on; see routes' Refresh."""
        self._post("/transactions/refresh", {"access_token": access_token})

    def liabilities(self, access_token: str) -> Dict[str, Any]:
        """Cards and loans, from the one /liabilities/get answer. The loans
        (mortgage, student, other closed-end loans, lines of credit) come in
        the same answer as the cards, so keeping them costs no new call or
        product (roadmap X11)."""
        data = self._post("/liabilities/get", {"access_token": access_token})
        found = data.get("liabilities") or {}
        out: Dict[str, Any] = {"accounts": data.get("accounts") or []}
        for kind in LIABILITY_KINDS:
            out[kind] = found.get(kind) or []
        return out

    def holdings(self, access_token: str) -> Dict[str, Any]:
        data = self._post("/investments/holdings/get", {"access_token": access_token})
        return {"accounts": data.get("accounts") or [], "holdings": data.get("holdings") or [],
                "securities": data.get("securities") or []}

    def investment_activity(self, access_token: str, start: str, end: str) -> Dict[str, Any]:
        """Buys, sells and dividends between two dates, every page."""
        out: List[Dict[str, Any]] = []
        securities: List[Dict[str, Any]] = []
        total = None
        complete = True
        while total is None or len(out) < total:
            data = self._post("/investments/transactions/get", {
                "access_token": access_token, "start_date": start, "end_date": end,
                "options": {"count": 500, "offset": len(out)}})
            page = data.get("investment_transactions") or []
            out.extend(page)
            securities.extend(data.get("securities") or [])
            total = int(data.get("total_investment_transactions") or 0)
            if not page:
                complete = len(out) >= total
                break
        return {"activity": out, "securities": securities, "complete": complete}

    # ── Sandbox only ──────────────────────────────────────────────────────────

    def sandbox_public_token(self, institution_id: str = "ins_109508",
                             products: Optional[List[str]] = None) -> str:
        """A test login without the connect window (Plaid's Sandbox only), for
        the probe script and for recording fixtures."""
        if self.config.env != "sandbox":
            raise NotConfigured("sandbox_public_token works only with PLAID_ENV=sandbox")
        data = self._post("/sandbox/public_token/create", {
            "institution_id": institution_id,
            "initial_products": products or ["transactions"]})
        return data["public_token"]
