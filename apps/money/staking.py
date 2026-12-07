"""Staking and rewards ledger (roadmap X13): every coin Coinbase paid for
holding one (staking and interest), per coin, per month and per year.

The IRS's instructions for Form 1099-DA say "Do not report rewards and
staking payments on Form 1099-DA" (irs.gov/instructions/i1099da), so the
broker's form will not carry them; this ledger is a record of his own.
Not tax advice.

What counts, by the Coinbase type kept as the activity's subtype
(coinbase.py `activity_row`; the types seen in the owner's history on
2026-11-07 were staking_reward, inflation_reward, interest and earn_payout):

  * **staking**: `staking_reward` (ETH, ETH2, ALGO ...) and
    `inflation_reward` (ALGO's protocol rewards);
  * **interest**: `interest`, Coinbase's USDC rewards.

One home a type, so nothing is counted twice (review, Nov 8): `earn_payout`
("Payout for user earn on Coinbase", Coinbase's transaction types) and
`incentives_rewards_payout` (referral and promotion redemptions) are one-off
rewards, not a rate on what is held, and are counted in the Investments
sheet's "Dividends and rewards" (portfolio.REWARDS), not here.

For each reward: the units received and their value in dollars when they
arrived (Coinbase's `native_amount`, kept as the activity's `amount`). For
each coin: the units received in all, what they were worth then, and what
they are worth now at the latest price kept (the coin's latest holding, or
its last close), and an effective yield where it can be worked out: the
units received over the last year (or since the first reward, when that is
sooner, at least 30 days), over the units held today, as a yearly rate.
A coin no longer held, or with no reward in the last 45 days, has
none.

ETH2 (Coinbase's staked ETH until it became ETH, 1:1, in Jan 2025) is
counted as ETH, so its rewards are valued at ETH's price.

Coinbase's type names move (its list says "additional types will be added
over time", and none of the three types above is on it today). So a name
Coinbase doesn't document is read by its shape: one with "interest" in it
is interest, and one with "staking", "inflation" or "reward" in it (but not a
transfer, a wrap, a clawback or a referral) is staking, and either way it is
listed in `unknown_types` so the screen says so. Nothing is dropped without a
word: an undocumented type that isn't counted is listed too. And when staking
rewards stop while `earn_payout` keeps arriving, `rewards_moved` says Coinbase
may have started calling them that (review, Nov 13: the ledger would
otherwise read zero without a word).

Read-only: only investment_activity, holdings and securities are read.
Nothing here is sent to Claude.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
import logging
from typing import Any, Dict, List, Optional

from apps.money import portfolio, views

log = logging.getLogger("money.staking")

KINDS = {
    "staking_reward": "staking", "inflation_reward": "staking",
    "interest": "interest",
}
# Coinbase's documented transaction types (docs.cdp.coinbase.com/coinbase-app/
# track-apis/transactions, checked 2026-11-14). None of them is a staking
# reward; earn_payout and incentives_rewards_payout are Dividends and rewards
# (portfolio.REWARDS).
DOCUMENTED = frozenset({
    "advanced_trade_fill", "buy", "clawback", "derivatives_settlement", "earn_payout", "fiat_deposit",
    "fiat_withdrawal", "incentives_rewards_payout", "incentives_shared_clawback", "intx_deposit",
    "intx_withdrawal", "receive", "request", "retail_simple_dust", "sell", "send", "staking_transfer",
    "subscription_rebate", "subscription", "trade", "transfer", "tx", "unstaking_transfer",
    "unsupported_asset_recovery", "unwrap_asset", "vault_withdrawal", "wrap_asset", "fcm_futures_usdc_sell",
    "fcm_futures_usdc_sell_additional_encumberment_rollup",
})
# Words that make an undocumented type a move or a promotion, never a reward.
NOT_REWARD_WORDS = ("transfer", "wrap", "clawback", "incentive", "referral", "withdraw", "deposit")
# Staking stopped this long ago while earn_payout kept coming: maybe renamed.
MOVED_DAYS = 45
KIND_WORDS = {"staking": "Staking", "interest": "Interest"}
# Kinds that are a rate on what is held, so a yield means something.
YIELDING = ("staking", "interest")
# A coin that became another, 1:1.
ALIASES = {"ETH2": "ETH"}

YIELD_MIN_DAYS = 30
YIELD_MAX_DAYS = 365
# A coin with no reward this recently is not earning now.
YIELD_RECENT_DAYS = 45


def _code(security_id: Optional[str], ticker: Optional[str]) -> str:
    raw = (ticker or (security_id or "").split(":")[-1] or "").upper()
    return ALIASES.get(raw, raw)


def _prices_and_held(conn: sqlite3.Connection) -> Dict[str, Dict[str, Any]]:
    """Each coin's latest price and units held today at Coinbase, from the
    latest holdings reading of each account, then a coin's last close where
    nothing is held. Coinbase only: a coin held at another broker isn't
    what earns these rewards, so it would understate the yield."""
    out: Dict[str, Dict[str, Any]] = {}
    for h in conn.execute(views.HOLDING_SELECT + "AND l.source = 'coinbase' AND " + views.LATEST):
        code = _code(h["security_id"], h["ticker"])
        c = out.setdefault(code, {"price": None, "held": 0.0, "name": h["name"]})
        c["held"] += float(h["quantity"] or 0)
        price = h["price"] if h["price"] else (float(h["value"]) / float(h["quantity"])
                                              if h["value"] is not None and h["quantity"] else None)
        if price:
            c["price"] = float(price)
    for s in conn.execute("SELECT id, ticker, name, close_price FROM securities "
                          "WHERE id LIKE 'coinbase:%' AND close_price IS NOT NULL"):
        code = _code(s["id"], s["ticker"])
        c = out.setdefault(code, {"price": None, "held": 0.0, "name": s["name"]})
        if c["price"] is None:
            c["price"] = float(s["close_price"])
    return out


def kind_of(subtype: Optional[str]) -> Optional[str]:
    """"staking", "interest" or None (not counted here), for a Coinbase type."""
    s = (subtype or "").strip().lower()
    if s in KINDS:
        return KINDS[s]
    if s in DOCUMENTED or s in portfolio.REWARDS or any(w in s for w in NOT_REWARD_WORDS):
        return None
    if "interest" in s:
        return "interest"
    if any(w in s for w in ("stak", "inflation", "reward")):
        return "staking"
    return None


def _all_rows(conn: sqlite3.Connection, today: date) -> List[Dict[str, Any]]:
    return [dict(r) for r in conn.execute(
        "SELECT v.date, v.subtype, v.quantity, v.amount, v.security_id, s.ticker, s.name FROM investment_activity v "
        "JOIN accounts a ON a.id = v.account_id JOIN logins l ON l.id = a.login_id "
        "LEFT JOIN securities s ON s.id = v.security_id "
        "WHERE l.status != 'removed' AND l.source = 'coinbase' AND a.hidden = 0 AND v.security_id IS NOT NULL "
        "AND v.date <= ? ORDER BY v.date", (today.isoformat(),))]


def _unknown(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Every type Coinbase doesn't document (and Money hasn't seen before),
    with how many and whether the ledger counted it."""
    found: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        s = (r["subtype"] or "").strip().lower()
        if not s or s in KINDS or s in DOCUMENTED:
            continue
        t = found.setdefault(s, {"type": s, "count": 0, "counted": kind_of(s) is not None})
        t["count"] += 1
    out = sorted(found.values(), key=lambda t: (-t["count"], t["type"]))
    names = frozenset(t["type"] for t in out)
    if names - _warned:
        # Once per process for each new type, not on every GET /staking (review, Nov 15, F28).
        _warned.update(names)
        log.warning("money: Coinbase types Money doesn't know: %s",
                    ", ".join("{} ({}{})".format(t["type"], t["count"], ", counted" if t["counted"] else "")
                              for t in out))
    return out


_warned: set = set()


def _moved(rows: List[Dict[str, Any]], today: date) -> bool:
    """Staking rewards stopped while earn_payout keeps arriving."""
    since = (today - timedelta(days=MOVED_DAYS)).isoformat()
    staked = [r["date"] for r in rows if kind_of(r["subtype"]) == "staking" and float(r["quantity"] or 0) > 0]
    earned = [r["date"] for r in rows if (r["subtype"] or "").lower() == "earn_payout" and r["date"] >= since]
    return bool(staked) and max(staked) < since and bool(earned)


def _r(value: float, places: int = 2) -> float:
    return round(value, places)


def ledger(conn: sqlite3.Connection, today: Optional[date] = None) -> Dict[str, Any]:
    today = today or date.today()
    every = _all_rows(conn, today)
    rows = [r for r in every if kind_of(r["subtype"]) is not None]
    market = _prices_and_held(conn)
    coins: Dict[str, Dict[str, Any]] = {}
    years: Dict[str, Dict[str, Any]] = {}
    months: Dict[str, Dict[str, Any]] = {}
    unpriced = 0
    for r in rows:
        units = float(r["quantity"] or 0)
        if units <= 0:
            continue                      # a reward is coin arriving; anything else isn't one
        code = _code(r["security_id"], r["ticker"])
        kind = kind_of(r["subtype"])
        usd = float(r["amount"]) if r["amount"] is not None else None
        if usd is None:
            unpriced += 1
        coin = coins.setdefault(code, {
            "code": code, "name": (market.get(code) or {}).get("name") or r["name"] or code,
            "also": set(), "kinds": set(), "units": 0.0, "usd": 0.0, "count": 0,
            "first": r["date"], "last": r["date"], "dated": [],
        })
        raw = (r["ticker"] or (r["security_id"] or "").split(":")[-1] or "").upper()
        if raw != code:
            coin["also"].add(raw)
        coin["kinds"].add(kind)
        coin["units"] += units
        coin["usd"] += usd or 0.0
        coin["count"] += 1
        coin["last"] = r["date"]
        if kind in YIELDING:
            coin["dated"].append((r["date"], units))
        for key, bucket in ((r["date"][:4], years), (r["date"][:7], months)):
            b = bucket.setdefault(key, {"usd": 0.0, "count": 0, "coins": {}})
            b["usd"] += usd or 0.0
            b["count"] += 1
            c = b["coins"].setdefault(code, {"code": code, "units": 0.0, "usd": 0.0})
            c["units"] += units
            c["usd"] += usd or 0.0

    out_coins = []
    for c in coins.values():
        m = market.get(c["code"]) or {}
        price = m.get("price")
        held = m.get("held") or 0.0
        value_now = c["units"] * price if price is not None else None
        out_coins.append({
            "code": c["code"], "name": c["name"], "also": sorted(c["also"]),
            "kinds": [KIND_WORDS[k] for k in ("staking", "interest") if k in c["kinds"]],
            "units": _r(c["units"], 8), "usd": _r(c["usd"]), "count": c["count"],
            "first": c["first"], "last": c["last"],
            "price": _r(price, 8) if price is not None else None,
            "value_now": _r(value_now) if value_now is not None else None,
            "held": _r(held, 8), "yield": _yield(c["dated"], held, today),
        })
    out_coins.sort(key=lambda c: -(c["value_now"] if c["value_now"] is not None else c["usd"]))

    def _bucket(key: str, b: Dict[str, Any]) -> Dict[str, Any]:
        listed = sorted(b["coins"].values(), key=lambda c: -c["usd"])
        return {"key": key, "usd": _r(b["usd"]), "count": b["count"],
                "coins": [{"code": c["code"], "units": _r(c["units"], 8), "usd": _r(c["usd"])} for c in listed]}

    value_now = [c["value_now"] for c in out_coins if c["value_now"] is not None]
    return {
        "today": today.isoformat(),
        "coins": out_coins,
        "years": [_bucket(k, years[k]) for k in sorted(years, reverse=True)],
        "months": [_bucket(k, months[k]) for k in sorted(months, reverse=True)],
        "usd": _r(sum(c["usd"] for c in out_coins)),
        "value_now": _r(sum(value_now)) if value_now else None,
        # Coins with no price now (sold out of and delisted, say): their
        # current value is unknown and not in value_now.
        "without_price": sum(1 for c in out_coins if c["value_now"] is None),
        "unpriced": unpriced,
        "count": sum(c["count"] for c in out_coins),
        "since": min((c["first"] for c in out_coins), default=None),
        # Said on the screen, so a rename at Coinbase can't empty it quietly.
        "unknown_types": _unknown(every),
        "rewards_moved": _moved(every, today),
    }


def _yield(dated: List[Any], held: float, today: date) -> Optional[float]:
    """Units received over the window, over the units held now, a year's rate."""
    if not dated or held <= 0:
        return None
    first = date.fromisoformat(dated[0][0])
    last = date.fromisoformat(dated[-1][0])
    if (today - last).days > YIELD_RECENT_DAYS:
        return None
    days = min(YIELD_MAX_DAYS, (today - first).days)
    if days < YIELD_MIN_DAYS:
        return None
    since = (today - timedelta(days=days)).isoformat()
    units = sum(u for d, u in dated if d >= since)
    return round(units / held * 365.0 / days, 4)
