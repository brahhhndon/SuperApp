"""Split a purchase (roadmap X6): one charge as lines, each in its own
category, with an optional note and its own "Shared with the partner".

The model (migration 019): the purchase row is never changed by a split,
not even its category, and its lines live in `splits`. While it has lines,
**every category total reads the lines in its place**, through `LINES`: a
table of every purchase as the lines it counts as, the purchase itself
(`line` 0) when it isn't split. Its other columns are the purchase's own, so
a line is as private, as removed, as pending and on the same account as its
purchase, and nothing about a line can say more than its purchase says.

What reads `LINES` (each a category, a kind of category or "shared" sum):
Spending and its usual months, Bills, the category sheet (its year, types,
shops and purchases), the calendar, the Sankey, targets and rollover,
pace, the month review and its archive, a trip's categories, the room
the pace alert uses, With the partner's shared total, Activity's summary and its
category and shared filters, the CSV export (a row per line), and Ask
Money's tools. What deliberately doesn't: recurring detection (a charge is
one charge), Safe to spend, the forecast, cards and cash flow's money in
and out (they count money moving, which a split doesn't change), a shop's
sheet and Activity's list itself (one row per purchase, marked "Split").

Line notes never leave Money's own screens: a private purchase's are left
out there too (as its note is), and `LINES` has no note column, so no
query built on it can send one to Claude.

Spreading a charge over months (Copilot's 3, 6 or 12) is not here: a line
dated in another month would part Spending from cash flow, which the Sankey
promises never happens (views.flow), and move trips, pace and the calendar.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Dict, Iterable, List

from apps.money import store

# The purchase's own columns that every line carries. A query over LINES may
# read these, `amount`, `category`, `shared` and `line`; nothing else.
LINE_COLUMNS = ("id", "account_id", "date", "authorized_date", "kind", "removed", "pending", "private",
                "private_label", "merchant_key", "merchant_name", "name", "note", "partner_note", "guess", "looked_at",
                "category_source", "pfc_primary", "country", "own_name", "work", "work_trip_id",
                # Activity's search reads the bank's own words too (migration 023).
                "original_description")
_THEIRS = ", ".join("t." + c for c in LINE_COLUMNS)

# Every purchase as the lines it counts as. Use as `FROM {LINES} t`.
LINES = ("(SELECT {0}, t.amount, t.category, t.shared, 0 AS line FROM transactions t "
         "WHERE NOT EXISTS (SELECT 1 FROM splits s WHERE s.transaction_id = t.id) "
         "UNION ALL SELECT {0}, s.amount, s.category, s.shared, s.line FROM splits s "
         "JOIN transactions t ON t.id = s.transaction_id)").format(_THEIRS)

# "This purchase is split", for a SELECT over `transactions t`.
IS_SPLIT = "EXISTS (SELECT 1 FROM splits sp WHERE sp.transaction_id = t.id)"

MOST_LINES = 20
NOTE_MAX = 200
SPLITTABLE = ("spend", "refund")


def _cents(x: Any) -> float:
    return round(float(x), 2)


def raw(conn: sqlite3.Connection, tx_id: str) -> List[Dict[str, Any]]:
    """A purchase's lines as stored, in order; empty when it isn't split."""
    return [{"line": r["line"], "amount": _cents(r["amount"]), "category": r["category"], "note": r["note"],
             "shared": bool(r["shared"])}
            for r in conn.execute("SELECT line, amount, category, note, shared FROM splits "
                                  "WHERE transaction_id = ? ORDER BY line", (tx_id,))]


def is_split(conn: sqlite3.Connection, tx_id: str) -> bool:
    return conn.execute("SELECT 1 FROM splits WHERE transaction_id = ? LIMIT 1", (tx_id,)).fetchone() is not None


def shown(conn: sqlite3.Connection, row: Any) -> Dict[str, Any]:
    """The lines for the purchase sheet. A private purchase's lines show as
    it does, by its label: their notes are left out, as its own note is (P1)."""
    names = {r["id"]: r["name"] for r in conn.execute("SELECT id, name FROM categories")}
    private = bool(row["private"])
    lines = []
    for x in raw(conn, row["id"]):
        lines.append(dict(x, category_name=names.get(x["category"]), note=None if private else x["note"]))
    return {"id": row["id"], "amount": _cents(row["amount"]), "private": private, "split": bool(lines),
            "lines": lines}


def _clean(conn: sqlite3.Connection, row: Any, given: Iterable[Any]) -> List[Dict[str, Any]]:
    """The lines asked for, checked: two or more, each a positive amount
    (the purchase's direction is its sign), a category that exists, and
    adding up to the purchase to the cent. A line without a `note` keeps the
    note its place had: the sheet never has a private purchase's notes."""
    given = list(given or [])
    if not given:
        return []
    if len(given) < 2:
        raise ValueError("A split has two lines or more")
    if len(given) > MOST_LINES:
        raise ValueError("At most {} lines".format(MOST_LINES))
    total = _cents(row["amount"])
    sign = -1.0 if total < 0 else 1.0
    before = {x["line"]: x for x in raw(conn, row["id"])}
    known = {r[0] for r in conn.execute("SELECT id FROM categories")}
    out = []
    for n, g in enumerate(given, start=1):
        if not isinstance(g, dict):
            raise ValueError("Each line is an amount and a category")
        try:
            amount = _cents(abs(float(g.get("amount"))))
        except (TypeError, ValueError):
            raise ValueError("Line {} needs an amount".format(n)) from None
        if amount <= 0:
            raise ValueError("Line {} needs an amount above $0".format(n))
        category = g.get("category") or None
        if category is not None and category not in known:
            raise ValueError("no category {}".format(category))
        if "note" in g and g.get("note") is not None:
            note = str(g.get("note") or "").strip()[:NOTE_MAX]
        else:
            note = before.get(n, {}).get("note", "")
        out.append({"line": n, "amount": _cents(sign * amount), "category": category, "note": note,
                    "shared": bool(g.get("shared"))})
    left = _cents(total - sum(x["amount"] for x in out))
    if abs(left) >= 0.005:
        raise ValueError("The lines add up to ${:,.2f}; the purchase is ${:,.2f}".format(
            abs(sum(x["amount"] for x in out)), abs(total)))
    return out


def _write(conn: sqlite3.Connection, tx_id: str, lines: List[Dict[str, Any]]) -> None:
    conn.execute("DELETE FROM splits WHERE transaction_id = ?", (tx_id,))
    conn.executemany("INSERT INTO splits (transaction_id, line, amount, category, note, shared) "
                     "VALUES (?, ?, ?, ?, ?, ?)",
                     [(tx_id, x["line"], x["amount"], x["category"], x["note"], 1 if x["shared"] else 0)
                      for x in lines])


def set_lines(conn: sqlite3.Connection, tx_id: str, given: Iterable[Any]) -> Dict[str, Any]:
    """Split a purchase into `given` lines, or (none given) make it one
    purchase again. It counts as looked over, as a category you chose does.
    Returns the lines as the sheet shows them and `undo`, for undo()."""
    row = store.transaction(conn, tx_id)
    if row is None:
        raise LookupError("no transaction {}".format(tx_id))
    lines = list(given or [])
    if lines and row["kind"] not in SPLITTABLE:
        raise ValueError("Only a purchase or a refund can be split")
    if lines and abs(float(row["amount"] or 0)) < 0.02:
        raise ValueError("Too small to split")
    before = raw(conn, tx_id)
    after = _clean(conn, row, lines)
    if not before and not after:
        raise ValueError("It isn't split")
    _write(conn, tx_id, after)
    now = store.now()
    looked = None
    if after and row["looked_at"] is None:
        conn.execute("UPDATE transactions SET looked_at = ?, guess = 0 WHERE id = ?", (now, tx_id))
        looked = {"guess": row["guess"], "stamp": now}
    record = {"id": tx_id, "before": before, "after": after, "looked": looked}
    cur = conn.execute("INSERT INTO undo_batches (kind, made_at, rows, count, who) VALUES ('split', ?, ?, 1, ?)",
                       (now, json.dumps([record]), store.who()))
    return dict(shown(conn, store.transaction(conn, tx_id)), undo=int(cur.lastrowid))


def undo_rows(conn: sqlite3.Connection, rows: List[Dict[str, Any]]) -> int:
    """Put a split back as it was: the lines before (none: the purchase as
    one again), unless they have been changed since, and "looked over" off
    again if the split was what set it."""
    n = 0
    for r in rows:
        if raw(conn, r["id"]) != r["after"]:
            continue
        _write(conn, r["id"], r["before"])
        looked = r.get("looked")
        if looked:
            conn.execute("UPDATE transactions SET looked_at = NULL, guess = ? WHERE id = ? AND looked_at = ?",
                         (looked["guess"], r["id"], looked["stamp"]))
        n += 1
    return n


def fit(conn: sqlite3.Connection, tx_id: str) -> bool:
    """When the bank changes a split purchase's amount (a tip added as it
    posts), its lines keep their shares of it, to the cent: each scaled, the
    last taking what rounding leaves. Returns whether anything changed."""
    lines = raw(conn, tx_id)
    if not lines:
        return False
    row = conn.execute("SELECT amount FROM transactions WHERE id = ?", (tx_id,)).fetchone()
    total = _cents(row["amount"])
    was = _cents(sum(x["amount"] for x in lines))
    if abs(total - was) < 0.005:
        return False
    if abs(was) < 0.005 or abs(total) < 0.005:
        conn.execute("DELETE FROM splits WHERE transaction_id = ?", (tx_id,))
        return True
    for x in lines[:-1]:
        x["amount"] = _cents(x["amount"] * total / was)
    lines[-1]["amount"] = _cents(total - sum(x["amount"] for x in lines[:-1]))
    _write(conn, tx_id, lines)
    return True


def carry(conn: sqlite3.Connection, pending_id: str, posted_id: str) -> None:
    """A pending charge's lines go with it when it posts (store.inherit), fit
    to the posted amount."""
    if not is_split(conn, pending_id) or is_split(conn, posted_id):
        return
    conn.execute("UPDATE splits SET transaction_id = ? WHERE transaction_id = ?", (posted_id, pending_id))
    fit(conn, posted_id)

