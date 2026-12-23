"""Insights (2026-11-05: "1, 3, 4, 7, 8, 9 all sound good", from the
research into what people like in Monarch, Copilot, YNAB, Simplifi and the
rest):

* **Yearly bills, put aside** (YNAB's "true expenses"): every yearly charge
  the detector found, what it costs a month, and what it would take to have
  it ready by its date. With the setting on, Safe to spend keeps back what
  the yearly bills cost for the days until payday (safe.py).
* **Rollover** (Monarch, Copilot): a category's target carries what was left,
  or overspent, into the next month.
* **Cash flow** (Monarch's Sankey, Copilot's Cash Flow): money in, money out,
  what was kept, and the share of income that was, by month.
* **Forecast** (Simplifi's projected balance): checking day by day for 90
  days from the bills, paychecks and card payments on a rhythm, a card's
  usual month where its payments have no rhythm yet, and everyday spending
  from checking at its recent daily average. It says when a bank hasn't
  answered lately, since a stale balance makes every day wrong.
* **Trips** (Copilot's trip tags): what each trip cost, during it and booked
  ahead, found by date from the Trip section's dates or ones you type in.
* **Month in review** (Copilot's Month in Review): the month's numbers, what
  stood out, and what changed, with no model writing any of it.

Everything here passes through the privacy gate: totals count private
purchases, as Spending does, but no answer names one.
"""

from __future__ import annotations

import calendar
import sqlite3
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from apps.money import db, privacy, recurring, rent
from core import access

# How much of each cadence lands in a month.
PER_MONTH = {"weekly": 52 / 12, "biweekly": 26 / 12, "semimonthly": 2, "monthly": 1, "yearly": 1 / 12}
DAYS_A_MONTH = 365.25 / 12
FORECAST_DAYS = 90
# Everyday spending from checking is its average over this many days.
EVERYDAY_DAYS = 90
STALE_AFTER_HOURS = 48
# Booked ahead: travel bought this many days before a trip counts toward it.
BOOKED_AHEAD_DAYS = 180
# A trip whose start moved by up to this many days is the same trip.
SAME_TRIP_DAYS = 31
TRAVEL_PRIMARY = "TRAVEL"
# server/nights.py's plan key prefix for a planned night.
NIGHT_PREFIX = "dining:"


def _money(x: float) -> float:
    return round(x + 0.0, 2)


def _month_bounds(month: str) -> Tuple[date, date]:
    y, m = (int(x) for x in month.split("-"))
    return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])


def _shift_month(month: str, by: int) -> str:
    y, m = (int(x) for x in month.split("-"))
    n = y * 12 + (m - 1) + by
    return "{:04d}-{:02d}".format(n // 12, n % 12 + 1)


# ── Yearly bills, put aside ──────────────────────────────────────────────────

def yearly(conn: sqlite3.Connection, today: date) -> Dict[str, Any]:
    """Every live yearly charge: what it costs a month, its next date, and how
    much a month it takes to have it ready by then."""
    private = privacy.private_keys(conn)
    items = []
    for s in recurring.active(conn, "out"):
        if s["cadence"] != "yearly" or s["kind"] in ("transfer", "card_payment"):
            continue
        amount = float(s["average"] if s["variable"] else s["last_amount"])
        due = date.fromisoformat(s["next_date"]) if s["next_date"] else None
        months_left = max(1, round((due - today).days / DAYS_A_MONTH)) if due else 12
        hidden = s["merchant_key"] in private
        items.append({
            "id": s["id"],
            "name": privacy.FALLBACK if hidden else s["name"],
            "private": hidden,
            "amount": _money(amount),
            "next_date": s["next_date"],
            "monthly": _money(amount / 12),
            # To have it ready by its date from now on, not from a year ago.
            "to_be_ready": _money(amount / months_left),
            "status": s["status"],
            "account_name": s["account_name"],
        })
    items.sort(key=lambda i: i["next_date"] or "9999")
    return {"items": items,
            "yearly_total": _money(sum(i["amount"] for i in items)),
            "monthly": _money(sum(i["monthly"] for i in items)),
            "setting": db.setting(conn, "set_aside_yearly")}


def set_aside_until(conn: sqlite3.Connection, today: date, until: date,
                    leaving_ids: Iterable[int] = ()) -> Optional[Dict[str, Any]]:
    """What Safe to spend keeps back for yearly bills with the setting on: their
    cost for the days until payday. A bill already leaving before payday
    (`leaving_ids`, Safe to spend's own list) is counted there, not again
    here. None with it off or nothing yearly."""
    if db.setting(conn, "set_aside_yearly") != "on":
        return None
    skip = set(leaving_ids)
    items = [i for i in yearly(conn, today)["items"] if i["id"] not in skip]
    if not items:
        return None
    monthly = _money(sum(i["monthly"] for i in items))
    days = max(1, (until - today).days)
    return {"amount": _money(monthly / DAYS_A_MONTH * days), "days": days, "monthly": monthly, "count": len(items)}


# ── Rollover ─────────────────────────────────────────────────────────────────

class MonthlySpend:
    """Spending by top-level category (a subcategory counts in its parent,
    so a target covers its types), a month at a time, each month asked once.
    `private=False` leaves private purchases out, for what leaves Money."""

    def __init__(self, conn: sqlite3.Connection, private: bool = True) -> None:
        self.conn, self.private, self.months = conn, private, {}  # type: ignore[var-annotated]

    @property
    def hides_private(self) -> bool:
        """Whether its months leave private purchases out (for her, or `private=False`): a carry
        read with them starts from `rollover_carry_shared` (carried)."""
        from core import access
        return not self.private or access.is_partner()

    def __call__(self, month: str, category_id: Optional[str]) -> float:
        if month not in self.months:
            from apps.money import views
            from core import access

            first, last = _month_bounds(month)
            # The partner's category numbers hold no private purchase (views.spend_by_category).
            hide = not self.private or access.is_partner()
            rows = self.conn.execute(
                "SELECT {} AS category, SUM(t.amount) AS total FROM {} t WHERE {}{} "
                "AND t.date BETWEEN ? AND ? GROUP BY 1".format(
                    views.TOP, views.LINES, views.SPEND_WHERE, " AND t.private = 0" if hide else ""),
                (first.isoformat(), last.isoformat())).fetchall()
            self.months[month] = {r["category"]: round(r["total"] or 0, 2) for r in rows}
        return self.months[month].get(category_id, 0.0)


def carried(category: Any, month: str, spent: Callable[[str, Optional[str]], float]) -> Optional[float]:
    """What a rolling-over target carries into `month`: what it carried when
    the target last changed (`rollover_carry`), plus each month since then,
    the target less what was spent. Negative when the months before went
    over. None when the category doesn't roll over, or for a month before
    rollover began. A new target starts from now: it never rewrites what
    the old one carried (routes.update_category)."""
    if not category["rollover"] or category["target"] is None or not category["rollover_since"]:
        return None
    if month < category["rollover_since"]:
        return None
    # The stored carry made the same way as the months after it: without his private purchases
    # when they are left out (Neon review, Nov 22, #21).
    column = "rollover_carry_shared" if getattr(spent, "hides_private", False) else "rollover_carry"
    carry = float(category[column] or 0)
    m = category["rollover_since"]
    while m < month:
        carry += float(category["target"]) - spent(m, category["id"])
        m = _shift_month(m, 1)
    return _money(carry)


# ── Cash flow ────────────────────────────────────────────────────────────────

def _flows(conn: sqlite3.Connection, start: date, end: date) -> Dict[str, float]:
    """Money in (income) and money out (spending and bills, less refunds) in a
    date range. Card payments, transfers and saving move money between your
    own accounts, so they are neither."""
    # His payments to the partner toward a rent her account paid are not a second rent (rent.py).
    skip, skip_args = rent.exclusion(conn, start, end, "id")
    row = conn.execute(
        "SELECT COALESCE(-SUM(CASE WHEN kind = 'income' THEN amount END), 0) AS income, "
        "COALESCE(SUM(CASE WHEN kind IN ('spend', 'refund') THEN amount END), 0) AS out, "
        "COALESCE(SUM(CASE WHEN kind = 'saving' AND amount > 0 THEN amount END), 0) AS saving "
        "FROM transactions WHERE removed = 0 AND date BETWEEN ? AND ?" + skip,
        [start.isoformat(), end.isoformat()] + skip_args).fetchone()
    return {"income": _money(row["income"]), "out": _money(row["out"]), "moved_to_saving": _money(row["saving"])}


def _out_running(conn: sqlite3.Connection, first: date, days: int) -> List[float]:
    """Money out (as `_flows` counts it) added up day by day for `days` days
    from `first`: one figure a day, the total so far. Private purchases count,
    as in every total; nothing here names one."""
    if days <= 0:
        return []
    end = first + timedelta(days=days - 1)
    skip, skip_args = rent.exclusion(conn, first, end, "id")
    by_day = {r["date"]: r["out"] for r in conn.execute(
        "SELECT date, COALESCE(SUM(amount), 0) AS out FROM transactions WHERE removed = 0 "
        "AND kind IN ('spend', 'refund') AND date BETWEEN ? AND ?" + skip + " GROUP BY date",
        [first.isoformat(), end.isoformat()] + skip_args)}
    out, total = [], 0.0
    for n in range(days):
        total += by_day.get((first + timedelta(days=n)).isoformat(), 0.0)
        out.append(_money(total))
    return out


def _last_period(conn: sqlite3.Connection, month: str, first: date, last: date, today: date,
                 current: bool) -> Dict[str, Any]:
    """The same span of the month before (gameplan item 11, roadmap N23): for
    this month, last month to the same day (the 7th against the 7th, or its
    last day when it was shorter); for a month that's over, all of the one
    before. Its totals and its money out day by day beside this month's, for
    Cash flow's dotted line."""
    before = _shift_month(month, -1)
    b_first, b_last = _month_bounds(before)
    length, b_length = (last - first).days + 1, (b_last - b_first).days + 1
    shown = 0 if first > today else today.day if current else length
    b_shown = min(shown, b_length) if current or shown == 0 else b_length
    flows = _flows(conn, b_first, b_first + timedelta(days=b_shown - 1)) if b_shown else \
        {"income": 0.0, "out": 0.0}
    return {
        "prior": {"month": before, "days": b_shown,
                  "through": (b_first + timedelta(days=b_shown - 1)).isoformat() if b_shown else None,
                  "income": flows["income"], "out": flows["out"]},
        "daily": {"days": length if current or shown == 0 else max(length, b_length),
                  "this": _out_running(conn, first, shown), "last": _out_running(conn, b_first, b_shown)},
    }


def cashflow(conn: sqlite3.Connection, month: str, today: date, months: int = 12) -> Dict[str, Any]:
    first, last = _month_bounds(month)
    current = first <= today <= last
    flows = _flows(conn, first, min(last, today) if current else last)
    kept = _money(flows["income"] - flows["out"])
    history = []
    for back in range(months - 1, -1, -1):
        m = _shift_month(month, -back)
        f, l = _month_bounds(m)
        got = _flows(conn, f, l)
        history.append({"month": m, "income": got["income"], "out": got["out"],
                        "kept": _money(got["income"] - got["out"])})
    with_income = [h for h in history if h["income"] > 0]
    year_income = sum(h["income"] for h in with_income)
    year_kept = sum(h["kept"] for h in with_income)
    return {
        "month": month,
        "current": current,
        "income": flows["income"],
        "out": flows["out"],
        "kept": kept,
        "rate": round(kept / flows["income"], 3) if flows["income"] > 0 else None,
        "moved_to_saving": flows["moved_to_saving"],
        "history": history,
        "rate_12": round(year_kept / year_income, 3) if year_income > 0 else None,
        **_last_period(conn, month, first, last, today, current),
    }


# ── Forecast ─────────────────────────────────────────────────────────────────

def _occurrences(first: date, cadence: str, until: date, day: int = 0) -> List[date]:
    out, d = [], first
    while d <= until:
        out.append(d)
        d = recurring._next(d, cadence, day)
    return out


def safe_whose() -> str:
    """The asker's accounts as Safe to spend counts them (safe.whose): hers for her, his and joint for him."""
    from apps.money import safe

    return safe.whose()


def _stale(conn: sqlite3.Connection, now: datetime) -> List[str]:
    """Banks with checking that haven't answered in two days, or need a
    sign-in. Only checking feeds the forecast, so a brokerage or Coinbase gone
    quiet doesn't make it wrong."""
    out = []
    for login in conn.execute(
            "SELECT l.institution_name, l.status, l.synced_at FROM logins l WHERE l.status != 'removed' "
            "AND EXISTS (SELECT 1 FROM accounts a WHERE a.login_id = l.id AND a.role = 'checking' "
            "AND a.hidden = 0 AND a." + safe_whose() + ")"):
        when = None
        if login["synced_at"]:
            try:
                when = datetime.fromisoformat(login["synced_at"].replace("Z", "+00:00"))
            except ValueError:
                when = None
        if login["status"] != "ok" or when is None or (now - when).total_seconds() > STALE_AFTER_HOURS * 3600:
            out.append(login["institution_name"] or "A bank")
    return out


def forecast(conn: sqlite3.Connection, today: date, days: int = FORECAST_DAYS,
             now: Optional[datetime] = None) -> Dict[str, Any]:
    """Checking, day by day, for `days` days: what is there now, less the bills
    and card payments on a rhythm, plus the paychecks and money coming in on
    one. The card statement already issued is used until it is due; after
    that, each card's usual payment."""
    from apps.money import safe

    now = now or datetime.now(timezone.utc)
    until = today + timedelta(days=days)
    accounts = safe.checking(conn)
    ids = {a["id"] for a in accounts}
    held = safe.holds_pending(accounts)
    start = _money(sum(float((a["available"] if a["available"] is not None else a["current"]) or 0)
                       for a in accounts))
    private = privacy.private_keys(conn)
    events: List[Dict[str, Any]] = []

    # The statements already issued, as Safe to spend counts them.
    statement_due: Dict[str, date] = {}
    for x in safe.leaving(conn, today, until + timedelta(days=1)):
        if x["source"] == "statement":
            statement_due[x["account_id"]] = date.fromisoformat(x["date"])
            events.append({"date": x["date"], "name": x["name"], "amount": -x["amount"], "kind": "card"})

    projected = set()
    for direction in ("out", "in"):
        for s in recurring.active(conn, direction):
            if s["account_id"] not in ids or s["status"] != "established" or not s["next_date"]:
                continue
            projected.add(s["id"])
            amount = float(s["average"] if s["variable"] else s["last_amount"])
            name = privacy.FALLBACK if s["merchant_key"] in private else s["name"]
            first = date.fromisoformat(s["next_date"])
            day = recurring.stream_day(s)
            while first < today:
                first = recurring._next(first, s["cadence"], day)
            # Not again what the balance already has: a pending bill, a paycheck in this morning.
            still = recurring.still_due(conn, s, amount, direction == "out" and held[s["account_id"]])
            for d in _occurrences(first, s["cadence"], until, day):
                due = still(d)
                if due <= 0:
                    continue
                if s["kind"] == "card_payment":
                    # Paying a card from checking: the statements already issued
                    # cover the payments until they're due (a payment stream
                    # doesn't say which card it pays, so until the last one);
                    # the stream's usual amount covers the rest.
                    if statement_due and d <= max(statement_due.values()) + timedelta(days=5):
                        continue
                    kind = "card"
                else:
                    kind = "in" if direction == "in" else ("bill" if s["kind"] == "bill" else "subscription")
                events.append({"date": d.isoformat(), "name": name, "amount": _money(due if direction == "in" else -due),
                               "kind": kind, "variable": bool(s["variable"])})
    events.sort(key=lambda e: (e["date"], e["amount"]))

    # A card with no payment on a rhythm yet: its usual month of spending,
    # paid each month on its statement's due day, after the issued one.
    paying = any(s["kind"] == "card_payment" and s["status"] == "established" and s["account_id"] in ids
                 for s in recurring.active(conn, "out"))
    since = (today - timedelta(days=EVERYDAY_DAYS)).isoformat()
    if not paying:
        for card in conn.execute("SELECT id, name FROM accounts WHERE role = 'card' AND hidden = 0 AND " + db.LIVE +
                                 " AND " + safe.whose()):
            due = statement_due.get(card["id"])
            if not due:
                continue
            spent = conn.execute(
                "SELECT COALESCE(SUM(amount), 0) FROM transactions WHERE account_id = ? AND removed = 0 "
                "AND kind IN ('spend', 'refund') AND date >= ?", (card["id"], since)).fetchone()[0]
            monthly = _money(float(spent) / (EVERYDAY_DAYS / DAYS_A_MONTH))
            if monthly <= 0:
                continue
            d = recurring._next(due, "monthly")
            while d <= until:
                events.append({"date": d.isoformat(), "name": "{} (usual month)".format(card["name"]),
                               "amount": -monthly, "kind": "card", "variable": True})
                d = recurring._next(d, "monthly")
        events.sort(key=lambda e: (e["date"], e["amount"]))

    # Everyday spending straight from checking (a debit card, cash), at its
    # daily average over the last 90 days, leaving out only what was run
    # forward above, so nothing is counted twice and nothing not at all. By
    # charge, not by shop: with Prime run forward, the rest of what you buy
    # at Amazon is still everyday spending (several streams a shop, Nov 6).
    run_forward = recurring.claimed_ids(conn, projected)
    rows = conn.execute(
        "SELECT id, amount FROM transactions WHERE removed = 0 AND kind IN ('spend', 'refund') "
        "AND date >= ? AND date < ? AND account_id IN ({})".format(",".join("?" * len(ids)) or "''"),
        [since, today.isoformat()] + sorted(ids)).fetchall()
    everyday = _money(max(0.0, sum(r["amount"] for r in rows if r["id"] not in run_forward)) / EVERYDAY_DAYS)

    by_day: Dict[str, float] = {}
    for e in events:
        by_day[e["date"]] = by_day.get(e["date"], 0.0) + e["amount"]
    balance = start
    series = []
    low = {"date": today.isoformat(), "balance": start}
    d = today
    while d <= until:
        balance = _money(balance + by_day.get(d.isoformat(), 0.0) - (everyday if d > today else 0.0))
        series.append({"date": d.isoformat(), "balance": balance})
        if balance < low["balance"]:
            low = {"date": d.isoformat(), "balance": balance}
        d += timedelta(days=1)
    cushion = safe.cushion(conn)
    below = next((p for p in series if p["balance"] < cushion), None)
    return {"today": today.isoformat(), "days": days, "start": start, "end": series[-1]["balance"],
            "series": series, "events": events, "everyday_per_day": everyday, "low": low, "cushion": _money(cushion),
            "below_cushion": below, "stale": _stale(conn, now), "connected": bool(accounts)}


# ── Trips ────────────────────────────────────────────────────────────────────

# Set by the merged server (server/money_trips.py): returns the Trip
# section's current trip as {"name", "start", "end"}, or None. Money never
# imports another section.
TRIP_SOURCE: List[Callable[[], Optional[Dict[str, Any]]]] = []


REMEMBER_EVERY_SECONDS = 15 * 60
_remembered_at = 0.0


def remember_trip(conn: sqlite3.Connection, force: bool = False) -> None:
    """Keep the Trip section's trip, so its cost outlives it there. Asked at
    most every 15 minutes: building the trip's plan is the costly part, and
    its dates change rarely.

    One row per trip as its dates move: a stop added the day before the
    first one moves the trip's start, and it's still the same trip. The row
    it updates is the Trip section's trip that overlaps the new dates, or
    one of the same name that started within a month of them."""
    global _remembered_at
    now = time.monotonic()
    if not force and _remembered_at and now - _remembered_at < REMEMBER_EVERY_SECONDS:
        return
    _remembered_at = now
    for source in TRIP_SOURCE:
        try:
            answered = source()
        except Exception:                          # noqa: BLE001 — a broken source never breaks Money
            answered = None
        # A source answers one trip ({name, start, end}) or all it knows (a list of them).
        listed = [f for f in (answered if isinstance(answered, list) else [answered])
                  if f and f.get("start") and f.get("end")]
        batch_names = {(f.get("name") or "Trip")[:80] for f in listed}
        claimed: set = set()                        # rows a trip of this answer has taken: a row is one trip's

        def keep(found: Dict[str, Any], same: Any) -> None:
            name, start, end = (found.get("name") or "Trip")[:80], found["start"][:10], found["end"][:10]
            hidden = 1 if found.get("private") else 0     # the Trip section hides it from the partner
            if same:
                claimed.add(same["id"])
                conn.execute("UPDATE trips SET name = ?, start = ?, end = ?, private = ? WHERE id = ?",
                             (name, start, end, hidden, same["id"]))
            else:
                conn.execute("INSERT INTO trips (name, start, end, source, private) VALUES (?, ?, ?, 'trip', ?) "
                             "ON CONFLICT(source, owner, start) DO UPDATE SET name = excluded.name, end = excluded.end, "
                             "private = excluded.private", (name, start, end, hidden))

        # Two passes, so the answer's order cannot decide who gets a row. First every trip that is a row's own by
        # name (its dates move as stops are added); then, for those left, a row that overlaps and that no trip of
        # this answer has claimed or names (a trip renamed in Notion). Two trips listed together are two trips,
        # even when their dates overlap: an idea inside a real trip must not take that trip's row (2026-11-11
        # review), nor a rename plus a new trip inside it swap their rows by the order Notion listed them (review2 L5).
        pending = []
        for found in listed:
            name, start, end = (found.get("name") or "Trip")[:80], found["start"][:10], found["end"][:10]
            near = (date.fromisoformat(start) - timedelta(days=SAME_TRIP_DAYS)).isoformat()
            far = (date.fromisoformat(start) + timedelta(days=SAME_TRIP_DAYS)).isoformat()
            same = conn.execute(
                "SELECT id FROM trips WHERE source = 'trip' AND name = ? AND ((start <= ? AND end >= ?) "
                "OR start BETWEEN ? AND ?) ORDER BY start DESC LIMIT 1",
                (name, end, start, near, far)).fetchone()
            if same:
                keep(found, same)
            else:
                pending.append(found)
        # The pairs, closest dates first (a rename keeps its dates; a new trip inside it does not), each row and each
        # trip used once: the same answer in any order gives the same rows.
        pairs = []
        for index, found in enumerate(pending):
            start, end = found["start"][:10], found["end"][:10]
            for row in conn.execute("SELECT id, name, start, end FROM trips WHERE source = 'trip' AND start <= ? AND end >= ?",
                                    (end, start)).fetchall():
                if row["name"] in batch_names or row["id"] in claimed:
                    continue
                gap = (abs((date.fromisoformat(start) - date.fromisoformat(row["start"])).days)
                       + abs((date.fromisoformat(end) - date.fromisoformat(row["end"])).days))
                pairs.append((gap, found["start"][:10], found.get("name") or "", index, row["id"]))
        taken: Dict[int, Any] = {}
        for gap, _start, _name, index, row_id in sorted(pairs):
            if index not in taken and row_id not in taken.values():
                taken[index] = row_id
        for index, found in enumerate(pending):
            keep(found, {"id": taken[index]} if index in taken else None)


def _trip_cost(conn: sqlite3.Connection, trip: Any) -> Dict[str, Any]:
    start, end = trip["start"], trip["end"]
    # To the partner a private purchase is its amount in the trip's total and nothing else: not its
    # category, nor whether it was travel booked ahead or bought abroad (review, Nov 15, F6), as
    # views.spend_by_category leaves it out of her categories.
    hers = access.is_partner()
    open_ = " AND t.private = 0" if hers else ""
    during = conn.execute(
        "SELECT COALESCE(SUM(amount), 0) AS total, COUNT(*) AS n, "
        "COALESCE(SUM(CASE WHEN country IS NOT NULL AND country NOT IN ('', 'US'){} THEN amount END), 0) AS abroad "
        .format(" AND private = 0" if hers else "") +
        "FROM transactions WHERE removed = 0 AND kind IN ('spend', 'refund') "
        "AND COALESCE(authorized_date, date) BETWEEN ? AND ?", (start, end)).fetchone()
    # Booked ahead: travel bought in the six months before, but not before
    # the trip before this one ended (that trip's own bookings are its), and
    # nothing dated during another trip (a hotel paid on the road).
    ahead_from = (date.fromisoformat(start) - timedelta(days=BOOKED_AHEAD_DAYS)).isoformat()
    before = conn.execute("SELECT MAX(end) FROM trips WHERE id != ? AND end < ? AND " + visible(),
                          (trip["id"], start)).fetchone()[0]
    if before:
        ahead_from = max(ahead_from, (date.fromisoformat(before) + timedelta(days=1)).isoformat())
    from apps.money import views

    # By line (X6): a split purchase's travel line is booked ahead, its other lines aren't.
    ahead = conn.execute(
        "SELECT COALESCE(SUM(t.amount), 0) AS total, COUNT(DISTINCT t.id) AS n FROM " + views.LINES + " t "
        "WHERE t.removed = 0 AND t.kind IN ('spend', 'refund') AND COALESCE(t.authorized_date, t.date) >= ? "
        "AND COALESCE(t.authorized_date, t.date) < ? AND (t.pfc_primary = ? OR t.category = 'travel')" + open_ + " "
        "AND NOT EXISTS (SELECT 1 FROM trips o WHERE o.id != ? AND " + visible("o.") + " "
        "AND COALESCE(t.authorized_date, t.date) BETWEEN o.start AND o.end)",
        (ahead_from, start, TRAVEL_PRIMARY, trip["id"])).fetchone()

    # By top-level category: a trip's coffee counts in Eating out.
    by_cat = conn.execute(
        "SELECT COALESCE(c.name, 'Not sorted yet') AS name, x.id, x.total FROM (SELECT {} AS id, "
        "SUM(t.amount) AS total FROM {} t WHERE t.removed = 0 AND t.kind IN ('spend', 'refund') "
        "AND COALESCE(t.authorized_date, t.date) BETWEEN ? AND ?{} GROUP BY 1) x "
        "LEFT JOIN categories c ON c.id = x.id ORDER BY x.total DESC LIMIT 5".format(views.TOP, views.LINES, open_),
        (start, end)).fetchall()
    nights = max(1, (date.fromisoformat(end) - date.fromisoformat(start)).days + 1)
    total = _money(during["total"] + ahead["total"])
    return {"id": trip["id"], "name": trip["name"], "start": start, "end": end, "source": trip["source"],
            "during": _money(during["total"]), "during_count": during["n"], "abroad": _money(during["abroad"]),
            "booked_ahead": _money(ahead["total"]), "booked_ahead_count": ahead["n"],
            "booked_ahead_from": ahead_from, "total": total, "per_day": _money(during["total"] / nights),
            "days": nights, "categories": [{"id": r["id"], "name": r["name"], "total": _money(r["total"])}
                                           for r in by_cat]}


def mine() -> str:
    """Whose Money trips the asker keeps (migration 038): `partner` for her, `me` otherwise."""
    return "partner" if access.is_partner() else "me"


def visible(prefix: str = "") -> str:
    """The trips the asker's list holds, as SQL after WHERE (`prefix` names the table, as "o."): the Trip
    section's, shared by both (for her, not one planned privately), and the ones this person added in
    Money. Each person's own list (the owner, 2026-11-14: "Give her her own")."""
    p = prefix
    if access.is_partner():
        return "(({p}source = 'trip' AND {p}private = 0) OR ({p}source = 'you' AND {p}owner = 'partner'))".format(p=p)
    return "({p}source = 'trip' OR {p}owner = 'me')".format(p=p)


def trips(conn: sqlite3.Connection) -> Dict[str, Any]:
    rows = conn.execute("SELECT * FROM trips WHERE " + visible() + " ORDER BY start DESC").fetchall()
    return {"items": [_trip_cost(conn, r) for r in rows]}


def add_trip(conn: sqlite3.Connection, name: str, start: str, end: str) -> Dict[str, Any]:
    s, e = date.fromisoformat(start), date.fromisoformat(end)
    if e < s:
        raise ValueError("a trip ends on or after it starts")
    name = (name or "").strip()[:80] or "Trip"
    owner = mine()
    conn.execute("INSERT INTO trips (name, start, end, source, owner) VALUES (?, ?, ?, 'you', ?) "
                 "ON CONFLICT(source, owner, start) DO UPDATE SET name = excluded.name, end = excluded.end",
                 (name, s.isoformat(), e.isoformat(), owner))
    row = conn.execute("SELECT * FROM trips WHERE source = 'you' AND owner = ? AND start = ?",
                       (owner, s.isoformat())).fetchone()
    return _trip_cost(conn, row)


def remove_trip(conn: sqlite3.Connection, trip_id: int) -> None:
    """Off the asker's own list. Her: only a trip she added. Him: any on his list but hers (the Trip
    section's included, as before)."""
    owned = "source = 'you' AND owner = 'partner'" if access.is_partner() else "owner = 'me'"
    if conn.execute("DELETE FROM trips WHERE id = ? AND " + owned, (trip_id,)).rowcount == 0:
        raise LookupError("no trip {}".format(trip_id))


# ── Month in review ──────────────────────────────────────────────────────────

def review_months(conn: sqlite3.Connection, today: date) -> Dict[str, Any]:
    """Every month that's over and had any purchase, newest first, with what
    was spent as Spending counts it (roadmap X17's archive of month reviews).
    Totals only: nothing names a shop."""
    from apps.money import views

    rows = conn.execute(
        "SELECT substr(t.date, 1, 7) AS month, COALESCE(SUM(t.amount), 0) AS spent, COUNT(DISTINCT t.id) AS n "
        "FROM " + views.LINES + " t WHERE " + views.SPEND_WHERE + " AND t.date < ? "
        "GROUP BY substr(t.date, 1, 7) ORDER BY month DESC",
        (date(today.year, today.month, 1).isoformat(),)).fetchall()
    return {"items": [{"month": r["month"], "spent": round(r["spent"], 2), "purchases": r["n"]} for r in rows]}


def month_review(conn: sqlite3.Connection, month: str, today: date) -> Dict[str, Any]:
    """A month's numbers and what stood out, every line from the data."""
    from apps.money import views

    first, last = _month_bounds(month)
    spending = views.spending(conn, month, today)
    flow = cashflow(conn, month, today, months=1)
    over = [c for c in spending["categories"] if c["usual"] is not None and c["spent"] > c["usual"] * 1.15
            and c["spent"] - c["usual"] >= 25]
    under = [c for c in spending["categories"] if c["usual"] is not None and c["spent"] < c["usual"] * 0.85
             and c["usual"] - c["spent"] >= 25]
    over.sort(key=lambda c: c["usual"] - c["spent"])
    under.sort(key=lambda c: c["spent"] - c["usual"])
    targets = [{"name": c["name"], "spent": c["spent"], "target": c["target"],
                "met": c["spent"] <= c["target"]} for c in spending["categories"] if c["target"] is not None]

    private = privacy.private_keys(conn)
    new_subs, changed = [], []
    for r in conn.execute("SELECT * FROM recurring WHERE direction = 'out' AND kind IN ('subscription', 'bill') "
                          "AND answer NOT IN ('not_one')"):
        if r["merchant_key"] in private:
            continue
        if first.isoformat() <= r["first_date"] <= last.isoformat() and r["status"] != "ended":
            new_subs.append({"name": r["name"], "amount": r["last_amount"], "cadence": r["cadence"]})
        if r["price_changed_on"] and first.isoformat() <= r["price_changed_on"] <= last.isoformat():
            changed.append({"name": r["name"], "from": r["previous_amount"], "to": r["last_amount"]})

    # Purchases, as Spending counts them: rent and other bills aren't, and
    # a split purchase is its spending lines (X6).
    biggest = conn.execute(
        "SELECT t.id, t.name, " + views.store.SHOWN_NAME + " AS shown_name, t.date, t.private, "
        "SUM(t.amount) AS amount FROM " + views.LINES +
        " t WHERE " + views.SPEND_WHERE + " AND t.private = 0 AND t.kind = 'spend' "
        "AND t.date BETWEEN ? AND ? GROUP BY t.id ORDER BY amount DESC, t.id LIMIT 3",
        (first.isoformat(), last.isoformat())).fetchall()
    biggest = [{"id": b["id"], "name": b["shown_name"] or b["name"], "amount": b["amount"], "date": b["date"]}
               for b in privacy.outside(biggest)[0]]

    # Date nights: purchases a planned night claimed (sorting.link_plans;
    # server/nights.py keys them "dining:<night id>"). Private ones count in
    # the total, as everywhere, and are never named. Not for the partner: a private purchase a
    # night claimed would tie its amount to that evening, which may be a surprise (second review, M2);
    # her Activity hides `date_night` on such a row the same way.
    from core import access
    nights = conn.execute(
        "SELECT COUNT(DISTINCT l.plan_key) AS n, COALESCE(SUM(t.amount), 0) AS total FROM plan_links l "
        "JOIN transactions t ON t.id = l.transaction_id WHERE t.removed = 0 AND l.plan_key LIKE ? "
        "AND t.date BETWEEN ? AND ?" + (" AND t.private = 0" if access.is_partner() else ""),
        (NIGHT_PREFIX + "%", first.isoformat(), last.isoformat())).fetchone()

    worth = conn.execute(
        "SELECT b.day, SUM(CASE WHEN a.role IN ('card', 'loan') THEN -b.current ELSE b.current END) AS total "
        "FROM balances b JOIN accounts a ON a.id = b.account_id WHERE a.hidden = 0 AND b.day BETWEEN ? AND ? "
        "GROUP BY b.day ORDER BY b.day", (first.isoformat(), last.isoformat())).fetchall()
    net = None
    if len(worth) >= 2:
        net = {"from": _money(worth[0]["total"] or 0), "to": _money(worth[-1]["total"] or 0),
               "from_day": worth[0]["day"], "to_day": worth[-1]["day"],
               "change": _money((worth[-1]["total"] or 0) - (worth[0]["total"] or 0))}

    trips_in = [t for t in trips(conn)["items"] if t["start"] <= last.isoformat() and t["end"] >= first.isoformat()]
    count = conn.execute("SELECT COUNT(*) FROM transactions WHERE removed = 0 AND kind = 'spend' "
                         "AND date BETWEEN ? AND ?", (first.isoformat(), last.isoformat())).fetchone()[0]
    return {
        "month": month,
        "complete": today > last,
        "spent": spending["total"],
        "usual": spending["usual"],
        "purchases": count,
        "cashflow": {k: flow[k] for k in ("income", "out", "kept", "rate")},
        "over": [{"id": c["id"], "name": c["name"], "spent": c["spent"], "usual": c["usual"]} for c in over[:3]],
        "under": [{"id": c["id"], "name": c["name"], "spent": c["spent"], "usual": c["usual"]} for c in under[:3]],
        "targets": targets,
        "new_recurring": new_subs,
        "price_changes": changed,
        "biggest": biggest,
        "date_nights": {"count": nights["n"], "total": _money(nights["total"])},
        "net_worth": net,
        "trips": [{"id": t["id"], "name": t["name"], "total": t["total"]} for t in trips_in],
    }
