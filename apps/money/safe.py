"""Safe to spend: what is left in checking once the bills before payday are out.

    Safe to spend = checking, less everything due to leave it before the next
                    paycheck, less your cushion.

Every line of the sum is returned, so the sheet can write it out and each
number can be checked by hand. The plan's acceptance test is exactly that: a
hand count across two paydays.

  * **Checking**: every checking account not hidden and not the partner's alone
    (the owner's or joint), at its available balance where the bank gives one
    (it already holds pending debit charges).
  * **Payday**: your setting if you pinned a date, otherwise the next date of
    the largest established paycheck stream, otherwise the end of the month.
    It is today until the paycheck has posted: the balance doesn't have it yet.
  * **Leaving before payday**: recurring bills and transfers out of checking
    due before payday, and each card statement due before payday less what
    has been paid toward it since it was issued. A card's recurring payment
    stream is skipped, because its statement is already counted.
    A bill the bank already shows as pending has left: the available balance
    holds it (recurring.still_due).
  * **The low point**: the balance day by day until payday, with its lowest
    day, so "$310 short on Nov 9" can be said before it happens.
  * **Paid from** (review, Nov 13, #25): a card whose Paid from names one of
    the accounts counts against checking only when that account is among the
    checking counted here; a card paid from a bank Money doesn't see (Paid
    from typed as a name) or from savings or a brokerage leaves checking
    alone. A card without a Paid from is counted by whose it is, as before.
  * **Whose**: his is his and joint checking with his settings. The
    partner's (2026-11-14: "Compute hers from her accounts and let her set
    her own limit") is the checking on the connections she made, her
    paychecks, the cards those accounts pay, and her own cushion and payday
    (`partner_cushion`, `partner_payday`); never a balance of his.
  * **Yearly bills**, with the setting on: what they cost for the days until
    payday, kept back so the year's bills are ready when they come
    (insights.set_aside_until). It is money set aside, not money leaving, so
    the day-by-day balance doesn't change.
"""

from __future__ import annotations

import calendar
import math
import sqlite3
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from apps.money import db, freshness, privacy, recurring
from core import access


def _money(x: float) -> float:
    return round(x + 0.0, 2)


def _partner(partner: Optional[bool]) -> bool:
    return access.is_partner() if partner is None else partner


def whose(partner: Optional[bool] = None) -> str:
    """The accounts counted, as SQL after "a." or a bare column list: hers (on her own connections) or
    his and joint. `partner` defaults to whoever is asking."""
    return db.HER_LOGINS if _partner(partner) else db.HIS


def checking(conn: sqlite3.Connection, partner: Optional[bool] = None) -> List[sqlite3.Row]:
    return conn.execute("SELECT * FROM accounts WHERE role = 'checking' AND hidden = 0 AND " + db.LIVE +
                        " AND " + whose(partner) + " ORDER BY name").fetchall()


def holds_pending(accounts: List[sqlite3.Row]) -> Dict[str, bool]:
    """Whether the balance counted for each account already holds its pending charges: an available
    balance does, a current one (all some banks give) does not."""
    return {a["id"]: a["available"] is not None for a in accounts}


def cushion(conn: sqlite3.Connection, partner: Optional[bool] = None) -> float:
    """The asker's own cushion: his setting, or hers."""
    key = db.PARTNER_OWN["cushion"] if _partner(partner) else "cushion"
    try:
        value = float(db.setting(conn, key) or 0)
    except ValueError:
        return 0.0
    # One stored before Settings refused them ("inf", "nan") reads as none, not a page that fails.
    return max(0.0, value) if math.isfinite(value) else 0.0


def _paychecks(conn: sqlite3.Connection, partner: bool) -> List[Dict[str, Any]]:
    """Established paychecks into this person's accounts: hers into her own, his into any not hers
    (her paycheck is never his payday)."""
    mine = {r[0] for r in conn.execute("SELECT id FROM accounts a WHERE " + whose(partner))}
    return [s for s in recurring.active(conn, "in")
            if s["kind"] == "income" and s["status"] == "established" and s["account_id"] in mine
            and s["cadence"] in ("weekly", "biweekly", "semimonthly", "monthly")]


def _paid_today(conn: sqlite3.Connection, today: date, partner: bool) -> bool:
    """Whether income posted today, in this person's checking (for a pinned payday, which names no stream)."""
    return conn.execute("SELECT 1 FROM transactions WHERE removed = 0 AND pending = 0 AND kind = 'income' AND date = ? "
                        "AND account_id IN (SELECT id FROM accounts a WHERE role = 'checking' AND " + whose(partner) + ") LIMIT 1",
                        (today.isoformat(),)).fetchone() is not None


def payday(conn: sqlite3.Connection, today: date, partner: Optional[bool] = None) -> Dict[str, Any]:
    partner = _partner(partner)
    pinned = db.setting(conn, db.PARTNER_OWN["payday"] if partner else "payday")
    if pinned and pinned != "auto":
        try:
            day = date.fromisoformat(pinned)
            if day > today or (day == today and not _paid_today(conn, today, partner)):
                return {"date": day.isoformat(), "how": "set"}
        except ValueError:
            pass
    streams = _paychecks(conn, partner)
    if streams:
        pay = max(streams, key=lambda s: s["average"])
        day = date.fromisoformat(pay["next_date"])
        # Today is still payday until the deposit posts. Moving on before it does took the next two weeks'
        # bills out of a balance without the paycheck, on the morning of every payday (Dec 23).
        waiting = recurring.still_due(conn, pay, 1.0, held=False)
        while day < today or (day == today and not waiting(day)):
            # Twice a month is the 15th and the month's end (recurring._semimonthly_next), not every 15 days.
            day = recurring._next(day, pay["cadence"])
        return {"date": day.isoformat(), "how": "found", "amount": pay["average"], "name": pay["name"]}
    last = date(today.year, today.month, calendar.monthrange(today.year, today.month)[1])
    if last <= today:
        last = last + timedelta(days=1)
    return {"date": last.isoformat(), "how": "month_end"}


def _paid_since(conn: sqlite3.Connection, account_id: str, issued: str) -> float:
    row = conn.execute("SELECT COALESCE(SUM(-amount), 0) FROM transactions WHERE account_id = ? AND amount < 0 "
                       "AND kind = 'card_payment' AND date > ? AND removed = 0", (account_id, issued)).fetchone()
    return float(row[0] or 0)


def card_counts(card: Any, checking_ids: Any, payers: Dict[str, Any], partner: bool) -> bool:
    """Whether a card's statement leaves this checking (review, Nov 13, #25: "Safe to spend ignores which
    account pays each card"). Its Paid from decides when it names an account that is shown and still
    connected (as db.PAYER reads it): counted only when that account is one of these. Paid from typed as
    the name of a bank Money doesn't see: not from this checking. Otherwise by whose the card is: his or
    joint for him, on her own connections for her."""
    paid_from = card["paid_from"]
    if paid_from and paid_from in payers:
        return paid_from in checking_ids
    if (card["paid_from_name"] or "").strip():
        return False
    return bool(card["hers"]) if partner else card["owner"] != "partner"


# Days after its due date an unpaid statement still counts as leaving: a payment a day or two late, or
# one made and not posted yet. Past that the bank's data is stale, not the money still to go.
STATEMENT_LATE_DAYS = 5


def leaving(conn: sqlite3.Connection, today: date, until: date,
            partner: Optional[bool] = None) -> List[Dict[str, Any]]:
    partner = _partner(partner)
    out: List[Dict[str, Any]] = []
    accounts = checking(conn, partner)
    checking_ids = {a["id"] for a in accounts}
    held = holds_pending(accounts)
    apart = privacy.StreamsApart(conn)
    for s in recurring.active(conn, "out"):
        if s["account_id"] not in checking_ids or s["status"] != "established":
            continue
        if s["kind"] == "card_payment":
            continue
        amount = s["average"] if s["variable"] else s["last_amount"]
        hidden = apart.hides(s)
        # Every charge before payday (a weekly bill twice in two weeks), and one a little late that has
        # not posted (rent due on the 1st, not there on the 2nd): it still leaves, today, while within
        # its window, as Left to spend keeps it (review, Nov 15, F12).
        due = date.fromisoformat(s["next_date"])
        late = recurring.window(s)
        still = recurring.still_due(conn, s, float(amount), held[s["account_id"]])
        while due < until:
            left = _money(still(due))
            if left > 0 and (due >= today or (today - due).days <= late):
                out.append({"date": max(due, today).isoformat(), "name": privacy.FALLBACK if hidden else s["name"],
                            "amount": left, "source": "recurring", "variable": bool(s["variable"]),
                            "id": s["id"], "private": hidden, "late": due < today})
            due = recurring._next(due, s["cadence"], recurring.stream_day(s))
    payers = {r[0] for r in conn.execute("SELECT id FROM accounts WHERE hidden = 0 AND " + db.LIVE)}
    for st in conn.execute(
            "SELECT s.*, a.name AS account_name, a.mask, a.owner, a.paid_from, a.paid_from_name, a." + db.HER_LOGINS +
            " AS hers FROM statements s JOIN accounts a ON a.id = s.account_id "
            "WHERE a.role = 'card' AND a.hidden = 0 AND a." + db.LIVE + " AND s.issued = (SELECT MAX(issued) FROM statements "
            "WHERE account_id = s.account_id)"):
        if not st["due"] or not st["balance"]:
            continue
        if not card_counts(st, checking_ids, payers, partner):
            continue
        due = date.fromisoformat(st["due"])
        # A statement due a few days ago and still unpaid leaves today (review, Nov 15, F12).
        if not (today - timedelta(days=STATEMENT_LATE_DAYS) <= due < until):
            continue
        left = _money(float(st["balance"]) - _paid_since(conn, st["account_id"], st["issued"]))
        if left <= 0:
            continue
        out.append({"date": max(due, today).isoformat(), "name": "{} statement".format(st["account_name"]),
                    "amount": left, "source": "statement", "account_id": st["account_id"]})
    out.sort(key=lambda x: (x["date"], -x["amount"]))
    return out


def compute(conn: sqlite3.Connection, today: Optional[date] = None) -> Dict[str, Any]:
    today = today or date.today()
    partner = access.is_partner()
    accounts = checking(conn, partner)
    lines = []
    total = 0.0
    statuses = {r[0]: r[1] for r in conn.execute("SELECT id, status FROM logins")}
    for a in accounts:
        bal = a["available"] if a["available"] is not None else a["current"]
        bal = float(bal or 0)
        total += bal
        lines.append({"name": a["name"], "mask": a["mask"], "amount": _money(bal), "joint": bool(a["joint"]),
                      "owner": a["owner"],
                      # Its last reading, when that is old: the figure starts from this balance.
                      "as_of": freshness.since(statuses.get(a["login_id"], ""), a["balance_at"], today)})
    pay = payday(conn, today, partner)
    until = date.fromisoformat(pay["date"])
    going = leaving(conn, today, until, partner)
    out_total = sum(x["amount"] for x in going)
    # Hers is her own: her checking, her paychecks, the cards it pays and her own cushion (2026-11-14).
    # His cushion and his yearly set-aside stay his (security review F6): neither is in her sum.
    keep = cushion(conn, partner)
    # Yearly bills, put aside as you go (insights.py; a setting, off at first).
    from apps.money import insights
    aside = None if partner else insights.set_aside_until(
        conn, today, until, [x["id"] for x in going if x["source"] == "recurring"])
    safe = total - out_total - keep - (aside["amount"] if aside else 0.0)

    # Day by day to payday, and the lowest day.
    balance = total
    days = []
    low = {"date": today.isoformat(), "balance": _money(total)}
    d = today
    while d <= until:
        balance = _money(balance - sum(x["amount"] for x in going if x["date"] == d.isoformat()))
        days.append({"date": d.isoformat(), "balance": balance})
        # Rounded each day, or float dust makes a later, equal day "lower".
        if balance < low["balance"]:
            low = {"date": d.isoformat(), "balance": _money(balance)}
        d += timedelta(days=1)
    short = _money(max(0.0, keep - low["balance"]))
    days_left = max(1, (until - today).days)
    return {
        "today": today.isoformat(),
        "whose": "partner" if partner else "me",
        "connected": bool(accounts),
        "checking": lines,
        "checking_total": _money(total),
        "payday": pay,
        "leaving": going,
        "leaving_total": _money(out_total),
        "cushion": _money(keep),
        "set_aside": aside,
        "safe": _money(safe),
        "per_day": _money(max(0.0, safe) / days_left),
        "days": days,
        "low": low,
        "short": short,
    }
