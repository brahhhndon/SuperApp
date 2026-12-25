"""Investments, version 2 (roadmap X12): what the holdings add up to.

GET /holdings/summary answers, from what the syncs and the daily quotes
keep (nothing is asked of anyone when the page loads):

  * **allocation** by type (stocks, ETFs, mutual funds, crypto, cash, other),
    by account, and the three-way split of stocks and funds, crypto and
    cash. A stablecoin (USDC, USDT, DAI ...) counts as cash, as Kubera
    counts it: it is a dollar, not a bet on a coin. The largest single
    holding's share is the concentration figure.
  * **day change**, per holding and in all: a stock's or fund's from
    Finnhub's quote kept that morning (`market.py`: the last trading day's
    move), anything else's from its price against the reading before
    (coins, and a stock with no quote). Cash and stablecoins don't move.
  * **income by month**, the last twelve: dividends (Plaid's dividend
    subtypes; Robinhood's come with no security and are counted all the
    same) and Coinbase's one-off rewards (`earn_payout`, "Payout for user
    earn on Coinbase", and `incentives_rewards_payout`, referral and
    promotion redemptions). Staking rewards and USDC interest (`interest`)
    are the staking ledger's (staking.KINDS, roadmap X13): one home a type,
    so nothing is counted twice.
  * **realized and unrealized gains**. Unrealized is the existing gain over
    holdings with a known cost. Realized is each sale's proceeds less what
    the units sold cost: first in, first out over the activity kept when
    that activity explains the whole position (it started from nothing in
    the window), else the average cost of the reading on or before the sale
    day, else unknown, said so and counted, never $0. An estimate: the
    broker's own lot method and the 1099-B are the record.
  * **the benchmark**: the portfolio against SPY (the S&P 500), both indexed
    to 100 at the first day there are both. The portfolio's line is the
    return of what was held, day to day (each holding's price move times
    the units held the reading before, over what they were worth), so money
    moved in or out is not read as a gain. SPY's is its close as kept each
    morning; Finnhub's free plan has no past prices, so the line starts the
    first day a quote was kept.

Read-only, and only these tables: no Plaid, Coinbase or Finnhub call here.
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

from apps.money import market, store, views

# Dollar coins: cash, in allocation and in the day change.
STABLECOINS = frozenset({"USDC", "USDT", "DAI", "PYUSD", "USDP", "GUSD", "TUSD", "FDUSD", "USDS", "BUSD",
                         "RLUSD", "EURC"})

KINDS = {
    "stock": "Stocks", "etf": "ETFs", "fund": "Mutual funds", "crypto": "Crypto", "cash": "Cash", "other": "Other",
}
SPLIT = {"market": "Stocks and funds", "crypto": "Crypto", "cash": "Cash"}

# Plaid's subtypes for a dividend paid in cash. Reinvestment is a buy.
DIVIDENDS = ("dividend", "qualified dividend", "non-qualified dividend")
# Coinbase's one-off rewards (coinbase.py keeps its type as the subtype).
# Staking's and USDC interest (`staking_reward`, `inflation_reward`,
# `interest`) are the staking ledger's (staking.KINDS), never counted here.
REWARDS = ("earn_payout", "incentives_rewards_payout")
MONTHS = 12

# A line needs this many days with both a portfolio and an SPY reading.
BENCHMARK_MIN_POINTS = 3
# A price that moved by more than this while the units moved the other way
# by the same factor is a split, not a crash.
SPLIT_MOVE = 0.4

# How many sales the sheet lists.
SALES_SHOWN = 50


def kind(h: Dict[str, Any]) -> str:
    t = (h.get("type") or "").strip().lower()
    ticker = (h.get("ticker") or "").strip().upper()
    if t == "cash":
        return "cash"
    if t == "cryptocurrency":
        return "cash" if ticker in STABLECOINS else "crypto"
    if t == "equity":
        return "stock"
    if t == "etf":
        return "etf"
    if t == "mutual fund":
        return "fund"
    return "other"


def _split_of(k: str) -> str:
    return k if k in ("crypto", "cash") else "market"


def _share(part: float, whole: float) -> float:
    return round(part / whole, 4) if whole > 0 else 0.0


def _rows(groups: Dict[str, Dict[str, Any]], total: float) -> List[Dict[str, Any]]:
    out = [dict(g, value=round(g["value"], 2), share=_share(g["value"], total)) for g in groups.values()]
    out.sort(key=lambda g: -g["value"])
    return out


def _latest(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    return [dict(r) for r in conn.execute(views.HOLDING_SELECT + "AND " + views.LATEST + " ORDER BY h.value DESC")]


# ── Allocation ───────────────────────────────────────────────────────────────

def allocation(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    total = sum(max(0.0, float(i.get("value") or 0)) for i in items)
    by_type: Dict[str, Dict[str, Any]] = {}
    split: Dict[str, Dict[str, Any]] = {}
    by_account: Dict[str, Dict[str, Any]] = {}
    by_security: Dict[str, Dict[str, Any]] = {}
    for i in items:
        value = max(0.0, float(i.get("value") or 0))
        k = kind(i)
        g = by_type.setdefault(k, {"id": k, "label": KINDS[k], "value": 0.0, "count": 0})
        g["value"] += value
        g["count"] += 1
        s = _split_of(k)
        split.setdefault(s, {"id": s, "label": SPLIT[s], "value": 0.0})["value"] += value
        a = by_account.setdefault(i["account_id"], {"id": i["account_id"], "name": i.get("account_name") or "",
                                                     "institution": i.get("institution") or "", "value": 0.0})
        a["value"] += value
        if k != "cash":
            sec = by_security.setdefault(i["security_id"], {"security_id": i["security_id"], "ticker": i.get("ticker"),
                                                             "name": i.get("name") or "", "value": 0.0})
            sec["value"] += value
    largest = max(by_security.values(), key=lambda s: s["value"], default=None)
    return {
        "value": round(total, 2),
        "by_type": [r for r in _rows(by_type, total) if r["value"] > 0],
        "by_account": [r for r in _rows(by_account, total) if r["value"] > 0],
        # Always the three, in this order, so "stocks against crypto" reads
        # the same every day; one with nothing in it says $0.
        "split": [dict(split.get(s) or {"id": s, "label": SPLIT[s], "value": 0.0},
                       value=round((split.get(s) or {"value": 0.0})["value"], 2),
                       share=_share((split.get(s) or {"value": 0.0})["value"], total)) for s in SPLIT],
        "largest": dict(largest, value=round(largest["value"], 2), share=_share(largest["value"], total))
        if largest and largest["value"] > 0 else None,
    }


# ── Day change ───────────────────────────────────────────────────────────────

def _price(h: Dict[str, Any]) -> Optional[float]:
    p = h.get("price")
    if p is not None and float(p) > 0:
        return float(p)
    q, v = h.get("quantity"), h.get("value")
    if q and v is not None and float(q) != 0:
        return float(v) / float(q)
    return None


def _quote_day(stamp: Optional[int]) -> Optional[str]:
    """Finnhub's quote time as the New York day it was (the close it is)."""
    if not stamp:
        return None
    moment = datetime.fromtimestamp(int(stamp), tz=timezone.utc)
    return store.local_day(moment.strftime("%Y-%m-%dT%H:%M:%SZ")) or None


def _is_split(q_now: float, p_now: float, q_prev: float, p_prev: float) -> bool:
    move = p_now / p_prev - 1
    return abs(move) > SPLIT_MOVE and q_prev > 0 and abs((q_now / q_prev) * (p_now / p_prev) - 1) < 0.05


def day_change(conn: sqlite3.Connection, items: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    days = sorted({i["day"] for i in items})
    quotes: Dict[Tuple[str, str], Dict[str, Any]] = {}
    if days:
        marks = ",".join("?" * len(days))
        for r in conn.execute("SELECT symbol, day, price, change, change_pct, quote_time FROM market_quotes "
                              "WHERE day IN ({})".format(marks), days):
            quotes[(r["symbol"], r["day"])] = dict(r)
    moved: List[Dict[str, Any]] = []
    movable = 0
    for h in items:
        if kind(h) == "cash":
            continue
        movable += 1
        q = float(h.get("quantity") or 0)
        ticker = (h.get("ticker") or "").strip().upper()
        quote = None
        if h.get("source") != "coinbase" and (h.get("type") or "").lower() in market.QUOTED_TYPES:
            quote = quotes.get((ticker, h["day"]))
        row = {"security_id": h["security_id"], "ticker": h.get("ticker"), "name": h.get("name") or "",
               "account_id": h["account_id"], "value": round(float(h.get("value") or 0), 2)}
        if quote and quote.get("change") is not None and q:
            pct = quote.get("change_pct")
            moved.append(dict(row, change=round(q * float(quote["change"]), 2),
                              pct=round(float(pct) / 100, 4) if pct is not None else None,
                              source="quote", since=_quote_day(quote.get("quote_time"))))
            continue
        prev = conn.execute(
            "SELECT day, quantity, price, value FROM holdings WHERE account_id = ? AND security_id = ? AND day < ? "
            "ORDER BY day DESC LIMIT 1", (h["account_id"], h["security_id"], h["day"])).fetchone()
        p_now = _price(h)
        p_prev = _price(dict(prev)) if prev else None
        if not prev or not p_now or not p_prev or not q:
            continue
        if _is_split(q, p_now, float(prev["quantity"] or 0), p_prev):
            continue
        moved.append(dict(row, change=round(q * (p_now - p_prev), 2), pct=round(p_now / p_prev - 1, 4),
                          source="reading", since=prev["day"]))
    if not moved:
        return None
    total = sum(m["change"] for m in moved)
    base = sum(m["value"] - m["change"] for m in moved)
    quoted = [m["since"] for m in moved if m["source"] == "quote" and m["since"]]
    read = [m["since"] for m in moved if m["source"] == "reading"]
    moved.sort(key=lambda m: -abs(m["change"]))
    return {
        "change": round(total, 2), "pct": round(total / base, 4) if base > 0 else None,
        "covered": len(moved), "of": movable,
        "quote_day": max(quoted) if quoted else None,
        "reading_since": min(read) if read else None,
        "items": moved,
    }


# ── Income ───────────────────────────────────────────────────────────────────

def _months_back(today: date, n: int) -> List[str]:
    y, m = today.year, today.month
    out = []
    for _ in range(n):
        out.append("{:04d}-{:02d}".format(y, m))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return list(reversed(out))


def income(conn: sqlite3.Connection, today: date) -> Dict[str, Any]:
    """Dividends and Coinbase's rewards, by month, the last twelve with
    this one. Plaid's amount is negative when cash arrives; Coinbase's, in a
    coin's wallet, is the coin's value, positive when it arrived."""
    months = _months_back(today, MONTHS)
    start = months[0] + "-01"
    subtypes = DIVIDENDS + REWARDS
    marks = ",".join("?" * len(subtypes))
    rows = conn.execute(
        "SELECT v.date, v.subtype, v.amount, v.security_id, l.source FROM investment_activity v "
        "JOIN accounts a ON a.id = v.account_id JOIN logins l ON l.id = a.login_id "
        "WHERE l.status != 'removed' AND a.hidden = 0 AND v.date >= ? AND v.date <= ? "
        "AND LOWER(v.subtype) IN ({})".format(marks), (start, today.isoformat()) + subtypes).fetchall()
    by_month = {m: {"month": m, "dividends": 0.0, "rewards": 0.0} for m in months}
    unpriced = 0
    for r in rows:
        if r["amount"] is None:
            unpriced += 1
            continue
        amount = float(r["amount"])
        got = amount if (r["source"] == "coinbase" and r["security_id"]) else -amount
        key = "rewards" if (r["subtype"] or "").lower() in REWARDS else "dividends"
        month = by_month.get(r["date"][:7])
        if month is not None:
            month[key] += got
    out = []
    for m in months:
        b = by_month[m]
        out.append({"month": m, "dividends": round(b["dividends"], 2), "rewards": round(b["rewards"], 2),
                    "total": round(b["dividends"] + b["rewards"], 2)})
    return {
        "months": out,
        "dividends": round(sum(m["dividends"] for m in out), 2),
        "rewards": round(sum(m["rewards"] for m in out), 2),
        "total": round(sum(m["total"] for m in out), 2),
        "unpriced": unpriced,
    }


# ── Realized gains ───────────────────────────────────────────────────────────

_REWARD_SUBTYPES = frozenset(REWARDS + ("staking_reward", "inflation_reward"))


def _units(row: Dict[str, Any]) -> float:
    q = float(row.get("quantity") or 0)
    t = (row.get("type") or "").lower()
    if t == "buy":
        return abs(q)
    if t == "sell":
        return -abs(q)
    return q


def _cost_each(row: Dict[str, Any]) -> Optional[float]:
    """What one unit arriving in this row cost: a buy's amount or price, a
    reward's value when received. A coin sent in from elsewhere: unknown."""
    q = abs(float(row.get("quantity") or 0))
    t = (row.get("type") or "").lower()
    sub = (row.get("subtype") or "").lower()
    from apps.money import staking

    # A staking reward or USDC's interest is income valued the day it arrives, as a reward is, so its
    # coin has that cost, not none (review, Nov 15, F26).
    if not q or not (t == "buy" or sub in _REWARD_SUBTYPES or staking.kind_of(sub) is not None):
        return None
    if row.get("amount") is not None and float(row["amount"]) != 0:
        return abs(float(row["amount"])) / q
    if row.get("price") is not None and float(row["price"]) > 0:
        return float(row["price"])
    return None


def _proceeds(row: Dict[str, Any]) -> Optional[float]:
    if row.get("amount") is not None and float(row["amount"]) != 0:
        return abs(float(row["amount"]))
    if row.get("price") is not None and row.get("quantity"):
        return abs(float(row["quantity"])) * float(row["price"])
    return None


def _average_cost(conn: sqlite3.Connection, account_id: str, security_id: str, day: str) -> Optional[float]:
    """The average cost a unit on the latest reading on or before `day`."""
    r = conn.execute(
        "SELECT h.quantity, h.value, h.cost_basis, s.type FROM holdings h JOIN securities s ON s.id = h.security_id "
        "WHERE h.account_id = ? AND h.security_id = ? AND h.day <= ? AND h.quantity > 0 "
        "ORDER BY h.day DESC LIMIT 1", (account_id, security_id, day)).fetchone()
    if r is None:
        return None
    cost = views._known_cost(dict(r))
    return cost / float(r["quantity"]) if cost is not None else None


def realized(conn: sqlite3.Connection, items: List[Dict[str, Any]], today: date) -> Dict[str, Any]:
    """Each sale's gain, by Taxes' own replay, dates and cost for units bought
    before the activity, so the two agree (review, Nov 15, F24). A retirement
    account's sales are in it, and said so: it is a gain, not a tax figure."""
    from apps.money import taxes

    rows = taxes.by_trade_date([dict(r) for r in conn.execute(
        "SELECT v.*, s.ticker, s.name AS security_name, a.name AS account_name, a.subtype AS account_subtype, "
        "l.source AS source "
        "FROM investment_activity v JOIN accounts a ON a.id = v.account_id JOIN logins l ON l.id = a.login_id "
        "LEFT JOIN securities s ON s.id = v.security_id "
        "WHERE l.status != 'removed' AND a.hidden = 0 AND v.security_id IS NOT NULL AND v.quantity IS NOT NULL "
        "ORDER BY v.date, v.id")])
    held = {(i["account_id"], i["security_id"]): float(i.get("quantity") or 0) for i in items}
    # The day each account's holdings were read, a sold-out one's too: activity after it is not in
    # them (taxes.sales).
    read_on = views.holdings_read(conn)
    groups: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for r in rows:
        groups.setdefault((r["account_id"], r["security_id"]), []).append(r)

    sales: List[Dict[str, Any]] = []
    for key, group in groups.items():
        if not any((r["type"] or "").lower() == "sell" for r in group):
            continue
        opening = None
        if key[0] in read_on:
            opening = taxes._opening(held.get(key, 0.0), [r for r in group if r["posted"] <= read_on[key[0]]])
        pieces = {} if opening is None else {s["row"]["id"]: s["pieces"] for s in taxes.replay(group, opening)[1]}
        for r in group:
            if (r["type"] or "").lower() != "sell":
                continue
            proceeds = _proceeds(r)
            sold = abs(float(r["quantity"] or 0))
            parts = pieces.get(r["id"]) or [{"units": sold, "each": None}]
            method = "average" if any(p["each"] is None for p in parts) else "fifo"
            undated = taxes.undated_cost(conn, r, group, opening) if method == "average" else 0.0
            cost = None if undated is None else round(
                sum((undated if p["each"] is None else p["each"]) * p["units"] for p in parts), 2)
            gain = round(proceeds - cost, 2) if proceeds is not None and cost is not None else None
            sales.append({"id": r["id"], "date": r["date"], "security_id": r["security_id"],
                          "ticker": r.get("ticker"), "name": r.get("security_name") or "",
                          "account_name": r.get("account_name") or "", "quantity": sold,
                          "sheltered": taxes.sheltered(r),
                          "proceeds": round(proceeds, 2) if proceeds is not None else None,
                          "cost": cost, "gain": gain, "method": method if gain is not None else None})
    sales.sort(key=lambda s: (s["date"], s["id"]), reverse=True)

    def tally(chosen: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
        chosen = list(chosen)
        known = [s for s in chosen if s["gain"] is not None]
        unknown = [s for s in chosen if s["gain"] is None]
        return {"gain": round(sum(s["gain"] for s in known), 2) if known else None,
                "sales": len(chosen), "known": len(known), "unknown": len(unknown),
                "sheltered": sum(1 for s in chosen if s["sheltered"]),
                "unknown_proceeds": round(sum(s["proceeds"] or 0 for s in unknown), 2)}

    year = str(today.year)
    return {
        "since": rows[0]["date"] if rows else None,
        "year": today.year,
        "this_year": tally(s for s in sales if s["date"][:4] == year),
        "all": tally(sales),
        "sales": sales[:SALES_SHOWN],
    }


# ── Benchmark ────────────────────────────────────────────────────────────────

def portfolio_index(conn: sqlite3.Connection) -> List[Tuple[str, float]]:
    """The portfolio's return, chained day to day from 100 on its first
    reading. Each account's change since its own reading before, over the
    holdings in both: a holding bought or sold in between is in neither
    side that day, so a deposit or a sale is never read as a gain or loss.
    An account not read that day is still part of the portfolio: it counts at
    its last value with no change, and its whole move lands on the day it is
    read again. Without it a small account's day was the whole portfolio's."""
    rows = conn.execute(
        "SELECT h.account_id, h.security_id, h.day, h.quantity, h.price, h.value FROM holdings h "
        "JOIN accounts a ON a.id = h.account_id JOIN logins l ON l.id = a.login_id "
        "WHERE l.status != 'removed' AND a.hidden = 0 ORDER BY h.day").fetchall()
    readings: Dict[str, Dict[str, Dict[str, Dict[str, Any]]]] = {}
    for r in rows:
        readings.setdefault(r["account_id"], {}).setdefault(r["day"], {})[r["security_id"]] = dict(r)
    gains: Dict[str, List[float]] = {}             # day -> [change, base]
    days = set()
    for by_day in readings.values():
        ordered = sorted(by_day)
        days.update(ordered)
        for prev_day, day in zip(ordered, ordered[1:]):
            change = base = 0.0
            for sid, now in by_day[day].items():
                before = by_day[prev_day].get(sid)
                if before is None:
                    continue
                p_now, p_prev = _price(now), _price(before)
                q_prev, q_now = float(before.get("quantity") or 0), float(now.get("quantity") or 0)
                if not p_now or not p_prev or not q_prev:
                    continue
                worth = q_prev * p_prev
                if _is_split(q_now, p_now, q_prev, p_prev):
                    move = q_now * p_now - worth
                else:
                    move = q_prev * (p_now - p_prev)
                change += move
                base += worth
            g = gains.setdefault(day, [0.0, 0.0])
            g[0] += change
            g[1] += base
    for by_day in readings.values():
        ordered = sorted(by_day)
        at, worth = 0, 0.0
        for day in sorted(days):
            while at < len(ordered) and ordered[at] <= day:
                worth = sum(float(h.get("quantity") or 0) * (_price(h) or 0) for h in by_day[ordered[at]].values())
                at += 1
            if at and day not in by_day:
                gains.setdefault(day, [0.0, 0.0])[1] += worth
    index, out = 100.0, []
    for day in sorted(days):
        g = gains.get(day)
        if g and g[1] > 0:
            index *= 1 + g[0] / g[1]
        out.append((day, index))
    return out


def benchmark(conn: sqlite3.Connection) -> Optional[Dict[str, Any]]:
    spy = {r["day"]: float(r["price"]) for r in conn.execute(
        "SELECT day, price FROM market_quotes WHERE symbol = ? AND price > 0 ORDER BY day", (market.BENCHMARK,))}
    if not spy:
        return None
    ours = [(d, i) for d, i in portfolio_index(conn) if d in spy]
    started = min(spy)
    if not ours:
        return {"symbol": market.BENCHMARK, "name": market.BENCHMARK_NAME, "since": started, "points": [],
                "ready": False}
    first_day, first = ours[0]
    base = spy[first_day]
    points = [{"day": d, "portfolio": round(i / first * 100, 2), "spy": round(spy[d] / base * 100, 2)}
              for d, i in ours]
    return {"symbol": market.BENCHMARK, "name": market.BENCHMARK_NAME, "since": started, "points": points,
            "ready": len(points) >= BENCHMARK_MIN_POINTS}


# ── The whole answer ─────────────────────────────────────────────────────────

def summary(conn: sqlite3.Connection, today: date) -> Dict[str, Any]:
    items = _latest(conn)
    total = sum(float(i.get("value") or 0) for i in items)
    priced = [views._priced(dict(i), total) for i in items]
    totals = views._totals(priced) if priced else {"gain": None, "gain_pct": None, "cost_basis": None,
                                                   "value_with_cost": 0, "without_cost": 0}
    return {
        "day": min((i["day"] for i in items), default=None),
        "allocation": allocation(items),
        "day_change": day_change(conn, items),
        "income": income(conn, today),
        "unrealized": {k: totals[k] for k in ("gain", "gain_pct", "cost_basis", "value_with_cost", "without_cost")},
        "realized": realized(conn, items, today),
        "benchmark": benchmark(conn),
        "quotes": market.configured(),
    }
