"""The weekly check-in's three figures (Review.jsx): what a week's spending came to, how many
purchases are left to sort, and the bills due in the next seven days.

Private purchases and payments are in none of them, as in everything else the weekly page
holds (docs/guide/money.md): a total beside one that counts them would say how much they were.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from typing import Any, Dict

from apps.money import freshness, views

BILL_DAYS = 7
MAX_DAYS = 31


def compute(conn: sqlite3.Connection, start: date, end: date, today: date) -> Dict[str, Any]:
    """ValueError for days that are no week. The bills run from today, whatever week is asked about."""
    if not 0 <= (end - start).days < MAX_DAYS:
        raise ValueError("end must be on or after start, and within a month of it")
    bills = [{"date": b["date"], "name": b["name"], "amount": b["amount"], "variable": bool(b.get("variable"))}
             for b in views.coming_up(conn, today, BILL_DAYS) if not b.get("private")]
    to_sort = conn.execute("SELECT COUNT(*) FROM transactions WHERE removed = 0 AND private = 0 AND guess = 1 "
                           "AND looked_at IS NULL AND kind IN ('spend', 'refund')").fetchone()[0]
    # A bank not read lately may hold purchases this doesn't count yet.
    behind = [r["institution_name"] or "A bank" for r in conn.execute(
        "SELECT institution_name, status, kind, COALESCE(read_at, synced_at) AS read_at FROM logins "
        "WHERE status != 'removed' ORDER BY id")
        if r["kind"] != "investments" and freshness.since(r["status"], r["read_at"], today)]
    return {
        "start": start.isoformat(), "end": end.isoformat(), "today": today.isoformat(),
        "connected": conn.execute("SELECT 1 FROM logins WHERE status != 'removed' LIMIT 1").fetchone() is not None,
        "spent": round(sum(views.spend_by_category(conn, start, end, private=False).values()), 2),
        "to_sort": to_sort,
        "bills": bills, "bills_total": round(sum(b["amount"] for b in bills), 2), "bill_days": BILL_DAYS,
        "behind": behind,
    }
