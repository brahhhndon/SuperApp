"""Left to spend this month (roadmap X9): one flexible number, and a per-day
figure for the days left.

    Left to spend = what comes in this month
                  - the bills and subscriptions still to come
                  - what you have spent so far
                  - what is still kept for the categories you gave a budget

Monarch's Flex budgeting and Simplifi's per-day "can spend", on what Money
already knows: income streams (/income), the recurring calendar's rhythm,
Spending's targets and rollover. Every line is returned, so the sheet can
say the sum in words and each number can be checked by hand.

  * **Coming in**: income already received this month (any deposit Money
    filed as income, a bonus too), plus each paycheck stream's dates still
    to come this month. A paycheck is counted once: a date with a deposit
    near it has arrived and is in what was received.
  * **Bills still to come**: each bill and subscription on a rhythm whose
    date this month has not been paid yet, on any account (a subscription on
    a card is still money spent this month). Card statements and card
    payments are not: the purchases on the card already count as spent.
    Moves between your own accounts don't count either.
  * **Spent so far**: every purchase this month, bills and refunds included,
    less what was filed under Saving.
  * **Kept for budgets**: a category with a target (and what rolled over)
    keeps what is left of it. A bill still to come in that category comes
    out of its room, not twice. A category gone over keeps nothing, and
    its overspend comes out of the shared pool, because spent counts in full.
    A target is the household's, so what a budget has used is both people's
    spending in it, as Spending shows (2026-12-24).
  * Every other category shares what is left: that is the flexible pool.

The partner's own accounts are left out, as Safe to spend, the forecast and
the calendar leave them: her pay and her purchases are hers. Joint ones count.
The one place hers count is what a budget has used: that only lowers what the
budget keeps back, and is never in Spent so far, so nothing comes off twice.
A private purchase counts in every total and is never named. A private
shop's bills or paychecks still to come count too, as one line with no
dates ("Private", how many, their sum): a monthly $30 on the 25th would
point at the shop as surely as its name (review, Nov 8). The calendar and
Coming up leave them out (privacy.show_stream). For the partner a shop counts
as private by the payment, not by one purchase there (privacy.StreamsApart).
Nothing here is sent to Claude, and nothing here moves money.
"""

from __future__ import annotations

import calendar
import sqlite3
from datetime import date
from typing import Any, Dict, List, Optional

from apps.money import db, insights, privacy, recurring, views
from core import access

# The accounts whose money this is: the owner's and joint ones, not hidden.
MINE = "SELECT id FROM accounts WHERE hidden = 0 AND " + db.HIS


def _money(x: float) -> float:
    return round(x + 0.0, 2)


def _drawn(conn: sqlite3.Connection) -> set:
    """Accounts whose rhythms still count: his or joint, shown, connected."""
    return {r[0] for r in conn.execute(
        "SELECT id FROM accounts WHERE hidden = 0 AND " + db.LIVE + " AND " + db.HIS)}


def _still_to_come(conn: sqlite3.Connection, stream: Any, last: date, today: date) -> List[date]:
    """A stream's dates this month that haven't happened: from its next date
    on, each date with no charge near it (within its window) that is today,
    later, or only just past and still within its window. A date long past
    with nothing is late, not coming (the calendar says so instead). One due at
    the end of last month and still within its window is still to come: it will
    be this month's when it posts, as Safe to spend has it."""
    paid = recurring.payments(stream, recurring.charges_of(conn, stream["id"]))
    tol = recurring.window(stream)
    if stream["next_date"]:
        d = date.fromisoformat(stream["next_date"])
    else:
        d = recurring._next(date.fromisoformat(stream["last_date"] or stream["first_date"]), stream["cadence"],
                            recurring.stream_day(stream))
    out = []
    while d <= last:
        if (d >= today or (today - d).days <= tol) and recurring.paid_on(stream, paid, d) is None:
            out.append(d)
        d = recurring._next(d, stream["cadence"], recurring.stream_day(stream))
    return out


def _counts(stream: Any) -> bool:
    """A rhythm sure enough to plan on: established, or one you said yes to."""
    return stream["status"] == "established" or stream["answer"] == "yes"


def _top_of(conn: sqlite3.Connection, stream_id: int, parents: Dict[str, Optional[str]]) -> Optional[str]:
    """The top-level category a stream's charges are filed in (its latest)."""
    charges = recurring.charges_of(conn, stream_id)
    if not charges:
        return None
    cat = charges[-1]["category"]
    return parents.get(cat) or cat if cat else None


PRIVATE = "Private"


def _private_line(amounts: List[float], variable: bool, **extra: Any) -> List[Dict[str, Any]]:
    """Every private shop's dates still to come as one unnamed, undated line."""
    if not amounts:
        return []
    return [dict({"date": None, "name": PRIVATE, "amount": _money(sum(amounts)), "count": len(amounts),
                  "variable": variable, "private": True}, **extra)]


def compute(conn: sqlite3.Connection, today: Optional[date] = None, household: bool = True) -> Dict[str, Any]:
    """The sum, line by line. `household=False` leaves the partner's own purchases out of what each
    budget has used, for what is sent to Claude."""
    today = today or date.today()
    first = today.replace(day=1)
    last = date(today.year, today.month, calendar.monthrange(today.year, today.month)[1])
    month = first.strftime("%Y-%m")
    days_left = (last - today).days + 1
    apart = privacy.StreamsApart(conn)
    # For the partner a private purchase or a private shop's bill is in no category (as Spending
    # leaves them out of hers, views.spend_by_category): a budget's spent less its Spending total, or
    # its coming, would be the amount. Their dollars still count, in spent and the "Private" line.
    partner = access.is_partner()
    drawn = _drawn(conn)
    parents = {r["id"]: r["parent"] for r in conn.execute("SELECT id, parent FROM categories")}

    # Coming in: what arrived, and each paycheck date still to come.
    received = float(conn.execute(
        "SELECT COALESCE(SUM(-t.amount), 0) FROM transactions t WHERE t.removed = 0 AND t.kind = 'income' "
        "AND t.account_id IN (" + MINE + ") AND t.date BETWEEN ? AND ?",
        (first.isoformat(), today.isoformat())).fetchone()[0] or 0)
    expected: List[Dict[str, Any]] = []
    hidden_in: List[float] = []
    hidden_in_variable = False
    for s in recurring.active(conn, "in"):
        if s["kind"] != "income" or s["account_id"] not in drawn or not _counts(s):
            continue
        amount = abs(float(s["average"] if s["variable"] else s["last_amount"]))
        hidden = apart.hides(s)
        for d in _still_to_come(conn, s, last, today):
            if hidden:
                hidden_in.append(amount)
                hidden_in_variable = hidden_in_variable or bool(s["variable"])
                continue
            expected.append({"date": d.isoformat(), "name": s["name"], "amount": _money(amount),
                             "variable": bool(s["variable"]), "private": False})
    expected.sort(key=lambda x: (x["date"], x["name"]))
    expected += _private_line(hidden_in, hidden_in_variable)
    expected_total = _money(sum(x["amount"] for x in expected))
    income_total = _money(received + expected_total)

    # Bills and subscriptions still to come, on any of his or joint accounts.
    bills: List[Dict[str, Any]] = []
    hidden_out: List[float] = []
    hidden_out_variable = False
    coming_in: Dict[Optional[str], float] = {}
    for s in recurring.active(conn, "out"):
        if s["kind"] not in ("bill", "subscription") or s["account_id"] not in drawn or not _counts(s):
            continue
        dates = _still_to_come(conn, s, last, today)
        if not dates:
            continue
        hidden = apart.hides(s)
        amount = abs(float(s["average"] if s["variable"] else s["last_amount"]))
        top = _top_of(conn, s["id"], parents)
        for d in dates:
            if not (hidden and partner):
                coming_in[top] = coming_in.get(top, 0.0) + amount
            if hidden:
                hidden_out.append(amount)
                hidden_out_variable = hidden_out_variable or bool(s["variable"])
                continue
            bills.append({"date": d.isoformat(), "name": s["name"], "amount": _money(amount), "kind": s["kind"],
                          "variable": bool(s["variable"]), "private": False})
    bills.sort(key=lambda x: (x["date"], -x["amount"]))
    bills += _private_line(hidden_out, hidden_out_variable, kind=None)
    bills_total = _money(sum(x["amount"] for x in bills))

    # Spent so far: every purchase line, bills too, not what went to Saving.
    group = "CASE WHEN t.private = 1 THEN NULL ELSE {} END".format(views.TOP) if partner else views.TOP
    rows = conn.execute(
        "SELECT {} AS category, SUM(t.amount) AS total FROM {} t WHERE {} AND (t.category IS NULL OR t.category "
        "IN (SELECT id FROM categories WHERE kind IN ('spend', 'bills'))) AND t.account_id IN ({}) "
        "AND {} AND t.date BETWEEN ? AND ? GROUP BY 1".format(group, views.LINES, views.PURCHASES, MINE, views.WORK_OK),
        (first.isoformat(), today.isoformat())).fetchall()
    spent_by = {r["category"]: float(r["total"] or 0) for r in rows}
    spent = _money(sum(spent_by.values()))

    # Kept for budgets: each target's room still unspent (with what rolled over).
    budgets: List[Dict[str, Any]] = []
    monthly = insights.MonthlySpend(conn)
    # Spending's own totals, so a budget reads the same there and here; for the partner they hold no
    # private purchase (views.spend_by_category), as `spent_by` above doesn't.
    used_by = views.spend_by_category(conn, first, today) if household else spent_by
    for c in conn.execute("SELECT * FROM categories WHERE kind = 'spend' AND hidden = 0 AND parent IS NULL "
                          "AND target IS NOT NULL ORDER BY sort"):
        carry = insights.carried(c, month, monthly)
        available = float(c["target"]) + (carry or 0.0)
        used = used_by.get(c["id"], 0.0)
        coming = coming_in.get(c["id"], 0.0)
        budgets.append({"id": c["id"], "name": c["name"], "available": _money(available), "spent": _money(used),
                        "coming": _money(coming), "kept": _money(max(0.0, available - used - coming))})
    kept = _money(sum(b["kept"] for b in budgets))
    budgeted = {b["id"] for b in budgets}
    spent_budgeted = _money(sum(v for k, v in spent_by.items() if k in budgeted))

    left = _money(income_total - bills_total - spent - kept)
    return {
        "today": today.isoformat(),
        "month": month,
        "last_day": last.isoformat(),
        "days_left": days_left,
        # Without any income this month, received or on a rhythm, there is
        # nothing to take the rest from: the card says so instead of a number.
        "ready": income_total > 0,
        "income": {"received": _money(received), "expected": expected, "expected_total": expected_total,
                   "total": income_total},
        "bills": bills,
        "bills_total": bills_total,
        "spent": spent,
        "spent_budgeted": spent_budgeted,
        "spent_flexible": _money(spent - spent_budgeted),
        "budgets": budgets,
        "kept": kept,
        "left": left,
        "per_day": _money(max(0.0, left) / days_left),
        # Whether the partner has accounts of her own here, so the sheet can
        # say they are left out only when there are some.
        "partner_left_out": bool(conn.execute(
            "SELECT 1 FROM accounts WHERE owner = 'partner' AND hidden = 0 LIMIT 1").fetchone()),
    }
