"""Debts (roadmap X11): every card and loan with what it costs, for the
payoff planner.

GET /debts lists what is owed, one row a debt, from what the daily sync
already keeps (nothing is asked of Plaid here):

  * **cards**: today's balance (`accounts.current`), the purchase APR and the
    minimum from the latest statement (`statements`, Liabilities' `credit`),
    the limit, so the share used can be said;
  * **loans**: a mortgage, student loan, other closed-end loan (auto,
    personal) or line of credit, with the rate, the payment, the next due
    day, the payoff date and the amount first borrowed where the lender
    shares them (`loans`, migration 022). An account Money counts as a loan
    whose bank shares no Liabilities is still listed, with what is unknown
    said as unknown.

A debt with nothing owed (a card paid to zero) is left out of the plan but
counted, so "2 cards paid off" can be said. The planner itself (avalanche
against snowball, month by month) is pure arithmetic over this list and runs
in the browser (web/src/sections/money/payoff.js), so an extra amount typed
is answered at once.

Read-only, like everything in Money: nothing here pays, moves or schedules.
The partner's own cards and loans are hers, as Safe to spend, the forecast and
Left to spend treat her accounts (db.HIS): they are left out of the total, the
minimums, the share of limits used and the plan, and listed apart
(`partners`) with what each owes. Joint ones count. Nothing here reaches
Claude either way.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from typing import Any, Dict, List, Optional

from apps.money import db

# What each kind is called on screen.
KIND_WORDS = {
    "card": "Card", "mortgage": "Mortgage", "student": "Student loan", "auto": "Auto loan",
    "personal": "Personal loan", "loan": "Loan", "line_of_credit": "Line of credit",
}

# Less than this is nothing owed (a few cents of rounding, a credit balance).
OWED_FLOOR = 0.5


def _kind(account: sqlite3.Row, loan: Optional[sqlite3.Row]) -> str:
    """The word for a debt: Plaid's account subtype says which closed-end
    loan it is (auto, personal), the loan kind the rest."""
    subtype = (account["subtype"] or "").lower()
    if loan is not None:
        if loan["kind"] == "loan":
            if subtype == "auto":
                return "auto"
            if subtype in ("personal", "consumer"):
                return "personal"
            return "loan"
        return loan["kind"]
    if account["role"] == "card":
        return "card"
    if subtype in ("mortgage", "home equity"):
        return "mortgage"
    if subtype == "student":
        return "student"
    if subtype == "auto":
        return "auto"
    return "loan"


def _round(value: Any, places: int = 2) -> Optional[float]:
    return round(float(value), places) if value is not None else None


def debts(conn: sqlite3.Connection, today: Optional[date] = None) -> Dict[str, Any]:
    today = today or date.today()
    loans = {r["account_id"]: r for r in conn.execute("SELECT * FROM loans")}
    rows = conn.execute(
        "SELECT a.*, l.institution_name FROM accounts a JOIN logins l ON l.id = a.login_id "
        "WHERE a.hidden = 0 AND a." + db.LIVE + " AND (a.role IN ('card', 'loan') OR a.id IN "
        "(SELECT account_id FROM loans)) ORDER BY a.name").fetchall()
    interest: Dict[str, List[Dict[str, Any]]] = {}
    for r in conn.execute("SELECT * FROM loan_interest WHERE year BETWEEN ? AND ? ORDER BY year DESC",
                          (today.year - 1, today.year)):
        interest.setdefault(r["account_id"], []).append(
            {"year": r["year"], "paid": _round(r["paid"]), "read_on": r["read_on"]})
    items: List[Dict[str, Any]] = []
    partners: List[Dict[str, Any]] = []
    paid_off = 0
    limits = used = 0.0
    for a in rows:
        loan = loans.get(a["id"])
        balance = float(a["current"] or 0)
        kind = _kind(a, loan)
        hers = a["owner"] == "partner"
        if a["role"] == "card" and a["credit_limit"] and not hers:
            limits += float(a["credit_limit"])
            used += max(0.0, balance)
        if balance < OWED_FLOOR:
            paid_off += 0 if hers else 1
            continue
        item: Dict[str, Any] = {
            "id": a["id"], "name": a["name"], "mask": a["mask"], "owner": a["owner"],
            "institution": a["institution_name"], "kind": kind, "kind_words": KIND_WORDS[kind],
            "balance": round(balance, 2), "rate": None, "rate_type": None, "rate_from": None,
            "minimum": None, "due": None, "payoff": None, "original": None, "term": None,
            "kind_name": "", "overdue": False, "limit": None, "used": None,
            # What the lender says was paid in interest, this year and last (migration 044).
            "interest_paid": interest.get(a["id"], []),
        }
        if loan is not None:
            item.update({
                "rate": _round(loan["rate"], 3), "rate_type": loan["rate_type"],
                "rate_from": "lender" if loan["rate"] is not None else None,
                "minimum": _round(loan["minimum"]), "due": loan["due"], "payoff": loan["payoff"],
                "original": _round(loan["original"]), "term": loan["term"], "kind_name": loan["kind_name"],
                "overdue": bool(loan["overdue"]),
            })
        elif a["role"] == "card":
            s = conn.execute("SELECT * FROM statements WHERE account_id = ? ORDER BY issued DESC LIMIT 1",
                             (a["id"],)).fetchone()
            if s is not None:
                item.update({"rate": _round(s["apr"], 3), "rate_from": "statement" if s["apr"] is not None else None,
                             "minimum": _round(s["minimum"]), "due": s["due"], "overdue": bool(s["overdue"])})
        if a["role"] == "card" and a["credit_limit"]:
            item["limit"] = round(float(a["credit_limit"]), 2)
            item["used"] = round(balance / float(a["credit_limit"]), 3)
        (partners if hers else items).append(item)
    items.sort(key=lambda d: -d["balance"])
    partners.sort(key=lambda d: -d["balance"])
    return {
        "today": today.isoformat(),
        "items": items,
        # The partner's own: listed, never in the total or the plan.
        "partners": partners,
        "total": round(sum(d["balance"] for d in items), 2),
        "minimums": round(sum(d["minimum"] or 0 for d in items), 2),
        "without_rate": sum(1 for d in items if d["rate"] is None),
        "without_minimum": sum(1 for d in items if d["minimum"] is None),
        "paid_off": paid_off,
        # Every card's balance over every card's limit, today.
        "cards_used": round(used / limits, 3) if limits else None,
    }
