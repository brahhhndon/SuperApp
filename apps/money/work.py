"""Work expenses (the owner, 2026-11-12: "often my charges are related to work
trips that I can expense ... flag charges as being work expenses: they should
still show as coming from my account, but should be calculated differently").

A work expense is an ordinary purchase on his account with `transactions.work`
set. PAYER and Who paid never read the flag: it is still his account's money.
What changes is how Money adds it up: Spending's own totals, categories, usual
months, targets, shops, calendar and Where it went leave work-flagged purchases
out unless asked (`db.WORK_OK`, `include_work()`), because they are not his
personal spending, while accounts, balances, Safe to spend and the forecast
still read the money that really left. Work expenses has its own totals, and
`owed` says what is still to come back to him.

The flag lives on a purchase; `work_trip_id` says which trip it belongs to (NULL:
flagged and not yet on one). Everything here is reversible through `work_batches`
(its own Undo log, so the shared undo table's list of kinds is untouched).

Three ways to flag, all by the owner's tap and never by a guess:
  * by hand, one or many (`flag`);
  * by shop, 'always work', with a preview of the past ones before they move
    (`add_rule`, `rule_preview`, `apply_rule`);
  * by trip: `suggest` scores the purchases around a trip's dates and place and
    says WHY each matched; the owner ticks what is a work expense (`flag`).

Work trips are found from calendar events by `trips_from_events`, which is
conservative and only ever SUGGESTS: the owner confirms each (`create_trip`).
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from core import access

from apps.money import db, privacy, store

STATUSES = ("open", "submitted", "reimbursed")
SOURCES = ("manual", "calendar", "suggested")
MOST = 500                       # purchases changed in one tap, like batch.MOST

# ── Merchant category codes that travel buys ──────────────────────────────────
# (visa/mastercard MCC ranges, as Plaid passes them in `merchant_category_code`)
AIRLINE = "airline"
LODGING = "lodging"
CAR = "car rental"
GROUND = "ground transport"
MEALS = "restaurant"
AIRPORT = "airport vendor"


def mcc_kind(mcc: Any) -> Optional[str]:
    try:
        n = int(str(mcc).strip())
    except (TypeError, ValueError):
        return None
    if 3000 <= n <= 3299 or n in (4511, 4582, 4722):
        return AIRLINE
    if 3500 <= n <= 3999 or n in (7011, 7012, 7032, 7033):
        return LODGING
    if 3351 <= n <= 3441 or n in (7512, 7513, 7519):
        return CAR
    if n in (4111, 4112, 4121, 4131, 4784, 4789, 7523):
        return GROUND
    if n in (5812, 5813, 5814):
        return MEALS
    if n in (5994, 5993, 5947, 5942, 5943) and False:     # a news stand is not a signal on its own
        return AIRPORT
    return None


# Reasons that earn the most: travel itself. A meal is weaker: it needs the place.
_WEIGHT = {AIRLINE: 3, LODGING: 3, CAR: 3, GROUND: 2, MEALS: 1, AIRPORT: 1}


# ── Flagging, with Undo ───────────────────────────────────────────────────────

def _record(conn: sqlite3.Connection, kind: str, rows: List[Any]) -> int:
    cur = conn.execute("INSERT INTO work_batches (kind, made_at, rows, count) VALUES (?, ?, ?, ?)",
                       (kind, store.now(), json.dumps(rows), len(rows)))
    return int(cur.lastrowid)


def _ids(ids: Iterable[Any]) -> List[str]:
    out = [str(i) for i in ids if i not in (None, "")]
    if len(out) > MOST:
        raise ValueError("More than {:,} at once. Narrow it first.".format(MOST))
    return out


def _purchases(conn: sqlite3.Connection, ids: List[str]) -> List[sqlite3.Row]:
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    return conn.execute("SELECT id, work, work_trip_id, kind, private FROM transactions WHERE removed = 0 "
                        "AND kind IN ('spend', 'refund') AND id IN (%s)" % marks, ids).fetchall()


def flag(conn: sqlite3.Connection, ids: Iterable[Any], on: bool = True,
         trip_id: Optional[int] = None) -> Dict[str, Any]:
    """Flag (or unflag) purchases as work expenses, optionally on a trip. Anything
    already as asked is left. Undo puts every one back as it was."""
    if on and trip_id is not None:
        _trip(conn, trip_id)
    rows = _purchases(conn, _ids(ids))
    before, changed = [], 0
    for r in rows:
        want_trip = trip_id if on else None
        if int(r["work"]) == (1 if on else 0) and (not on or trip_id is None or r["work_trip_id"] == trip_id):
            continue
        before.append({"id": r["id"], "work": int(r["work"]), "work_trip_id": r["work_trip_id"]})
        new_trip = want_trip if (on and trip_id is not None) else (r["work_trip_id"] if on else None)
        conn.execute("UPDATE transactions SET work = ?, work_trip_id = ?, updated_at = ? WHERE id = ?",
                     (1 if on else 0, new_trip, store.now(), r["id"]))
        changed += 1
    return {"changed": changed, "skipped": len(rows) - changed, "unknown": len(set(_ids(ids))) - len(rows),
            "undo": _record(conn, "flag", before)}


def attach(conn: sqlite3.Connection, ids: Iterable[Any], trip_id: Optional[int]) -> Dict[str, Any]:
    """Put already-flagged work expenses on a trip (None: off any trip, still work)."""
    if trip_id is not None:
        _trip(conn, trip_id)
    rows = [r for r in _purchases(conn, _ids(ids)) if int(r["work"]) == 1 and r["work_trip_id"] != trip_id]
    before = [{"id": r["id"], "work": 1, "work_trip_id": r["work_trip_id"]} for r in rows]
    for r in rows:
        conn.execute("UPDATE transactions SET work_trip_id = ?, updated_at = ? WHERE id = ?",
                     (trip_id, store.now(), r["id"]))
    return {"changed": len(rows), "undo": _record(conn, "flag", before)}


# ── Trips ─────────────────────────────────────────────────────────────────────

def _day(value: Any, what: str) -> str:
    try:
        return date.fromisoformat(str(value)[:10]).isoformat()
    except ValueError:
        raise ValueError("{} must be a date like 2026-11-03".format(what))


def _trip(conn: sqlite3.Connection, trip_id: Any) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM work_trips WHERE id = ? AND removed = 0", (trip_id,)).fetchone()
    if row is None:
        raise LookupError("no work trip {}".format(trip_id))
    return row


def _coord(value: Any) -> Optional[float]:
    if value in (None, ""):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        raise ValueError("Latitude and longitude must be numbers")
    if not math.isfinite(out):
        raise ValueError("Latitude and longitude must be numbers")
    return out


def create_trip(conn: sqlite3.Connection, name: str, start: Any, end: Any, city: str = "", country: str = "",
                lat: Optional[float] = None, lon: Optional[float] = None, source: str = "manual",
                event_ids: Optional[List[str]] = None, notes: str = "", created_by: str = "me") -> Dict[str, Any]:
    name = " ".join(str(name or "").split())[:80]
    if not name:
        raise ValueError("Give the trip a name")
    first, last = _day(start, "Start"), _day(end, "End")
    if last < first:
        raise ValueError("The trip ends before it starts")
    if source not in SOURCES:
        raise ValueError("source must be one of {}".format(", ".join(SOURCES)))
    lat, lon = _coord(lat), _coord(lon)
    if not isinstance(event_ids or [], list):
        raise ValueError("event_ids must be a list")
    cur = conn.execute(
        "INSERT INTO work_trips (name, start, \"end\", city, country, lat, lon, source, event_ids, notes, created_by) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (name, first, last, str(city or "").strip()[:80], str(country or "").strip()[:40], lat, lon, source,
         json.dumps(list(event_ids or [])), str(notes or "")[:500], created_by))
    return trip_row(conn, int(cur.lastrowid))


def update_trip(conn: sqlite3.Connection, trip_id: int, **fields: Any) -> Dict[str, Any]:
    row = _trip(conn, trip_id)
    sets, args = [], []
    if "name" in fields:
        name = " ".join(str(fields["name"] or "").split())[:80]
        if not name:
            raise ValueError("Give the trip a name")
        sets.append("name = ?"); args.append(name)
    first = _day(fields["start"], "Start") if "start" in fields else row["start"]
    last = _day(fields["end"], "End") if "end" in fields else row["end"]
    if last < first:
        raise ValueError("The trip ends before it starts")
    if "start" in fields:
        sets.append("start = ?"); args.append(first)
    if "end" in fields:
        sets.append("\"end\" = ?"); args.append(last)
    for key, limit in (("city", 80), ("country", 40), ("notes", 500)):
        if key in fields:
            sets.append("%s = ?" % key); args.append(str(fields[key] or "").strip()[:limit])
    for key in ("lat", "lon"):
        if key in fields:
            sets.append("%s = ?" % key); args.append(_coord(fields[key]))      # as create_trip (F28)
    if sets:
        conn.execute("UPDATE work_trips SET %s WHERE id = ?" % ", ".join(sets), args + [trip_id])
    return trip_row(conn, trip_id)


def remove_trip(conn: sqlite3.Connection, trip_id: int) -> Dict[str, Any]:
    """Take a trip off the list. Its purchases stay flagged as work, off any trip."""
    _trip(conn, trip_id)
    rows = conn.execute("SELECT id, work, work_trip_id FROM transactions WHERE work_trip_id = ?", (trip_id,)).fetchall()
    before = [{"id": r["id"], "work": int(r["work"]), "work_trip_id": trip_id} for r in rows]
    conn.execute("UPDATE transactions SET work_trip_id = NULL WHERE work_trip_id = ?", (trip_id,))
    conn.execute("UPDATE work_trips SET removed = 1 WHERE id = ?", (trip_id,))
    return {"removed": 1, "detached": len(rows),
            "undo": _record(conn, "remove_trip", [{"trip": trip_id, "purchases": before}])}


def set_status(conn: sqlite3.Connection, trip_id: int, status: str,
               amount: Optional[float] = None) -> Dict[str, Any]:
    """Open, submitted or reimbursed (with the amount that came back, which may not be the total)."""
    if status not in STATUSES:
        raise ValueError("status must be one of {}".format(", ".join(STATUSES)))
    row = _trip(conn, trip_id)
    before = {"trip": trip_id, "status": row["status"], "submitted_at": row["submitted_at"],
              "reimbursed_at": row["reimbursed_at"], "reimbursed_amount": row["reimbursed_amount"]}
    now = store.now()
    if status == "open":
        sets = ("open", None, None, None)
    elif status == "submitted":
        sets = ("submitted", row["submitted_at"] or now, None, None)
    else:
        if amount is None:
            amount = trip_total(conn, trip_id)
        if not math.isfinite(float(amount)) or float(amount) < 0:
            raise ValueError("The amount that came back can't be negative")
        sets = ("reimbursed", row["submitted_at"] or now, now, round(float(amount), 2))
    conn.execute("UPDATE work_trips SET status = ?, submitted_at = ?, reimbursed_at = ?, reimbursed_amount = ? "
                 "WHERE id = ?", (*sets, trip_id))
    return {"trip": trip_row(conn, trip_id), "undo": _record(conn, "status", [before])}


def undo(conn: sqlite3.Connection, batch_id: Any) -> Dict[str, Any]:
    """Put a batch back, once, to how those rows were when it was made (a later change to them is overwritten)."""
    batch = conn.execute("SELECT * FROM work_batches WHERE id = ?", (batch_id,)).fetchone()
    if batch is None:
        raise LookupError("nothing to undo with id {}".format(batch_id))
    if batch["undone_at"]:
        raise ValueError("that was undone already")
    rows = json.loads(batch["rows"] or "[]")
    n = 0
    if batch["kind"] == "flag":
        for b in rows:
            n += conn.execute("UPDATE transactions SET work = ?, work_trip_id = (SELECT id FROM work_trips "
                              "WHERE id = ? AND removed = 0), updated_at = ? WHERE id = ?",
                              (b["work"], b["work_trip_id"], store.now(), b["id"])).rowcount
    elif batch["kind"] == "status":
        for b in rows:
            n += conn.execute("UPDATE work_trips SET status = ?, submitted_at = ?, reimbursed_at = ?, "
                              "reimbursed_amount = ? WHERE id = ?",
                              (b["status"], b["submitted_at"], b["reimbursed_at"], b["reimbursed_amount"],
                               b["trip"])).rowcount
    elif batch["kind"] == "remove_trip":
        for b in rows:
            n += conn.execute("UPDATE work_trips SET removed = 0 WHERE id = ?", (b["trip"],)).rowcount
            for p in b["purchases"]:
                conn.execute("UPDATE transactions SET work_trip_id = ? WHERE id = ? AND work = 1",
                             (b["trip"], p["id"]))
    elif batch["kind"] == "rule":
        for b in rows:
            if b.get("had"):
                conn.execute("INSERT OR IGNORE INTO work_rules (merchant_key, label) VALUES (?, ?)",
                             (b["key"], b.get("label", "")))
            else:
                conn.execute("DELETE FROM work_rules WHERE merchant_key = ?", (b["key"],))
            n += 1
    conn.execute("UPDATE work_batches SET undone_at = ? WHERE id = ?", (store.now(), batch_id))
    return {"restored": n, "kind": batch["kind"]}


# ── Totals ────────────────────────────────────────────────────────────────────

def _hide() -> str:
    # The partner sees work totals like everything of his that is not private; a private
    # purchase is never added into a total keyed to anything (privacy.py).
    return " AND t.private = 0" if access.is_partner() else ""


def _sum(conn: sqlite3.Connection, where: str, args: List[Any]) -> Tuple[float, int]:
    from apps.money import views

    row = conn.execute("SELECT COALESCE(SUM(t.amount), 0) AS total, COUNT(DISTINCT t.id) AS n FROM " + views.LINES +
                       " t WHERE t.removed = 0 AND t.kind IN ('spend', 'refund') AND t.work = 1 AND " + where + _hide(),
                       args).fetchone()
    return round(float(row["total"] or 0), 2), int(row["n"] or 0)


def trip_total(conn: sqlite3.Connection, trip_id: int) -> float:
    return _sum(conn, "t.work_trip_id = ?", [trip_id])[0]


def trip_row(conn: sqlite3.Connection, trip_id: int) -> Dict[str, Any]:
    r = _trip(conn, trip_id)
    total, count = _sum(conn, "t.work_trip_id = ?", [trip_id])
    out = {k: r[k] for k in r.keys() if k not in ("removed",)}
    out["event_ids"] = json.loads(r["event_ids"] or "[]")
    out["total"], out["count"] = total, count
    if access.is_partner():
        # What came back is judged against his whole total, private purchases included, so next to a
        # total that leaves them out it would show how much was left out.
        out["reimbursed_amount"] = None
        out["notes"] = ""
    out["owed"] = owed_for(r["status"], total, None if access.is_partner() else r["reimbursed_amount"])
    if access.is_partner() and r["status"] == "reimbursed":
        # Without what came back (hidden above) a reimbursed trip read as owed in full (review, Nov 15, F22).
        out["owed"] = 0.0
    return out


def owed_for(status: str, total: float, reimbursed: Optional[float]) -> float:
    """What is still to come back: all of it until reimbursed, then what the reimbursement fell short by."""
    if status == "reimbursed":
        return round(max(0.0, total - float(reimbursed or 0)), 2)
    return round(total, 2)


def trips(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    ids = [r["id"] for r in conn.execute("SELECT id FROM work_trips WHERE removed = 0 ORDER BY start DESC, id DESC")]
    return [trip_row(conn, i) for i in ids]


def unattached(conn: sqlite3.Connection) -> Tuple[float, int]:
    return _sum(conn, "t.work_trip_id IS NULL", [])


def summary(conn: sqlite3.Connection) -> Dict[str, Any]:
    """The Work expenses tile: every trip, what is flagged but on no trip, and what is owed to him."""
    listed = trips(conn)
    loose, loose_n = unattached(conn)
    total = round(sum(t["total"] for t in listed) + loose, 2)
    owed = round(sum(t["owed"] for t in listed) + loose, 2)
    return {"trips": listed, "unattached": {"total": loose, "count": loose_n}, "total": total, "owed": owed}


def by_month(conn: sqlite3.Connection, months: List[date], include_personal: bool = True) -> List[Dict[str, Any]]:
    """For the chart: each month's personal spending (by Spending's own rule) and its work
    expenses, the work ones split by the trip they belong to (a segment each, named) with
    those on no trip together. `months` are first days, oldest first."""
    from apps.money import views

    out = []
    for first in months:
        last = date(first.year, first.month, __import__("calendar").monthrange(first.year, first.month)[1])
        personal = 0.0
        if include_personal:
            personal = round(sum(views.spend_by_category(conn, first, last, private=not access.is_partner()).values()), 2)
        segments: List[Dict[str, Any]] = []
        rows = conn.execute(
            "SELECT t.work_trip_id AS trip, COALESCE(SUM(t.amount), 0) AS total, COUNT(DISTINCT t.id) AS n FROM " +
            views.LINES + " t WHERE t.removed = 0 AND t.kind IN ('spend', 'refund') AND t.work = 1 AND t.date BETWEEN ? AND ?" +
            _hide() + " GROUP BY 1 ORDER BY 2 DESC", (first.isoformat(), last.isoformat())).fetchall()
        names = {r["id"]: r for r in conn.execute("SELECT id, name, start, \"end\" FROM work_trips WHERE removed = 0")}
        for r in rows:
            trip = names.get(r["trip"]) if r["trip"] is not None else None
            segments.append({"trip": r["trip"] if trip else None, "name": trip["name"] if trip else "Not on a trip",
                             "start": trip["start"] if trip else None, "end": trip["end"] if trip else None,
                             "amount": round(float(r["total"]), 2), "count": int(r["n"])})
        out.append({"month": first.strftime("%Y-%m"), "personal": personal,
                    "work": round(sum(s["amount"] for s in segments), 2), "segments": segments})
    return out


# ── "Always work" rules for shops ─────────────────────────────────────────────

def rules(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    if access.is_partner():
        return []                      # a rule's key and label can name a shop he later made private
    return [dict(r) for r in conn.execute("SELECT merchant_key, label, created_at FROM work_rules ORDER BY label")]


def add_rule(conn: sqlite3.Connection, merchant_key: str, label: str = "") -> Dict[str, Any]:
    key = str(merchant_key or "").strip()
    if not key:
        raise ValueError("a rule needs a shop")
    if key in privacy.private_keys(conn):
        raise ValueError("A private shop can't have a rule: flag its purchases by hand")
    had = conn.execute("SELECT label FROM work_rules WHERE merchant_key = ?", (key,)).fetchone()
    conn.execute("INSERT INTO work_rules (merchant_key, label) VALUES (?, ?) ON CONFLICT(merchant_key) "
                 "DO UPDATE SET label = excluded.label", (key, str(label or "")[:80]))
    return {"rule": key, "undo": _record(conn, "rule", [{"key": key, "had": bool(had),
                                                         "label": had["label"] if had else ""}])}


def remove_rule(conn: sqlite3.Connection, merchant_key: str) -> Dict[str, Any]:
    had = conn.execute("SELECT label FROM work_rules WHERE merchant_key = ?", (merchant_key,)).fetchone()
    if had is None:
        raise LookupError("no such rule")
    conn.execute("DELETE FROM work_rules WHERE merchant_key = ?", (merchant_key,))
    return {"removed": 1, "undo": _record(conn, "rule", [{"key": merchant_key, "had": True, "label": had["label"]}])}


def rule_preview(conn: sqlite3.Connection, merchant_key: str, limit: int = 100) -> Dict[str, Any]:
    """The shop's past purchases a rule would flag, newest first, to tick."""
    from apps.money import views

    rows = conn.execute(
        "SELECT t.id, t.date, t.amount, " + store.SHOP_NAME + " AS shop, t.private, t.private_label FROM transactions t "
        "WHERE t.removed = 0 AND t.kind IN ('spend', 'refund') AND t.work = 0 AND " + store.SHOP_KEY +
        " = ? ORDER BY t.date DESC, t.id LIMIT ?", (merchant_key, limit + 1)).fetchall()
    items = [{"id": r["id"], "date": r["date"], "amount": round(float(r["amount"]), 2),
              "name": (r["private_label"] or "A private purchase") if r["private"] else r["shop"]}
             for r in rows[:limit]]
    return {"merchant_key": merchant_key, "items": items, "more": len(rows) > limit}


def apply_new(conn: sqlite3.Connection, ids: Iterable[str]) -> int:
    """For purchases that have just arrived: flag those from an 'always work' shop. Run after sorting."""
    ids = list(ids)
    if not ids:
        return 0
    marks = ",".join("?" * len(ids))
    if "work" not in {r[1] for r in conn.execute("PRAGMA table_info(transactions)")}:
        return 0                       # a database built at an earlier migration (the migration tests)
    # The key a rule is stored under is the shop's merged key (store.SHOP_KEY), as in rule_preview.
    hit = [r["id"] for r in conn.execute(
        "SELECT t.id FROM transactions t WHERE t.work = 0 AND t.removed = 0 AND t.kind IN ('spend', 'refund') "
        "AND t.id IN (%s) AND " % marks + store.SHOP_KEY + " IN (SELECT merchant_key FROM work_rules)", ids)]
    if not hit:
        return 0
    return conn.execute("UPDATE transactions SET work = 1, updated_at = ? WHERE id IN (%s)" % ",".join("?" * len(hit)),
                        [store.now()] + hit).rowcount


# ── Suggestions: which purchases look like part of a trip ─────────────────────

def _near(lat1: Any, lon1: Any, lat2: Any, lon2: Any) -> Optional[float]:
    try:
        la1, lo1, la2, lo2 = (math.radians(float(x)) for x in (lat1, lon1, lat2, lon2))
    except (TypeError, ValueError):
        return None
    a = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(a))


def _words(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", (text or "").lower())


def suggest(conn: sqlite3.Connection, trip_id: int, min_score: int = 3, limit: int = 200,
            radius_km: float = 60.0) -> Dict[str, Any]:
    """Purchases that look like part of a trip, strongest first, each with WHY.
    Nothing is flagged: the owner ticks what is a work expense."""
    trip = _trip(conn, trip_id)
    first, last = date.fromisoformat(trip["start"]), date.fromisoformat(trip["end"])
    window_first, window_last = first - timedelta(days=1), last + timedelta(days=1)
    rows = conn.execute(
        "SELECT t.id, t.date, t.amount, t.work, t.work_trip_id, t.mcc, t.city, t.region, t.country, t.lat, t.lon, "
        "t.name, t.original_description, t.private, t.private_label, " + store.SHOP_NAME + " AS shop FROM transactions t "
        "WHERE t.removed = 0 AND t.kind IN ('spend', 'refund') AND t.date BETWEEN ? AND ? "
        "ORDER BY t.date, t.id", (window_first.isoformat(), window_last.isoformat())).fetchall()
    dest = _words(trip["city"]).strip()
    out = []
    for r in rows:
        if r["work"] and r["work_trip_id"] == trip_id:
            continue
        day = date.fromisoformat(r["date"])
        inside = first <= day <= last
        kind = mcc_kind(r["mcc"])
        score, why = 0, []
        if inside:
            score += 2
            why.append("during the trip")
        elif kind in (AIRLINE, LODGING, CAR):
            score += 1
            why.append("a day either side, and it is {}".format(kind))
        else:
            continue
        if kind:
            score += _WEIGHT[kind]
            why.append(kind)
        # A private purchase shows only its label, never the shop or the words it was named by (privacy.py).
        place = _words(" ".join(str(r[c] or "") for c in (("city",) if r["private"] else ("city", "name", "original_description"))))
        if dest and re.search(r"(?<![a-z0-9])" + re.escape(dest) + r"(?![a-z0-9])", place):
            score += 3
            why.append("names {}".format(trip["city"]))
        else:
            km = _near(trip["lat"], trip["lon"], r["lat"], r["lon"])
            if km is not None and km <= radius_km:
                score += 3
                why.append("{:.0f} km from {}".format(km, trip["city"] or "the trip"))
            elif km is not None and km > 500 and kind not in (AIRLINE,):
                score -= 3
                why.append("{:.0f} km away".format(km))
        if score >= min_score:
            name = (r["private_label"] or "A private purchase") if r["private"] else r["shop"]
            out.append({"id": r["id"], "date": r["date"], "amount": round(float(r["amount"]), 2), "name": name,
                        "kind": kind, "score": score, "why": why, "flagged": bool(r["work"]),
                        "on_trip": r["work_trip_id"]})
    out.sort(key=lambda s: (-s["score"], s["date"], s["id"]))
    return {"trip": trip_row(conn, trip_id), "items": out[:limit], "more": len(out) > limit}


# ── Work trips from calendar events ───────────────────────────────────────────

# A conservative reading of his calendar. Each rule says what an event is; a trip is
# suggested only from an all-day 'work trip' style title, or from a flight AND a
# stay that overlap. The owner confirms every one: a personal holiday looks the same.
_WORK_TITLE = re.compile(r"\b(work trip|business trip|offsite|off-site|conference|summit|site visit|client visit|"
                         r"travel for work|on[- ]site)\b", re.I)
_FLIGHT = re.compile(r"(\bflight\b|✈|\b(american|delta|united|southwest|jetblue|alaska|spirit|frontier|lufthansa|"
                     r"british airways|air france|klm|virgin)\b|\b(AA|DL|UA|WN|B6|AS|NK|F9)\s?\d{2,4}\b)", re.I)
_STAY = re.compile(r"(\bhotel\b|\bmarriott\b|\bhilton\b|\bhyatt\b|\bairbnb\b|\bresort\b|\bhampton\b|\bsheraton\b|"
                   r"\bwestin\b|\bcheck[- ]?in\b|\blodging\b|\bstay at\b)", re.I)
_TO = re.compile(r"\bto\s+([A-Z][A-Za-z .'-]{2,30}|[A-Z]{3})\b")


def _event_days(event: Dict[str, Any]) -> Optional[Tuple[date, date]]:
    """First and last day of a Google-style event (all-day ends are exclusive)."""
    start, end = event.get("start") or {}, event.get("end") or {}
    try:
        if "date" in start:
            first = date.fromisoformat(start["date"])
            last = date.fromisoformat(end.get("date", start["date"])) - timedelta(days=1)
            return first, max(first, last)
        if "dateTime" in start:
            first = datetime.fromisoformat(str(start["dateTime"]).replace("Z", "+00:00")).date()
            raw_end = end.get("dateTime", start["dateTime"])
            last = datetime.fromisoformat(str(raw_end).replace("Z", "+00:00")).date()
            return first, max(first, last)
    except ValueError:
        return None
    return None


def _kind_of_event(event: Dict[str, Any]) -> Optional[str]:
    if event.get("status") == "cancelled":
        return None
    text = "{} {}".format(event.get("summary") or "", event.get("description") or "")
    if _WORK_TITLE.search(event.get("summary") or ""):
        return "work"
    if _FLIGHT.search(text):
        return "flight"
    if _STAY.search(text):
        return "stay"
    return None


def trips_from_events(events: Iterable[Dict[str, Any]], gap_days: int = 1) -> List[Dict[str, Any]]:
    """Suggested work trips from Google-style calendar events: [{name, start, end, city, event_ids, why,
    confidence}]. `confidence` is 'titled' (its title says work) or 'travel' (a flight and a stay overlap)."""
    items = []
    for e in events:
        days, kind = _event_days(e), _kind_of_event(e)
        if days and kind:
            items.append((days[0], days[1], kind, e))
    items.sort(key=lambda x: (x[0], x[1]))
    clusters: List[List[Tuple[date, date, str, Dict[str, Any]]]] = []
    for it in items:
        if clusters and it[0] <= max(c[1] for c in clusters[-1]) + timedelta(days=gap_days):
            clusters[-1].append(it)
        else:
            clusters.append([it])
    out = []
    for cluster in clusters:
        kinds = {c[2] for c in cluster}
        if "work" in kinds:
            confidence = "titled"
        elif "flight" in kinds and "stay" in kinds:
            confidence = "travel"
        else:
            continue
        start, end = min(c[0] for c in cluster), max(c[1] for c in cluster)
        place = ""
        for c in cluster:
            loc = str(c[3].get("location") or "").strip()
            if loc and c[2] == "stay":
                place = loc.split(",")[-3 if loc.count(",") >= 2 else -1].strip() if "," in loc else loc
                break
        if not place:
            for c in cluster:
                m = _TO.search(str(c[3].get("summary") or ""))
                if m:
                    place = m.group(1).strip()
                    break
        titled = next((str(c[3].get("summary")) for c in cluster if c[2] == "work"), "")
        name = titled or ("Trip to {}".format(place) if place else "Trip {} to {}".format(start.isoformat(), end.isoformat()))
        why = ["{}: {}".format(c[2], str(c[3].get("summary") or "").strip()[:60]) for c in cluster][:5]
        out.append({"name": name[:80], "start": start.isoformat(), "end": end.isoformat(), "city": place[:80],
                    "event_ids": [str(c[3].get("id")) for c in cluster if c[3].get("id")], "why": why,
                    "confidence": confidence})
    return out


def new_trip_suggestions(conn: sqlite3.Connection, events: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """`trips_from_events` without the ones he already has (overlapping dates, or the same events)."""
    have = [(r["start"], r["end"], set(json.loads(r["event_ids"] or "[]")))
            for r in conn.execute("SELECT start, \"end\", event_ids FROM work_trips WHERE removed = 0")]
    out = []
    for s in trips_from_events(events):
        if any(s["start"] <= h[1] and s["end"] >= h[0] for h in have) or any(set(s["event_ids"]) & h[2] for h in have):
            continue
        out.append(s)
    return out


class CalendarUnavailable(Exception):
    """Google Calendar is not connected, or cannot be read from here."""


def calendar_events(start: date, end: date, fetch: Optional[Callable[..., List[Dict[str, Any]]]] = None,
                    calendars: Optional[Callable[[], List[Dict[str, str]]]] = None) -> List[Dict[str, Any]]:
    """Events between two days from every calendar Date Night reads (the same Google
    authorization; reading only). The two callables are replaceable for tests."""
    try:
        if fetch is None or calendars is None:
            from app.database import SessionLocal
            from app.services import google_calendar as gc

            session = SessionLocal()
            try:
                if not gc.token_available():
                    raise CalendarUnavailable("Google Calendar is not connected. Connect it once in Date Night's settings.")
                cals = (calendars or (lambda: gc.read_calendars(session)))()
                events: List[Dict[str, Any]] = []
                for cal in cals or [{"id": "primary"}]:
                    events.extend((fetch or gc.fetch_events)(start, end, session, cal["id"]))
                return events
            finally:
                session.close()
        events = []
        for cal in calendars() or [{"id": "primary"}]:
            events.extend(fetch(start, end, None, cal["id"]))
        return events
    except CalendarUnavailable:
        raise
    except Exception as exc:                                   # noqa: BLE001
        raise CalendarUnavailable("Google Calendar could not be read from here: {}".format(exc))
