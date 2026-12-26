"""The Sunday weekly review and the weekly goals (docs/specs/today.md,
"Weekly review and goals").

  Weekly review  Sunday, optional, about ten minutes, one guided screen:
                 empty the inbox → look back at last week → look ahead five
                 weeks → browse the someday lists. Skips carry to Monday.
  Goals          "Cooked at home 2 of 3 this week", "Date nights 1 of 2 this
                 month", from the plans. A milestone is celebrated; nothing
                 ever says "behind last week"; a missed week resets nothing.

The week reviewed is the seven days ending on the most recent Sunday (today,
on a Sunday). It is offered on that Sunday and, if it was not finished or a
step was skipped, again on Monday; after that it lapses quietly.

Pure apart from the small store of what was done (review.db, beside the
other app databases). main.py gathers the plans, since it is the only file
that may reach every section, and this file shapes them.
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

from core import schedules as coreschedules

STEPS = ("inbox", "back", "ahead", "someday")
AHEAD_DAYS = 35                       # "look ahead five weeks"
SOMEDAY_SHOWN = 6

GOALS = {
    # id: (label, period, default target, highest target)
    "cooked": ("Cooked at home", "this week", 3, 7),
    "dates": ("Date nights", "this month", 2, 10),
}


# ── The week ─────────────────────────────────────────────────────────────────


def review_sunday(today: date) -> date:
    """The Sunday that closes the week under review: today on a Sunday,
    else the one before."""
    return today - timedelta(days=(today.weekday() + 1) % 7)


def week_of(today: date) -> Dict[str, str]:
    sunday = review_sunday(today)
    monday = sunday - timedelta(days=6)
    same_month = monday.month == sunday.month
    label = "{} {}–{}".format(monday.strftime("%b"), monday.day, sunday.day) if same_month else \
        "{} {} – {} {}".format(monday.strftime("%b"), monday.day, sunday.strftime("%b"), sunday.day)
    return {"key": sunday.isoformat(), "from": monday.isoformat(), "to": sunday.isoformat(), "label": label}


def is_due(today: date, record: Optional[Dict[str, Any]]) -> bool:
    """Sunday until it is finished; Monday too while it is unfinished or a
    step was skipped. Never otherwise: a missed week resets nothing."""
    weekday = today.weekday()
    if weekday == 6:
        return record is None
    if weekday == 0:
        return record is None or bool(record.get("skipped"))
    return False


# ── Goals ────────────────────────────────────────────────────────────────────


def goals(today: date, *, cooked_dates: Iterable[str],
          night_dates: Iterable[str], targets: Dict[str, int]) -> List[Dict[str, Any]]:
    """`cooked_dates`: the cook log's local days; `night_dates`: planned
    nights that were not canceled. Each counts up to today only, so a plan for
    Friday is not yet a night in.

    "Cooked at home" counts the cook log alone. It used to take the planned
    meals too and count every past one, so a meal that was planned and then
    skipped still read as cooked (#22)."""
    monday = today - timedelta(days=today.weekday())
    first = today.replace(day=1)

    def within(dates: Iterable[str], start: date) -> set:
        out = set()
        for raw in dates:
            try:
                d = date.fromisoformat(str(raw)[:10])
            except ValueError:
                continue
            if start <= d <= today:
                out.add(d)
        return out

    counts = {
        "cooked": len(within(cooked_dates, monday)),
        "dates": len(within(night_dates, first)),
    }
    out = []
    for gid, (label, period, default, _top) in GOALS.items():
        target = targets.get(gid, default)
        count = counts[gid]
        out.append({"id": gid, "label": label, "period": period, "count": count, "target": target,
                    "met": count >= target,
                    "line": "{} {} of {} {}".format(label, count, target, period)})
    return out


def goals_then(closed: date, today: date, *, cooked_dates: Iterable[str], night_dates: Iterable[str],
               targets: Dict[str, int]) -> List[Dict[str, Any]]:
    """The goals as they stood on `closed`, the Sunday of the week under review, worded as past."""
    month = "this month" if (closed.year, closed.month) == (today.year, today.month) else "in " + closed.strftime("%B")
    periods = {"cooked": "that week", "dates": month}
    out = goals(closed, cooked_dates=cooked_dates, night_dates=night_dates, targets=targets)
    return [{**g, "period": periods[g["id"]],
             "line": "{} {} of {} {}".format(g["label"], g["count"], g["target"], periods[g["id"]])} for g in out]


def check_target(gid: str, value: Any) -> int:
    if gid not in GOALS:
        raise ValueError("no goal called {!r}".format(gid))
    top = GOALS[gid][3]
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= top:
        raise ValueError("{} takes a whole number from 1 to {}".format(GOALS[gid][0], top))
    return value


# ── The four steps ───────────────────────────────────────────────────────────


def _short(d: str) -> str:
    on = date.fromisoformat(d[:10])
    return "{} {} {}".format(on.strftime("%a"), on.strftime("%b"), on.day)


def look_back(week: Dict[str, str], *, nights: List[Dict[str, Any]], meals: List[Dict[str, Any]],
              events: List[Dict[str, Any]], trip_days: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Last week's plans, day by day, as one list: what there was to look
    back on, oldest first. A canceled night is shown as canceled."""
    rows = []
    for n in nights:
        rows.append({"date": n["date"], "section": "dining", "title": n.get("name") or "Planned",
                     "detail": "Canceled" if n.get("status") == "cancelled" else ""})
    for m in meals:
        rows.append({"date": m["date"], "section": "kitchen", "title": m.get("title") or "A meal", "detail": ""})
    for e in events:
        rows.append({"date": e["date"], "section": "city", "title": e.get("title") or "An event",
                     "detail": e.get("venue") or ""})
    for d in trip_days:
        count = len(d.get("stops") or [])
        if count:
            rows.append({"date": d["date"], "section": "trip", "title": d.get("title") or "Trip day",
                         "detail": "{} stop{}".format(count, "" if count == 1 else "s")})
    rows = [r for r in rows if week["from"] <= str(r["date"])[:10] <= week["to"]]
    order = {"trip": 0, "dining": 1, "kitchen": 2, "city": 3}
    rows.sort(key=lambda r: (str(r["date"])[:10], order[r["section"]]))
    for r in rows:
        r["date"] = str(r["date"])[:10]
        r["day"] = _short(r["date"])
    return rows


def look_ahead(today: date, *, trips: List[Dict[str, Any]], nights: List[Dict[str, Any]],
               events: List[Dict[str, Any]]) -> Dict[str, Any]:
    """The next five weeks: every trip that begins, the planned nights and the
    saved events. `trip` is the first of `trips`, for a screen from before there
    could be two."""
    end = (today + timedelta(days=AHEAD_DAYS)).isoformat()
    start = today.isoformat()
    soon = []
    for trip in trips:
        if not trip.get("start") or not start <= trip["start"] <= end:
            continue
        days = (date.fromisoformat(trip["start"]) - today).days
        soon.append({"name": trip.get("name") or "Trip", "start": trip["start"], "end": trip.get("end"),
                     "when": "tomorrow" if days == 1 else "today" if days == 0 else "in {} days".format(days)})
    return {
        "trip": soon[0] if soon else None,
        "trips": soon,
        "nights": [{"date": str(n["date"])[:10], "day": _short(str(n["date"])), "name": n.get("name") or "Planned",
                    "status": n.get("status") or ""}
                   for n in nights if start <= str(n["date"])[:10] <= end and n.get("status") != "cancelled"],
        "events": [{"date": e["date"], "day": _short(e["date"]), "title": e.get("title") or "",
                    "venue": e.get("venue") or ""}
                   for e in events if start <= e["date"] <= end],
    }


def someday(*, recipes: List[Dict[str, Any]], restaurants: List[Dict[str, Any]],
            planned_names: Iterable[str]) -> Dict[str, Any]:
    """Recipes waiting to be tried, and starred restaurants with nothing
    planned. A few of each, newest recipes first, and how many in all."""
    want = [r for r in recipes if (r.get("status") or "").lower() == "want to try"]
    planned = {n.lower() for n in planned_names if n}
    starred = [r for r in restaurants if r.get("starred") and not r.get("closed")
               and (r.get("name") or "").lower() not in planned]
    return {
        "recipes": [r.get("title") or "" for r in want[:SOMEDAY_SHOWN]], "recipes_total": len(want),
        "restaurants": [r.get("name") or "" for r in starred[:SOMEDAY_SHOWN]], "restaurants_total": len(starred),
    }


# ── What was done ────────────────────────────────────────────────────────────


def path() -> str:
    return os.path.join(os.path.dirname(coreschedules.db_path()) or ".", "review.db")


def _connect() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(os.path.abspath(path())), exist_ok=True)
    conn = sqlite3.connect(path())
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE IF NOT EXISTS reviews (week TEXT PRIMARY KEY, done_at TEXT NOT NULL, "
                 "skipped TEXT NOT NULL DEFAULT '[]')")
    conn.execute("CREATE TABLE IF NOT EXISTS goals (id TEXT PRIMARY KEY, target INTEGER NOT NULL)")
    return conn


def record(week: str) -> Optional[Dict[str, Any]]:
    conn = _connect()
    try:
        row = conn.execute("SELECT done_at, skipped FROM reviews WHERE week = ?", (week,)).fetchone()
    finally:
        conn.close()
    return None if row is None else {"at": row["done_at"], "skipped": json.loads(row["skipped"])}


def finish(week: str, skipped: Iterable[str]) -> Dict[str, Any]:
    """Mark the week's review done. Skipped steps are kept so Monday can offer
    them again; finishing Monday's pass with none skipped clears them."""
    skipped = [s for s in STEPS if s in set(skipped)]
    at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    conn = _connect()
    try:
        conn.execute("INSERT INTO reviews (week, done_at, skipped) VALUES (?, ?, ?) "
                     "ON CONFLICT(week) DO UPDATE SET done_at = excluded.done_at, skipped = excluded.skipped",
                     (week, at, json.dumps(skipped)))
        conn.commit()
    finally:
        conn.close()
    return {"at": at, "skipped": skipped}


def targets() -> Dict[str, int]:
    conn = _connect()
    try:
        return {r["id"]: r["target"] for r in conn.execute("SELECT id, target FROM goals")}
    finally:
        conn.close()


def set_targets(changes: Dict[str, Any]) -> Dict[str, int]:
    clean = {gid: check_target(gid, value) for gid, value in changes.items()}
    conn = _connect()
    try:
        for gid, value in clean.items():
            conn.execute("INSERT INTO goals (id, target) VALUES (?, ?) "
                         "ON CONFLICT(id) DO UPDATE SET target = excluded.target", (gid, value))
        conn.commit()
    finally:
        conn.close()
    return targets()
