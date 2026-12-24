"""Tax lots and a tax-year view (roadmap N21 then L3, Wave 4): estimates for
his own records, never the record. The brokerage's 1099-B (and 1099-DIV,
1099-INT, 1099-DA) is the record; every answer here says so.

**What Plaid gives** (plaid.com/docs/api/products/investments, checked
2026-11-14). A holding carries `cost_basis`, "the total cost basis of the
holding", and, where the institution provides them, `tax_lots`: each with
`original_purchase_datetime`, `quantity`, `purchase_price` (a unit),
`cost_basis` (the lot's total, fees included), `current_value`,
`position_type` (LONG or SHORT) and `institution_lot_id`, every one nullable.
An empty list means the institution doesn't give lots. Investment
transactions carry `quantity`, `amount`, `price` and `fees` and no realized
gain or cost, so a sale's cost is always worked out here. Its activity
reaches back 24 months before the login was linked.

**A holding's lots**, best answer first, each said as which it is:

  1. ``broker``: Plaid's own lots, as sent.
  2. ``assumed``: first in, first out over the activity kept, when that
     activity explains the position. Units held from before the activity
     reaches are one lot of unknown date; its cost is what the holding's
     total cost leaves after the dated lots, when the brokerage gave one.
  3. ``aggregate``: only the holding's total cost; no dates, so no term.

**Short or long term**: held more than one year. The holding period starts
the day after the purchase, so a lot bought on 2025-03-10 is long-term when
sold on 2026-03-11 or later (IRS Publication 544, "Holding Period"); one
bought on Feb 29 is long-term from Mar 1 two years on.

**A tax year**: each sale, matched to the units it sold first in, first
out (assumed, and labeled so; a broker may use another method), split by
term like Form 8949's Parts I and II. A sale whose units go back before the
activity has the unknown part at the average cost on the reading before
the sale (less what its dated lots cost), with no term. A loss sale with a
buy of the same security within 30 days before or after it is flagged as a
possible wash sale; nothing is adjusted. Crypto is not checked. Sales go by
the trade date where the brokerage gives one (Plaid's `transaction_datetime`;
its `date` is the posting date, typically settlement, and Form 8949 wants the
trade date). Retirement and other tax-advantaged accounts (`SHELTERED`) are
left out and counted, but a buy in one can still make a wash sale. Income: dividends (Plaid's subtypes, its
"qualified dividend" apart), interest, capital gain distributions, and
Coinbase's staking rewards, USDC interest and one-off rewards (staking.py's
kinds, portfolio.REWARDS), each valued when it arrived. Interest a bank paid
into savings or checking counts as interest too, by the bank's own label for
the deposit (Plaid's INCOME_INTEREST_EARNED, however it was sorted since) and
grouped by bank, to match each 1099-INT. A brokerage can list one payment both
as activity and as a deposit; it counts once (`_bank_interest`).

Whose: his view reads his own and joint accounts (`db.HIS`); the partner's
own accounts are hers. The tax routes are not on her allow-list
(core/access.py), and on a holding's sheet she sees lots only in her own and
joint accounts.

Read-only: holdings, securities, investment_activity, transactions, accounts, logins.
Nothing here calls Plaid or Coinbase, and nothing is sent to Claude.
"""

from __future__ import annotations

import csv
import io
import sqlite3
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from apps.money import db, portfolio, staking, views

WASH_DAYS = 30
# A sale on the last trading day of the year posts by this day of January.
LATE_POST_DAY = 5
# Until this day (month, day) the year opened first is the one being filed.
FILING_ENDS = (4, 15)
# Plaid's account subtypes whose trades and income are on no tax-year form.
SHELTERED = frozenset((
    "401a", "401k", "403b", "457b", "529", "education savings account", "fixed annuity",
    "health reimbursement arrangement", "hsa", "ira", "keogh", "non-taxable brokerage account", "other annuity",
    "pension", "profit sharing plan", "retirement", "roth", "roth 401k", "roth 403b", "roth 457b", "sarsep",
    "sep ira", "simple ira", "thrift savings plan", "variable annuity",
    "isa", "lif", "lira", "lrif", "lrsp", "prif", "qshr", "rdsp", "resp", "rlif", "rrif", "rrsp", "sipp", "tfsa"))
TOLERANCE = 1e-6

NOTE = ("Estimates for your own records, not tax advice. Check every figure against your 1099-B and your "
        "brokerage's other tax forms: they are the record.")

SOURCE_WORDS = {
    "broker": "From the brokerage",
    "assumed": "Assumed: first in, first out from the activity kept",
    "aggregate": "The brokerage gave only a total cost",
    "none": "No cost from the brokerage",
}

# Plaid's subtypes for income paid in cash (reinvestment is a buy, not more income).
ORDINARY_DIVIDENDS = ("dividend", "non-qualified dividend")
QUALIFIED_DIVIDENDS = ("qualified dividend",)
INTEREST = ("interest",)
# Plaid's label (v1 and v2 alike) for interest paid into a bank account.
BANK_INTEREST = "INCOME_INTEREST_EARNED"
# The same payment, as a brokerage's activity and as a deposit, can be dated this many days apart.
SAME_PAYMENT_DAYS = 5
CAPITAL_GAIN_DISTRIBUTIONS = {"long-term capital gain": "long", "short-term capital gain": "short"}


# ── Term ─────────────────────────────────────────────────────────────────────

def _day(value: Any) -> Optional[date]:
    """A date from Plaid's datetime or a stored day, or None."""
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def long_term_from(acquired: date) -> date:
    """The first day a sale of a lot bought on `acquired` is long-term."""
    try:
        anniversary = acquired.replace(year=acquired.year + 1)
    except ValueError:                      # Feb 29: a year on is Feb 28
        anniversary = date(acquired.year + 1, 2, 28)
    return anniversary + timedelta(days=1)


def term(acquired: Optional[date], sold: date) -> Optional[str]:
    """"long", "short", or None when the date bought is unknown."""
    if acquired is None:
        return None
    return "long" if sold >= long_term_from(acquired) else "short"


def days_to_long(acquired: Optional[date], today: date) -> Optional[int]:
    """Days until a lot is long-term: 0 once it is, None when undated."""
    if acquired is None:
        return None
    return max(0, (long_term_from(acquired) - today).days)


# ── Whose ────────────────────────────────────────────────────────────────────

def scope(partner: bool) -> str:
    """The accounts a view reads, written after "a.": hers and joint, or his and joint."""
    return "owner IN ('partner', 'both')" if partner else db.HIS


def sheltered(row: Any) -> bool:
    return (row["account_subtype"] or "").strip().lower() in SHELTERED


def by_trade_date(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Activity dated the day it was traded where that is known, with the
    posting date kept as `posted`."""
    return [dict(r, date=r["traded_on"] or r["date"], posted=r["date"] or "") for r in rows]


# ── First in, first out ──────────────────────────────────────────────────────

def _is_split(row: Dict[str, Any]) -> bool:
    return (row.get("subtype") or "").lower() == "split"


def _moved_in(row: Dict[str, Any]) -> bool:
    """Units that arrived as a transfer (shares moved in from another brokerage, a coin sent in, a
    merger's or spin-off's shares): bought some other day, which the activity doesn't say. Plaid's
    investment transactions carry no acquisition date (only a holding's broker `tax_lots` do,
    `original_purchase_datetime`, read first in position_lots), so the lot's date is unknown and
    said so: dating it the day it arrived would file a long-held sale short-term (review, Nov 15).
    A reward or staking payout is acquired the day it arrives, so it keeps that date."""
    if (row.get("type") or "").lower() != "transfer" or _is_split(row):
        return False
    sub = (row.get("subtype") or "").strip().lower()
    return sub not in portfolio._REWARD_SUBTYPES and staking.kind_of(sub) is None


def replay(rows: List[Dict[str, Any]], opening: float = 0.0) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """The lots left and each sale's pieces, first in, first out.

    `rows` are one account's activity in one security, oldest first.
    `opening` units of unknown date and cost were held before the first.
    A lot is {"id", "acquired", "units", "each"} (`each` None: unknown); a
    sale is {"row", "pieces": [{"lot", "acquired", "units", "each"}]}, with a
    piece of lot None for units sold beyond everything the activity shows.
    A split scales the lots held (units up, cost a unit down); any other
    outflow (a transfer out, a coin sent) takes units first in, first out.
    Units moved in (`_moved_in`) are a lot of unknown date, `moved_in` the
    day they arrived; its pieces say so too."""
    lots: List[Dict[str, Any]] = []
    if opening > TOLERANCE:
        lots.append({"id": None, "acquired": None, "units": opening, "each": None})
    sales: List[Dict[str, Any]] = []
    # Within a day, what arrived before what left (review, Nov 15, F14): a buy and a sell the same
    # day are in id order otherwise, and ids are the broker's, in no order, so the sale could find no
    # lot and the buy stay behind as a phantom one. Stable, so each kind keeps its order.
    rows = sorted(rows, key=lambda r: (r.get("date") or "", portfolio._units(r) < 0))
    for row in rows:
        units = portfolio._units(row)
        if _is_split(row) and units:
            held = sum(l["units"] for l in lots)
            if held > TOLERANCE and held + units > TOLERANCE:
                factor = (held + units) / held
                for l in lots:
                    l["units"] *= factor
                    if l["each"] is not None:
                        l["each"] /= factor
                continue
        if units > 0:
            lot = {"id": row.get("id"), "acquired": row.get("date"), "units": units, "each": portfolio._cost_each(row)}
            if _moved_in(row):
                lot.update(acquired=None, moved_in=row.get("date"))
            lots.append(lot)
            continue
        if units == 0:
            continue
        need, pieces = -units, []
        while need > TOLERANCE and lots:
            first = lots[0]
            take = min(need, first["units"])
            piece = {"lot": first["id"], "acquired": first["acquired"], "units": take, "each": first["each"]}
            if first.get("moved_in"):
                piece["moved_in"] = first["moved_in"]
            pieces.append(piece)
            first["units"] -= take
            need -= take
            if first["units"] <= TOLERANCE:
                lots.pop(0)
        if need > TOLERANCE * max(1.0, -units):
            pieces.append({"lot": None, "acquired": None, "units": need, "each": None})
        if (row.get("type") or "").lower() == "sell":
            sales.append({"row": row, "pieces": pieces})
    return lots, sales


def _opening(now: Optional[float], group: List[Dict[str, Any]]) -> Optional[float]:
    """Units held before the activity starts, or None when the activity
    doesn't explain the position (it shows more leaving than there was)."""
    if now is None:
        return None
    opening = now - sum(portfolio._units(r) for r in group)
    tolerance = TOLERANCE * max(1.0, abs(now), max((abs(portfolio._units(r)) for r in group), default=0.0))
    if opening < -tolerance:
        return None
    return opening if opening > tolerance else 0.0


# ── A holding's lots ─────────────────────────────────────────────────────────

def _r(value: Optional[float], places: int = 2) -> Optional[float]:
    return round(value, places) if value is not None else None


def _lot(acquired: Optional[date], quantity: float, cost: Optional[float], value: Optional[float],
         today: date, **extra: Any) -> Dict[str, Any]:
    gain = value - cost if value is not None and cost is not None else None
    out = {"acquired": acquired.isoformat() if acquired else None, "quantity": round(quantity, 8),
           "cost_basis": _r(cost), "value": _r(value), "gain": _r(gain),
           "term": term(acquired, today),
           "long_term_on": long_term_from(acquired).isoformat() if acquired else None,
           "days_to_long": days_to_long(acquired, today)}
    out.update(extra)
    return out


def broker_lots(raw: List[Dict[str, Any]], price: Optional[float], today: date) -> List[Dict[str, Any]]:
    """Plaid's lots as rows. Its `cost_basis` is the lot's total; without it,
    `purchase_price` times the units. Its `current_value`, else the price now."""
    out = []
    for lot in raw:
        q = lot.get("quantity")
        if q is None:
            continue
        q = float(q)
        cost = lot.get("cost_basis")
        if cost is None and lot.get("purchase_price") is not None:
            cost = float(lot["purchase_price"]) * q
        value = lot.get("current_value")
        if value is None and price is not None:
            value = float(price) * q
        out.append(_lot(_day(lot.get("original_purchase_datetime")), q,
                        float(cost) if cost is not None else None, float(value) if value is not None else None,
                        today, short=(lot.get("position_type") or "").upper() == "SHORT"))
    out.sort(key=lambda l: (l["acquired"] is None, l["acquired"] or ""))
    return out


def _price_of(p: Dict[str, Any]) -> Optional[float]:
    if p.get("price"):
        return float(p["price"])
    if p.get("value") is not None and p.get("quantity"):
        return float(p["value"]) / float(p["quantity"])
    return None


def position_lots(p: Dict[str, Any], group: List[Dict[str, Any]], today: date) -> Dict[str, Any]:
    """One account's position in one security as lots, with which kind of
    answer they are (`source`) and a sentence on what is missing (`gap`)."""
    price = _price_of(p)
    cost = views._known_cost(p)
    quantity = float(p.get("quantity") or 0)
    raw = views._lots(p.get("tax_lots"))
    base = {"account_id": p["account_id"], "account_name": p.get("account_name") or "",
            "institution": p.get("institution") or "", "quantity": quantity, "cost_basis": _r(cost)}
    lots = broker_lots(raw, price, today)
    if lots:
        return dict(base, source="broker", lots=lots, gap="")
    opening = _opening(quantity, group) if group else None
    if group and opening is not None:
        left, _ = replay(group, opening)
        rows = []
        dated_cost = 0.0
        moved = 0.0
        for l in left:
            if l.get("moved_in"):
                # Moved in: a lot of its own, of unknown date (its cost, too, unless the row gave one).
                c = l["each"] * l["units"] if l["each"] is not None else None
                dated_cost += c or 0.0
                moved += l["units"]
                rows.append(_lot(None, l["units"], c, price * l["units"] if price else None, today,
                                 assumed=True, moved_in=l["moved_in"]))
                continue
            if l["acquired"] is None:
                continue
            c = l["each"] * l["units"] if l["each"] is not None else None
            dated_cost += c or 0.0
            rows.append(_lot(_day(l["acquired"]), l["units"], c, price * l["units"] if price else None, today,
                             assumed=True))
        undated = sum(l["units"] for l in left if l["acquired"] is None and not l.get("moved_in"))
        gap = ""
        if undated > TOLERANCE:
            rest = None
            if cost is not None and all(r["cost_basis"] is not None for r in rows) and cost - dated_cost >= 0:
                rest = cost - dated_cost
            rows.append(_lot(None, undated, rest, price * undated if price else None, today, assumed=True,
                             before_activity=True))
            gap = ("{} held from before the activity reaches: no date, so no term{}.".format(
                round(undated, 8), "" if rest is not None else ", and no cost"))
        if moved > TOLERANCE:
            gap = (gap + " {} moved in from another account: the date first bought is unknown, so no "
                   "term.".format(round(moved, 8))).strip()
        if any(r["cost_basis"] is None for r in rows if not r.get("before_activity")):
            gap = (gap + " Some units arrived with no cost (moved in from elsewhere).").strip()
        return dict(base, source="assumed", lots=rows, gap=gap)
    if cost is not None:
        gap = ("Only a total cost: no dates, so no term." if not group else
               "Only a total cost: the activity kept doesn't add up to what is held, so no lots are assumed.")
        return dict(base, source="aggregate", lots=[_lot(None, quantity, cost, price * quantity if price else None,
                                                         today)], gap=gap)
    return dict(base, source="none", lots=[], gap="The brokerage shared no cost and no lots for this holding.")


def _activity(conn: sqlite3.Connection, partner: bool, security_id: Optional[str] = None) -> List[Dict[str, Any]]:
    where = " AND v.security_id = ?" if security_id else ""
    args: Tuple[Any, ...] = (security_id,) if security_id else ()
    return by_trade_date([dict(r) for r in conn.execute(
        "SELECT v.*, s.ticker, s.name AS security_name, s.type AS security_type, a.name AS account_name, "
        "a.subtype AS account_subtype, "
        "l.source AS source FROM investment_activity v JOIN accounts a ON a.id = v.account_id "
        "JOIN logins l ON l.id = a.login_id LEFT JOIN securities s ON s.id = v.security_id "
        "WHERE l.status != 'removed' AND a.hidden = 0 AND a." + scope(partner) +
        " AND v.security_id IS NOT NULL AND v.quantity IS NOT NULL" + where + " ORDER BY v.date, v.id", args)])


def holding_lots(conn: sqlite3.Connection, security_id: str, today: date, partner: bool = False) -> Dict[str, Any]:
    """Every position in one security, as lots (GET /holdings/{id} `tax_lots`).
    Cash has none. For the partner, only her own and joint accounts."""
    positions = [dict(r) for r in conn.execute(
        views.HOLDING_SELECT + "AND a." + scope(partner) + " AND h.security_id = ? AND " + views.LATEST,
        (security_id,))]
    positions = [p for p in positions if (p.get("type") or "") != "cash"]
    rows = _activity(conn, partner, security_id)
    out = []
    for p in sorted(positions, key=lambda p: -float(p.get("value") or 0)):
        group = [r for r in rows if r["account_id"] == p["account_id"]]
        out.append(position_lots(p, group, today))
    return {"positions": out, "sources": SOURCE_WORDS, "note": NOTE}


# ── A tax year ───────────────────────────────────────────────────────────────

def _crypto(row: Dict[str, Any]) -> bool:
    return (row.get("security_type") or "") == "cryptocurrency" or row.get("source") == "coinbase"


def _description(quantity: float, row: Dict[str, Any]) -> str:
    what = row.get("ticker") or row.get("security_name") or "security"
    q = "{:,.8f}".format(quantity).rstrip("0").rstrip(".")
    return "{} {}".format(q, what) if _crypto(row) else "{} sh. {}".format(q, what)


def sales(conn: sqlite3.Connection, today: date, partner: bool = False) -> List[Dict[str, Any]]:
    """Every sale kept, as Form 8949-style rows: one per sale and term."""
    rows = _activity(conn, partner)
    latest = [dict(h) for h in conn.execute(
        views.HOLDING_SELECT + "AND a." + scope(partner) + " AND " + views.LATEST)]
    held = {(h["account_id"], h["security_id"]): float(h["quantity"] or 0) for h in latest}
    # The day each account's holdings were last read, a sold-out one's too (store.close_out writes it
    # as zeros). Activity after that day is not in what it held (BRIEF, Nov 15: "a fully closed account
    # makes every sale Term unknown": it had no holdings, so no reading at all).
    read = views.holdings_read(conn)
    groups: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for r in rows:
        groups.setdefault((r["account_id"], r["security_id"]), []).append(r)
    buys: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows:
        if (r["type"] or "").lower() == "buy" and portfolio._units(r) > 0:
            buys.setdefault(r["security_id"], []).append(r)

    out: List[Dict[str, Any]] = []
    for key, group in groups.items():
        if not any((r["type"] or "").lower() == "sell" for r in group):
            continue
        opening = (_opening(held.get(key, 0.0), [r for r in group if r["posted"] <= read[key[0]]])
                   if key[0] in read else None)
        if opening is None:
            # The activity doesn't explain the position: every unit sold is of unknown date.
            matched = [{"row": r, "pieces": [{"lot": None, "acquired": None, "units": abs(float(r["quantity"])),
                                               "each": None}]}
                       for r in group if (r["type"] or "").lower() == "sell"]
        else:
            _, matched = replay(group, opening)
        for sale in matched:
            out.extend(_sale_rows(conn, sale, buys.get(key[1], []), group, opening))
    out.sort(key=lambda s: (s["date_sold"], s["id"]), reverse=True)
    return out


def undated_cost(conn: sqlite3.Connection, sold: Dict[str, Any], group: List[Dict[str, Any]],
                 opening: Optional[float]) -> Optional[float]:
    """What a unit of unknown cost cost, for a sale: on the latest reading
    before it that the activity explains, the holding's total less what its
    dated lots cost, as `position_lots` does. The plain average counted later
    buys twice (review, Dec 24). That average is still the answer where no
    reading adds up."""
    if opening is not None:
        for h in conn.execute(
                "SELECT h.day, h.quantity, h.value, h.cost_basis, s.type FROM holdings h JOIN securities s "
                "ON s.id = h.security_id WHERE h.account_id = ? AND h.security_id = ? AND h.day <= ? "
                "AND h.quantity > 0 ORDER BY h.day DESC LIMIT 10",
                (sold["account_id"], sold["security_id"], sold["date"])).fetchall():
            cost = views._known_cost(dict(h))
            lots, _ = replay([r for r in group if r["posted"] <= h["day"]], opening)
            held, quantity = sum(l["units"] for l in lots), float(h["quantity"])
            undated = sum(l["units"] for l in lots if l["each"] is None)
            if cost is None or undated <= TOLERANCE or abs(held - quantity) > TOLERANCE * max(1.0, quantity):
                continue
            rest = cost - sum(l["units"] * l["each"] for l in lots if l["each"] is not None)
            if rest >= 0:
                return rest / undated
    return portfolio._average_cost(conn, sold["account_id"], sold["security_id"], sold["date"])


def _replacements(sale: Dict[str, Any], buys: List[Dict[str, Any]], sold_on: date) -> List[Dict[str, Any]]:
    """The buys that may make this loss a wash sale: within the window, less
    the units the sale itself used. Selling part of one fresh buy is not one
    (Rev. Rul. 56-602), so a buy counts only when other units were sold too."""
    start, end = (sold_on - timedelta(days=WASH_DAYS)).isoformat(), (sold_on + timedelta(days=WASH_DAYS)).isoformat()
    used: Dict[Any, float] = {}
    for p in sale["pieces"]:
        used[p["lot"]] = used.get(p["lot"], 0.0) + p["units"]
    out = []
    for b in buys:
        left = abs(float(b["quantity"])) - used.get(b["id"], 0.0)
        if start <= b["date"] <= end and left > TOLERANCE and set(used) != {b["id"]}:
            out.append({"date": b["date"], "quantity": round(left, 8), "account_name": b.get("account_name") or ""})
    return out


def _sale_rows(conn: sqlite3.Connection, sale: Dict[str, Any], buys: List[Dict[str, Any]],
               group: List[Dict[str, Any]], opening: Optional[float]) -> List[Dict[str, Any]]:
    row = sale["row"]
    sold_on = date.fromisoformat(row["date"])
    quantity = abs(float(row["quantity"] or 0))
    proceeds = portfolio._proceeds(row)
    average: Optional[float] = None
    if any(p["each"] is None for p in sale["pieces"]):
        average = undated_cost(conn, row, group, opening)
    by_term: Dict[Optional[str], Dict[str, Any]] = {}
    for piece in sale["pieces"]:
        acquired = _day(piece["acquired"])
        t = term(acquired, sold_on)
        g = by_term.setdefault(t, {"units": 0.0, "cost": 0.0, "known": True, "dates": set(), "average": False,
                                   "moved_in": set()})
        g["units"] += piece["units"]
        if piece.get("moved_in"):
            g["moved_in"].add(piece["moved_in"])
        g["dates"].add(piece["acquired"])
        each = piece["each"]
        if each is None and average is not None:
            each, g["average"] = average, True
        if each is None:
            g["known"] = False
        else:
            g["cost"] += each * piece["units"]
    out = []
    for t, g in by_term.items():
        share = g["units"] / quantity if quantity else 0.0
        part_proceeds = proceeds * share if proceeds is not None else None
        cost = g["cost"] if g["known"] else None
        gain = part_proceeds - cost if part_proceeds is not None and cost is not None else None
        dates = g["dates"]
        acquired = None if None in dates else (next(iter(dates)) if len(dates) == 1 else "various")
        method = "average" if g["average"] else ("fifo" if cost is not None else None)
        wash = []
        if gain is not None and gain < -0.005 and not _crypto(row):
            wash = _replacements(sale, buys, sold_on)
        out.append({
            "id": "{}:{}".format(row["id"], t or "unknown"), "sale_id": row["id"],
            "security_id": row["security_id"], "ticker": row.get("ticker"), "name": row.get("security_name") or "",
            "account_name": row.get("account_name") or "", "crypto": _crypto(row),
            "description": _description(g["units"], row), "quantity": round(g["units"], 8),
            "date_acquired": acquired, "date_sold": row["date"], "term": t,
            "proceeds": _r(part_proceeds), "cost_basis": _r(cost), "gain": _r(gain), "method": method,
            "wash_sale": wash, "sheltered": sheltered(row),
            # Dated the day it posted, early in January: the trade may have been the year before's.
            "maybe_year_before": (not row["traded_on"] and not _crypto(row) and sold_on.month == 1
                                  and sold_on.day <= LATE_POST_DAY),
            # The days units in it were moved in from another account: their date bought is unknown.
            "moved_in": sorted(g["moved_in"]),
        })
    order = {"short": 0, "long": 1, None: 2}
    out.sort(key=lambda s: order[s["term"]])
    return out


def _sum(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    known = [r for r in rows if r["gain"] is not None]
    return {"count": len(rows), "known": len(known), "unknown": len(rows) - len(known),
            "proceeds": round(sum(r["proceeds"] or 0 for r in rows), 2),
            "cost_basis": round(sum(r["cost_basis"] for r in known), 2) if known else None,
            "gain": round(sum(r["gain"] for r in known), 2) if known else None}


def _bank_interest(conn: sqlite3.Connection, partner: bool, counted: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Interest paid into bank accounts, posted and still there, less what `counted` (the interest in
    investment activity) already has: any in an account whose interest that year came as activity, and a
    deposit matching one at the same institution by amount within a few days."""
    in_activity = {(c["account_id"], c["date"][:4]) for c in counted}
    unmatched = list(counted)
    out = []
    for r in conn.execute(
            "SELECT t.account_id, t.date, t.amount, l.institution_name AS bank, a.subtype AS account_subtype "
            "FROM transactions t JOIN accounts a ON a.id = t.account_id JOIN logins l ON l.id = a.login_id "
            "WHERE t.pfc_detailed = ? AND t.removed = 0 AND t.pending = 0 AND a.type = 'depository' "
            "AND l.status != 'removed' AND a.hidden = 0 AND a." + scope(partner) +
            (" AND t.private = 0" if partner else "") + " ORDER BY t.date, t.id", (BANK_INTEREST,)):
        if (r["account_id"], r["date"][:4]) in in_activity:
            continue
        same = next((c for c in unmatched if c["bank"] == r["bank"] and abs(c["amount"] - r["amount"]) < 0.005
                     and abs((date.fromisoformat(c["date"]) - date.fromisoformat(r["date"])).days)
                     <= SAME_PAYMENT_DAYS), None)
        if same is not None:
            unmatched.remove(same)
            continue
        out.append(dict(r))
    return out


def income(conn: sqlite3.Connection, partner: bool = False) -> Dict[str, Dict[str, Any]]:
    """Each year's investment income and bank interest by kind, valued when it
    arrived, with how many entries in tax-advantaged accounts were left out (`sheltered`)."""
    rows = conn.execute(
        "SELECT v.date, v.type, v.subtype, v.quantity, v.amount, v.security_id, v.account_id, l.source, "
        "l.institution_name AS bank, "
        "a.subtype AS account_subtype FROM investment_activity v "
        "JOIN accounts a ON a.id = v.account_id JOIN logins l ON l.id = a.login_id "
        "WHERE l.status != 'removed' AND a.hidden = 0 AND a." + scope(partner)).fetchall()
    years: Dict[str, Dict[str, Any]] = {}
    counted: List[Dict[str, Any]] = []

    def in_year(day: str) -> Dict[str, Any]:
        return years.setdefault(day[:4], dict({k: 0.0 for k in INCOME_KINDS}, unpriced=0, sheltered=0, banks={}))

    for r in rows:
        sub = (r["subtype"] or "").strip().lower()
        coinbase = r["source"] == "coinbase"
        if coinbase:
            k = staking.kind_of(sub)
            kind = {"staking": "staking", "interest": "crypto_interest"}.get(k or "") or (
                "rewards" if sub in portfolio.REWARDS else None)
            if kind and float(r["quantity"] or 0) <= 0 and kind != "rewards":
                kind = None                 # a reward is coin arriving
        else:
            kind = ("dividends" if sub in ORDINARY_DIVIDENDS else "qualified" if sub in QUALIFIED_DIVIDENDS
                    else "interest" if sub in INTEREST and (r["type"] or "").lower() == "cash" else
                    "cap_gain_" + CAPITAL_GAIN_DISTRIBUTIONS[sub] if sub in CAPITAL_GAIN_DISTRIBUTIONS else None)
            if kind and (r["type"] or "").lower() == "buy":
                kind = None                 # a reinvestment: the buy of what was paid
        if kind is None:
            continue
        y = in_year(r["date"])
        if kind == "interest" and r["amount"] is not None:
            counted.append(dict(r))
        if sheltered(r):
            y["sheltered"] += 1
            continue
        if r["amount"] is None:
            y["unpriced"] += 1
            continue
        amount = float(r["amount"])
        # Plaid: cash in is negative. Coinbase, in a coin's wallet: the coin's value, positive.
        y[kind] += amount if (coinbase and r["security_id"]) else -amount
    for r in _bank_interest(conn, partner, counted):
        y = in_year(r["date"])
        if sheltered(r):
            y["sheltered"] += 1
            continue
        y["interest"] -= float(r["amount"])
        y["banks"][r["bank"]] = y["banks"].get(r["bank"], 0.0) - float(r["amount"])
    for y in years.values():
        y["banks"] = [{"name": name, "interest": round(paid, 2)}
                      for name, paid in sorted(y["banks"].items(), key=lambda b: (-b[1], b[0]))]
        for k in INCOME_KINDS:
            y[k] = round(y[k], 2)
        y["total"] = round(sum(y[k] for k in INCOME_KINDS), 2)
    return years


INCOME_KINDS = ("dividends", "qualified", "interest", "cap_gain_short", "cap_gain_long", "staking",
                "crypto_interest", "rewards")


def tax_year(conn: sqlite3.Connection, year: Optional[int], today: date, partner: bool = False) -> Dict[str, Any]:
    """GET /taxes: one year's sales by term, its income, and the years there
    are. Unasked, the year being filed: last year's until April 15."""
    every = sales(conn, today, partner)
    by_year = income(conn, partner)
    years = sorted({int(s["date_sold"][:4]) for s in every} | {int(y) for y in by_year} | {today.year, today.year - 1},
                   reverse=True)
    year = year or (today.year - 1 if (today.month, today.day) <= FILING_ENDS else today.year)
    in_year = [s for s in every if s["date_sold"][:4] == str(year)]
    rows = [s for s in in_year if not s["sheltered"]]
    inc = dict(by_year.get(str(year)) or dict({k: 0.0 for k in INCOME_KINDS}, unpriced=0, total=0.0, sheltered=0, banks=[]))
    left_out = {"sales": len({s["sale_id"] for s in in_year if s["sheltered"]}), "income": inc.pop("sheltered")}
    next_january = {s["sale_id"] for s in every if s["maybe_year_before"] and not s["sheltered"]
                    and s["date_sold"][:4] == str(year + 1)}
    since = conn.execute(
        "SELECT MIN(v.date) FROM investment_activity v JOIN accounts a ON a.id = v.account_id "
        "JOIN logins l ON l.id = a.login_id WHERE l.status != 'removed' AND a.hidden = 0 AND a." +
        scope(partner)).fetchone()[0]
    return {
        "year": year, "years": years, "today": today.isoformat(), "since": since,
        "sales": rows,
        "short": _sum([r for r in rows if r["term"] == "short"]),
        "long": _sum([r for r in rows if r["term"] == "long"]),
        "unknown_term": _sum([r for r in rows if r["term"] is None]),
        "all": _sum(rows),
        "wash_sales": sum(1 for r in rows if r["wash_sale"]),
        "crypto_sales": sum(1 for r in rows if r["crypto"]),
        "income": inc,
        "left_out": left_out,
        # Sales in the first days of the next January that may have been traded in this year.
        "next_january": len(next_january),
        "note": NOTE,
    }


# ── Form 8949-style CSV ──────────────────────────────────────────────────────

CSV_COLUMNS = ("Part", "(a) Description of property", "(b) Date acquired", "(c) Date sold or disposed of",
               "(d) Proceeds", "(e) Cost or other basis", "(f) Code(s)", "(g) Amount of adjustment",
               "(h) Gain or (loss)", "Account", "How the cost was found", "Note")
PART_WORDS = {"short": "I (short-term)", "long": "II (long-term)", None: "Term unknown"}
METHOD_WORDS = {"fifo": "Assumed first in, first out", "average": "Average cost before the sale", None: "Unknown"}


def _form_date(iso: Optional[str]) -> str:
    if iso is None:
        return ""
    if iso == "various":
        return "VARIOUS"
    d = date.fromisoformat(iso)
    return "{:02d}/{:02d}/{:04d}".format(d.month, d.day, d.year)


def _money(v: Optional[float]) -> str:
    return "" if v is None else "{:.2f}".format(v)


def csv_8949(answer: Dict[str, Any]) -> str:
    """The year's sales as a Form 8949-style table, Part I then Part II,
    codes and adjustments left blank, ending with the estimate's note."""
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow(CSV_COLUMNS)
    order = {"short": 0, "long": 1, None: 2}
    for r in sorted(answer["sales"], key=lambda r: (order[r["term"]], r["date_sold"], r["id"])):
        note = []
        if r["wash_sale"]:
            note.append("Possible wash sale: bought " + "; ".join(
                "{} on {}".format("{:,.8f}".format(b["quantity"]).rstrip("0").rstrip("."), _form_date(b["date"]))
                for b in r["wash_sale"]) + ". Not adjusted.")
        if r.get("moved_in"):
            note.append("Moved in from another account on {}: the date first bought is unknown (see the "
                        "1099-B).".format(", ".join(_form_date(d) for d in r["moved_in"])))
        elif r["term"] is None:
            note.append("Bought before the activity kept reaches: date unknown.")
        if r["cost_basis"] is None:
            note.append("Cost unknown.")
        if r["maybe_year_before"]:
            note.append("Dated the day it posted: if you sold it in December, it belongs to the year before.")
        w.writerow([PART_WORDS[r["term"]], r["description"], _form_date(r["date_acquired"]),
                    _form_date(r["date_sold"]), _money(r["proceeds"]), _money(r["cost_basis"]), "", "",
                    _money(r["gain"]), r["account_name"], METHOD_WORDS[r["method"]], " ".join(note)])
    w.writerow([])
    if answer["left_out"]["sales"]:
        w.writerow(["{} in retirement or other tax-advantaged accounts left out.".format(
            "1 sale" if answer["left_out"]["sales"] == 1 else "{} sales".format(answer["left_out"]["sales"]))])
    w.writerow(["Estimates from Money for {}. {}".format(answer["year"], NOTE)])
    return out.getvalue()
