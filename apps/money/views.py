"""What each screen reads, built from money.db and passed through the privacy
gate before it leaves this module. Routes only call these.

"Usual" is the average of the three full months before, so a month is compared
with your recent normal rather than a goal; partway through a month it is
scaled to the day. Trip charges are not yet left out of usual (phase 5 adds
trip matching).
"""

from __future__ import annotations

import calendar
import json
import re
import sqlite3
from datetime import date, timedelta
from typing import Any, Dict, Iterable, List, Optional, Tuple

from core import access

from apps.money import db, freshness, insights, merges, privacy, recurring, relink, rent, safe, splits, store, tags
from apps.money import shops as shop_actions

TX_SELECT = (
    "SELECT t.*, a.name AS account_name, a.mask AS account_mask, a.role AS account_role, "
    "a.joint AS account_joint, a.owner AS account_owner, c.name AS category_name, "
    # The name it shows by (yours, its shop's, the bank's: migration 018).
    + store.NAME_COLUMNS + ", "
    # Linked to a planned Date Night (roadmap N23): Activity tags the row.
    # Only a dining plan's link (server/nights.py keys them "dining:<id>"),
    # and never on a private purchase: the tag would say what it was.
    "(t.private = 0 AND EXISTS (SELECT 1 FROM plan_links pl WHERE pl.transaction_id = t.id "
    "AND pl.plan_key LIKE '" + insights.NIGHT_PREFIX + "%')) AS date_night, "
    "EXISTS (SELECT 1 FROM splits sp WHERE sp.transaction_id = t.id) AS split FROM transactions t "
    "JOIN accounts a ON a.id = t.account_id LEFT JOIN categories c ON c.id = t.category ")

# Work expenses (work.py) are not personal spending: left out here unless the connection
# includes them (db.WORK_OK), so every reader of this clause agrees.
WORK_OK = db.WORK_OK
SPEND_WHERE = ("t.removed = 0 AND t.kind IN ('spend', 'refund') "
               "AND (t.category IS NULL OR t.category IN (SELECT id FROM categories WHERE kind = 'spend')) "
               "AND " + WORK_OK)

# Purchases and refunds of any category: Spending's and Bills' alike.
PURCHASES = "t.removed = 0 AND t.kind IN ('spend', 'refund')"
# Bills and their types (rent, internet ...), which Spending leaves out.
BILLS_WHERE = PURCHASES + " AND t.category IN (SELECT id FROM categories WHERE kind = 'bills')"

# The top-level category a purchase counts in: a subcategory's parent, else
# its own (migration 010). Every total that shows a top-level category groups
# by this, so "Coffee" counts in Eating out and "Internet and TV" in Bills,
# and a target or a usual month is always the whole category's.
# Whose a purchase is (the owner, 2026-11-11: a joint card paid out of his own
# account is his): the owner of the account that pays the card when the card's
# "Paid from" names one, and the owner of the account it went on otherwise.
# Every query that uses it joins the purchase's account as `a`. A "Paid from" that is hidden, or
# whose login was removed, does not decide (pre-deploy review M5): the card's own owner does.
PAYER = db.PAYER

TOP = "COALESCE((SELECT c_top.parent FROM categories c_top WHERE c_top.id = t.category), t.category)"

# A parent's own purchases, filed under no type, in a list of its types.
NO_TYPE = "No type"

# Every purchase as the lines it counts as (roadmap X6): a split purchase's
# lines, each in its own category, in place of the purchase. Every category
# total below reads `FROM {LINES} t` (splits.py says which don't, and why).
LINES = splits.LINES


def in_category(category: Optional[str], column: str = "t.category") -> Tuple[str, List[Any]]:
    """SQL for "in this category": a top-level one with its subcategories, a
    subcategory alone, and None or 'none' for what isn't sorted yet."""
    if category in (None, "", "none"):
        return "{} IS NULL".format(column), []
    return ("({0} = ? OR {0} IN (SELECT id FROM categories WHERE parent = ?))".format(column),
            [category, category])


# A period is a month ("2026-10") or a run of months ("2026-07..2026-09": a
# quarter, a year, the last twelve months). Every screen that answers for a
# month answers for a period the same way, from its first day to its last
# (the owner, 2026-11-11: "see views for the year, quarter, etc.").
PERIOD_PATTERN = r"^\d{4}-(0[1-9]|1[0-2])(\.\.\d{4}-(0[1-9]|1[0-2]))?$"
MAX_PERIOD_MONTHS = 24


def is_run(period: str) -> bool:
    """A run of months, not one month."""
    return ".." in period


def _month_bounds(period: str) -> Tuple[date, date]:
    """First and last day of a period; ValueError when it is not one (a run
    that ends before it starts, or runs past MAX_PERIOD_MONTHS)."""
    start, _, end = period.partition("..")
    y, m = (int(x) for x in start.split("-"))
    first = date(y, m, 1)
    y, m = (int(x) for x in (end or start).split("-"))
    last = date(y, m, calendar.monthrange(y, m)[1])
    if last < first or (last.year - first.year) * 12 + last.month - first.month >= MAX_PERIOD_MONTHS:
        raise ValueError("not a period: " + period)
    return first, last


def period_ok(period: str) -> str:
    """The period, or ValueError (routes turn it into a 422)."""
    _month_bounds(period)
    return period


def _history_months(last: date) -> List[date]:
    """The twelve months to the one a period ends in, oldest first."""
    end = date(last.year, last.month, 1)
    return [_shift_month(end, -back) for back in range(11, -1, -1)]


def _shift_month(first: date, months: int) -> date:
    m = first.month - 1 + months
    return date(first.year + m // 12, m % 12 + 1, 1)


def spend_by_category(conn: sqlite3.Connection, start: date, end: date, private: bool = True,
                      top: bool = True, where: str = SPEND_WHERE,
                      args: Optional[List[Any]] = None, everything: bool = False) -> Dict[Optional[str], float]:
    """Totals by top-level category (a subcategory counts in its parent), or
    by the category itself with `top=False`. `private=False` leaves private
    purchases out, for anything that leaves Money (the pace alert). `where`
    picks the purchases: Spending's by default, BILLS_WHERE for bills.

    For the partner a private purchase is in NO category's number (its category is not hers to
    learn, and a category's total minus its list would give her the amount), so she gets the
    categories without them unless `everything`: only for a caller that adds the categories up
    to one category-free number (the month's total, a history bar), never one that shows them."""
    group = TOP if top else "t.category"
    hide = (not private) or (access.is_partner() and not everything)
    rows = conn.execute(
        "SELECT {} AS category, SUM(t.amount) AS total FROM {} t WHERE {}{} AND t.date BETWEEN ? AND ? "
        "GROUP BY 1".format(group, LINES, where, " AND t.private = 0" if hide else ""),
        list(args or []) + [start.isoformat(), end.isoformat()]).fetchall()
    return {r["category"]: round(r["total"] or 0, 2) for r in rows}


def private_counts(conn: sqlite3.Connection, start: date, end: date) -> Dict[Optional[str], int]:
    if access.is_partner():
        return {}               # "2 private" under a category would say what they were
    rows = conn.execute(
        "SELECT {} AS category, COUNT(DISTINCT t.id) AS n FROM {} t WHERE {} AND t.private = 1 "
        "AND t.date BETWEEN ? AND ? GROUP BY 1".format(TOP, LINES, SPEND_WHERE),
        (start.isoformat(), end.isoformat())).fetchall()
    return {r["category"]: r["n"] for r in rows}


# ── Who paid, by category (the owner, 2026-11-11: "look at Groceries or Eating
# Out or another category and see a split of paid by me vs paid by [the
# partner] vs paid from joint") ───────────────────────────────────────────────
#
# ONE place splits a category's money by who paid it, by PAYER (the owner of
# the account that pays a card when Paid from says one, else of the account it
# went on), so a category's three shares add up to the same dollars as Who paid
# for the same days, and anything that changes who paid a purchase (the rent
# split, a Paid from) changes every screen at once.
#
# For the partner a private purchase is in NO category's shares, total, list or count (PR #183, and
# the pre-deploy review): its category is not hers to learn, and a "N left out" note or the gap between
# a category's total and its shares would give her the amount. Its dollars live only in category-free
# places (the month's total, a day, Who paid) and in one 'Private purchases' line with no category.

def _blank_owners() -> Dict[str, Dict[str, Any]]:
    return {o: {"spent": 0.0, "count": 0} for o in db.OWNERS}


def _no_private() -> str:
    return " AND t.private = 0" if access.is_partner() else ""


def _owner_totals(rows: Iterable[Any]) -> Dict[str, Dict[str, Any]]:
    out = _blank_owners()
    for r in rows:
        if r["owner"] in out:
            out[r["owner"]] = {"spent": round(float(r["spent"] or 0), 2), "count": r["n"]}
    return out


def spend_by_owner(conn: sqlite3.Connection, start: date, end: date, top: bool = True,
                   where: str = SPEND_WHERE, args: Optional[List[Any]] = None
                   ) -> Dict[Optional[str], Dict[str, Dict[str, Any]]]:
    """spend_by_category's totals split by who paid: {category: {me|partner|both:
    {spent, count}}}. `top`, `where` and `args` as spend_by_category; a purchase
    split into lines counts once in each category its lines are in (`count` is
    of distinct purchases)."""
    group = TOP if top else "t.category"
    rows = conn.execute(
        "SELECT {} AS category, {} AS owner, SUM(t.amount) AS spent, COUNT(DISTINCT t.id) AS n "
        "FROM {} t JOIN accounts a ON a.id = t.account_id WHERE {}{} AND t.date BETWEEN ? AND ? "
        "GROUP BY 1, 2".format(group, PAYER, LINES, where, _no_private()),
        list(args or []) + [start.isoformat(), end.isoformat()]).fetchall()
    out: Dict[Optional[str], Dict[str, Dict[str, Any]]] = {}
    for r in rows:
        out.setdefault(r["category"], _blank_owners())
        if r["owner"] in out[r["category"]]:
            out[r["category"]][r["owner"]] = {"spent": round(float(r["spent"] or 0), 2), "count": r["n"]}
    return out


def owners_in(conn: sqlite3.Connection, start: date, end: date, where: str = SPEND_WHERE,
              args: Optional[List[Any]] = None) -> Dict[str, Dict[str, Any]]:
    """One set of purchases (a category with its types, Bills, all of Spending) split by who paid."""
    rows = conn.execute(
        "SELECT {} AS owner, SUM(t.amount) AS spent, COUNT(DISTINCT t.id) AS n "
        "FROM {} t JOIN accounts a ON a.id = t.account_id WHERE {}{} AND t.date BETWEEN ? AND ? "
        "GROUP BY 1".format(PAYER, LINES, where, _no_private()),
        list(args or []) + [start.isoformat(), end.isoformat()]).fetchall()
    return _owner_totals(rows)


def owners_by_month(conn: sqlite3.Connection, months: List[date], where: str = SPEND_WHERE,
                    args: Optional[List[Any]] = None) -> List[Dict[str, Any]]:
    """`owners_in` for each of `months` (first days, oldest first), in one read."""
    last = months[-1]
    end = date(last.year, last.month, calendar.monthrange(last.year, last.month)[1])
    rows = conn.execute(
        "SELECT substr(t.date, 1, 7) AS month, {} AS owner, SUM(t.amount) AS spent, COUNT(DISTINCT t.id) AS n "
        "FROM {} t JOIN accounts a ON a.id = t.account_id WHERE {}{} AND t.date BETWEEN ? AND ? "
        "GROUP BY 1, 2".format(PAYER, LINES, where, _no_private()),
        list(args or []) + [months[0].isoformat(), end.isoformat()]).fetchall()
    by: Dict[str, List[Any]] = {}
    for r in rows:
        by.setdefault(r["month"], []).append(r)
    return [{"month": m.strftime("%Y-%m"), "owners": _owner_totals(by.get(m.strftime("%Y-%m"), []))} for m in months]


def _with_rent(owners: Dict[str, Dict[str, Any]], shift: Dict[str, float]) -> Dict[str, Dict[str, Any]]:
    """`owners` (a Bills or Rent split) with rent counted once, as Who paid counts it
    (rent.py): `shift` is dollars to add to each owner's `spent`. Counts stay as the
    lines are, so a list behind a share is the same."""
    return {o: {**v, "spent": round(v["spent"] + shift.get(o, 0.0), 2)} for o, v in owners.items()}


def _usual_sums(conn: sqlite3.Connection, first: date, through_day: Optional[int], private: bool, top: bool,
                where: str, args: Optional[List[Any]], everything: bool):
    """`usual`'s working: each category's dollars over the three full months
    before `first`, how many of those months have data, and the scale to the day."""
    totals: Dict[Optional[str], float] = {}
    months = 0
    for back in (1, 2, 3):
        m_first = _shift_month(first, -back)
        m_last = date(m_first.year, m_first.month, calendar.monthrange(m_first.year, m_first.month)[1])
        has = conn.execute("SELECT 1 FROM transactions WHERE date BETWEEN ? AND ? AND removed = 0 LIMIT 1",
                           (m_first.isoformat(), m_last.isoformat())).fetchone()
        if not has:
            continue
        months += 1
        for k, v in spend_by_category(conn, m_first, m_last, private=private, top=top, where=where,
                                      args=args, everything=everything).items():
            totals[k] = totals.get(k, 0) + v
    scale = 1.0
    if through_day:
        scale = through_day / calendar.monthrange(first.year, first.month)[1]
    return totals, months, scale


def usual(conn: sqlite3.Connection, first: date, through_day: Optional[int] = None,
          private: bool = True, top: bool = True, where: str = SPEND_WHERE,
          args: Optional[List[Any]] = None, everything: bool = False) -> Dict[Optional[str], float]:
    """The average of the three full months before `first`, per category,
    scaled to `through_day` of the month when given. `private=False` leaves
    private purchases out; `top`, `where` and `args` as spend_by_category."""
    totals, months, scale = _usual_sums(conn, first, through_day, private, top, where, args, everything)
    if not months:
        return {}
    return {k: round(v / months * scale, 2) for k, v in totals.items()}


def usual_total(conn: sqlite3.Connection, first: date, through_day: Optional[int] = None) -> Optional[float]:
    """A usual month as ONE category-free number, private purchases in it: the months' dollars
    added up first and rounded once. Not the sum of the rounded per-category usuals: their cents
    of rounding depend on which category each purchase is in, so for the partner that sum moved
    by a cent when a private purchase changed category (found 2026-11-19, a day of the month
    when 19/30 of a month left a different half-cent in each category)."""
    totals, months, scale = _usual_sums(conn, first, through_day, True, True, SPEND_WHERE, None, True)
    if not months or not totals:
        return None
    # In whole cents, so the order the categories come in cannot move a float's last digit either.
    cents = sum(int(round(v * 100)) for v in totals.values())
    return round(cents / 100 / months * scale, 2)


def spending(conn: sqlite3.Connection, month: str, today: Optional[date] = None) -> Dict[str, Any]:
    today = today or date.today()
    first, last = _month_bounds(month)
    current = first <= today <= last
    through = today.day if current else None
    run = is_run(month)
    months = (last.year - first.year) * 12 + last.month - first.month + 1
    totals = spend_by_category(conn, first, min(last, today) if current else last)
    partner = access.is_partner()
    # The month's one category-free number: for the partner `totals` has no private purchase in
    # it, so what they add up to is carried on one 'Private purchases' line (below) with no category.
    everything = (spend_by_category(conn, first, min(last, today) if current else last, everything=True)
                  if partner else totals)
    # "Usual" is a month's, and a month's target is a month's: a run has neither
    # a usual to compare with nor a rollover to carry, and its targets are
    # as many months' worth as it has months.
    normal = {} if run else usual(conn, first, through)
    privates = private_counts(conn, first, last)
    end_day = min(last, today) if current else last
    owned = spend_by_owner(conn, first, end_day)
    cats = conn.execute("SELECT * FROM categories WHERE kind = 'spend' AND hidden = 0 AND parent IS NULL "
                        "ORDER BY sort").fetchall()
    rows = []
    spend = insights.MonthlySpend(conn)

    for c in cats:
        spent = totals.get(c["id"], 0.0)
        typical = normal.get(c["id"])
        if not spent and not typical and c["target"] is None:
            continue
        carry = None if run else insights.carried(c, month, spend)
        rows.append({"id": c["id"], "name": c["name"], "spent": spent, "usual": typical,
                     "target": round(c["target"] * months, 2) if run and c["target"] is not None else c["target"],
                     "private": privates.get(c["id"], 0),
                     "owners": owned.get(c["id"]) or _blank_owners(),
                     "rollover": bool(c["rollover"]), "carried": carry,
                     # The target with what rolled over: this month's room.
                     "available": (round(c["target"] + carry, 2) if carry is not None
                                   else round(c["target"] * months, 2) if run and c["target"] is not None
                                   else c["target"])})
    if totals.get(None):
        rows.append({"id": None, "name": "Not sorted yet", "spent": totals[None], "usual": None,
                     "target": None, "private": privates.get(None, 0),
                     "owners": owned.get(None) or _blank_owners(),
                     "rollover": False, "carried": None, "available": None})
    rows.sort(key=lambda r: -r["spent"])
    total = round(sum(everything.values()), 2)
    if partner:
        # A usual month as one number, with private purchases in it as in his; no category's usual has them.
        # Added up before rounding (usual_total), so which category a private purchase is in moves no cent.
        typical_total = None if run else usual_total(conn, first, through)
    else:
        typical_total = round(sum(v for v in normal.values()), 2) if normal else None
    # Twelve months of totals for the bars: category-free, so they hold every purchase for both of us.
    history = []
    for m_first in _history_months(last):
        m_last = date(m_first.year, m_first.month, calendar.monthrange(m_first.year, m_first.month)[1])
        history.append({"month": m_first.strftime("%Y-%m"),
                        "spent": round(sum(spend_by_category(conn, m_first, m_last, everything=True).values()), 2)})
    answer = {"month": month, "current": current, "total": total, "usual": typical_total,
              "categories": rows, "history": history,
              # A whole usual month, not one scaled to the day: rent lands on
              # the 1st, not a thirtieth a day.
              "bills": bills(conn, first, min(last, today) if current else last, usual_month=not run)}
    if partner:
        # One line for what the categories above leave out for her: no category, no list behind it
        # that says which, and no "left out" count anywhere (a count or a gap would give the category away).
        left = sum(everything.values()) - sum(totals.values())
        count = conn.execute(
            "SELECT COUNT(DISTINCT t.id) FROM {} t WHERE {} AND t.private = 1 AND t.date BETWEEN ? AND ?".format(
                LINES, SPEND_WHERE), (first.isoformat(), end_day.isoformat())).fetchone()[0]
        if count:
            answer["private_purchases"] = {"spent": round(left, 2), "count": count}
    return answer


def types(conn: sqlite3.Connection, parent: str, spent: Dict[Optional[str], float],
          normal: Optional[Dict[Optional[str], float]] = None) -> List[Dict[str, Any]]:
    """A parent's split by type: each subcategory with something spent (or a
    usual month), and the parent's own purchases as "No type", biggest
    first. Empty for a category without subcategories."""
    kids = conn.execute("SELECT id, name FROM categories WHERE parent = ? ORDER BY sort, name", (parent,)).fetchall()
    if not kids:
        return []
    normal = normal or {}
    out = []
    for c in kids:
        s, u = spent.get(c["id"], 0.0), normal.get(c["id"])
        if s or u:
            out.append({"id": c["id"], "name": c["name"], "spent": s, "usual": u})
    if spent.get(parent) or normal.get(parent):
        out.append({"id": parent, "name": NO_TYPE, "spent": spent.get(parent, 0.0), "usual": normal.get(parent),
                    "untyped": True})
    out.sort(key=lambda r: -r["spent"])
    return out


def bills(conn: sqlite3.Connection, first: date, end: date, usual_month: bool = True) -> Optional[Dict[str, Any]]:
    """This month's bills by type (rent, internet, phone ...), each against
    a whole usual month (bills come on their day, not spread across the
    month as spending is), for Spending's Bills card. Bills are kept out of
    Spending's own total and categories, as they always were. None when
    there is no bills category (it can't be removed, so: never)."""
    parent = conn.execute("SELECT id, name FROM categories WHERE kind = 'bills' AND parent IS NULL "
                          "ORDER BY sort LIMIT 1").fetchone()
    if parent is None:
        return None
    where, args = in_category(parent["id"])
    # His payments to the partner toward a rent her account paid are not a second rent (rent.py);
    # the usual month reads three months back, so those are left out too.
    skip, skip_args = rent.exclusion(conn, _shift_month(first, -3), end)
    scope = PURCHASES + " AND " + where + skip + " AND " + WORK_OK
    args = list(args) + skip_args
    spent = spend_by_category(conn, first, end, top=False, where=scope, args=args)
    normal = usual(conn, first, top=False, where=scope, args=args) if usual_month else {}
    # Who paid, for Bills as for every category (rent through the one helper that splits money by payer).
    by_owner = spend_by_owner(conn, first, end, top=False, where=scope, args=args)
    kinds = types(conn, parent["id"], spent, normal)
    # Rent counts once, as Who paid has it: his share counted for him and off hers
    # (the scope above has already left his reimbursement lines out).
    event = rent.event_shift(conn, first, end)
    for t in kinds:
        t["owners"] = by_owner.get(t["id"]) or _blank_owners()
        if t["id"] == "rent":
            t["owners"] = _with_rent(t["owners"], event)
    return {"id": parent["id"], "name": parent["name"],
            "spent": round(sum(spent.values()), 2),
            "usual": round(sum(normal.values()), 2) if normal else None,
            "owners": _with_rent(owners_in(conn, first, end, scope, args), event),
            "types": kinds}


PRIVATE_SHOPS = "Private purchases"


def _scope(category: Optional[str]) -> Tuple[str, List[Any]]:
    """The purchases a category's views read: Spending's for "all" and for
    what isn't sorted; a category's own (with its subcategories) otherwise,
    whatever its kind, so Bills and its types have a year and shops too."""
    if category == "all":
        return SPEND_WHERE, []
    if category in (None, "", "none"):
        return SPEND_WHERE + " AND t.category IS NULL", []
    where, args = in_category(category)
    return PURCHASES + " AND " + where + " AND " + WORK_OK, args


def _rent_scope(conn: sqlite3.Connection, category: Optional[str], first: date, last: date) -> Tuple[str, List[Any]]:
    """`_scope`, for a sheet or list over `first`..`last`, with his reimbursement lines left out
    when the category holds rent (Bills, Rent): the landlord payment on her account is the rent,
    and his Venmo halves are not a second one (rent.py). The Bills card, Cash flow and Who paid
    already do this; without it a sheet's bars, average and list total counted the rent twice."""
    where, args = _scope(category)
    if category in ("bills", "rent"):
        skip, skip_args = rent.exclusion(conn, first, last)
        return where + skip, list(args) + skip_args
    return where, list(args)


def shops(conn: sqlite3.Connection, month: str, category: Optional[str] = None, limit: int = 8,
          today: Optional[date] = None) -> List[Dict[str, Any]]:
    """Where a month's spending went, shop by shop, biggest first (Tiller's
    top merchants). Every purchase from a private shop (privacy.private_keys:
    the private list, private rules, any shop with a private purchase) is
    folded into one "Private purchases" row, so the total stays true and no
    private shop is named, even through its ordinary purchases. Shops merged
    into one (merges.py) are one row, under the one shop's key."""
    first, last = _month_bounds(month)
    if today and first <= today <= last:
        last = today
    where, args = _rent_scope(conn, category, first, last)
    rows = conn.execute(
        "SELECT t.id, t.merchant_key, " + store.SHOP_KEY + " AS shop_key, " + store.SHOP_NAME + " AS shop, t.private, "
        "t.own_name, t.amount FROM {} t WHERE {} AND t.date BETWEEN ? AND ?".format(LINES, where),
        args + [first.isoformat(), last.isoformat()]).fetchall()
    hidden = privacy.shops_named_apart(conn)
    partner = access.is_partner()
    apart = privacy.renamed_keys(conn) if partner else set()      # once, not once a row (review, Nov 15)
    out: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        secret = r["private"] or (r["merchant_key"] and r["merchant_key"] in hidden)
        if secret and category != "all" and partner:
            continue            # inside a category, a "Private purchases" row would say which category they are in
        own = not secret and partner and (r["own_name"] or "").strip()
        if own:
            # To the partner a purchase renamed by itself is its own row by that name, with no shop
            # to open: under its shop it would say the bank's name for it (2026-11-15).
            row = out.setdefault("\x00own:" + own, {"name": own, "spent": 0.0, "count": 0, "private": False,
                                                     "key": None, "ids": set()})
            row["spent"] += r["amount"]
            row["ids"].add(r["id"])
            continue
        key = "\x00private" if secret else (r["shop_key"] or r["shop"])
        # `key`: the shop's, for Activity filtered to it (a tap on the row);
        # never a private shop's, whose row opens its label-only list.
        row = out.setdefault(key, {"name": PRIVATE_SHOPS if secret else r["shop"], "spent": 0.0, "count": 0,
                                   "private": bool(secret),
                                   "key": None if secret else (privacy.key_for_her(conn, r["shop_key"], apart)
                                                               or None),
                                   "ids": set()})
        row["spent"] += r["amount"]
        # A purchase split into two lines here is still one purchase.
        row["ids"].add(r["id"])
    ranked = sorted(out.values(), key=lambda x: -x["spent"])
    for x in ranked:
        x["spent"] = round(x["spent"], 2)
        x["count"] = len(x.pop("ids"))
    return [x for x in ranked if x["spent"] > 0][:limit]


def shop_detail(conn: sqlite3.Connection, key: str, month: str, today: Optional[date] = None) -> Dict[str, Any]:
    """One shop's sheet (roadmap N15): its twelve months to `month`, the
    total and count of every purchase there of all time (not only those
    months), its latest purchases and the rule that sorts it. A private shop (privacy.private_keys) is not there: LookupError, as
    Top shops folds it into "Private purchases" and never names it."""
    today = today or date.today()
    # For the partner a shop with one private purchase among ordinary ones still opens, from its
    # ordinary purchases alone: those are named in her Activity, so a sheet that 404ed only for
    # such shops would say which shop has a private purchase (security review F5). Only a shop
    # kept private as a whole (the private list, a private rule) is not there, as an unknown
    # shop is not.
    partner = access.is_partner()
    hidden = privacy.kept_private_keys(conn) if partner else privacy.private_keys(conn)
    if not key or key in hidden:
        raise LookupError("no such shop")  # never echo the key: it can name the shop
    # A shop merged into another (merges.py) opens as the one they make.
    key = store.shop_key(conn, key)
    if key in hidden:
        raise LookupError("no such shop")
    rows = conn.execute(
        "SELECT t.id, t.date, t.amount, t.name, t.merchant_name, t.merchant_key, t.looked_at, "
        "c.name AS category_name, a.name AS account_name FROM transactions t JOIN accounts a ON a.id = t.account_id "
        "LEFT JOIN categories c ON c.id = t.category WHERE " + store.SHOP_KEY + " = ? AND t.removed = 0 "
        "AND t.private = 0 AND t.kind IN ('spend', 'refund')"
        # A purchase renamed by itself is not this shop's to the partner (shops(), above).
        + (" AND t.own_name = ''" if partner else "") +
        " ORDER BY t.date DESC, t.id DESC", (key,)).fetchall()
    if not rows:
        raise LookupError("no such shop")  # never echo the key: it can name the shop
    first, _ = _month_bounds(month)
    by_month: Dict[str, float] = {}
    for r in rows:
        by_month[r["date"][:7]] = by_month.get(r["date"][:7], 0.0) + float(r["amount"])
    history = []
    for back in range(11, -1, -1):
        m = _shift_month(first, -back).strftime("%Y-%m")
        history.append({"month": m, "spent": round(by_month.get(m, 0.0), 2)})
    rule = conn.execute("SELECT r.id, r.category, c.name AS category_name, r.flag, r.amount_min, r.amount_max, "
                        "r.account_id FROM rules r LEFT JOIN categories c "
                        "ON c.id = r.category WHERE r.merchant_key = ?", (key,)).fetchone()
    keys = store.shop_group(conn, key) or [key]
    # A stream made partly of a private charge is not in her Recurring, so not here (privacy.StreamsApart).
    apart = privacy.StreamsApart(conn)
    marks = ",".join("?" * len(keys)) or "NULL"
    # Its recurring payments, each with what you said of it (2026-11-09: a
    # shop's every decision in one place). Named as the shop is: ordinary.
    streams = [{f: r[f] for f in ("id", "name", "cadence", "kind", "answer", "status", "average", "last_amount",
                                   "variable", "next_date", "source", "together")} for r in conn.execute(
        "SELECT * FROM recurring WHERE merchant_key IN ({}) AND direction = 'out' ORDER BY id".format(marks), keys)
        if not apart.hides(r)
        # To her, a stream made of a purchase he renamed by itself is not this shop's: that purchase
        # is left out of the sheet above, and the stream's dates and amounts would point to it.
        and (not partner or not any((c["own_name"] or "").strip() for c in recurring.charges_of(conn, r["id"])))]
    # The tags on its purchases, and how many have each, to add to or take off all.
    shop_tags = [{"id": r["id"], "name": r["name"], "count": r["n"]} for r in conn.execute(
        "SELECT g.id, g.name, COUNT(DISTINCT t.id) AS n FROM transactions t JOIN transaction_tags tt "
        "ON tt.transaction_id = t.id JOIN tags g ON g.id = tt.tag_id WHERE " + store.SHOP_KEY + " = ? "
        "AND t.removed = 0 AND t.private = 0 GROUP BY g.id ORDER BY n DESC, g.name COLLATE NOCASE", (key,))]
    new = sum(1 for r in rows if r["looked_at"] is None)
    # A name you gave the shop, with the bank's beside it (migration 018);
    # the bank's from the shop's own purchases, not one merged into it.
    own = next((r for r in rows if r["merchant_key"] == key), rows[0])
    bank = own["merchant_name"] or own["name"]
    renamed = conn.execute("SELECT id, name FROM shop_names WHERE merchant_key = ?", (key,)).fetchone()
    return {
        "key": privacy.key_for_her(conn, key), "name": renamed["name"] if renamed else bank,
        # The bank's name beside yours: never the partner's to read (2026-11-15: "The original name
        # should be hidden").
        "bank_name": None if partner else (bank if renamed else None),
        # The shops merged into it, each by its bank name, to unmerge (merges.py).
        "merged": merges.merged_into(conn, key),
        # The name's own id, so its sheet can take it back (DELETE /shop-names/{id}).
        "name_id": renamed["id"] if renamed else None, "month": month,
        "history": history, "total": round(sum(float(r["amount"]) for r in rows), 2), "count": len(rows),
        "first": rows[-1]["date"],
        "rule": dict(dict(rule), covers=shop_actions.covers_shop(conn, key, rule["category"], private=not partner))
        if rule and rule["category"] else None,
        "streams": streams, "tags": shop_tags, "new": new,
        # Tags its purchases get as they arrive (migration 028), each to stop.
        "auto_tags": tags.shop_rules(conn, keys),
        "purchases": [{"id": r["id"], "date": r["date"], "amount": round(float(r["amount"]), 2),
                       "category_name": r["category_name"], "account_name": r["account_name"]} for r in rows[:15]],
    }


PRIVATE_PURCHASE = "Private purchase"
OWN = "own"


def category_purchases(conn: sqlite3.Connection, category: Optional[str], month: str,
                       only: Optional[str] = None, limit: int = 15) -> Dict[str, Any]:
    """A category's purchases in `month`, newest first, for its sheet
    (2026-11-06: "why can't I click into a category to see the
    transactions that make up that category?"): the first `limit`, how many
    there are and what they add up to, over the same purchases as its year
    (`_scope`). `only` narrows a parent to one of its types, or to "own":
    its own purchases of no type, without its types (the "No type" row).

    A private purchase, and any purchase from a shop kept private
    (privacy.private_keys), is "Private purchase" here, as shops() folds
    them: no shop, label or note, only its date, amount and category."""
    first, last = _month_bounds(month)
    where, args = _rent_scope(conn, category, first, last)
    if only and category not in (None, "", "none", "all"):
        if only == OWN:
            target = category
        else:
            known = conn.execute("SELECT 1 FROM categories WHERE id = ? AND parent = ?", (only, category)).fetchone()
            if known is None:
                raise ValueError("{} isn't a type of {}".format(only, category))
            target = only
        where += " AND t.category = ?"
        args = args + [target]
    rows = conn.execute(
        "SELECT t.id, t.line, t.date, t.amount, t.category, t.private, t.pending, t.merchant_key, "
        + store.SHOWN_NAME + " AS shop, c.name AS category_name "
        "FROM {} t LEFT JOIN categories c ON c.id = t.category "
        "WHERE {}{} AND t.date BETWEEN ? AND ? ORDER BY t.date DESC, t.id DESC, t.line".format(
            LINES, where, _no_private()),
        args + [first.isoformat(), last.isoformat()]).fetchall()
    hidden = privacy.shops_named_apart(conn)
    # For the partner a private purchase is not in a category at all (the query leaves it out), so
    # the total, the count and the list agree and nothing says one was left out. A purchase from a
    # shop kept private that is not itself private stays, as "Private purchase", amount and date only.
    listed = rows
    items = []
    for r in listed[:max(0, limit)]:
        secret = bool(r["private"] or (r["merchant_key"] and r["merchant_key"] in hidden))
        item = {"id": r["id"], "date": r["date"], "amount": r["amount"], "category": r["category"],
                "category_name": r["category_name"], "pending": bool(r["pending"]), "private": secret,
                "name": PRIVATE_PURCHASE if secret else (r["shop"] or "A purchase")}
        if r["line"]:
            # One line of a split purchase (X6): its category is the line's,
            # changed from the purchase's sheet, not here.
            item["line"] = r["line"]
        items.append(item)
    answer = {"month": month, "category": category or None, "only": only or None, "items": items,
              "count": len({r["id"] for r in listed}), "spent": round(sum(r["amount"] for r in rows), 2)}
    return answer


def category_year(conn: sqlite3.Connection, category: Optional[str], month: str,
                  today: Optional[date] = None) -> Dict[str, Any]:
    """One category over the twelve months up to `month` (Monarch's and
    Tiller's category trend): each month's total, the average of the full
    months among them, and where the money went in `month`. A parent with
    subcategories also says how `month` split among them (`types`); a
    subcategory names its parent."""
    first, month_last = _month_bounds(month)
    where, args = _rent_scope(conn, category, _shift_month(first, -11), month_last)
    history = []
    for back in range(11, -1, -1):
        m_first = _shift_month(first, -back)
        m_last = date(m_first.year, m_first.month, calendar.monthrange(m_first.year, m_first.month)[1])
        total = conn.execute(
            "SELECT COALESCE(SUM(t.amount), 0) FROM {} t WHERE {}{} AND t.date BETWEEN ? AND ?".format(
                LINES, where, _no_private()), args + [m_first.isoformat(), m_last.isoformat()]).fetchone()[0]
        history.append({"month": m_first.strftime("%Y-%m"), "spent": round(total or 0, 2)})
    today = today or date.today()
    full = [h for h in history if h["month"] < today.strftime("%Y-%m")]
    # Months before the first purchase anywhere in Money are not "zero months".
    started = conn.execute("SELECT MIN(date) FROM transactions WHERE removed = 0").fetchone()[0]
    if started:
        full = [h for h in full if h["month"] >= started[:7]]
    name, parent, split = "Not sorted yet", None, []
    if category not in (None, "", "none"):
        row = conn.execute("SELECT c.name, c.parent, p.name AS parent_name FROM categories c "
                           "LEFT JOIN categories p ON p.id = c.parent WHERE c.id = ?", (category,)).fetchone()
        name = row["name"] if row else category
        if row and row["parent"]:
            parent = {"id": row["parent"], "name": row["parent_name"]}
        elif row:
            end = min(month_last, today) if first <= today <= month_last else month_last
            split = types(conn, category, spend_by_category(conn, first, end, top=False, where=where, args=args))
    # Who paid it (the owner, 2026-11-11), this month and each of the twelve: by the helper Who paid shares.
    end_day = min(month_last, today) if first <= today <= month_last else month_last
    months_back = [_shift_month(first, -back) for back in range(11, -1, -1)]
    owners = owners_in(conn, first, end_day, where, args)
    owners_history = owners_by_month(conn, months_back, where, args)
    if category in ("bills", "rent"):
        # The scope leaves his reimbursement lines out (_rent_scope), so what is left to do is the
        # events' own shift: his share counted for him in the rent's month and off hers.
        owners = _with_rent(owners, rent.event_shift(conn, first, end_day))
        for h, m in zip(owners_history, months_back):
            m_last = date(m.year, m.month, calendar.monthrange(m.year, m.month)[1])
            h["owners"] = _with_rent(h["owners"], rent.event_shift(conn, m, m_last))
    return {"id": category or None, "name": name, "parent": parent, "month": month, "history": history,
            "average": round(sum(h["spent"] for h in full) / len(full), 2) if full else None,
            "owners": owners,
            "owners_history": owners_history,
            "types": split, "shops": shops(conn, month, category, today=today)}


def days(conn: sqlite3.Connection, month: str, today: Optional[date] = None) -> Dict[str, Any]:
    """A month's spending day by day, for the calendar (Lunch Money's and
    Actual's), with the days money came in marked. Days after today are
    left out of a month still running."""
    today = today or date.today()
    first, last = _month_bounds(month)
    end = min(last, today)
    spent = {r["date"]: round(r["total"] or 0, 2) for r in conn.execute(
        "SELECT t.date, SUM(t.amount) AS total FROM {} t WHERE {} AND t.date BETWEEN ? AND ? "
        "GROUP BY t.date".format(LINES, SPEND_WHERE), (first.isoformat(), end.isoformat()))}
    paid = {r[0] for r in conn.execute(
        "SELECT DISTINCT date FROM transactions WHERE removed = 0 AND kind = 'income' AND amount < 0 "
        "AND date BETWEEN ? AND ?", (first.isoformat(), end.isoformat()))}
    out = []
    d = first
    while d <= end:
        iso = d.isoformat()
        out.append({"date": iso, "spent": spent.get(iso, 0.0), "income": iso in paid})
        d += timedelta(days=1)
    return {"month": month, "first_weekday": first.weekday(), "length": (last - first).days + 1, "days": out}


def flow(conn: sqlite3.Connection, month: str, today: Optional[date] = None, top: int = 6) -> Dict[str, Any]:
    """Where a month's money went, for the Sankey (Monarch's, Fina's): what
    came in, split into bills, everyday spending (by category, the biggest
    `top` and the rest together), moved to saving, and left over. Categories
    only: no shop is named, so nothing private can show. Each subcategory
    counts in its parent's band, and Bills fans out to its types
    (`bill_types`: rent, internet ..., the biggest four and "Other bills").

    The same sums as cash flow (insights._flows), so the two never disagree:
    `bills + spending` is cash flow's money out, and `saving + left` is its
    kept (so "left" is not called kept here). A category whose refunds beat
    its purchases this month can't be drawn as a negative band, so the
    categories are what was bought (each one's total, if above zero) and the
    money that came back is `refunds`, a source beside income. Both columns
    of the Sankey then add up to the same total:

        income + refunds + from_before == bills + bought + saving + left

    with `bought` the categories' sum. If more went out than came in, the
    difference is `from_before`, drawn as coming from what you had."""
    today = today or date.today()
    first, last = _month_bounds(month)
    end = min(last, today)
    totals = insights._flows(conn, first, end)
    # The same lines `_flows` leaves out (rent.py), so the two never disagree.
    skip, skip_args = rent.exclusion(conn, first, end)
    rows = conn.execute(
        "SELECT t.category, c.name, c.kind, c.parent, p.name AS parent_name, SUM(t.amount) AS total "
        "FROM " + LINES + " t LEFT JOIN categories c ON c.id = t.category "
        "LEFT JOIN categories p ON p.id = c.parent WHERE " + PURCHASES + " "
        "AND t.date BETWEEN ? AND ?" + _no_private() + skip + " GROUP BY t.category",
        [first.isoformat(), end.isoformat()] + skip_args).fetchall()
    # For the partner the bands above hold no private purchase (their category is not hers to learn);
    # what they come to is one band with no category, so both columns still add up (below).
    private_net = 0.0
    if access.is_partner():
        private_net = float(conn.execute(
            "SELECT COALESCE(SUM(t.amount), 0) FROM " + LINES + " t WHERE " + PURCHASES + " AND t.private = 1 "
            "AND t.date BETWEEN ? AND ?" + skip, [first.isoformat(), end.isoformat()] + skip_args).fetchone()[0] or 0)
    bill_rows = [r for r in rows if r["kind"] == "bills"]
    bills_net = sum(r["total"] or 0 for r in bill_rows)
    # Spending's categories, each subcategory counted in its parent.
    by_top: Dict[Optional[str], Dict[str, Any]] = {}
    for r in rows:
        if r["kind"] == "bills":
            continue
        key = r["parent"] or r["category"]
        name = r["parent_name"] or r["name"] or "Not sorted yet"
        entry = by_top.setdefault(key, {"id": key, "name": name, "spent": 0.0})
        entry["spent"] += r["total"] or 0
    spend = sorted(({**c, "spent": round(c["spent"], 2)} for c in by_top.values() if c["spent"] > 0.005),
                   key=lambda c: -c["spent"])
    shown, rest = spend[:top], spend[top:]
    if rest:
        shown.append({"id": "other", "name": "Everything else", "spent": round(sum(c["spent"] for c in rest), 2)})
    if private_net > 0.005:
        shown.append({"id": "private", "name": PRIVATE_SHOPS, "spent": round(private_net, 2)})
    # Bills by type, the biggest few, the rest (and bills of no type) as
    # "Other bills". Drawn as what was paid, like the categories: a type
    # whose refunds beat its bills this month is money that came back.
    paid = sorted(({"id": r["category"], "name": r["name"] if r["parent"] else None, "spent": round(r["total"], 2)}
                   for r in bill_rows if (r["total"] or 0) > 0.005), key=lambda c: -c["spent"])
    named = [b for b in paid if b["name"]]
    bill_types, other_bills = named[:top - 2], [b for b in paid if b not in named[:top - 2]]
    if other_bills:
        parent_name = next((r["parent_name"] or r["name"] for r in bill_rows), None) or "bills"
        bill_types.append({"id": "other_bills", "name": "Other {}".format(parent_name.lower()),
                           "spent": round(sum(b["spent"] for b in other_bills), 2)})
    bills_paid = sum(b["spent"] for b in paid)
    # What came back: categories and bill types whose refunds beat their purchases.
    refunds = (-sum(c["spent"] for c in by_top.values() if c["spent"] < 0)
               - sum(r["total"] or 0 for r in bill_rows if (r["total"] or 0) < 0)
               - min(0.0, private_net))
    saving = totals["moved_to_saving"]
    left = totals["income"] - totals["out"] - saving
    return {"month": month, "income": totals["income"], "bills": round(bills_paid, 2),
            "spending": round(totals["out"] - max(0.0, bills_net), 2), "bought": round(sum(c["spent"] for c in spend) + max(0.0, private_net), 2),
            "refunds": round(refunds, 2), "saving": saving, "left": round(max(0.0, left), 2),
            "from_before": round(max(0.0, -left), 2), "categories": shown, "bill_types": bill_types}


SORTS = {
    "newest": "t.date DESC, t.id DESC",
    "oldest": "t.date ASC, t.id ASC",
    "largest": "ABS(t.amount) DESC, t.date DESC, t.id DESC",
    "smallest": "ABS(t.amount) ASC, t.date DESC, t.id DESC",
}
KINDS = ("spend", "income", "transfer", "card_payment", "saving", "refund")
FLAGS = {
    "private": "t.private = 1",
    "pending": "t.pending = 1",
    "shared": "t.shared = 1",
    "noted": "(t.note != '' OR t.partner_note != '')",
    "need_you": "t.guess = 1 AND t.looked_at IS NULL",
    # The other half of To look over: new, from a firm source.
    "sorted": "t.guess = 0 AND t.looked_at IS NULL",
    "unsorted": "t.category IS NULL AND t.kind IN ('spend', 'refund')",
}


# Flags that ask about what a private purchase hides from the partner: its note, Claude's guess, and
# whether it was looked over.
PARTNER_CLOSED_FLAGS = ("noted", "need_you", "sorted")


def _words(q: str) -> Tuple[str, List[Any]]:
    """Text search: a shop, the bank's words, a name you gave it or its shop
    (migration 018), a note, a private purchase's label, or an amount
    ("16.42", "$1,200"). A private purchase is found by its label and amount
    only, never by the shop it hides or a name it had before. The partner's
    search does not read the label (it is the owner's own word for it: a guess
    at it would find, and so confirm, it): to her a private purchase is found
    by its amount and category only."""
    like = "%{}%".format(q.replace("%", "").replace("_", ""))
    # To the partner a purchase he renamed is found by its new name only, never the bank's words
    # (2026-11-15: "The original name should be hidden"): a search that found it would say them.
    bank = ("(t.name LIKE ? OR t.merchant_name LIKE ? OR t.original_description LIKE ?)")
    if access.is_partner():
        bank = "(NOT " + store.RENAMED + " AND " + bank + ")"
    parts = ["(t.private = 0 AND (" + bank + " OR t.note LIKE ? OR t.partner_note LIKE ? "
             "OR t.own_name LIKE ? OR " + store.SHOP_RENAME + " LIKE ?))"]
    args: List[Any] = [like] * 7
    if not access.is_partner():
        parts.append("(t.private = 1 AND t.private_label LIKE ?)")
        args.append(like)
    # A private purchase is not found by its category's name for the partner: that would say it.
    parts.append("(t.private = 0 AND c.name LIKE ?)" if access.is_partner() else "c.name LIKE ?")
    args.append(like)
    try:
        args.append(float(q.replace("$", "").replace(",", "")))
        parts.append("ABS(ABS(t.amount) - ?) < 0.005")
    except ValueError:
        pass
    return "(" + " OR ".join(parts) + ")", args


UNREVIEWED = "t.looked_at IS NULL AND t.kind IN ('spend', 'refund')"
# A private purchase's split lines, over `LINES t`: hidden from the partner on its sheet
# (GET /transactions/{id}/split), so a total by line must not hold them for her either: "shared"
# on a line would say it was split and how (Neon review, Nov 22, #22).
PRIVATE_LINE_OUT = "NOT (t.private = 1 AND t.line > 0)"


def _private_lines_out() -> str:
    return " AND " + PRIVATE_LINE_OUT if access.is_partner() else ""


# Flags a split purchase's lines answer, not the purchase (a line's category
# or its own "Shared with the partner"); the search's words name a category too.
BY_LINE = ("shared", "unsorted")


def activity_where(account: Optional[str] = None, category: Optional[str] = None,
                   review: bool = False, q: Optional[str] = None, kind: Optional[str] = None,
                   start: Optional[str] = None, end: Optional[str] = None,
                   least: Optional[float] = None, most: Optional[float] = None,
                   flag: Optional[str] = None, shop: Optional[str] = None,
                   owner: Optional[str] = None, tag: Optional[Any] = None,
                   lines: bool = False, keep_private: bool = False, work: Optional[str] = None,
                   work_trip: Optional[Any] = None) -> Tuple[str, List[Any]]:
    """Activity's filters as SQL over `transactions t`: the list, its totals
    and "Mark all looked over" all read the same set.

    A split purchase (X6) is in a category, shared or not sorted by its
    lines: with `lines` the SQL is over `LINES t` (the totals, the export),
    and without, a filter that asks about a line finds the purchases with
    any line it matches."""
    where = ["t.removed = 0"]
    args: List[Any] = []
    if account:
        where.append("t.account_id = ?")
        args.append(account)
    if owner in db.OWNERS:
        # Whose: the owner's, the partner's or joint (PAYER; every query here joins `a`).
        where.append(PAYER + " = ?")
        args.append(owner)
    if category:
        # A parent brings its subcategories; a subcategory is itself alone.
        clause, more = in_category(category)
        where.append(clause)
        args.extend(more)
        if access.is_partner() and not keep_private:
            # A category's list is not hers to learn a private purchase's category from:
            # they count in its total (Spending) and are left out of the list behind it.
            where.append("t.private = 0")
    if kind:
        kinds = [k for k in kind.split(",") if k in KINDS]
        if kinds:
            where.append("t.kind IN ({})".format(",".join("?" * len(kinds))))
            args.extend(kinds)
    if start:
        where.append("t.date >= ?")
        args.append(date.fromisoformat(start).isoformat())
    if end:
        where.append("t.date <= ?")
        args.append(date.fromisoformat(end).isoformat())
    if least is not None:
        where.append("ABS(t.amount) >= ?")
        args.append(least)
    if most is not None:
        where.append("ABS(t.amount) <= ?")
        args.append(most)
    if flag in FLAGS:
        where.append(FLAGS[flag])
        if flag == "shared" and access.is_partner() and not keep_private:
            # By a private purchase's own row, never its lines (Neon review, Nov 22, #22).
            where.append(PRIVATE_LINE_OUT)
        if flag == "unsorted" and access.is_partner():
            # "No category" is a fact about a private purchase's category: hers is none (second review).
            where.append("t.private = 0")
    if shop:
        # Never a private one: "all from this shop" would name the shop it hides.
        # By the shop it counts as, so a merged one (merges.py) is the one shop.
        where.append("t.private = 0 AND " + store.SHOP_KEY + " = " + store.shop_key_sql("?"))
        args.extend([shop, shop])
        if access.is_partner():
            # Renamed by itself, a purchase is no shop's to her (as views.shops and shop_detail):
            # listed under the shop's key it would name the shop its new name hides (Neon review, Nov 22).
            where.append("t.own_name = ''")
    if work == "only":
        # Work expenses (work.py): the lists behind Work expenses, and 'on a trip'.
        where.append("t.work = 1")
    elif work == "hide":
        # What Spending counts: the same rule its totals read (db.WORK_OK, without the switch).
        where.append("t.work = 0")
    if work_trip not in (None, ""):
        where.append("t.work = 1 AND t.work_trip_id = ?")
        args.append(int(work_trip))
    if tag not in (None, ""):
        # By the tag's id (X7): its words never reach an address.
        where.append(tags.HAS_TAG)
        args.append(int(tag))
    if q and q.strip():
        clause, more_args = _words(q.strip())
        where.append(clause)
        args.extend(more_args)
    if review:
        where.append(UNREVIEWED)
    if access.is_partner() and not keep_private and (
            tag not in (None, "") or work or work_trip not in (None, "") or flag in PARTNER_CLOSED_FLAGS):
        # A tag, a work expense or trip, a note or a guess is a fact about a private purchase that her
        # copy of it hides (privacy.show), so a filter on one never finds one (review, Nov 15, F7).
        where.append("t.private = 0")
    clause = " AND ".join(where)
    if lines or not (category or flag in BY_LINE or (q and q.strip())):
        return clause, args
    return ("t.id IN (SELECT t.id FROM " + LINES + " t JOIN accounts a ON a.id = t.account_id "
            "LEFT JOIN categories c ON c.id = t.category WHERE " + clause + ")"), args


def activity(conn: sqlite3.Connection, limit: int = 100, before: Optional[str] = None,
             account: Optional[str] = None, category: Optional[str] = None,
             review: bool = False, q: Optional[str] = None, kind: Optional[str] = None,
             start: Optional[str] = None, end: Optional[str] = None,
             least: Optional[float] = None, most: Optional[float] = None,
             flag: Optional[str] = None, shop: Optional[str] = None, owner: Optional[str] = None,
             tag: Optional[Any] = None, sort: str = "newest", work: Optional[str] = None,
             work_trip: Optional[Any] = None) -> Dict[str, Any]:
    """Purchases, filtered and sorted, a page at a time, with what the whole
    filtered set adds up to. `before` is the `next` of the previous page:
    a date and id for newest first (so a purchase arriving meanwhile doesn't
    shift the pages), a position for the other orders."""
    sort = sort if sort in SORTS else "newest"
    filters = dict(account=account, category=category, review=review, q=q, kind=kind, start=start, end=end,
                   least=least, most=most, flag=flag, shop=shop, owner=owner, tag=tag, work=work,
                   work_trip=work_trip)
    base_where, args = activity_where(**filters)
    page_where, page_args, offset = base_where, list(args), 0
    if before and sort == "newest":
        page_where += " AND (t.date || t.id) < ?"
        page_args.append(before)
    elif before and before.startswith("o:"):
        offset = max(0, int(before[2:] or 0))
    rows = conn.execute(TX_SELECT + "WHERE " + page_where + " ORDER BY " + SORTS[sort] +
                        " LIMIT ? OFFSET ?", page_args + [limit + 1, offset]).fetchall()
    more = len(rows) > limit
    rows = rows[:limit]
    items = privacy.show_all(rows)
    next_cursor = None
    if more and rows:
        next_cursor = (rows[-1]["date"] + rows[-1]["id"]) if sort == "newest" else "o:{}".format(offset + limit)
    # By line: filtered to a category, a split purchase adds only its lines
    # there; counted, it is still one purchase.
    line_where, line_args = activity_where(lines=True, **filters)
    totals = conn.execute(
        "SELECT COUNT(DISTINCT t.id) AS n, "
        "COALESCE(SUM(CASE WHEN t.kind IN ('spend', 'refund') THEN t.amount END), 0) AS spent, "
        "COALESCE(-SUM(CASE WHEN t.kind = 'income' THEN t.amount END), 0) AS income, "
        "COUNT(DISTINCT CASE WHEN " + UNREVIEWED + " THEN t.id END) AS unreviewed "
        "FROM " + LINES + " t JOIN accounts a ON a.id = t.account_id "
        "LEFT JOIN categories c ON c.id = t.category WHERE " + line_where, line_args).fetchone()
    summary = {"count": totals["n"], "spent": round(totals["spent"], 2), "income": round(totals["income"], 2),
               "net": round(totals["income"] - totals["spent"], 2), "unreviewed": totals["unreviewed"]}
    # What each tag adds up to here (X7), biggest first; only when there are some.
    by_tag = tags.totals(conn, LINES, line_where, line_args)
    if by_tag:
        summary["tags"] = by_tag
    return {"items": items, "next": next_cursor, "sort": sort, "summary": summary}


# ── CSV export (roadmap X15) ──────────────────────────────────────────────────

EXPORT_COLUMNS = ("date", "name", "amount", "category", "account", "kind", "note", "private label", "split",
                  "tags")
EXPORT_MOST = 50000
KIND_WORDS = {"spend": "spending", "income": "income", "transfer": "transfer", "card_payment": "card payment",
              "saving": "saving", "refund": "refund"}
def owner_words(conn: sqlite3.Connection) -> Dict[str, str]:
    """How an account that isn't only the owner's is labeled: the partner's
    by her name as set (`partner_name`), a joint one "Joint"."""
    return {"partner": "{}'s".format(db.partner_name(conn)), "both": "Joint"}


def _cell(value: Any) -> Any:
    """A text cell a spreadsheet won't run: one starting =, +, -, @ or a tab
    is a formula to Numbers and Excel, so it gets a leading apostrophe."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def export_rows(conn: sqlite3.Connection, sort: str = "newest", **filters: Any) -> List[List[Any]]:
    """Every purchase in Activity's list as filtered (all of it, not a
    page), as CSV rows under EXPORT_COLUMNS. Each row passes the privacy
    gate first: a private purchase is its label, amount, date, category,
    account and kind, never its shop, bank words or note (P1). An amount is
    signed as money moves: out is negative, in is positive.

    A split purchase (X6) is a row per line, each with its own category,
    amount and note after the purchase's, and "1 of 2" under split, so the
    rows add up to what Spending counts; filtered to a category, only its
    lines there."""
    sort = sort if sort in SORTS else "newest"
    where, args = activity_where(lines=True, **filters)
    rows = conn.execute(
        "SELECT t.*, a.name AS account_name, a.mask AS account_mask, a.owner AS account_owner, "
        "c.name AS category_name, p.name AS parent_name, s.note AS line_note, " + store.NAME_COLUMNS + ", "
        "(SELECT group_concat(g.name, ', ') FROM (SELECT g.name FROM transaction_tags tt JOIN tags g "
        "ON g.id = tt.tag_id WHERE tt.transaction_id = t.id ORDER BY g.name COLLATE NOCASE) g) AS tag_names, "
        "(SELECT COUNT(*) FROM splits n WHERE n.transaction_id = t.id) AS parts FROM " + LINES + " t "
        "JOIN accounts a ON a.id = t.account_id LEFT JOIN categories c ON c.id = t.category "
        "LEFT JOIN categories p ON p.id = c.parent "
        "LEFT JOIN splits s ON s.transaction_id = t.id AND s.line = t.line WHERE " + where +
        " ORDER BY " + SORTS[sort] + ", t.line LIMIT ?", args + [EXPORT_MOST]).fetchall()
    out = []
    words = owner_words(conn)
    for row in rows:
        tx = privacy.show(row)
        note = " · ".join(x for x in (tx.get("note") or "", row["line_note"] or "") if x)
        category = tx.get("category_name") or ""
        if category and tx.get("parent_name"):
            category = "{} › {}".format(tx["parent_name"], category)
        account = tx.get("account_name") or ""
        if tx.get("account_mask"):
            account = "{} ••{}".format(account, tx["account_mask"])
        if tx.get("account_owner") in words:
            account = "{} · {}".format(account, words[tx["account_owner"]])
        name = tx["private_label"] if tx["private"] else (tx.get("shown_name") or tx.get("name") or "")
        out.append([tx["date"], _cell(name), round(-float(tx["amount"] or 0), 2), _cell(category), _cell(account),
                    KIND_WORDS.get(tx.get("kind") or "", tx.get("kind") or ""),
                    "" if tx["private"] else _cell(note),
                    _cell(tx["private_label"]) if tx["private"] else "",
                    "{} of {}".format(row["line"], row["parts"]) if row["line"] else "",
                    # His words, but as free as a note: a private purchase's stay in the app.
                    "" if tx["private"] else _cell(row["tag_names"] or "")])
    return out


# Need you, a page at a time (the screen shows 25 of a page, then asks for
# the next page as you reach its end). Sorted for you is accepted in one tap,
# up to SORTED_PAGE at once.
NEED_PAGE = 100
SORTED_PAGE = 500


def need_you(conn: sqlite3.Connection, before: Optional[str] = None, limit: int = NEED_PAGE) -> Dict[str, Any]:
    """One page of Need you, newest first, with how many there are in all and
    the `next` to ask for the page after."""
    page = activity(conn, limit=limit, before=before, review=True, flag="need_you")
    return {"items": page["items"], "next": page["next"], "count": page["summary"]["count"]}


def review(conn: sqlite3.Connection) -> Dict[str, Any]:
    """New purchases split into those that need you (guesses) and those sorted
    for you (a firm source). Accepting the second group is one tap.

    Each half is its own query with its own count: one window of the newest
    500 new purchases (as it was until Nov 7) held only the guesses among
    them, so with 2,745 new most of the 237 that need you were out of reach."""
    need = need_you(conn)
    sorted_ = activity(conn, limit=SORTED_PAGE, review=True, flag="sorted")
    return {"need_you": need["items"], "need_count": need["count"], "need_next": need["next"],
            "sorted": sorted_["items"], "sorted_count": sorted_["summary"]["count"]}


def accounts(conn: sqlite3.Connection, today: Optional[date] = None) -> List[Dict[str, Any]]:
    today = today or date.today()
    rows = conn.execute(
        "SELECT a.*, l.institution_name, l.status AS login_status, l.synced_at, l.consent_expires, "
        "l.owner AS login_owner FROM accounts a JOIN logins l ON l.id = a.login_id WHERE l.status != 'removed' "
        "ORDER BY CASE a.role WHEN 'checking' THEN 0 WHEN 'savings' THEN 1 WHEN 'card' THEN 2 "
        "WHEN 'investment' THEN 3 ELSE 4 END, a.name").fetchall()
    suggested = {} if access.is_partner() else relink.suggested(conn)
    # `as_of`: when an old balance was read (freshness.py); None while it is current.
    out = [dict(account_row(r), as_of=freshness.account_since(
        r["login_status"], r["login_owner"], r["balance_at"], today, r["role"] == "investment")) for r in rows]
    if not access.is_partner():
        # Looks linked by both people, from before that was noticed (relink.py): his to decide.
        for a in out:
            if a["id"] in suggested:
                a["may_be"] = {"name": suggested[a["id"]]["name"], "institution_name": suggested[a["id"]]["institution_name"]}
    return out


# The sign-in's own columns, and what matches accounts (migration 045): no screen reads these.
_ACCOUNT_KEEPS = ("login_owner", "login_status", "consent_expires", "persistent_id", "duplicate_hid",
                  "duplicate_settled", "duplicate_of")


# When it was read and its sign-in last synced: only for whoever is told (freshness.dated).
_ACCOUNT_DATES = ("balance_at", "synced_at")


def account_row(row: Any) -> Dict[str, Any]:
    """An account as a screen reads it, from a row that has its sign-in's `login_owner`.
    `counted_once`: a copy of one linked elsewhere, in no total."""
    keeps = _ACCOUNT_KEEPS if freshness.dated(row["login_owner"]) else _ACCOUNT_KEEPS + _ACCOUNT_DATES
    out = {k: row[k] for k in row.keys() if k not in keeps}
    out["counted_once"] = _has(row, "duplicate_of")
    return out


def account_balances(conn: sqlite3.Connection, account_id: str, days: int = 365,
                     today: Optional[date] = None) -> Dict[str, Any]:
    """One account's daily balances, oldest first, for its sheet (roadmap
    N13): the snapshots the daily job has kept all along, never drawn per
    account. LookupError for an account that isn't there."""
    today = today or date.today()
    if conn.execute("SELECT 1 FROM accounts WHERE id = ?", (account_id,)).fetchone() is None:
        raise LookupError("no account {}".format(account_id))
    since = (today - timedelta(days=days)).isoformat()
    rows = conn.execute("SELECT day, current, available FROM balances WHERE account_id = ? AND day >= ? "
                        "ORDER BY day", (account_id, since)).fetchall()
    return {"id": account_id, "balances": [dict(r) for r in rows]}


# What each kind of connection shares (plaid.LINK_PRODUCTS; Coinbase's key).
SHARES = {"bank": ["purchases", "card statements"], "investments": ["holdings", "investment activity"],
          "coinbase": ["wallets", "activity"]}
SKIPPED_WORDS = {"PRODUCTS_NOT_SUPPORTED": "the bank doesn't share it",
                 "ADDITIONAL_CONSENT_REQUIRED": "not allowed when it was connected",
                 "NO_INVESTMENT_ACCOUNTS": "no investment accounts", "NO_LIABILITY_ACCOUNTS": "no card or loan accounts"}


def _has(row: Any, key: str) -> bool:
    try:
        return bool(row[key])
    except (IndexError, KeyError):
        return False


def login_health(conn: sqlite3.Connection, login: Any) -> Dict[str, Any]:
    """What a connection actually brings in (roadmap N20; Schwab sat silent
    for days as a bank sharing nothing): its accounts by kind, what it
    shares, its last purchase sync and daily run and what that skipped, how
    old its oldest balance is, and a warning when it's set up wrong."""
    roles: Dict[str, int] = {}
    oldest = None
    for a in conn.execute("SELECT role, balance_at FROM accounts WHERE login_id = ?", (login["id"],)):
        roles[a["role"]] = roles.get(a["role"], 0) + 1
        if a["balance_at"] and (oldest is None or a["balance_at"] < oldest):
            oldest = a["balance_at"]
    runs = {}
    for job in ("transactions", "daily"):
        r = conn.execute("SELECT finished_at, ok, message FROM sync_runs WHERE login_id = ? AND job = ? "
                         "ORDER BY id DESC LIMIT 1", (login["id"], job)).fetchone()
        if r:
            runs[job] = {"at": r["finished_at"], "ok": bool(r["ok"]), "message": r["message"] or ""}
    skipped = []
    for part in (runs.get("daily", {}).get("message") or "").split(";"):
        part = part.strip()
        if "skipped:" in part:
            name, _, code = part.partition(": skipped: ")
            skipped.append({"part": name.strip(), "code": code.strip(),
                            "why": SKIPPED_WORDS.get(code.strip(), code.strip().replace("_", " ").lower())})
    warning = ""
    count = sum(roles.values())
    # Choose accounts (#24) fixes both on the same login: account selection
    # ticks a brokerage account, and Investments consent brings its holdings.
    invests = _has(login, "investments")
    if login["source"] == "plaid" and login["synced_at"] and count == 0:
        warning = "Shares no accounts" + (": a brokerage shares its accounts as investments, so use Choose "
                                          "accounts and tick them" if login["kind"] == "bank" else "")
    elif login["kind"] == "bank" and count and roles.get("investment", 0) == count and not invests:
        warning = "Only investment accounts, connected as a bank: use Choose accounts to bring their holdings"
    shares = list(SHARES["coinbase" if login["source"] == "coinbase" else login["kind"]])
    if login["kind"] == "bank" and invests:
        shares.append("holdings")
    # Connected again (relink.py): purchases it sent that only the owner can say are ones already here.
    unsure = conn.execute("SELECT COUNT(*) FROM relink_held WHERE login_id = ?", (login["id"],)).fetchone()[0]
    return {"accounts": roles, "count": count, "shares": shares, "runs": runs, "skipped": skipped,
            "oldest_balance": oldest, "warning": warning, "unsure": 0 if access.is_partner() else unsure}


def net_worth(conn: sqlite3.Connection) -> Dict[str, Any]:
    rows = accounts(conn)
    cash = sum(float(r["current"] or 0) for r in rows if r["role"] in ("checking", "savings") and not r["hidden"])
    owed = sum(float(r["current"] or 0) for r in rows if r["role"] in ("card", "loan") and not r["hidden"])
    invested = sum(float(r["current"] or 0) for r in rows if r["role"] == "investment" and not r["hidden"])
    # The same total split by whose it is, so the partner's own accounts can be told
    # apart from the rest (migration 011).
    by_owner = {o: 0.0 for o in db.OWNERS}
    for r in rows:
        if r["hidden"] or r["role"] not in ("checking", "savings", "card", "loan", "investment"):
            continue
        sign = -1 if r["role"] in ("card", "loan") else 1
        by_owner[r["owner"]] += sign * float(r["current"] or 0)
    history = net_worth_history(conn)["days"]
    return {"cash": round(cash, 2), "owed": round(owed, 2), "invested": round(invested, 2),
            "total": round(cash + invested - owed, 2),
            "by_owner": {o: round(v, 2) for o, v in by_owner.items()},
            "history": [{k: h[k] for k in ("day", "total", "new", "added")} for h in history]}


NET_ROLES = ("checking", "savings", "card", "loan", "investment")


def net_worth_history(conn: sqlite3.Connection, days: Optional[int] = None,
                      today: Optional[date] = None) -> Dict[str, Any]:
    """Net worth each day (roadmap N16): cash, invested, owed and the total,
    and the total by whose it is. Each account's last reading carries
    forward to the days it wasn't read, so a sync that skipped a day isn't a
    dip. `days` keeps only the last so many (all when None).

    `new` is what accounts read for the first time that day brought in, in all and by whose, and `added`
    how many: linking a bank is not getting richer, so a change over some days leaves it out (worth_change)."""
    today = today or date.today()
    # Only accounts still drawn: a removed login's account (one since
    # reconnected under a new id) would count twice.
    roles = {r["id"]: (r["role"], r["owner"]) for r in conn.execute(
        "SELECT id, role, owner FROM accounts WHERE hidden = 0 AND " + db.LIVE + " AND role IN ({})".format(
            ",".join("?" * len(NET_ROLES))), NET_ROLES)}
    rows = conn.execute("SELECT account_id, day, current FROM balances ORDER BY day").fetchall()
    latest: Dict[str, float] = {}
    out = []
    i = 0
    days_seen = sorted({r["day"] for r in rows if r["account_id"] in roles})
    for day in days_seen:
        new = {"total": 0.0, **{o: 0.0 for o in db.OWNERS}}
        added = 0
        while i < len(rows) and rows[i]["day"] <= day:
            if rows[i]["account_id"] in roles:
                if rows[i]["account_id"] not in latest:
                    role, owner = roles[rows[i]["account_id"]]
                    first = float(rows[i]["current"] or 0) * (-1 if role in ("card", "loan") else 1)
                    new["total"] += first
                    new[owner or "me"] += first
                    added += 1
                latest[rows[i]["account_id"]] = float(rows[i]["current"] or 0)
            i += 1
        cash = invested = owed = 0.0
        owners = {o: 0.0 for o in db.OWNERS}
        for acct, value in latest.items():
            role, owner = roles[acct]
            if role in ("card", "loan"):
                owed += value
                owners[owner or "me"] -= value
            else:
                if role == "investment":
                    invested += value
                else:
                    cash += value
                owners[owner or "me"] += value
        out.append({"day": day, "cash": round(cash, 2), "invested": round(invested, 2), "owed": round(owed, 2),
                    "total": round(cash + invested - owed, 2), **{o: round(v, 2) for o, v in owners.items()},
                    "new": {k: round(v, 2) for k, v in new.items()}, "added": added})
    if days is not None:
        since = (today - timedelta(days=days)).isoformat()
        out = [d for d in out if d["day"] >= since]
    return {"days": out, "owners": list(db.OWNERS)}


def worth_change(days: List[Dict[str, Any]]) -> float:
    """What net worth did over some of `net_worth_history`'s days, less what accounts added since the
    first of them brought in."""
    return round(days[-1]["total"] - days[0]["total"] - sum(d["new"]["total"] for d in days[1:]), 2)


PAYING_ROLES = ("checking", "savings", "investment", "other")


def _paying(conn: sqlite3.Connection, account_id: Optional[str]) -> Optional[Dict[str, Any]]:
    """An account as the card that it pays shows it: its name, last digits, bank and whose it is."""
    if not account_id:
        return None
    row = conn.execute("SELECT a.id, a.name, a.mask, a.owner, l.institution_name FROM accounts a "
                       "JOIN logins l ON l.id = a.login_id WHERE a.id = ? AND a.hidden = 0 AND l.status != 'removed'",
                       (account_id,)).fetchone()
    return dict(row) if row else None


def paid_from_suggestion(conn: sqlite3.Connection, card_id: str) -> Optional[Dict[str, Any]]:
    """Where a card's payments came from: the account that sent most of the
    last six, matched by amount and a few days (as transfers are paired), when
    it was most of them. `payments` of `of`; None when there is no clear one."""
    recent = conn.execute("SELECT date, amount FROM transactions WHERE account_id = ? AND kind = 'card_payment' "
                          "AND amount < 0 AND removed = 0 ORDER BY date DESC LIMIT 6", (card_id,)).fetchall()
    counts: Dict[str, int] = {}
    for p in recent:
        day = date.fromisoformat(p["date"])
        lo = (day - timedelta(days=4)).isoformat()
        hi = (day + timedelta(days=4)).isoformat()
        sender = conn.execute(
            "SELECT t.account_id FROM transactions t JOIN accounts a ON a.id = t.account_id "
            "WHERE t.account_id != ? AND t.kind = 'card_payment' AND t.removed = 0 AND a.role IN ({}) "
            "AND ABS(t.amount + ?) < 0.005 AND t.date BETWEEN ? AND ? "
            "ORDER BY ABS(julianday(t.date) - julianday(?)) LIMIT 1".format(",".join("?" * len(PAYING_ROLES))),
            [card_id, *PAYING_ROLES, p["amount"], lo, hi, p["date"]]).fetchone()
        if sender:
            counts[sender["account_id"]] = counts.get(sender["account_id"], 0) + 1
    if not counts:
        return None
    top, n = max(counts.items(), key=lambda kv: kv[1])
    shown = _paying(conn, top)
    if shown is None or n * 2 <= len(recent):
        return None
    return dict(shown, payments=n, of=len(recent))


def cards(conn: sqlite3.Connection, today: Optional[date] = None) -> List[Dict[str, Any]]:
    today = today or date.today()
    out = []
    for a in conn.execute("SELECT * FROM accounts WHERE role = 'card' AND hidden = 0 AND " + db.LIVE + " ORDER BY name"):
        statements = conn.execute("SELECT * FROM statements WHERE account_id = ? ORDER BY issued DESC LIMIT 24",
                                  (a["id"],)).fetchall()
        latest = statements[0] if statements else None
        # Interest by the year each statement was issued, over every one kept, not only the 24 listed.
        interest = {r["year"]: round(r["paid"], 2) for r in conn.execute(
            "SELECT substr(issued, 1, 4) AS year, COALESCE(SUM(interest), 0) AS paid FROM statements "
            "WHERE account_id = ? GROUP BY 1", (a["id"],))}
        since = latest["issued"] if latest else (today - timedelta(days=30)).isoformat()
        spent = conn.execute("SELECT COALESCE(SUM(amount), 0) FROM transactions WHERE account_id = ? "
                             "AND date > ? AND removed = 0 AND kind IN ('spend', 'refund')",
                             (a["id"], since)).fetchone()[0]
        paid = safe._paid_since(conn, a["id"], latest["issued"]) if latest else 0.0
        # Paid in full: a payment at least the size of the statement after it was issued.
        streak = 0
        for i, s in enumerate(statements[1:], start=1):
            later = statements[i - 1]
            got = conn.execute("SELECT COALESCE(SUM(-amount), 0) FROM transactions WHERE account_id = ? AND "
                               "amount < 0 AND kind = 'card_payment' AND date > ? AND date <= ? AND removed = 0",
                               (a["id"], s["issued"], later["issued"])).fetchone()[0]
            if s["balance"] is not None and got + 0.005 >= s["balance"]:
                streak += 1
            else:
                break
        out.append({
            "id": a["id"], "name": a["name"], "mask": a["mask"], "owner": a["owner"], "balance": a["current"],
            "limit": a["credit_limit"],
            "used": round(a["current"] / a["credit_limit"], 3) if a["current"] and a["credit_limit"] else None,
            "statement": dict(latest) if latest else None,
            "paid_since_statement": round(paid, 2),
            "left_to_pay": round(max(0.0, float(latest["balance"] or 0) - paid), 2) if latest else None,
            "spent_since_statement": round(spent, 2),
            "paid_in_full_streak": streak,
            # Which account pays it (migration 029): one of his accounts, or a
            # bank's name typed for one that isn't connected; else, a guess
            # from where its payments came from.
            "paid_from": _paying(conn, a["paid_from"]),
            "paid_from_name": a["paid_from_name"],
            "paid_from_suggestion": None if a["paid_from"] or a["paid_from_name"]
            else paid_from_suggestion(conn, a["id"]),
            # The card's sheet (roadmap N12): every statement kept (24 at
            # most), the rate, and interest paid this year and
            # last (None with no statement from last year).
            "apr": latest["apr"] if latest else None,
            "interest_ytd": interest.get(str(today.year), 0),
            "interest_last_year": interest.get(str(today.year - 1)),
            "last_year": today.year - 1,
            "statements": [{k: s[k] for k in ("issued", "balance", "due", "minimum", "interest", "apr",
                                              "last_payment_amount", "last_payment_date")} for s in statements],
            # Share of the limit used each day this past year, from the daily
            # balances against today's limit (the bank shares no past limit).
            "usage": [{"day": b["day"], "used": round(float(b["current"] or 0) / a["credit_limit"], 3)}
                      for b in conn.execute("SELECT day, current FROM balances WHERE account_id = ? AND day >= ? "
                                            "ORDER BY day", (a["id"], (today - timedelta(days=365)).isoformat()))]
            if a["credit_limit"] else [],
        })
    return out


def stream_detail(conn: sqlite3.Connection, stream_id: int) -> Dict[str, Any]:
    """One recurring payment's sheet (roadmap N14): every charge it took,
    newest first, and each time its price changed. A private shop's stream
    is not there (LookupError), as Recurring never lists it."""
    row = conn.execute("SELECT r.*, a.name AS account_name, a.mask AS account_mask FROM recurring r "
                       "JOIN accounts a ON a.id = r.account_id WHERE r.id = ?", (stream_id,)).fetchone()
    stream = privacy.show_stream(row, privacy.StreamsApart(conn)) if row else None
    if stream is None:
        raise LookupError("no recurring payment {}".format(stream_id))
    charges = recurring.charges_of(conn, stream_id)
    prices, last = [], None
    for c in recurring.payments(row, charges):
        amount = round(abs(float(c["amount"])), 2)
        if last is None or abs(amount - last) >= 0.01:
            prices.append({"date": c["date"], "amount": amount})
        last = amount
    return {"stream": stream, "windows": recurring.windows(),
            "charges": [{"id": c["id"], "date": c["date"], "amount": round(abs(float(c["amount"])), 2),
                         "pending": bool(c["pending"]), "private": bool(c["private"])} for c in reversed(charges)],
            "prices": prices,
            "total": round(sum(abs(float(c["amount"])) for c in charges), 2)}


def recurring_list(conn: sqlite3.Connection) -> Dict[str, Any]:
    apart = privacy.StreamsApart(conn)
    rows = conn.execute(
        "SELECT r.*, a.name AS account_name, a.mask AS account_mask FROM recurring r "
        "JOIN accounts a ON a.id = r.account_id WHERE r.direction = 'out' AND r.kind IN ('subscription', 'bill') "
        "ORDER BY CASE r.status WHEN 'ended' THEN 1 ELSE 0 END, r.next_date").fetchall()
    items = [s for s in (privacy.show_stream(r, apart) for r in rows) if s]
    live = [s for s in items if s["status"] != "ended" and s["answer"] not in ("not_one", "cancelled")]

    def monthly(s: Dict[str, Any]) -> float:
        per = {"weekly": 52 / 12, "biweekly": 26 / 12, "semimonthly": 2, "monthly": 1, "yearly": 1 / 12}
        return s["average"] * per[s["cadence"]]

    subs = [s for s in live if s["kind"] == "subscription" and s["status"] == "established"]
    bills = [s for s in live if s["kind"] == "bill" and s["status"] == "established"]
    return {"items": items,
            "subscriptions_monthly": round(sum(monthly(s) for s in subs), 2),
            "subscriptions_count": len(subs),
            "bills_monthly": round(sum(monthly(s) for s in bills), 2),
            "p2p": p2p_streams(conn, apart),
            "in_parts": parts_offers(conn, apart),
            "income": income_streams(conn, apart),
            "bill_categories": [dict(r) for r in conn.execute(
                "SELECT id, name, kind, parent, hidden FROM categories WHERE kind = 'bills' ORDER BY sort")]}


def income_streams(conn: sqlite3.Connection, apart: Optional[privacy.StreamsApart] = None) -> List[Dict[str, Any]]:
    """What comes in on a rhythm (roadmap N17): paychecks and the like,
    soonest first, each with its monthly share. They set payday and fed the
    forecast all along and were listed nowhere. Only income (money moved in
    from savings or a refund on a rhythm is not), never a private shop's,
    never one on an account that isn't drawn (hidden or its login removed),
    and never one on the partner's own accounts (her pay isn't his)."""
    apart = apart or privacy.StreamsApart(conn)
    per = {"weekly": 52 / 12, "biweekly": 26 / 12, "semimonthly": 2, "monthly": 1, "yearly": 1 / 12}
    rows = conn.execute(
        "SELECT r.*, a.name AS account_name, a.mask AS account_mask, a.owner AS account_owner FROM recurring r "
        "JOIN accounts a ON a.id = r.account_id JOIN logins l ON l.id = a.login_id "
        "WHERE r.direction = 'in' AND r.kind = 'income' AND r.status != 'ended' "
        "AND r.answer NOT IN ('not_one', 'cancelled') AND a.hidden = 0 AND l.status != 'removed' AND a." + db.HIS +
        " ORDER BY r.next_date").fetchall()
    out = []
    for r in rows:
        shown = privacy.show_stream(r, apart)
        if not shown:
            continue
        amount = abs(float(r["average"] if r["variable"] else r["last_amount"]))
        out.append({"id": r["id"], "name": r["name"], "cadence": r["cadence"], "amount": round(amount, 2),
                    "variable": bool(r["variable"]), "next_date": r["next_date"], "last_date": r["last_date"],
                    "status": r["status"], "account_name": r["account_name"], "account_mask": r["account_mask"],
                    "account_owner": r["account_owner"],
                    "monthly": round(amount * per.get(r["cadence"], 1), 2)})
    return out


def bills_calendar(conn: sqlite3.Connection, month: str, today: Optional[date] = None) -> Dict[str, Any]:
    """A month of what recurs, day by day (roadmap N18; Monarch's recurring
    calendar): each bill, subscription and paycheck on the days its rhythm
    puts it, and each card's statement on its due date, with what happened:
    `paid` (a charge of it came, near its date), `different` (it came at
    another amount), `waiting` (its day has passed, still within its window),
    `late` (its day and window have gone by with nothing), `due` (today) or
    `upcoming`. Never a private shop's stream, and never one on the partner's own
    accounts (her bills and pay aren't his).

    What came is each payment that month on its own day (a payment in parts
    as one whole); what is still to come steps on from the stream's next
    date, not its first one, so a charge that moved a few days doesn't
    leave its old day behind as late beside it."""
    today = today or date.today()
    first, last = _month_bounds(month)
    apart = privacy.StreamsApart(conn)
    out: List[Dict[str, Any]] = []
    rows = conn.execute(
        "SELECT r.* FROM recurring r JOIN accounts a ON a.id = r.account_id "
        "WHERE r.status != 'ended' AND r.answer NOT IN ('not_one', 'cancelled') AND a.hidden = 0 "
        "AND a." + db.LIVE + " AND a." + db.HIS + " AND ((r.direction = 'in' AND r.kind = 'income') "
        "OR (r.direction = 'out' AND r.kind IN ('subscription', 'bill')))").fetchall()
    for r in rows:
        if not privacy.show_stream(r, apart) or r["cadence"] not in recurring.CADENCES:
            continue
        kind = "income" if r["direction"] == "in" else r["kind"]
        expected = abs(float(r["average"] if r["variable"] else r["last_amount"]))
        took = [(recurring._day(c), abs(float(c["amount"]))) for c in recurring.payments(r, recurring.charges_of(conn, r["id"]))]
        tol = recurring.window(r)

        def entry(d: date, amount: float, state: str) -> Dict[str, Any]:
            return {"date": d.isoformat(), "kind": kind, "id": r["id"], "name": r["name"],  # noqa: B023 — called in this turn of the loop
                    "amount": round(amount, 2), "expected": round(expected, 2), "state": state}  # noqa: B023 — called in this turn of the loop

        for d, amount in took:
            if first <= d <= last:
                same = r["variable"] or abs(amount - expected) < max(1.0, 0.01 * expected)
                out.append(entry(d, amount, "paid" if same else "different"))
        if r["next_date"]:
            d = date.fromisoformat(r["next_date"])
        else:
            d = recurring._next(date.fromisoformat(r["last_date"] or r["first_date"]), r["cadence"],
                                recurring.stream_day(r))
        while d <= last:
            # A charge already near this day is the one shown as paid.
            if d >= first and not any(abs((t - d).days) <= tol for t, _ in took):
                out.append(entry(d, expected, "due" if d == today else "upcoming" if d > today
                                 else "late" if (today - d).days > tol else "waiting"))
            d = recurring._next(d, r["cadence"], recurring.stream_day(r))
    for c in cards(conn, today):
        st = c.get("statement")
        if c.get("owner") == "partner" or not st or not st.get("due") or not st.get("balance"):
            continue
        due = date.fromisoformat(st["due"])
        if first <= due <= last:
            paid = (c.get("left_to_pay") or 0) <= 0.005
            out.append({"date": st["due"], "kind": "card", "id": c["id"], "name": c["name"],
                        "amount": round(float(st["balance"]), 2), "expected": round(float(st["balance"]), 2),
                        "state": "paid" if paid else "due" if due == today else "late" if due < today else "upcoming"})
    out.sort(key=lambda x: (x["date"], x["kind"] != "income", x["name"]))
    return {"month": month, "first_weekday": first.weekday(), "length": last.day, "items": out}


def _by_owner(conn: sqlite3.Connection, first: date, last: date) -> Dict[str, Dict[str, Any]]:
    """What each owner paid between two days: every purchase and refund, bills
    too, as the lines it counts as (X6), by PAYER: a card's purchases are the
    owner of the account that pays the card's when "Paid from" is set. `bills` is the part of
    `spent` that is in the Bills category, so a screen can leave it out."""
    rows = conn.execute(
        "SELECT " + PAYER + " AS owner, SUM(t.amount) AS spent, COUNT(DISTINCT t.id) AS n, "
        "SUM(CASE WHEN t.category IN (SELECT id FROM categories WHERE kind = 'bills')" + _no_private() +
        " THEN t.amount ELSE 0 END) AS bills "
        "FROM " + LINES + " t JOIN accounts a ON a.id = t.account_id WHERE " + PURCHASES +
        " AND t.date BETWEEN ? AND ? GROUP BY " + PAYER, (first.isoformat(), last.isoformat())).fetchall()
    by = {r["owner"]: r for r in rows}
    # Rent counts once, shared as it was paid (rent.py): his reimbursements to the
    # partner stop being a second rent and the landlord payment on her account is
    # split by what he sent. Counts and lists stay as the lines are.
    shift = rent.owner_shift(conn, first, last)
    return {o: {"spent": round(float(by[o]["spent"] or 0) + shift[o]["spent"] if o in by else shift[o]["spent"], 2),
                "bills": round(float(by[o]["bills"] or 0) + shift[o]["bills"] if o in by else shift[o]["bills"], 2),
                "count": by[o]["n"] if o in by else 0} for o in db.OWNERS}


def who_paid(conn: sqlite3.Connection, month: str, today: Optional[date] = None) -> Dict[str, Any]:
    """Who paid for a month (the owner, 2026-11-10: "of the total purchases
    made each month, how many were paid out of accounts that I own, that the
    partner owns, or that we jointly own? ... what proportion of expenses we
    are each paying").

    Each purchase counts for whoever paid it (`owner`: me, partner, both): the
    owner of the account that pays the card when the card's "Paid from" names
    one (a joint card paid out of his own account is his, 2026-11-11), and
    otherwise the owner of the account it went on. Every purchase and refund counts, bills
    too (rent), private ones included: only amounts and counts leave here,
    never a shop. `bills` is the part of each owner's `spent` that is bills.
    `history`: the twelve months to this one, the same way.

    The month is as far as it has got when it is this month (`current`)."""
    today = today or date.today()
    first, last = _month_bounds(month)
    current = first <= today <= last
    history = []
    for m_first in _history_months(last):
        m_last = date(m_first.year, m_first.month, calendar.monthrange(m_first.year, m_first.month)[1])
        history.append({"month": m_first.strftime("%Y-%m"), "owners": _by_owner(conn, m_first, m_last)})
    # The period's own total (the last month's, when it is one month).
    owners = _by_owner(conn, first, last) if is_run(month) else history[-1]["owners"]
    return {"month": month, "current": current, "owners": owners, "history": history,
            "rent": rent.summary(conn, first, last)}


def _saved_by_owner(conn: sqlite3.Connection, first: date, last: date) -> Dict[str, Dict[str, Any]]:
    """What each owner moved into savings and investments between two days:
    the money-out side of every transfer Money read as saving (a checking
    account into a savings or investment one, sorting.pair_transfers), for the
    owner of the account it left. `savings` and `investments` split it by
    where it went, found by pairing the leg that arrived (the same amount, a
    few days either side, nearest first; two transfers of one amount in the
    same days can swap places, which moves dollars between `savings` and
    `investments` and never changes `saved`); `elsewhere` is what it could
    not be matched to a savings or investment account: the bank's own label
    for money out to savings (categories.py) counts too, with no leg of ours."""
    out = {o: {"saved": 0.0, "count": 0, "savings": 0.0, "investments": 0.0, "elsewhere": 0.0} for o in db.OWNERS}
    # The pairing is done here and not in SQL: the SQLite in the image (3.46)
    # refuses a subquery that orders by the outer row's date ("no such column"),
    # which a Mac's SQLite accepted, so the card never drew on the server.
    reach = timedelta(days=4)
    rows = conn.execute(
        "SELECT t.id AS id, t.account_id AS account_id, a.role AS role, a.owner AS owner, t.amount AS amount, "
        "t.date AS date FROM transactions t JOIN accounts a ON a.id = t.account_id "
        "WHERE t.kind = 'saving' AND t.removed = 0 AND t.date BETWEEN ? AND ?",
        ((first - reach).isoformat(), (last + reach).isoformat())).fetchall()
    legs = [(r["account_id"], r["role"], float(r["amount"]), date.fromisoformat(r["date"][:10]), r["id"]) for r in rows]
    for r in rows:
        amount = float(r["amount"])
        if amount <= 0 or not first.isoformat() <= r["date"][:10] <= last.isoformat():
            continue
        day = date.fromisoformat(r["date"][:10])
        # Nearest day first, then the lower id: the same order the pairing has always had.
        near = [(abs((d - day).days), i, role) for acct, role, amt, d, i in legs
                if acct != r["account_id"] and abs(amt + amount) < 0.005 and abs((d - day).days) <= 4]
        went = min(near)[2] if near else None
        o = out[r["owner"]]
        o["saved"] += amount
        o["count"] += 1
        o["investments" if went == "investment" else "savings" if went == "savings" else "elsewhere"] += amount
    for o in out.values():
        for k in ("saved", "savings", "investments", "elsewhere"):
            o[k] = round(o[k], 2)
    return out


def who_saved(conn: sqlite3.Connection, month: str, today: Optional[date] = None) -> Dict[str, Any]:
    """Who saved (the owner, 2026-11-10: "how much each of us are
    contributing towards our investments/savings based on transfers between
    different accounts"): a month's transfers into savings and investment
    accounts, by whose account the money left (mine, the partner's, joint),
    and the twelve months to it. Only transfers between accounts Money syncs
    different accounts"): a month's transfers into savings and investment
    accounts, by whose account the money left (mine, the partner's, joint),
    and the twelve months to it. A transfer is read as saving when Money
    paired it between two of your accounts or the bank labels it as money out
    to savings or investments (kind 'saving'); what is taken back out is not
    taken off. Amounts and counts only; it has no list in Activity, because
    Activity cannot show only the leg that left."""
    today = today or date.today()
    first, last = _month_bounds(month)
    history = []
    for m_first in _history_months(last):
        m_last = date(m_first.year, m_first.month, calendar.monthrange(m_first.year, m_first.month)[1])
        history.append({"month": m_first.strftime("%Y-%m"), "owners": _saved_by_owner(conn, m_first, m_last)})
    owners = _saved_by_owner(conn, first, last) if is_run(month) else history[-1]["owners"]
    return {"month": month, "current": first <= today <= last, "owners": owners, "history": history}


def with_partner(conn: sqlite3.Connection, month: str, today: Optional[date] = None) -> Dict[str, Any]:
    """A month with the partner (roadmap N19; 2026-11-06: his half of the
    rent goes to her by Venmo in two payments, she pays the whole by Zelle).

    `owed`: each bill he pays a person (a payment-app stream counted as a
    bill: rent to the partner), what it comes to, what went this month and whether
    that settles it. A bill is paid to a person as `recurring.person` says:
    keyed by payee (Zelle from a bank, "p:..."), on a linked payment app's
    own account (Venmo, keyed "n:jordan lee"), or a bank line naming only
    the app. `shared`: this month's purchases marked "Shared with the partner", and
    with "Split shared purchases" on, her half of those on his and joint
    accounts (one on her own account she paid). His view only (one user,
    CLAUDE.md); nothing here leaves the app."""
    today = today or date.today()
    first, last = _month_bounds(month)
    apart = privacy.StreamsApart(conn)
    apps = store.app_accounts(conn)
    owed = []
    for r in conn.execute(
            "SELECT r.* FROM recurring r JOIN accounts a ON a.id = r.account_id WHERE r.direction = 'out' "
            "AND r.kind = 'bill' AND r.status != 'ended' AND r.answer NOT IN ('not_one', 'cancelled') "
            "AND a.hidden = 0 AND a." + db.LIVE + " AND a." + db.HIS + " ORDER BY r.name"):
        if not privacy.show_stream(r, apart):
            continue
        latest = recurring._latest(conn, r)
        if latest is None or not recurring.person(recurring._group(r), latest, apps):
            continue
        went = [c for c in recurring.charges_of(conn, r["id"]) if first.isoformat() <= c["date"] <= last.isoformat()]
        paid = round(sum(abs(float(c["amount"])) for c in went), 2)
        whole = round(abs(float(r["last_amount"])), 2)
        owed.append({"id": r["id"], "name": r["name"], "amount": whole, "paid": paid, "payments": len(went),
                     "left": round(max(0.0, whole - paid), 2), "settled": paid + 0.005 >= whole,
                     "next_date": r["next_date"]})
    # Read by line (X6): "50/50 with the partner" splits a purchase into his half
    # and hers, marked shared, so her line is what is shared, and is her
    # half already: it isn't halved again (`line` > 0).
    row = conn.execute(
        "SELECT COALESCE(SUM(t.amount), 0), COUNT(DISTINCT t.id), COALESCE(SUM(CASE WHEN a.owner = 'partner' THEN 0 "
        "WHEN t.line > 0 THEN t.amount ELSE t.amount / 2.0 END), 0) FROM " + LINES + " t "
        "JOIN accounts a ON a.id = t.account_id WHERE t.shared = 1 "
        "AND t.removed = 0 AND t.kind IN ('spend', 'refund') AND t.date BETWEEN ? AND ?" + _private_lines_out(),
        (first.isoformat(), last.isoformat())).fetchone()
    split = db.setting(conn, "split_shared") == "on"
    total = round(float(row[0]), 2)
    return {"month": month, "owed": owed,
            "shared": {"total": total, "count": row[1], "split": split,
                       "half": round(float(row[2]), 2) if split else None}}


def parts_offers(conn: sqlite3.Connection, apart: Optional[privacy.StreamsApart] = None) -> List[Dict[str, Any]]:
    """Bills and subscriptions of yours that take one part of a payment made
    in parts (rent sent to the partner as $1,500 and $900), for Recurring's
    "Count as one payment" (recurring.parts_offer). Never a private shop's."""
    apart = apart or privacy.StreamsApart(conn)
    out = []
    for r in conn.execute(
            "SELECT r.* FROM recurring r JOIN accounts a ON a.id = r.account_id WHERE r.direction = 'out' "
            "AND r.kind IN ('bill', 'subscription') AND r.together = 0 AND r.status = 'established' "
            "AND r.answer NOT IN ('not_one', 'cancelled') AND a.hidden = 0 AND a." + db.LIVE +
            " ORDER BY r.next_date").fetchall():
        if apart.hides(r):
            continue
        offer = recurring.parts_offer(conn, r)
        if offer:
            out.append({"id": r["id"], "name": r["name"], "cadence": r["cadence"], "kind": r["kind"],
                         "parts": offer["parts"], "total": offer["total"]})
    return out


def p2p_streams(conn: sqlite3.Connection, apart: Optional[privacy.StreamsApart] = None) -> List[Dict[str, Any]]:
    """Repeating payments to a person by Zelle, Venmo or Cash App that Money
    filed as transfers (recurring.py, "Payments to a person by app"), for
    Recurring's notice: those not answered yet, and those you said aren't a
    bill (`answer` 'not_one'), so they can be put back. Only established ones
    on the owner's and joint accounts: the partner's own payments aren't his bills,
    as her checking isn't his to spend. Never a private shop's."""
    apart = apart or privacy.StreamsApart(conn)
    out = []
    for r in conn.execute(
            "SELECT r.*, a.name AS account_name, a.mask AS account_mask, a.owner AS account_owner FROM recurring r "
            "JOIN accounts a ON a.id = r.account_id WHERE r.direction = 'out' AND r.kind = 'transfer' "
            "AND r.status = 'established' AND r.answer IN ('', 'not_one') AND a.hidden = 0 AND a." + db.LIVE +
            " AND a." + db.HIS + " ORDER BY r.next_date").fetchall():
        if apart.hides(r):
            continue
        paid = recurring.p2p_of(conn, r)
        if paid is None:
            continue
        out.append({"id": r["id"], "payee": paid["payee"], "app": paid["app"], "cadence": r["cadence"],
                    "amount": r["average"] if r["variable"] else r["last_amount"], "variable": bool(r["variable"]),
                    "next_date": r["next_date"], "last_date": r["last_date"], "count": r["count"],
                    "account_name": r["account_name"], "account_mask": r["account_mask"],
                    "account_owner": r["account_owner"], "answer": r["answer"],
                    "suggested": recurring.suggested_category(conn, r)})
    return out


# ── Investments ──────────────────────────────────────────────────────────────
#
# 2026-11-06: "This only shows a partial view of the investments I
# have in those accounts, where are the others? How do I dive deeper into a
# stock?" Every holding, grouped by account, and one holding's cost, gain and
# activity. Read-only, from what the syncs already keep: no price feed.

HOLDING_SELECT = (
    "SELECT h.*, s.name, s.ticker, s.type, a.name AS account_name, l.institution_name AS institution, "
    "l.source AS source FROM holdings h "
    "JOIN securities s ON s.id = h.security_id JOIN accounts a ON a.id = h.account_id "
    "JOIN logins l ON l.id = a.login_id "
    # A sold-out account's day is written as zeros (store.close_out), so its latest is not a stale
    # position; those rows are not holdings to show.
    "WHERE l.status != 'removed' AND a.hidden = 0 AND COALESCE(h.quantity, 1) != 0 ")
LATEST = "h.day = (SELECT MAX(day) FROM holdings x WHERE x.account_id = h.account_id)"


def holdings_read(conn: sqlite3.Connection) -> Dict[str, str]:
    """The day each account's holdings were last read, a sold-out one's too (store.close_out)."""
    return {r[0]: r[1] for r in conn.execute("SELECT account_id, MAX(day) FROM holdings GROUP BY account_id")}

# A value line needs this many days of snapshots before it says anything.
HISTORY_MIN_DAYS = 7


def _is_cash(h: Dict[str, Any]) -> bool:
    return (h.get("type") or "") == "cash"


def _known_cost(h: Dict[str, Any]) -> Optional[float]:
    """What was paid, or None when the brokerage didn't say. Cash has no cost;
    a cost of 0 on something worth money is a missing cost (a transfer in),
    not a free gain, so it is left out rather than shown as $0."""
    if _is_cash(h) or h.get("cost_basis") is None:
        return None
    cost = float(h["cost_basis"])
    if cost <= 0 and float(h.get("value") or 0) > 0:
        return None
    return cost


def _gain(value: float, cost: Optional[float]) -> Tuple[Optional[float], Optional[float]]:
    if cost is None:
        return None, None
    gain = value - cost
    return round(gain, 2), (round(gain / cost, 4) if cost > 0 else None)


def _priced(h: Dict[str, Any], total: float) -> Dict[str, Any]:
    """A holding with its gain, average cost and share of everything."""
    value = float(h.get("value") or 0)
    cost = _known_cost(h)
    gain, pct = _gain(value, cost)
    q = h.get("quantity")
    h.update({
        "cash": _is_cash(h),
        "cost_basis": round(cost, 2) if cost is not None else None,
        "avg_cost": round(cost / float(q), 8) if cost is not None and q else None,
        "gain": gain, "gain_pct": pct,
        "share": round(value / total, 4) if total > 0 else 0,
    })
    return h


def _totals(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Value, and the gain only over what has a known cost: cash and holdings
    without a cost are left out of both sides, so they never read as profit."""
    value = sum(float(i.get("value") or 0) for i in items)
    known = [i for i in items if i["cost_basis"] is not None]
    cost = sum(float(i["cost_basis"]) for i in known) if known else None
    with_cost = sum(float(i.get("value") or 0) for i in known)
    gain, pct = _gain(with_cost, cost)
    return {"value": round(value, 2), "cost_basis": round(cost, 2) if cost is not None else None,
            "value_with_cost": round(with_cost, 2), "gain": gain, "gain_pct": pct,
            "without_cost": sum(1 for i in items if i["cost_basis"] is None and not i["cash"])}


def holdings(conn: sqlite3.Connection) -> Dict[str, Any]:
    """What each investment account held on its latest day. Per account: a
    Robinhood pull that failed this morning must not hide Coinbase's, or the
    other way round. `day` is the oldest of those days, so "As of" is never
    newer than the oldest figure in the total.

    Every holding, largest first, each with its gain and share; `accounts`
    totals each account the same way, largest first."""
    items = [dict(r) for r in conn.execute(HOLDING_SELECT + "AND " + LATEST + " ORDER BY h.value DESC")]
    if not items:
        return {"day": None, "items": [], "accounts": [], "value": 0, "cost_basis": None,
                "value_with_cost": 0, "gain": None, "gain_pct": None, "without_cost": 0,
                "count": 0, "activity": []}
    day = min(i["day"] for i in items)
    total = sum(float(i["value"] or 0) for i in items)
    items = [_priced(i, total) for i in items]
    accounts: List[Dict[str, Any]] = []
    for account_id in dict.fromkeys(i["account_id"] for i in items):
        held = [i for i in items if i["account_id"] == account_id]
        accounts.append(dict(_totals(held), id=account_id, name=held[0]["account_name"],
                             institution=held[0]["institution"], day=held[0]["day"], count=len(held)))
    accounts.sort(key=lambda a: -a["value"])
    activity = [dict(r) for r in conn.execute(
        "SELECT v.*, s.ticker, s.name AS security_name FROM investment_activity v "
        "LEFT JOIN securities s ON s.id = v.security_id ORDER BY v.date DESC LIMIT 50")]
    out = _totals(items)
    out.update({"day": day, "items": items, "accounts": accounts, "activity": activity,
                "count": len({i["security_id"] for i in items})})
    return out


# Words for a row of activity: Plaid's types (buy, sell, cash, fee, transfer)
# and subtypes, which Coinbase's rows borrow (coinbase.py keeps its own type
# as the subtype).
_SUBTYPE_WORDS = {
    "dividend": "Dividend", "qualified dividend": "Dividend", "non-qualified dividend": "Dividend",
    "interest": "Interest", "staking_reward": "Staking reward", "inflation_reward": "Reward",
    "earn_payout": "Reward", "incentives_rewards_payout": "Reward", "staking_transfer": "Staked",
    "unstaking_transfer": "Unstaked", "split": "Split", "fee": "Fee", "subscription": "Fee",
}


def activity_label(row: Dict[str, Any]) -> str:
    subtype = (row.get("subtype") or "").lower()
    kind = (row.get("type") or "").lower()
    q = row.get("quantity")
    if subtype in _SUBTYPE_WORDS:
        return _SUBTYPE_WORDS[subtype]
    if kind == "buy":
        return "Bought"
    if kind == "sell":
        return "Sold"
    if kind == "fee":
        return "Fee"
    if subtype in ("send", "receive", "tx", "transfer", "request"):
        return "Received" if (q or 0) > 0 else "Sent"
    if kind == "transfer":
        return "Moved in" if (q or 0) > 0 else "Moved out" if (q or 0) < 0 else "Transfer"
    if kind == "cash":
        return "Cash"
    return (subtype or kind or "Activity").replace("_", " ").capitalize()


def holding(conn: sqlite3.Connection, security_id: str, today: date,
            activity_days: int = 730) -> Dict[str, Any]:
    """One security: what you hold of it in every account, what it cost, how
    far up or down, its share of everything, its value on each day kept, and
    its activity newest first. Raises LookupError when it is neither held nor
    in any activity.

    Robinhood (through Plaid) files a dividend under no security, its name
    saying "Cash dividend of $0.12 from AAPL"; one in an account that holds
    the stock, naming its ticker that way, is counted as the stock's."""
    sec = conn.execute("SELECT id, name, ticker, type FROM securities WHERE id = ?", (security_id,)).fetchone()
    if sec is None:
        raise LookupError("no security {}".format(security_id))
    sec = dict(sec)
    everything = [dict(r) for r in conn.execute(HOLDING_SELECT + "AND " + LATEST)]
    total = sum(float(i["value"] or 0) for i in everything)
    positions = [_priced(i, total) for i in everything if i["security_id"] == security_id]
    positions.sort(key=lambda p: -float(p["value"] or 0))
    accounts = [p["account_id"] for p in positions]

    rows = [dict(r) for r in conn.execute(
        "SELECT v.*, a.name AS account_name, l.institution_name AS institution, l.source AS source "
        "FROM investment_activity v JOIN accounts a ON a.id = v.account_id JOIN logins l ON l.id = a.login_id "
        "WHERE l.status != 'removed' AND v.security_id = ?", (security_id,))]
    ticker = (sec.get("ticker") or "").strip()
    if ticker and accounts:
        named = re.compile(r"\bfrom {}\b".format(re.escape(ticker)))
        marks = ",".join("?" * len(accounts))
        for r in conn.execute(
                "SELECT v.*, a.name AS account_name, l.institution_name AS institution, l.source AS source "
                "FROM investment_activity v JOIN accounts a ON a.id = v.account_id "
                "JOIN logins l ON l.id = a.login_id WHERE v.security_id IS NULL "
                "AND v.account_id IN ({})".format(marks), accounts):
            if named.search(r["name"] or ""):
                rows.append(dict(r))
    if not positions and not rows:
        raise LookupError("no holding {}".format(security_id))
    rows.sort(key=lambda r: (r["date"], r["id"]), reverse=True)
    activity = [{"id": r["id"], "date": r["date"], "label": activity_label(r), "type": r["type"],
                 "subtype": r["subtype"], "quantity": r["quantity"], "price": r["price"],
                 "amount": r["amount"], "fees": r["fees"], "account_name": r["account_name"]} for r in rows]

    # How far back activity reaches, per place that holds it: Plaid gives
    # Robinhood's last `activity_days`, Coinbase its whole history.
    reach = []
    for p in positions:
        if p["source"] == "coinbase":
            continue
        reach.append({"institution": p["institution"],
                      "since": (today - timedelta(days=activity_days)).isoformat()})

    value = sum(float(p["value"] or 0) for p in positions)
    quantity = sum(float(p["quantity"] or 0) for p in positions)
    sums = _totals(positions) if positions else {"cost_basis": None, "gain": None, "gain_pct": None,
                                                  "value_with_cost": 0, "without_cost": 0}
    whole_cost = sums["cost_basis"] if positions and sums["without_cost"] == 0 else None
    history = [dict(r) for r in conn.execute(
        "SELECT h.day, SUM(h.value) AS value FROM holdings h JOIN accounts a ON a.id = h.account_id "
        "JOIN logins l ON l.id = a.login_id WHERE l.status != 'removed' AND a.hidden = 0 "
        "AND h.security_id = ? GROUP BY h.day ORDER BY h.day", (security_id,))]
    return {
        "security": sec, "held": bool(positions), "cash": (sec.get("type") or "") == "cash",
        "day": min((p["day"] for p in positions), default=None),
        "quantity": quantity if positions else None,
        "price": positions[0]["price"] if positions else None,
        "price_as_of": positions[0]["price_as_of"] if positions else None,
        "value": round(value, 2),
        "cost_basis": sums["cost_basis"], "complete_cost": whole_cost is not None,
        "avg_cost": round(whole_cost / quantity, 8) if whole_cost is not None and quantity else None,
        "gain": sums["gain"], "gain_pct": sums["gain_pct"],
        "share": round(value / total, 4) if total > 0 else 0,
        "positions": [{k: p[k] for k in ("account_id", "account_name", "institution", "source", "quantity",
                                          "price", "value", "cost_basis", "avg_cost", "gain", "gain_pct", "day")}
                      for p in positions],
        "activity": activity, "reach": reach,
        "history": history if len(history) >= HISTORY_MIN_DAYS else [],
        # Plaid's tax lots, as sent (roadmap N21): their shape is checked on
        # a real answer before the sheet draws them, so for now they're counted.
        "lots": [lot for p in positions for lot in _lots(p.get("tax_lots"))],
    }


def _lots(raw: Any) -> List[Dict[str, Any]]:
    """A holding's stored tax lots, or none when there aren't any or they
    don't read as a list of objects."""
    if not raw:
        return []
    try:
        lots = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return [lot for lot in lots if isinstance(lot, dict)] if isinstance(lots, list) else []


def _daily(conn: sqlite3.Connection, start: date, end: date) -> Dict[int, float]:
    rows = conn.execute(
        "SELECT t.date, SUM(t.amount) AS total FROM {} t WHERE {} AND t.date BETWEEN ? AND ? "
        "GROUP BY t.date".format(LINES, SPEND_WHERE), (start.isoformat(), end.isoformat())).fetchall()
    return {int(r["date"][8:10]): float(r["total"] or 0) for r in rows}


def _running(by_day: Dict[int, float], days: int) -> List[float]:
    out, total = [], 0.0
    for d in range(1, days + 1):
        total += by_day.get(d, 0.0)
        out.append(round(total, 2))
    return out


def pace(conn: sqlite3.Connection, today: date) -> Dict[str, Any]:
    """This month's spending, added up day by day, beside a usual month added
    up the same way (Copilot's pace line, the Mint chart Monarch's users ask
    for). Usual is the three full months before, each stretched to this
    month's length so day 15 of a 30-day month meets the middle of a 31-day
    one; the same months and the same purchases as `usual()`, so the line ends
    where Spending's usual does. Private purchases count, as they do in every
    total in Money; nothing here names one."""
    first = today.replace(day=1)
    length = calendar.monthrange(first.year, first.month)[1]
    spent = _running(_daily(conn, first, today), today.day)
    curves = []
    for back in (1, 2, 3):
        m_first = _shift_month(first, -back)
        m_len = calendar.monthrange(m_first.year, m_first.month)[1]
        m_last = date(m_first.year, m_first.month, m_len)
        if not conn.execute("SELECT 1 FROM transactions WHERE date BETWEEN ? AND ? AND removed = 0 LIMIT 1",
                            (m_first.isoformat(), m_last.isoformat())).fetchone():
            continue
        running = _running(_daily(conn, m_first, m_last), m_len)
        # Stretch to this month's length: day d here is the same share of the way through.
        curves.append([running[min(m_len, max(1, round(d * m_len / length))) - 1] for d in range(1, length + 1)])
    usual_line = [round(sum(c[i] for c in curves) / len(curves), 2) for i in range(length)] if curves else None
    return {"days": length, "today": today.day, "spent": spent, "usual": usual_line}


def coming_up(conn: sqlite3.Connection, today: date, days: int) -> List[Dict[str, Any]]:
    """What leaves the asker's money from today through `days` days on, soonest first."""
    upcoming_until = today + timedelta(days=days)
    coming = [x for x in safe.leaving(conn, today, upcoming_until + timedelta(days=1))]
    apart = privacy.StreamsApart(conn)
    # Coming up is what leaves the asker's money: his for him (the partner's own subscriptions are
    # hers), and for her only what leaves her own accounts (safe.whose).
    mine = {r[0] for r in conn.execute("SELECT id FROM accounts WHERE " + safe.whose())}
    cards = {r[0] for r in conn.execute("SELECT id FROM accounts WHERE role = 'card'")}
    for stream in recurring.active(conn, "out"):
        if not stream["next_date"] or stream["account_id"] not in mine:
            continue
        # A bill paid by card (internet, a phone) comes too. One paid from checking is in `leaving`,
        # unless it is already paid or not settled yet, and then it doesn't belong here.
        on_card = stream["account_id"] in cards
        if not (stream["kind"] == "subscription"
                or (stream["kind"] == "bill" and on_card and stream["status"] == "established")):
            continue
        due = date.fromisoformat(stream["next_date"])
        if today <= due <= upcoming_until and not apart.hides(stream) \
                and not any(c.get("id") == stream["id"] for c in coming):
            varies = stream["kind"] == "bill" and bool(stream["variable"])
            coming.append({"date": due.isoformat(), "name": stream["name"],
                           "amount": stream["average"] if varies else stream["last_amount"], "variable": varies,
                           "source": "recurring", "id": stream["id"], "account": stream["account_name"],
                           "on_card": on_card})
    coming.sort(key=lambda x: x["date"])
    return coming


def overview(conn: sqlite3.Connection, today: Optional[date] = None) -> Dict[str, Any]:
    today = today or date.today()
    month = today.strftime("%Y-%m")
    s = spending(conn, month, today)
    stand = safe.compute(conn, today)
    coming = coming_up(conn, today, 10)
    new = conn.execute("SELECT COUNT(*) FROM transactions WHERE removed = 0 AND looked_at IS NULL "
                       "AND kind IN ('spend', 'refund')"
                       # A private one is not hers to look over, so for her the count never cleared.
                       + (" AND private = 0" if access.is_partner() else "")).fetchone()[0]
    # Hers only for her, as GET /status lists them (review Nov 15, F7): his banks, his Coinbase and
    # their error text are not hers (Neon review, Nov 22).
    logins = [dict(r) for r in conn.execute(
        "SELECT id, institution_name, kind, source, status, status_detail, synced_at, consent_expires "
        "FROM logins WHERE status != 'removed'"
        + (" AND COALESCE(owner, 'me') = 'partner'" if access.is_partner() else "") + " ORDER BY id")]
    return {"today": today.isoformat(), "safe": stand, "coming": coming, "month": s, "pace": pace(conn, today),
            "accounts": accounts(conn, today), "net_worth": net_worth(conn), "new": new, "logins": logins,
            "settings": db.settings_for(conn, access.is_partner())}
