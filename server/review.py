"""The weekly check-in and the weekly goals (docs/specs/today.md,
"Weekly check-in and goals").

  Check-in       Sunday, optional, one Money card that ends with Done
                 (apps/money/checkin.py has its figures). Under it, to open
                 when wanted: the next five weeks, and the someday lists. It
                 replaced the four-step weekly review (the owner, Jan 1 2027).
  Goals          "Cooked at home 2 of 3 this week", "Date nights 1 of 2 this
                 month", from the plans. A milestone is celebrated; nothing
                 ever says "behind last week"; a missed week resets nothing.

The week is the seven days ending on the most recent CHECK_IN_DAY (today, on
that day). It is offered that day and, if it was not finished, the day after;
then it lapses quietly.

Pure apart from the small store of what was done (review.db, beside the
other app databases). main.py gathers the plans, since it is the only file
that may reach every section, and this file shapes them.
"""

from __future__ import annotations

import os
import sqlite3
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

from core import schedules as coreschedules

CHECK_IN_DAY = 6                      # Sunday; Monday is 0
AHEAD_DAYS = 35                       # "look ahead five weeks"
SOMEDAY_SHOWN = 6

GOALS = {
    # id: (label, period, default target, highest target)
    "cooked": ("Cooked at home", "this week", 3, 7),
    "dates": ("Date nights", "this month", 2, 10),
}


# ── The week ─────────────────────────────────────────────────────────────────


def closing_day(today: date) -> date:
    """The day that closes the week: today on a check-in day, else the one before."""
    return today - timedelta(days=(today.weekday() - CHECK_IN_DAY) % 7)


def week_of(today: date) -> Dict[str, str]:
    last = closing_day(today)
    first = last - timedelta(days=6)
    label = "{} {}–{}".format(first.strftime("%b"), first.day, last.day) if first.month == last.month else \
        "{} {} – {} {}".format(first.strftime("%b"), first.day, last.strftime("%b"), last.day)
    return {"key": last.isoformat(), "from": first.isoformat(), "to": last.isoformat(), "label": label}


def is_due(today: date, record: Optional[Dict[str, Any]]) -> bool:
    """On the check-in day and the day after, until it is finished. Never
    otherwise: a missed week resets nothing."""
    return record is None and (today - closing_day(today)).days <= 1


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


def check_target(gid: str, value: Any) -> int:
    if gid not in GOALS:
        raise ValueError("no goal called {!r}".format(gid))
    top = GOALS[gid][3]
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= top:
        raise ValueError("{} takes a whole number from 1 to {}".format(GOALS[gid][0], top))
    return value


# ── The two lists ───────────────────────────────────────────────────────────


def _short(d: str) -> str:
    on = date.fromisoformat(d[:10])
    return "{} {} {}".format(on.strftime("%a"), on.strftime("%b"), on.day)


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
        row = conn.execute("SELECT done_at FROM reviews WHERE week = ?", (week,)).fetchone()
    finally:
        conn.close()
    return None if row is None else {"at": row["done_at"]}


def finish(week: str) -> Dict[str, Any]:
    """Mark the week's check-in done. (`skipped` is the old review's, left in the table.)"""
    at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    conn = _connect()
    try:
        conn.execute("INSERT INTO reviews (week, done_at) VALUES (?, ?) "
                     "ON CONFLICT(week) DO UPDATE SET done_at = excluded.done_at", (week, at))
        conn.commit()
    finally:
        conn.close()
    return {"at": at}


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
