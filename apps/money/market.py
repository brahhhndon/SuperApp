"""Market quotes from Finnhub, once a day (roadmap X12, key approved Nov 7).

What it is for: each stock's and fund's day change, and the S&P 500 line the
portfolio is compared with on the Investments sheet. Plaid and Coinbase
already give each holding's price; this adds only what they don't, the
day's move and a benchmark.

**What Finnhub's free tier allows**, read from its own API reference on
2026-11-07 (finnhub.io/docs/api, whose page carries a "Premium Access
Required" mark per endpoint): `/quote` is free (current price `c`, change
`d`, percent change `dp`, previous close `pc`, time `t`; US stocks and
ETFs). `/stock/candle`, `/crypto/candle` and `/stock/dividend` are premium.
So there is no past SPY series to draw from: the daily job keeps each day's
SPY quote (`market_quotes`, migration 017), and the line starts the first
day it was kept. Every plan has a 30 calls a second ceiling and answers 429
over its limit; the free plan is reported at 60 a minute, so calls are paced
a second apart.

**Only symbols leave the server.** One GET `/quote?symbol=AAPL` per ticker
held in a brokerage (stocks, ETFs and funds), plus SPY: never a quantity, a
value, an account, a name, or anything about a purchase. Coins are not
asked about (Finnhub's quote is for US stocks, and "BTC" is also an ETF's
ticker); their day change comes from the last two readings Coinbase gave.

**Never on a page load.** Only the 5:05am daily job asks (`sync.run_all`),
and a symbol already asked today is not asked again, so a second daily run
costs nothing. The key is read from `FINNHUB_API_KEY` when the job runs,
sent as the `X-Finnhub-Token` header (so it is never in a URL, a log line
or an exception), and never stored. Without it nothing is asked and the
sheet leaves out the day change from quotes and the S&P 500 line; the rest
works as before. Read-only: nothing here can trade.
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
import time
from datetime import date
from typing import Any, Callable, Dict, List, Optional

import httpx

from apps.money import store

log = logging.getLogger("money.market")

BASE_URL = "https://finnhub.io/api/v1"
TIMEOUT = 15.0
BENCHMARK = "SPY"
BENCHMARK_NAME = "S&P 500"
# Plaid's security types Finnhub's /quote answers for. Not "cryptocurrency"
# (Robinhood's coins come through Plaid too) and not "cash".
QUOTED_TYPES = ("equity", "etf", "mutual fund")
# A plain US ticker: "AAPL", "BRK.B", "BF-B". Anything else (an option's
# long symbol, a CUSIP) is not asked about.
_TICKER = re.compile(r"^[A-Z][A-Z0-9]{0,5}([.\-][A-Z0-9]{1,2})?$")
# A second apart keeps far under the free plan's 60 a minute; this many at
# most per run, so a runaway list can't hold the daily job.
PACE_SECONDS = 1.0
MAX_SYMBOLS = 50


class MarketError(RuntimeError):
    """Finnhub said no or couldn't be reached. Never carries the key.

    `stop`: the rest of today's symbols would fail the same way (the key was
    refused, the limit was reached, or Finnhub is down), so the run ends."""

    def __init__(self, message: str, status: int = 0, stop: bool = False) -> None:
        super().__init__(message)
        self.status = status
        self.stop = stop


def api_key() -> str:
    return (os.environ.get("FINNHUB_API_KEY") or "").strip()


def configured() -> bool:
    return bool(api_key())


class Client:
    def __init__(self, key: str, transport: Optional[httpx.BaseTransport] = None) -> None:
        if not key:
            raise MarketError("FINNHUB_API_KEY is not set", stop=True)
        self._http = httpx.Client(base_url=BASE_URL, timeout=TIMEOUT, transport=transport,
                                  headers={"X-Finnhub-Token": key})

    def __repr__(self) -> str:                    # never show the key
        return "market.Client()"

    def close(self) -> None:
        self._http.close()

    def quote(self, symbol: str) -> Optional[Dict[str, Any]]:
        """Finnhub's quote for one symbol, or None when it has no price for
        it (an unknown symbol answers all zeros)."""
        try:
            response = self._http.get("/quote", params={"symbol": symbol})
        except httpx.HTTPError as exc:
            raise MarketError("could not reach Finnhub ({})".format(type(exc).__name__), stop=True) from None
        status = response.status_code
        if status in (401, 403):
            raise MarketError("Finnhub refused the key ({})".format(status), status, stop=True)
        if status == 429:
            raise MarketError("Finnhub's limit was reached", status, stop=True)
        if status >= 500:
            raise MarketError("Finnhub answered {}".format(status), status, stop=True)
        if status >= 400:
            raise MarketError("Finnhub answered {} for one symbol".format(status), status)
        try:
            data = response.json()
        except ValueError:
            return None
        price = _num(data.get("c")) if isinstance(data, dict) else None
        if not price or price <= 0:
            return None
        t = _num(data.get("t"))
        return {"price": price, "change": _num(data.get("d")), "change_pct": _num(data.get("dp")),
                "prev_close": _num(data.get("pc")), "quote_time": int(t) if t else None}


def _num(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if out == out else None            # NaN is no number


def quotable(ticker: Optional[str]) -> bool:
    return bool(ticker) and bool(_TICKER.match(ticker or ""))


def symbols(conn: sqlite3.Connection) -> List[str]:
    """SPY, then every ticker held today in a brokerage that Finnhub can
    quote, each once. Read from the latest holdings, not the activity: a
    stock sold two years ago isn't asked about."""
    marks = ",".join("?" * len(QUOTED_TYPES))
    rows = conn.execute(
        "SELECT DISTINCT UPPER(TRIM(s.ticker)) FROM holdings h JOIN securities s ON s.id = h.security_id "
        "JOIN accounts a ON a.id = h.account_id JOIN logins l ON l.id = a.login_id "
        "WHERE l.status != 'removed' AND a.hidden = 0 AND l.source != 'coinbase' "
        "AND LOWER(COALESCE(s.type, '')) IN ({}) "
        "AND h.day = (SELECT MAX(day) FROM holdings x WHERE x.account_id = h.account_id) "
        "AND COALESCE(h.quantity, 1) != 0 "
        "ORDER BY 1".format(marks), QUOTED_TYPES).fetchall()
    held = [r[0] for r in rows if quotable(r[0]) and r[0] != BENCHMARK]
    return [BENCHMARK] + held


def fetch_daily(conn: sqlite3.Connection, today: Optional[date] = None,
                transport: Optional[httpx.BaseTransport] = None,
                sleep: Callable[[float], None] = time.sleep) -> Dict[str, Any]:
    """Asks for today's quote of each symbol not yet asked today and keeps
    it. Quiet without a key. Commits what it got, even when Finnhub stops
    answering partway: tomorrow's run asks again."""
    key = api_key()
    if not key:
        return {"ok": True, "skipped": "no FINNHUB_API_KEY"}
    day = (today or date.today()).isoformat()
    have = {r[0] for r in conn.execute("SELECT symbol FROM market_quotes WHERE day = ?", (day,))}
    wanted = [s for s in symbols(conn) if s not in have][:MAX_SYMBOLS]
    if not wanted:
        return {"ok": True, "asked": 0, "kept": 0}
    client = Client(key, transport=transport)
    kept, missing, problem = 0, [], ""
    try:
        for i, symbol in enumerate(wanted):
            if i:
                sleep(PACE_SECONDS)
            try:
                quote = client.quote(symbol)
            except MarketError as exc:
                if exc.stop:
                    problem = str(exc)
                    break
                missing.append(symbol)
                continue
            if quote is None:
                missing.append(symbol)
                continue
            conn.execute(
                "INSERT INTO market_quotes (symbol, day, price, change, change_pct, prev_close, quote_time, "
                "fetched_at) VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(symbol, day) DO UPDATE SET "
                "price=excluded.price, change=excluded.change, change_pct=excluded.change_pct, "
                "prev_close=excluded.prev_close, quote_time=excluded.quote_time, fetched_at=excluded.fetched_at",
                (symbol, day, quote["price"], quote["change"], quote["change_pct"], quote["prev_close"],
                 quote["quote_time"], store.now()))
            # Each quote on its own: SQLite's write lock is never held across the next call to
            # Finnhub (a second each), where every other Money write would fail "database is locked"
            # (review, Nov 15, F25).
            conn.commit()
            kept += 1
    finally:
        client.close()
        conn.commit()
    if problem:
        log.warning("money: market quotes stopped after %d: %s", kept, problem)
    out: Dict[str, Any] = {"ok": not problem, "asked": len(wanted), "kept": kept}
    if missing:
        out["no_quote"] = missing
    if problem:
        out["message"] = problem
    return out
