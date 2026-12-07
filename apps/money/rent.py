"""Rent shared with the partner (the owner, 2026-11-11: he pays the partner half
of the rent by Venmo and she sends the full amount to the landlord, so Money
must not show her paying all of the rent on her own, even though the full rent
comes out of her account).

Two kinds of line carry one rent:

  * the **landlord payment**: a purchase in Rent on an account that is the
    partner's (her checking, or a card her account pays: views.PAYER). It is the
    whole rent, and it counts once;
  * his **reimbursements**: purchases in Rent that are payments to a person (his
    Venmo account's lines naming the payee, a Zelle line from his bank, a bank
    line naming only the app: recurring.person's own test) on an account that
    is not hers. These are his half, sent to her.

Without her account there is no landlord payment to see, and his half is simply
his (what Who paid always did). With it, left alone the two would read as two
rents ($5,000 and $2,500 for a $5,000 rent), and as hers alone. So each
landlord payment is its month's **event**, and a reimbursement within a few days
of it (before: the rent is often sent the day before the first; after: a late
one) belongs to it. For an event:

    his share  = what he reimbursed
    hers       = the landlord payment less his share (never below nothing)
    counted    = the landlord payment (a reimbursement above it is all still his)

His reimbursement lines stop counting as a second rent wherever rent is added up
for the household, and their dollars move to the event's month. A reimbursement
with no event near it (before her account was connected, or while it is not) is
nothing special: his rent, as it was. Nothing here writes a line or changes a
kind: it is read fresh from the lines each time, so it can't go stale, and
unconnecting her account puts everything back as it was.

Counts and lists are untouched (a purchase is listed under whoever's account it
is on, views.PAYER), so Who paid's "See them" shows the same lines as before;
only the dollars shift between the two shares.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from apps.money import db, splits, store

# A reimbursement belongs to the landlord payment it is this close to: rent is
# often sent the day before it is due (Aug 31 for Sept 1) and sometimes a few
# days late. Less than half a month, so two months' windows never overlap.
BEFORE_DAYS = 10
AFTER_DAYS = 10
# Landlord payments this close together, in one calendar month, are one rent.
CLUSTER_DAYS = 10

# Whose a purchase is: the one definition views.PAYER uses too (db.PAYER).
_PAYER = db.PAYER


def _rent_categories(conn: sqlite3.Connection) -> List[str]:
    return [r[0] for r in conn.execute("SELECT id FROM categories WHERE id = 'rent' OR parent = 'rent'")]


def _lines(conn: sqlite3.Connection, first: date, last: date) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """(landlord payments, his reimbursements) with a date between `first` and `last`.

    The same purchases every total counts: a hidden account or a removed login is counted
    there, so it is counted here (the rule once skipped them, and hiding her account brought
    the double rent back). A purchase is read by its lines: a landlord payment counts its rent
    lines; one of his reimbursements counts only when EVERY line of it is rent, so a split
    purchase that is part utilities is never matched and never half taken off (`other_lines`)."""
    cats = _rent_categories(conn)
    if not cats:
        return [], []
    marks = ",".join("?" * len(cats))
    # To her, a private purchase is in no category (privacy.show): one of his filed under Rent is no
    # rent of hers to match or count, or Who paid would say what it was filed under (Neon review,
    # Nov 22, #22).
    from core import access
    hidden = " AND t.private = 0" if access.is_partner() else ""
    rows = conn.execute(
        "SELECT t.id, t.date, SUM(CASE WHEN t.category IN (" + marks + ") THEN t.amount ELSE 0 END) AS amount, "
        "SUM(CASE WHEN t.category IN (" + marks + ") THEN 0 ELSE 1 END) AS other_lines, "
        "t.name, t.merchant_name, t.account_id, a.owner AS account_owner, " + _PAYER + " AS payer "
        "FROM " + splits.LINES + " t JOIN accounts a ON a.id = t.account_id "
        "WHERE t.removed = 0 AND t.kind = 'spend' AND t.date BETWEEN ? AND ?" + hidden + " "
        "GROUP BY t.id HAVING SUM(CASE WHEN t.category IN (" + marks + ") THEN 1 ELSE 0 END) > 0 "
        "ORDER BY t.date, t.id",
        cats + cats + [first.isoformat(), last.isoformat()] + cats).fetchall()
    apps = store.app_accounts(conn)
    landlord, his = [], []
    for r in rows:
        line = dict(r)
        line["amount"] = float(line["amount"])
        if line["payer"] == "partner":
            landlord.append(line)
        elif line["other_lines"] == 0 and (
                line["account_id"] in apps or store.p2p(line) is not None or store.app_only(line) is not None):
            his.append(line)
    return landlord, his


def _clusters(landlord: List[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
    """Her landlord payments grouped into rents: lines in the same calendar month and within
    CLUSTER_DAYS of each other are one rent. A rent paid early (Aug 31 for September) is its own
    rent beside August's, which is why this is not 'one event per calendar month'."""
    out: List[List[Dict[str, Any]]] = []
    for line in sorted(landlord, key=lambda r: (r["date"], r["id"])):
        if out:
            prev = out[-1][-1]
            if (prev["date"][:7] == line["date"][:7]
                    and (date.fromisoformat(line["date"]) - date.fromisoformat(prev["date"])).days <= CLUSTER_DAYS):
                out[-1].append(line)
                continue
        out.append([line])
    return out


def events(conn: sqlite3.Connection, first: date, last: date) -> List[Dict[str, Any]]:
    """Each rent her account paid, with the reimbursements that belong to it, for every rent
    whose first payment is dated between `first` and `last`.

    {month, date, landlord (the sum), count, ids, reimbursed (the sum of his lines that belong
    to it), his (his share), hers (hers), lines: [his lines]}

    A reimbursement belongs to the rent whose payment it is nearest, within BEFORE_DAYS before
    to AFTER_DAYS after. His credit is capped at the landlord payment: lines are taken nearest
    first while they fit, and one that would take it past what the landlord was paid is not a
    reimbursement of this rent, so it stays an ordinary payment of his (counted as it was)."""
    reach_first, reach_last = first - timedelta(days=BEFORE_DAYS), last + timedelta(days=AFTER_DAYS)
    landlord, his = _lines(conn, reach_first, reach_last)
    clusters = _clusters(landlord)
    all_events = []
    for lines in clusters:
        all_events.append({"month": lines[0]["date"][:7], "date": lines[0]["date"],
                           "landlord": round(sum(x["amount"] for x in lines), 2), "count": len(lines),
                           "ids": [x["id"] for x in lines], "lines": [], "_dates": [x["date"] for x in lines]})
    nearest: Dict[str, Tuple[int, int, Dict[str, Any]]] = {}
    for line in his:
        day = date.fromisoformat(line["date"])
        for ei, e in enumerate(all_events):
            gaps = [(day - date.fromisoformat(d)).days for d in e["_dates"]]
            valid = [g for g in gaps if -BEFORE_DAYS <= g <= AFTER_DAYS]
            if not valid:
                continue
            gap = min(abs(g) for g in valid)
            if line["id"] not in nearest or (gap, ei) < nearest[line["id"]][:2]:
                nearest[line["id"]] = (gap, ei, line)
    claimed: Dict[int, List[Tuple[int, Dict[str, Any]]]] = {}
    for gap, ei, line in nearest.values():
        claimed.setdefault(ei, []).append((gap, line))
    for ei, got in claimed.items():
        e = all_events[ei]
        room = e["landlord"]
        for gap, line in sorted(got, key=lambda g: (g[0], g[1]["date"], g[1]["id"])):
            if line["amount"] <= room + 0.005:
                e["lines"].append(line)
                room -= line["amount"]
    out = [e for e in all_events if first.isoformat() <= e["date"] <= last.isoformat()]
    for e in out:
        e.pop("_dates", None)
        e["reimbursed"] = round(sum(x["amount"] for x in e["lines"]), 2)
        e["his"] = e["reimbursed"]
        e["hers"] = round(max(0.0, e["landlord"] - e["reimbursed"]), 2)
    return out


def matched(conn: sqlite3.Connection, first: date, last: date) -> List[Dict[str, Any]]:
    """His reimbursement lines dated between `first` and `last` that belong to a
    landlord payment (in any month: one dated Aug 31 belongs to Sept 1's rent).

    `events` lists a rent by its first payment, and a rent paid in parts can start up to a
    month before the part a line is near (Oct 20 and Oct 28, his half Nov 5): reach back to
    the start of that month, or November counts Oct's half again (Neon review, finding 17)."""
    reach_first = (first - timedelta(days=AFTER_DAYS)).replace(day=1)
    reach_last = last + timedelta(days=BEFORE_DAYS)
    out = []
    for e in events(conn, reach_first, reach_last):
        for line in e["lines"]:
            if first.isoformat() <= line["date"] <= last.isoformat():
                out.append({**line, "event_month": e["month"]})
    return out


def owner_shift(conn: sqlite3.Connection, first: date, last: date) -> Dict[str, Dict[str, float]]:
    """What to add to each owner's `spent` and `bills` in Who paid for a period
    so that its rent counts once: his reimbursements stop counting where they
    were paid, and the event's month counts his share for him and takes it
    off hers. {owner: {spent, bills}}; rent is a bill, so both move together."""
    shift: Dict[str, Dict[str, float]] = {o: {"spent": 0.0, "bills": 0.0} for o in db.OWNERS}

    def add(owner: str, amount: float) -> None:
        if owner in shift:
            shift[owner]["spent"] += amount
            shift[owner]["bills"] += amount

    for line in matched(conn, first, last):
        add(line["payer"], -line["amount"])
    for e in events(conn, first, last):
        for line in e["lines"]:
            add(line["payer"], line["amount"])
        add("partner", -min(e["reimbursed"], e["landlord"]))
    return {o: {k: round(v, 2) for k, v in d.items()} for o, d in shift.items()}


def event_shift(conn: sqlite3.Connection, first: date, last: date) -> Dict[str, float]:
    """The part of `owner_shift` that is the events' own: his share counted for him in
    the event's month and taken off hers, {owner: dollars}. For a scope that already
    leaves his reimbursement lines out (rent.exclusion: Bills' card), where the
    removal half of `owner_shift` is done by the scope."""
    shift = {o: 0.0 for o in db.OWNERS}
    for e in events(conn, first, last):
        for line in e["lines"]:
            if line["payer"] in shift:
                shift[line["payer"]] += line["amount"]
        shift["partner"] -= min(e["reimbursed"], e["landlord"])
    return {o: round(v, 2) for o, v in shift.items()}


def summary(conn: sqlite3.Connection, first: date, last: date) -> Dict[str, Any]:
    """What Who paid says about rent for a period, so it can say it plainly:
    `events` (rents the partner's account paid), `landlord` (their total), `his` and
    `hers` (the two shares of it), and `alone`: his payments to a person for rent
    that no landlord payment accounts for (the partner's account not connected,
    or not for that month), which count as his own. All zero is nothing to say."""
    evs = events(conn, first, last)
    taken = {x["id"] for x in matched(conn, first, last)}
    alone_lines = [l for l in _lines(conn, first, last)[1] if l["id"] not in taken]
    return {"events": len(evs), "landlord": round(sum(e["landlord"] for e in evs), 2),
            "his": round(sum(min(e["his"], e["landlord"]) for e in evs), 2),
            "hers": round(sum(e["hers"] for e in evs), 2),
            "alone": round(sum(l["amount"] for l in alone_lines), 2), "alone_count": len(alone_lines)}


def excluded_ids(conn: sqlite3.Connection, first: date, last: date) -> List[str]:
    """The ids of his reimbursement lines that are not a second rent: leave them out of
    anything that adds the household's rent up (Bills, Cash flow), which already has
    the landlord payment."""
    return [l["id"] for l in matched(conn, first, last)]


def exclusion(conn: sqlite3.Connection, first: date, last: date, column: str = "t.id") -> Tuple[str, List[str]]:
    """SQL (` AND t.id NOT IN (...)`) and its arguments to leave those lines out; empty
    when there are none, which is every month before the partner's account is connected."""
    ids = excluded_ids(conn, first, last)
    if not ids:
        return "", []
    return " AND {} NOT IN ({})".format(column, ",".join("?" * len(ids))), ids
