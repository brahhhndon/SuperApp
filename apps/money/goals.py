"""Goals and money set aside (roadmap X10; Copilot's and Monarch's goals).

A goal is a target amount with an optional date, funded one of two ways:

  * **A linked account**: a savings (or investment) account's balance is
    what the goal has. Read only, as all of Money is: linking moves nothing,
    and the balance is whatever the bank last said. One account funds one
    goal, so no dollar counts toward two.
  * **Amounts you note**: "I put $200 aside", or a negative amount when
    some came back out. Each note can be undone.

What it says, from the server's arithmetic only:

  * **Progress**: what it has against the target, as a share.
  * **A month**: with a date, what is left to go spread over the months
    until then (days / 30.44, at least one), so it reads "$340 a month".
  * **On track**: at or above the straight line from where the plan began
    (when the goal was made, or its target, date or funding last changed)
    to the target on its date. Behind says by how much. A goal without a
    date has no line to be on: it says what is left to go. One past its date
    says so; one that has reached its target says that, whatever its date.

**Each person's own** (the owner, 2026-11-14: "Give her her own"; migration
038): a goal is his (`owner = 'me'`) or the partner's (`'partner'`), and each
sees, makes and changes only their own. His goals link his or joint savings,
never hers; hers link her own or joint savings, never his. One account still
funds one goal, whoever's. Goals are each person's own words: the app shows
them, and nothing here is sent to Claude.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from typing import Any, Dict, List, Optional

from apps.money import db, freshness
from core import access

NAME_MOST = 80
TARGET_MOST = 100_000_000
MONTH_DAYS = 30.437
ROLES = ("savings", "investment")
# A dollar's slack before a goal reads as behind its line.
SLACK = 1.0


def _money(x: float) -> float:
    return round(x + 0.0, 2)


def mine() -> str:
    """Whose goals the asker keeps: `partner` for her, `me` otherwise."""
    return "partner" if access.is_partner() else "me"


def _accounts_for(owner: str) -> str:
    """Accounts a goal of `owner`'s may read, written after "a.": his or joint for him, hers or joint for her."""
    return "owner IN ('partner', 'both')" if owner == "partner" else db.HIS


def _read_at(account: Any) -> Optional[str]:
    """When its balance was read, for whoever is told (freshness.dated)."""
    return account["balance_at"] if freshness.dated(account["login_owner"]) else None


def linkable(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    """Accounts the asker's goal can be funded by: savings and investment
    accounts that are theirs or joint, shown and still connected, and which of
    their goals (if any) each already funds. `taken` says one funds a goal of
    the other person's, without saying which."""
    owner = mine()
    rows = conn.execute(
        "SELECT a.id, a.name, a.mask, a.role, a.owner, a.current, a.balance_at, "
        "(SELECT l.owner FROM logins l WHERE l.id = a.login_id) AS login_owner, "
        "(SELECT g.id FROM goals g WHERE g.account_id = a.id AND g.removed = 0 AND g.owner = ?) AS goal_id, "
        "EXISTS (SELECT 1 FROM goals g WHERE g.account_id = a.id AND g.removed = 0 AND g.owner != ?) AS taken "
        "FROM accounts a WHERE a.hidden = 0 AND a." + db.LIVE + " AND a." + _accounts_for(owner) +
        " AND a.role IN ('savings', 'investment') ORDER BY a.role, a.name", (owner, owner)).fetchall()
    return [{"id": r["id"], "name": r["name"], "mask": r["mask"], "role": r["role"], "owner": r["owner"],
             "balance": _money(float(r["current"] or 0)), "balance_at": _read_at(r), "goal_id": r["goal_id"],
             "taken": bool(r["taken"])}
            for r in rows]


def _noted(conn: sqlite3.Connection, goal_id: int) -> float:
    return float(conn.execute("SELECT COALESCE(SUM(amount), 0) FROM goal_amounts WHERE goal_id = ?",
                              (goal_id,)).fetchone()[0] or 0)


def _linked(conn: sqlite3.Connection, account_id: str) -> Optional[sqlite3.Row]:
    return conn.execute("SELECT id, name, mask, owner, role, hidden, current, balance_at, " + db.LIVE + " AS live, "
                        "(SELECT l.owner FROM logins l WHERE l.id = login_id) AS login_owner "
                        "FROM accounts WHERE id = ?", (account_id,)).fetchone()


def _funded(conn: sqlite3.Connection, account_id: Optional[str], goal_id: Optional[int],
            owner: Optional[str] = None) -> float:
    """What a goal has: its account's balance while that still funds it
    (`_why_not`), else the amounts noted."""
    if account_id:
        row = _linked(conn, account_id)
        return float(row["current"] or 0) if _why_not(row, owner or mine()) is None else 0.0
    return _noted(conn, goal_id) if goal_id is not None else 0.0


def _row(conn: sqlite3.Connection, goal_id: int) -> sqlite3.Row:
    """One of the asker's own goals: another person's is not found, as if it were not there."""
    row = conn.execute("SELECT * FROM goals WHERE id = ? AND removed = 0 AND owner = ?", (goal_id, mine())).fetchone()
    if row is None:
        raise LookupError("no goal {}".format(goal_id))
    return row


def _why_not(a: Optional[sqlite3.Row], owner: str = "me") -> Optional[str]:
    """Why a goal's linked account no longer funds it, or None while it does:
    the same accounts `linkable` offers the goal's owner. His goal says
    `partner` for an account that is hers now, hers says `owner` for his."""
    if a is None:
        return "removed"
    if not a["live"]:
        return "disconnected"
    if owner != "partner" and a["owner"] == "partner":
        return "partner"
    if owner == "partner" and a["owner"] == "me":
        return "owner"
    if a["hidden"]:
        return "hidden"
    return None


def view(conn: sqlite3.Connection, g: Any, today: date) -> Dict[str, Any]:
    """One goal as the screens show it: what it has, and where it stands.

    A linked account that is now the partner's, hidden or disconnected no
    longer funds it (her savings are hers; a hidden account is out of every
    total): the goal reads as unlinked, says why (`unlinked`), and its
    balance isn't counted. The link is kept, so showing the account again
    brings it back, and an edit of its name alone leaves it be."""
    target = float(g["target"])
    account = None
    unlinked = None
    if g["account_id"]:
        a = _linked(conn, g["account_id"])
        why = _why_not(a, g["owner"])
        if why is None:
            account = {"id": a["id"], "name": a["name"], "mask": a["mask"], "owner": a["owner"], "role": a["role"],
                       "balance_at": _read_at(a)}
        else:
            unlinked = {"id": g["account_id"], "why": why}
    has = _funded(conn, g["account_id"], g["id"], g["owner"])
    to_go = _money(max(0.0, target - has))
    out: Dict[str, Any] = {
        "id": g["id"], "name": g["name"], "target": _money(target), "due": g["due"], "account": account,
        "unlinked": unlinked,
        "has": _money(has), "to_go": to_go, "progress": round(min(1.0, max(0.0, has / target)), 4),
        "monthly": None, "months_left": None, "behind_by": None, "ahead_by": None,
        "amounts": [] if g["account_id"] else [
            {"id": r["id"], "day": r["day"], "amount": _money(r["amount"])} for r in conn.execute(
                "SELECT id, day, amount FROM goal_amounts WHERE goal_id = ? ORDER BY day DESC, id DESC", (g["id"],))],
    }
    if has >= target:
        out["state"] = "reached"
        return out
    if not g["due"]:
        out["state"] = "no_date"
        return out
    due = date.fromisoformat(g["due"])
    days = (due - today).days
    if days <= 0:
        out["state"] = "past"
        return out
    months = max(1.0, days / MONTH_DAYS)
    out["months_left"] = round(days / MONTH_DAYS, 1)
    out["monthly"] = _money(to_go / months)
    start_day = date.fromisoformat(g["plan_from"])
    span = (due - start_day).days
    start = float(g["plan_start"])
    gone = min(span, max(0, (today - start_day).days))
    expected = target if span <= 0 else start + (target - start) * gone / span
    if has + SLACK >= expected:
        out["state"] = "on_track"
        out["ahead_by"] = _money(max(0.0, has - expected))
    else:
        out["state"] = "behind"
        out["behind_by"] = _money(expected - has)
    return out


def every(conn: sqlite3.Connection, today: date) -> Dict[str, Any]:
    items = [view(conn, g, today) for g in conn.execute(
        "SELECT * FROM goals WHERE removed = 0 AND owner = ? ORDER BY sort, id", (mine(),))]
    return {"items": items, "accounts": linkable(conn),
            "on_track": sum(1 for g in items if g["state"] in ("on_track", "reached")),
            "dated": sum(1 for g in items if g["state"] in ("on_track", "behind", "reached", "past") and g["due"])}


# ── Changes ──────────────────────────────────────────────────────────────────

def _name(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("name must be text")
    name = " ".join(value.split())
    if not 1 <= len(name) <= NAME_MOST or not name.isprintable():
        raise ValueError("name must be 1 to {} characters".format(NAME_MOST))
    return name


def _amount(value: Any, what: str) -> float:
    if isinstance(value, bool):
        raise ValueError("{} must be a number".format(what))
    try:
        x = round(float(value), 2)
    except (TypeError, ValueError):
        raise ValueError("{} must be a number".format(what))
    if x != x or abs(x) > TARGET_MOST:
        raise ValueError("{} is out of range".format(what))
    return x


def _target(value: Any) -> float:
    x = _amount(value, "target")
    if x <= 0:
        raise ValueError("target must be more than 0")
    return x


def _due(value: Any) -> Optional[str]:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value)).isoformat()
    except ValueError:
        raise ValueError("due must be a date like 2027-06-01")


def _account(conn: sqlite3.Connection, value: Any, goal_id: Optional[int]) -> Optional[str]:
    if value in (None, ""):
        return None
    found = next((a for a in linkable(conn) if a["id"] == value), None)
    if found is None:
        raise ValueError("that account can't fund a goal: a savings or investment account of yours or joint")
    if (found["goal_id"] is not None and found["goal_id"] != goal_id) or found["taken"]:
        raise ValueError("that account already funds another goal")
    return str(value)


def create(conn: sqlite3.Connection, body: Dict[str, Any], today: date) -> Dict[str, Any]:
    name, target, due = _name(body.get("name")), _target(body.get("target")), _due(body.get("due"))
    account = _account(conn, body.get("account_id"), None)
    start = _amount(body.get("saved") or 0, "saved") if not account else 0.0
    owner = mine()
    sort = conn.execute("SELECT COALESCE(MAX(sort), 0) + 1 FROM goals WHERE owner = ?", (owner,)).fetchone()[0]
    goal_id = conn.execute(
        "INSERT INTO goals (name, target, due, account_id, plan_from, plan_start, sort, owner) VALUES (?,?,?,?,?,?,?,?)",
        (name, target, due, account, today.isoformat(), 0.0, sort, owner)).lastrowid
    if start:
        conn.execute("INSERT INTO goal_amounts (goal_id, day, amount) VALUES (?,?,?)", (goal_id, today.isoformat(), start))
    # The plan starts from what it has today: the account's balance, or what you said you had.
    conn.execute("UPDATE goals SET plan_start = ? WHERE id = ?", (_funded(conn, account, goal_id), goal_id))
    return view(conn, _row(conn, goal_id), today)


FIELDS = ("name", "target", "due", "account_id", "plan_from", "plan_start")


def edit(conn: sqlite3.Connection, goal_id: int, body: Dict[str, Any], today: date) -> Dict[str, Any]:
    """Change a goal's name, target, date or funding. A change to the last
    three starts its plan again from today. Returns the goal and `undo`,
    its fields before, for undo()."""
    g = _row(conn, goal_id)
    before = {f: g[f] for f in FIELDS}
    new = dict(before)
    if "name" in body:
        new["name"] = _name(body["name"])
    if "target" in body:
        new["target"] = _target(body["target"])
    if "due" in body:
        new["due"] = _due(body["due"])
    # Checked only when it changes: a name-only edit of a goal whose account
    # is hidden now, or the partner's, keeps the link as it is (review, Nov 8).
    if "account_id" in body and (body["account_id"] or None) != before["account_id"]:
        new["account_id"] = _account(conn, body["account_id"], goal_id)
    if any(new[f] != before[f] for f in ("target", "due", "account_id")):
        new["plan_from"] = today.isoformat()
        new["plan_start"] = _funded(conn, new["account_id"], goal_id)
    _write(conn, goal_id, new)
    return {"goal": view(conn, _row(conn, goal_id), today), "undo": before}


def _write(conn: sqlite3.Connection, goal_id: int, fields: Dict[str, Any]) -> None:
    conn.execute("UPDATE goals SET name = ?, target = ?, due = ?, account_id = ?, plan_from = ?, plan_start = ? "
                 "WHERE id = ?", tuple(fields[f] for f in FIELDS) + (goal_id,))


def undo(conn: sqlite3.Connection, goal_id: int, before: Any, today: date) -> Dict[str, Any]:
    """Put back the fields an edit returned, checked as an edit checks them."""
    g = _row(conn, goal_id)
    if not isinstance(before, dict) or set(before) != set(FIELDS):
        raise ValueError("undo needs the goal's fields from before")
    same = (before["account_id"] or None) == g["account_id"]
    fields = {"name": _name(before["name"]), "target": _target(before["target"]), "due": _due(before["due"]),
              "account_id": g["account_id"] if same else _account(conn, before["account_id"], goal_id),
              "plan_from": _due(before["plan_from"]) or today.isoformat(),
              "plan_start": _amount(before["plan_start"], "plan_start")}
    _write(conn, goal_id, fields)
    return view(conn, _row(conn, goal_id), today)


def remove(conn: sqlite3.Connection, goal_id: int) -> None:
    """Off the list, kept for Undo. Its account is free to fund another."""
    _row(conn, goal_id)
    conn.execute("UPDATE goals SET removed = 1 WHERE id = ? AND owner = ?", (goal_id, mine()))


def restore(conn: sqlite3.Connection, goal_id: int, today: date) -> Dict[str, Any]:
    g = conn.execute("SELECT * FROM goals WHERE id = ? AND removed = 1 AND owner = ?", (goal_id, mine())).fetchone()
    if g is None:
        raise LookupError("no removed goal {}".format(goal_id))
    if g["account_id"] and conn.execute("SELECT 1 FROM goals WHERE account_id = ? AND removed = 0 AND id != ?",
                                        (g["account_id"], goal_id)).fetchone():
        raise ValueError("its account funds another goal now")
    conn.execute("UPDATE goals SET removed = 0 WHERE id = ? AND owner = ?", (goal_id, mine()))
    return view(conn, _row(conn, goal_id), today)


def note(conn: sqlite3.Connection, goal_id: int, amount: Any, day: Any, today: date) -> Dict[str, Any]:
    """An amount you put aside (negative: took back) for a goal you fund
    yourself. A goal funded by an account reads its balance instead."""
    g = _row(conn, goal_id)
    if g["account_id"]:
        raise ValueError("this goal is funded by its account's balance")
    x = _amount(amount, "amount")
    if x == 0:
        raise ValueError("amount must not be 0")
    when = _due(day) or today.isoformat()
    entry = conn.execute("INSERT INTO goal_amounts (goal_id, day, amount) VALUES (?,?,?)",
                         (goal_id, when, x)).lastrowid
    return {"goal": view(conn, g, today), "amount_id": entry}


def unnote(conn: sqlite3.Connection, goal_id: int, amount_id: int, today: date) -> Dict[str, Any]:
    g = _row(conn, goal_id)
    if conn.execute("DELETE FROM goal_amounts WHERE id = ? AND goal_id = ?", (amount_id, goal_id)).rowcount == 0:
        raise LookupError("no amount {} on goal {}".format(amount_id, goal_id))
    return view(conn, g, today)
