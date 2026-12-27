"""How fast the app is on the devices it is used on (phase 1.7; docs/QUALITY.md).

The browser reports Core Web Vitals (web-vitals, with attribution) and the
app's own `today-ready` mark; the owner can flag a moment that felt slow. Both
land here, in the mirror database (`MIRROR_DB_PATH`), which phase 2.2 grows
into the full SQLite mirror. The `/vitals` screen reads the summary.

Nothing here is personal: a metric name, a number, the first segment of the
route, whether it was a phone. Rows older than RETAIN_DAYS are dropped as new
ones arrive, so the table cannot grow without bound. Like `core.push`, it never
raises into a caller over bad input: a malformed report is skipped, counted,
and the rest are kept.
"""

from __future__ import annotations

import json
import math
import sqlite3
import threading
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

NAMES = ("LCP", "INP", "CLS", "FCP", "TTFB", "today-ready")
RATINGS = ("", "good", "needs-improvement", "poor")
DEVICES = ("phone", "computer", "other")
KINDS = ("friction", "note")
# A section opened (web/src/shared/opens.js), counted by day in `opens`. Only these: the route is
# whatever the address said, and a table of made-up ones would grow without bound.
OPEN = "open"
SECTIONS = ("/today", "/dining", "/kitchen", "/city", "/trip", "/money", "/career")
MAX_BATCH = 50
RETAIN_DAYS = 180
# A sanity ceiling per metric: a value past it is a broken measurement (a tab
# left in the background for an hour), not a slow app.
CEILING = {"CLS": 10.0}
DEFAULT_CEILING = 120_000.0

# docs/QUALITY.md, "Budgets". `good` is the line the summary colors by;
# `target` is what this app aims for.
BUDGETS = {
    "LCP": {"good": 2500, "target": 1200, "unit": "ms"},
    "INP": {"good": 200, "target": 100, "unit": "ms"},
    "CLS": {"good": 0.1, "target": 0.02, "unit": ""},
    "FCP": {"good": 1800, "target": 1000, "unit": "ms"},
    "TTFB": {"good": 800, "target": 400, "unit": "ms"},
    "today-ready": {"good": 2000, "target": 1000, "unit": "ms"},
}

_lock = threading.Lock()


def _connect() -> sqlite3.Connection:
    # The mirror's own connection (phase 2.2): one file, one migration runner.
    from core import mirror
    return mirror.connect()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(when: datetime) -> str:
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def _route(value: Any) -> str:
    """The first path segment only: "/dining/restaurants?x=1" -> "/dining"."""
    text = str(value or "/").split("?")[0].split("#")[0]
    first = text.strip("/").split("/")[0][:40]
    return "/" + first if first else "/"


def _one(raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    name = raw.get("name")
    if name not in NAMES:
        return None
    try:
        value = float(raw.get("value"))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value < 0 or value > CEILING.get(name, DEFAULT_CEILING):
        return None
    rating = raw.get("rating") if raw.get("rating") in RATINGS else ""
    device = raw.get("device") if raw.get("device") in DEVICES else "other"
    attribution = raw.get("attribution")
    if not isinstance(attribution, str):
        attribution = json.dumps(attribution, separators=(",", ":"))[:400] if attribution else ""
    return {
        "name": name, "value": round(value, 4), "rating": rating, "route": _route(raw.get("route")),
        "device": device, "installed": 1 if raw.get("installed") else 0,
        "nav": str(raw.get("nav") or "")[:20], "attribution": attribution[:400],
        "build": str(raw.get("build") or "")[:40],
    }


def _opened(raw: Any) -> Optional[Tuple[str, str]]:
    """(section, device) for a section opened, or None."""
    if not isinstance(raw, dict) or raw.get("name") != OPEN:
        return None
    section = _route(raw.get("route"))
    device = raw.get("device") if raw.get("device") in DEVICES else "other"
    return (section, device) if section in SECTIONS else None


def record(items: Iterable[Any]) -> Dict[str, int]:
    """Keep a batch of measurements. Returns how many were kept and skipped."""
    batch = list(items or [])[:MAX_BATCH]
    rows = [r for r in (_one(x) for x in batch) if r]
    opened = [o for o in (_opened(x) for x in batch) if o]
    kept = len(rows) + len(opened)
    skipped = len(batch) - kept
    if not kept:
        return {"kept": 0, "skipped": skipped}
    now = _now()
    day = date.today()
    with _lock:
        conn = _connect()
        try:
            with conn:
                conn.executemany(
                    "INSERT INTO vitals (at, name, value, rating, route, device, installed, nav, attribution, build) "
                    "VALUES (:at, :name, :value, :rating, :route, :device, :installed, :nav, :attribution, :build)",
                    [dict(r, at=_iso(now)) for r in rows])
                conn.executemany(
                    "INSERT INTO opens (day, section, device, count) VALUES (?, ?, ?, 1) "
                    "ON CONFLICT (day, section, device) DO UPDATE SET count = count + 1",
                    [(day.isoformat(), section, device) for section, device in opened])
                conn.execute("DELETE FROM opens WHERE day < ?", ((day - timedelta(days=RETAIN_DAYS)).isoformat(),))
                conn.execute("DELETE FROM vitals WHERE at < ?", (_iso(now - timedelta(days=RETAIN_DAYS)),))
        finally:
            conn.close()
    return {"kept": kept, "skipped": skipped}


def flag(kind: str, route: Any = "/", device: Any = "other", detail: Any = "") -> Dict[str, Any]:
    """One "that felt slow" (or a note), with where it happened."""
    if kind not in KINDS:
        raise ValueError("kind is one of: " + ", ".join(KINDS))
    now = _now()
    with _lock:
        conn = _connect()
        try:
            with conn:
                cur = conn.execute(
                    "INSERT INTO usage (at, kind, route, device, detail) VALUES (?, ?, ?, ?, ?)",
                    (_iso(now), kind, _route(route), device if device in DEVICES else "other",
                     str(detail or "")[:500]))
                conn.execute("DELETE FROM usage WHERE at < ?", (_iso(now - timedelta(days=RETAIN_DAYS)),))
        finally:
            conn.close()
    return {"id": cur.lastrowid, "at": _iso(now)}


def _p75(values: List[float]) -> Optional[float]:
    """The 75th percentile, nearest-rank: what Google's field data reports."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.75 * len(ordered)) - 1)]


def summary(days: int = 7) -> Dict[str, Any]:
    """p75 per metric, device and route over the last `days`, with budgets."""
    days = max(1, min(int(days or 7), RETAIN_DAYS))
    since = _iso(_now() - timedelta(days=days))
    with _lock:
        conn = _connect()
        try:
            rows = conn.execute(
                "SELECT name, value, device, route FROM vitals WHERE at >= ?", (since,)).fetchall()
            friction = [dict(r) for r in conn.execute(
                "SELECT at, kind, route, device, detail FROM usage WHERE at >= ? ORDER BY at DESC LIMIT 50",
                (since,)).fetchall()]
            opens = [dict(r) for r in conn.execute(
                "SELECT section, device, SUM(count) AS count, COUNT(*) AS days FROM opens WHERE day > ? "
                "GROUP BY section, device ORDER BY count DESC, section, device",
                ((date.today() - timedelta(days=days)).isoformat(),)).fetchall()]
        finally:
            conn.close()
    groups: Dict[tuple, List[float]] = {}
    for r in rows:
        for key in ((r["name"], r["device"], "all"), (r["name"], r["device"], r["route"])):
            groups.setdefault(key, []).append(r["value"])
    metrics = []
    for (name, device, route), values in sorted(groups.items()):
        p75 = _p75(values)
        budget = BUDGETS[name]
        metrics.append({
            "name": name, "device": device, "route": route, "count": len(values),
            "p75": round(p75, 4), "within": p75 <= budget["good"], "on_target": p75 <= budget["target"],
        })
    return {"days": days, "since": since, "budgets": BUDGETS, "metrics": metrics, "friction": friction,
            "opens": opens}
