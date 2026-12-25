"""Finding what recurs: subscriptions, bills, paychecks.

Money runs its own detector over every account rather than relying on Plaid's
Recurring product (which the Trial may not include, and which works only with
Plaid). The rules, from the Scoping tab:

  * **Group** charges by shop, per account, per direction (out or in).
  * **Find the rhythm**: the gaps cluster around 7, 14, about 15, about 30 or
    about 365 days, within a few days' tolerance.
  * **Check the amount** stays within about 5% or $2; a wider swing still
    recurs but is marked variable (a utility bill).
  * **Count the evidence**: three charges on rhythm is established, two for a
    yearly one; fewer is early.
  * **Notice when it stops**: no charge by the expected date plus its
    tolerance marks it ended.

Your answers ("not a subscription", "I cancelled it") are kept across runs.
A price change is the first charge at a new amount on a steady stream.

A shop can have several streams (Nov 6): the detector finds at most one per
shop, account and direction, and any you mark from a purchase ("This
repeats") sit beside it, each taking only the charges within its amount
range and day window (`claims`), so Amazon Prime is followed among ordinary
Amazon orders. The detector looks only at the charges none of yours took.
"""

from __future__ import annotations

import itertools
import sqlite3
from datetime import date, timedelta
from statistics import median
from typing import Any, Callable, Dict, List, Optional, Tuple

from apps.money import store
from core import access

# cadence: (typical gap in days, tolerance in days)
CADENCES: Dict[str, Tuple[float, float]] = {
    "weekly": (7, 1.5),
    "biweekly": (14, 2),
    "semimonthly": (15.2, 3),
    "monthly": (30.4, 5),
    "yearly": (365, 12),
}
BAND_PCT, BAND_DOLLARS = 0.05, 2.0
LOOKBACK_DAYS = 800


def _within_band(a: float, b: float) -> bool:
    return abs(a - b) <= max(BAND_DOLLARS, BAND_PCT * max(abs(a), abs(b)))


def rhythm(days: List[date]) -> Optional[Tuple[str, int]]:
    """The cadence that the most recent gaps fit, and how many charges in a row
    fit it (counting back from the latest)."""
    if len(days) < 2:
        return None
    gaps = [(b - a).days for a, b in zip(days, days[1:])]
    best: Optional[Tuple[str, int]] = None
    off = 0.0
    for name, (typical, tol) in CADENCES.items():
        run = 0
        for gap in reversed(gaps):
            if abs(gap - typical) <= tol:
                run += 1
            else:
                break
        if not run:
            continue
        # Gaps of 13 to 16 days fit both every two weeks and twice a month: a tie goes to the
        # cadence nearest the run's usual gap, so pay on the 15th and the month's end (15, 16, 13)
        # is twice a month, and every other Friday (14) every two weeks (review, Nov 15, F10).
        miss = abs(median(gaps[-run:]) - typical)
        if best is None or run > best[1] - 1 or (run == best[1] - 1 and miss < off):
            best, off = (name, run + 1), miss
    return best


def _next(last: date, cadence: str, day: Optional[int] = None) -> date:
    """The charge after `last`. `day`: the day of the month a monthly one is on (`anchor_day`), so one
    on the 31st clamped to Feb 28 comes back to Mar 31, not the 28th from then on (review, Nov 15, F23)."""
    if cadence == "monthly":
        month = last.month + 1
        year = last.year + (month > 12)
        month = month - 12 if month > 12 else month
        want = last.day
        if day and day >= 28 and last.day >= 28:
            want = max(last.day, min(int(day), 31))
        for d in [want] + [x for x in (30, 29, 28) if x < want]:
            try:
                return date(year, month, d)
            except ValueError:
                continue
    if cadence == "yearly":
        try:
            return last.replace(year=last.year + 1)
        except ValueError:
            return last.replace(year=last.year + 1, day=28)
    if cadence == "semimonthly":
        return _semimonthly_next(last)
    return last + timedelta(days=round(CADENCES[cadence][0]))


def anchor_day(days: List[date]) -> int:
    """The day of the month a monthly stream is on, from its charge days (or its first, last and next
    dates): one at the month's end that a short month clamped (Jan 31, Feb 28) is on its latest day."""
    days = [d for d in days if d is not None]
    if not days:
        return 0
    if min(d.day for d in days) >= 28:
        return max(d.day for d in days)
    return days[-1].day


def stream_day(stream: Any) -> int:
    """`anchor_day` of a stored stream, for stepping it forward more than once."""
    return anchor_day([date.fromisoformat(stream[k]) for k in ("first_date", "last_date") if _get(stream, k)])


def _month_end(year: int, month: int) -> date:
    nxt = date(year + (month == 12), 1 if month == 12 else month + 1, 1)
    return nxt - timedelta(days=1)


def _semimonthly_next(last: date) -> date:
    """Twice a month is the 15th and the month's end (or the 1st and the
    15th), not every 15.2 days: after Oct 15 comes Oct 31, and after Feb 15,
    Feb 28, not Mar 2 (review, Nov 5). A payday moved earlier for a weekend
    still lands in its half: the 13th is the 15th's, the 29th the end's."""
    if last.day <= 3:
        return date(last.year, last.month, 15)
    if last.day <= 20:
        return _month_end(last.year, last.month)
    month = last.month + 1
    year = last.year + (month > 12)
    return date(year, month - 12 if month > 12 else month, 15)


def classify(rows: List[Any], today: date) -> Optional[Dict[str, Any]]:
    """One stream from one shop's charges on one account, oldest first."""
    days = [date.fromisoformat(r["authorized_date"] or r["date"]) for r in rows]
    found = rhythm(days)
    if not found:
        return None
    cadence, count = found
    on_rhythm = rows[-count:]
    amounts = [abs(r["amount"]) for r in on_rhythm]
    recent = amounts[-3:]
    variable = variable_without_last(amounts)
    needed = 2 if cadence == "yearly" else 3
    status = "established" if count >= needed else "early"
    last = days[-1]
    next_date = _next(last, cadence, anchor_day(days[-count:][-3:]))
    if today > next_date + timedelta(days=CADENCES[cadence][1] * 2):
        status = "ended"
    # A price change: the same amount every time, then a new one.
    previous, changed_on = None, None
    earlier = amounts[:-1][-3:]
    if len(earlier) >= 2 and not variable and all(abs(a - earlier[0]) < 0.01 for a in earlier) \
            and abs(amounts[-1] - earlier[-1]) >= 0.01:
        previous, changed_on = earlier[-1], last.isoformat()
    return {
        "cadence": cadence,
        "count": count,
        "average": round(sum(recent) / len(recent), 2),
        "last_amount": round(amounts[-1], 2),
        "previous_amount": previous,
        "price_changed_on": changed_on,
        "variable": variable,
        "first_date": days[-count].isoformat(),
        "last_date": last.isoformat(),
        "next_date": next_date.isoformat(),
        "status": status,
    }


def variable_without_last(amounts: List[float]) -> bool:
    """A stream whose amounts swing before the latest charge is variable; one
    steady stream with a new last amount is a price change, not variable."""
    earlier = amounts[:-1][-3:]
    if len(earlier) < 2:
        return False
    usual = median(earlier)
    if all(_within_band(a, usual) for a in earlier):
        return False
    # A price change seen from the next charges ([old, old, new], then [old, new, new]) is one steady
    # run then another, not a swing: read as variable it dropped out of Recurring for two cycles
    # (review, Nov 15, F11). Only with three earlier charges and the latest at the new price: two
    # amounts that differ are a swing as much as a step.
    if len(earlier) < 3 or not _within_band(amounts[-1], earlier[-1]):
        return True
    return not any(all(_within_band(a, earlier[0]) for a in earlier[:k])
                   and all(_within_band(a, earlier[-1]) for a in earlier[k:])
                   for k in range(1, len(earlier)))


# Plaid's groups for what is billed at a changing amount.
BILLED_PRIMARY = {"RENT_AND_UTILITIES", "LOAN_PAYMENTS"}
BILLED_DETAILED = {"GENERAL_SERVICES_INSURANCE", "BANK_FEES_INTEREST_CHARGE"}


def _is_bill(row: Any) -> bool:
    """Filed under Bills or one of its types (Rent, Internet and TV ...): by
    the category's kind, which detect() reads beside each charge."""
    if "category_kind" in row.keys():
        return row["category_kind"] == "bills"
    return row["category"] == "bills"


def _billed(row: Any) -> bool:
    return (_is_bill(row) or (row["pfc_primary"] or "") in BILLED_PRIMARY
            or (row["pfc_detailed"] or "") in BILLED_DETAILED or row["kind"] in ("transfer", "saving", "card_payment"))


def _kind(rows: List[Any], direction: str) -> str:
    """What the stream is, by most of its charges rather than the latest: one
    misfiled charge (a card payment filed as a purchase) used to turn a
    stream into a "subscription" (review, 2026-11-06). Rent, utilities,
    insurance and interest are bills by the bank's own label, whatever
    category they were filed under."""
    def most(test) -> bool:
        return sum(1 for r in rows if test(r)) * 2 > len(rows)

    if direction == "in":
        return "income" if most(lambda r: r["kind"] == "income") else "transfer"
    if most(lambda r: r["kind"] in ("transfer", "saving")):
        return "transfer"
    if most(lambda r: r["kind"] == "card_payment"):
        return "card_payment"
    if most(lambda r: _is_bill(r) or (r["pfc_primary"] or "") in BILLED_PRIMARY
            or (r["pfc_detailed"] or "") in BILLED_DETAILED):
        return "bill"
    return "subscription"


def habit(charges: List[Any], count: int, cadence: str) -> bool:
    """Shopping somewhere often, not a subscription: before the run on a
    rhythm there are at least as many charges again, and they neither keep
    the run's amount nor its rhythm. Greenpoint Wine's last three were two
    weeks apart; the nine before them came whenever, at $20 to $160. A
    subscription that changed price (Disney+) or skipped a month still kept
    one or the other, so it stays."""
    earlier = charges[:-count]
    if len(earlier) < count:
        return False
    usual = median(abs(r["amount"]) for r in charges[-count:])
    alike = sum(1 for r in earlier if _within_band(abs(r["amount"]), usual))
    days = [date.fromisoformat(r["authorized_date"] or r["date"]) for r in earlier + charges[-count:-count + 1]]
    typical, tol = CADENCES[cadence]
    gaps = [(b - a).days for a, b in zip(days, days[1:])]
    on_beat = sum(1 for g in gaps if abs(g - typical) <= tol)
    return alike * 2 < len(earlier) and on_beat * 2 < len(gaps)


# ── Several streams per shop ─────────────────────────────────────────────────
#
# Amazon Prime at $14.99 a month and ordinary Amazon purchases come from one
# shop on one card (gameplan item 15, Nov 6; the complaint Monarch's users
# make most, and what Copilot answers with an amount range and a day window).
# A stream you marked takes the charges that are its own, before the
# detector looks: an amount within its range (the one you set, else 5% or $2
# of its amount) on a date within its window of when it was expected (the
# days you set, else the cadence's tolerance). Every other charge there is
# ordinary shopping: it neither moves the stream on nor breaks it, and the
# detector finds its one stream per shop among what is left.


def _day(charge: Any) -> date:
    return date.fromisoformat(charge["authorized_date"] or charge["date"])


def _group(row: Any) -> Tuple[str, str, str]:
    return (row["merchant_key"], row["account_id"], row["direction"])


def window(stream: Any) -> float:
    """Days a charge may come early or late: yours, else the cadence's."""
    if stream["day_window"] is not None:
        return float(stream["day_window"])
    return CADENCES[stream["cadence"]][1]


def windows() -> Dict[str, int]:
    """Each cadence's tolerance in whole days, to prefill "within N days"."""
    return {name: int(tol) for name, (_, tol) in CADENCES.items()}


def in_band(stream: Any, amount: float) -> bool:
    """Whether an amount is this stream's: within the range you set, else the
    usual band (5% or $2) of its amount, or of its amount before a price
    change. One whose amounts swing, with no range set, takes any amount (a
    utility the detector found; it still takes one charge a cycle)."""
    a = abs(amount)
    if stream["amount_min"] is not None:
        return stream["amount_min"] - 0.005 <= a <= stream["amount_max"] + 0.005
    if stream["variable"]:
        return True
    return _within_band(a, stream["last_amount"]) or (
        stream["previous_amount"] is not None and _within_band(a, stream["previous_amount"]))


MAX_MISSED = 2      # going back, a stream may skip this many charges in a row


def chain(charges: List[Any], cadence: str, days: float, anchor: date) -> List[Any]:
    """The charges that keep one rhythm through `anchor`, oldest first: the
    one on (or within `days` of) the anchor, then back from it each a whole
    number of cycles earlier, then forward each within `days` of the date
    the one before it set. One a cycle: a second charge in the same window
    (or one between them) is not the stream's."""
    ordered = sorted(charges, key=_day)
    back: List[Any] = []
    edge = anchor
    for c in reversed([c for c in ordered if _day(c) <= anchor]):
        d = _day(c)
        if not back and (edge - d).days <= days:
            back.append(c)
            edge = d
            continue
        # By the calendar, as going forward: the 15th's next is the 15th.
        step = d
        for _ in range(MAX_MISSED + 1):
            step = _next(step, cadence)
            if abs((edge - step).days) <= days:
                back.append(c)
                edge = d
                break
            if step > edge:
                break
    back.reverse()
    out = list(back)
    expected = _next(_day(back[-1]) if back else anchor, cadence)
    for c in (c for c in ordered if _day(c) > anchor):
        d = _day(c)
        while expected + timedelta(days=days) < d:
            expected = _next(expected, cadence)          # it skipped a cycle
        if abs((d - expected).days) <= days:
            out.append(c)
            expected = _next(d, cadence)
    return out


def _rank(stream: Any) -> Tuple[int, int]:
    """Who takes charges first: yours, then the one found, then any of yours
    you said is not recurring (only so a purchase's sheet can still find it)."""
    if stream["source"] == "you" and stream["answer"] != "not_one":
        return (0, stream["id"])
    return (1 if stream["source"] == "found" else 2, stream["id"])


def claims(streams: List[Any], charges: List[Any]) -> Dict[int, List[Any]]:
    """Which of one shop's charges (one account, one direction) each stream
    takes, in turn, so no charge belongs to two."""
    out: Dict[int, List[Any]] = {}
    left = list(charges)
    for s in sorted(streams, key=_rank):
        if s["cadence"] not in CADENCES:
            out[s["id"]] = []
            continue
        if _get(s, "together"):
            taken = _together(s, left)
        else:
            taken = chain([c for c in left if in_band(s, c["amount"])], s["cadence"], window(s),
                          date.fromisoformat(s["last_date"]))
        out[s["id"]] = taken
        ids = {c["id"] for c in taken}
        left = [c for c in left if c["id"] not in ids]
    return out


def charges_of(conn: sqlite3.Connection, stream_id: int) -> List[Any]:
    """The charges one stream takes, oldest first: claims() over its shop's
    group, so a charge another stream there takes isn't counted twice (a
    stream's sheet, roadmap N14). LookupError for one that isn't there."""
    stream = conn.execute("SELECT * FROM recurring WHERE id = ?", (stream_id,)).fetchone()
    if stream is None:
        raise LookupError("no recurring payment {}".format(stream_id))
    here = conn.execute("SELECT * FROM recurring WHERE merchant_key = ? AND account_id = ? AND direction = ?",
                        (stream["merchant_key"], stream["account_id"], stream["direction"])).fetchall()
    return claims(here, group_charges(conn, stream["merchant_key"], stream["account_id"], stream["direction"]))[stream_id]


def payments(stream: Any, charges: List[Any]) -> List[Any]:
    """A stream's payments, oldest first: each charge, or for one paid in
    parts (rent as $1,500 and $900) each whole, for the parts' sum, so a
    part isn't read as a price change or a payment at another amount."""
    return bundle(charges) if _get(stream, "together") else list(charges)


def paid_on(stream: Any, paid: List[Any], due: date) -> Optional[Any]:
    """The payment that answers one of a stream's dates, or None while it is
    still to come: the one nearest it, within the stream's window and never
    more than half a cycle away (that one is another date's). The one rule for
    Safe to spend, the forecast and Left to spend: the detector reads only
    posted charges, so `next_date` stays on a bill the bank already holds as
    pending. `paid` is `payments(stream, charges_of(conn, stream["id"]))`."""
    near = min(paid, key=lambda c: abs((_day(c) - due).days), default=None)
    if near is None:
        return None
    return near if abs((_day(near) - due).days) <= min(window(stream), CADENCES[stream["cadence"]][0] / 2) else None


def still_due(conn: sqlite3.Connection, stream: Any, amount: float, held: bool = True) -> Callable[[date], float]:
    """What is still to come of one of a stream's dates, against a bank
    balance: `amount`, 0 once it is paid, or what is left of one paid in parts.
    `held`: the balance already holds pending charges (an available balance
    does; a current one, and any balance waiting for a deposit, does not)."""
    paid = payments(stream, [c for c in charges_of(conn, stream["id"]) if held or not c["pending"]])

    def left(due: date) -> float:
        got = paid_on(stream, paid, due)
        if got is None:
            return amount
        if _get(stream, "together") and not in_band(stream, got["amount"]):
            return max(0.0, amount - abs(float(got["amount"])))
        return 0.0
    return left


def edit_with_undo(conn: sqlite3.Connection, stream_id: int, cadence: str, kind: str, today: date,
                   amount_min: Any = None, amount_max: Any = None, day_window: Any = None) -> Dict[str, Any]:
    """A recurring payment changed from its own sheet (roadmap N14): how
    often, subscription or bill, its amount range and days early or late.
    It is "This repeats" said of its latest charge, so it works the same way
    and has the same Undo (`undo_mark`); the undo names that charge."""
    charges = charges_of(conn, stream_id)
    if not charges:
        raise ValueError("it has no charges to go by")
    tx = charges[-1]
    undo = mark_with_undo(conn, tx, cadence, kind, today, amount_min, amount_max, day_window)
    return dict(undo, tx_id=tx["id"])


def group_charges(conn: sqlite3.Connection, key: str, account: str, direction: str) -> List[Any]:
    """Every charge at one shop on one account in one direction, pending ones
    too (the purchase you are looking at may be one), oldest first."""
    sign = ">" if direction == "out" else "<"
    return conn.execute(
        "SELECT * FROM transactions WHERE removed = 0 AND merchant_key = ? AND account_id = ? AND amount {} 0 "
        "AND kind != 'refund' ORDER BY date, id".format(sign), (key, account)).fetchall()


def claimed_ids(conn: sqlite3.Connection, stream_ids: set) -> set:
    """The ids of the charges these streams take (the forecast leaves them out
    of everyday spending, and only them: Prime is run forward, the rest of
    Amazon is still everyday)."""
    if not stream_ids:
        return set()
    shops: Dict[Tuple[str, str, str], List[Any]] = {}
    for r in conn.execute("SELECT * FROM recurring"):
        shops.setdefault(_group(r), []).append(r)
    out: set = set()
    for group, here in shops.items():
        if not any(s["id"] in stream_ids for s in here):
            continue
        taken = claims(here, group_charges(conn, *group))
        for s in here:
            if s["id"] in stream_ids:
                out |= {c["id"] for c in taken[s["id"]]}
    return out


def detect(conn: sqlite3.Connection, today: date) -> int:
    since = (today - timedelta(days=LOOKBACK_DAYS)).isoformat()
    rows = conn.execute(
        "SELECT t.*, (SELECT c.kind FROM categories c WHERE c.id = t.category) AS category_kind "
        "FROM transactions t WHERE t.removed = 0 AND t.pending = 0 AND t.merchant_key != '' "
        "AND t.date >= ? AND t.kind != 'refund' ORDER BY t.merchant_key, t.account_id, t.date, t.id",
        (since,)).fetchall()
    groups: Dict[Tuple[str, str, str], List[Any]] = {}
    for r in rows:
        direction = "out" if r["amount"] > 0 else "in"
        groups.setdefault((r["merchant_key"], r["account_id"], direction), []).append(r)
    streams: Dict[Tuple[str, str, str], List[Any]] = {}
    for r in conn.execute("SELECT * FROM recurring ORDER BY id"):
        streams.setdefault(_group(r), []).append(r)
    found = 0
    seen: set = set()
    apps = store.app_accounts(conn)
    for group, charges in groups.items():
        here = streams.get(group, [])
        # Yours first: each takes its own charges and moves on by them.
        mine = [s for s in here if s["source"] == "you" and s["answer"] != "not_one"]
        taken = claims(mine, charges)
        for s in mine:
            if s["answer"] in ("yes", "") and _follow(conn, s, taken[s["id"]]):
                seen.add(s["id"])
        claimed = {c["id"] for t in taken.values() for c in t}
        left = [c for c in charges if c["id"] not in claimed]
        to_person = person(group, charges[-1], apps)
        if to_person:
            # Paid to a person: payments a few days apart are one payment in
            # parts (rent as $1,500 and $900), then the one amount that
            # keeps a rhythm among everything else paid to them.
            rest = _p2p_cluster(bundle(left), today)
        else:
            rest = _one_a_day(left)
        kept = next((s for s in here if s["source"] == "found"), None)
        written = _found(conn, group, rest, kept, today, to_person)
        if written is not None:
            found += 1
            seen.add(written)
        elif kept is not None and kept["answer"] == "yes" and _follow(conn, kept, claims([kept], left)[kept["id"]]):
            # One you said yes to, which the rules no longer find: followed.
            seen.add(kept["id"])
    _end_quiet(conn, today, seen)
    # A sync can make a merged shop private (a rule, a private shop list):
    # its partner's streams lose the name the merge gave them.
    rename_merged(conn)
    return found


def _found(conn: sqlite3.Connection, group: Tuple[str, str, str], charges: List[Any], kept: Optional[Any],
           today: date, to_person: bool = False) -> Optional[int]:
    """The detector's one stream for a shop, from the charges no stream of
    yours took. Returns its id when it found one."""
    key, account, direction = group
    stream = classify(charges, today) if charges else None
    if not stream:
        return None
    # A rhythm alone is a habit, not a subscription: dinner out every
    # Thursday at a different price each time recurs and is not billed.
    # An amount that swings is recurring only for what is billed that way
    # (power, phone, insurance) or for money arriving (a paycheck).
    billed = _billed(charges[-1]) or _kind(charges, direction) != "subscription"
    if stream["variable"] and direction == "out" and not billed:
        return None
    if direction == "out" and not billed and habit(charges, stream["count"], stream["cadence"]):
        # Not recurring: forget a row nobody answered, so it leaves the list.
        if kept is not None:
            conn.execute("DELETE FROM recurring WHERE id = ? AND answer = ''", (kept["id"],))
        return None
    if stream["cadence"] == "yearly" and stream["count"] == 2 and stream["status"] == "established" \
            and (not billed or to_person) \
            and not _within_band(abs(charges[-1]["amount"]), abs(charges[-2]["amount"])):
        # Twice, a year apart, at different amounts: worth asking, not
        # counting. Paid to a person, even labeled rent: two of the monthly
        # rent's months whose note differed ("Rent 1" for "🏠") are not a
        # yearly bill of $2,400.
        stream["status"] = "early"
    last = charges[-1]
    # In parts when most of its latest payments were.
    together = 1 if sum(1 for c in charges[-3:] if len(_parts(c)) > 1) * 2 > len(charges[-3:]) else 0
    parts = len(_parts(last))
    values = (stream_name(conn, key, last), stream["cadence"], stream["average"], stream["last_amount"],
              stream["previous_amount"], stream["price_changed_on"], 1 if stream["variable"] else 0,
              stream["first_date"], stream["last_date"], stream["next_date"], stream["count"], stream["status"],
              _kind(charges, direction), together, parts)
    if kept is not None:
        conn.execute(
            "UPDATE recurring SET name=?, cadence=?, average=?, last_amount=?, "
            "previous_amount=COALESCE(?, previous_amount), price_changed_on=COALESCE(?, price_changed_on), "
            "variable=?, first_date=?, last_date=?, next_date=?, count=?, status=?, kind=?, together=?, parts=? "
            "WHERE id=?", values + (kept["id"],))
        return kept["id"]
    return conn.execute(
        "INSERT INTO recurring (merchant_key, account_id, direction, name, cadence, average, last_amount, "
        "previous_amount, price_changed_on, variable, first_date, last_date, next_date, count, status, kind, "
        "together, parts, source) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'found')",
        (key, account, direction) + values).lastrowid


def _p2p_cluster(charges: List[Any], today: date) -> List[Any]:
    """A person paid by app is paid for more than one thing: rent at $1,500
    on the 1st, and $40 for dinner whenever. A transfer skips the habit
    check (it is billed), so the $40 would break rent's rhythm. Of the
    payee's charges, the ones at one amount (within the usual band) that keep
    a rhythm, the largest such set by money; all of them when none does."""
    clusters: List[List[Any]] = []
    for c in sorted(charges, key=lambda c: -abs(c["amount"])):
        home = next((cl for cl in clusters if _within_band(abs(c["amount"]), abs(cl[0]["amount"]))), None)
        if home is None:
            clusters.append([c])
        else:
            home.append(c)
    best, best_total = None, 0.0
    for cl in clusters:
        cl = sorted(cl, key=lambda c: (c["authorized_date"] or c["date"], c["id"]))
        if len(cl) < 2 or classify(cl, today) is None:
            continue
        total = sum(abs(c["amount"]) for c in cl)
        if total > best_total:
            best, best_total = cl, total
    return best if best is not None else charges


def _one_a_day(charges: List[Any]) -> List[Any]:
    """Several charges a day at one shop (two coffees) are one visit for rhythm."""
    by_day: Dict[str, Any] = {}
    for c in charges:
        by_day[c["authorized_date"] or c["date"]] = c
    return [by_day[d] for d in sorted(by_day)]


# ── One payment in parts ─────────────────────────────────────────────────────
#
# 2026-11-06: rent split between two people, each paying from their own
# accounts. The other person sends the full amount by Zelle; the owner's
# share goes to them by Venmo, split into two payments because of a transfer
# limit (say $1,500 and $900 on the 1st, from Venmo linked through Plaid as
# its own account). Neither part is rent: the whole is. A stream that is
# `together` takes the payments a few days apart as one, for their sum, on
# the first one's day; one you marked from a part ($900) is offered as the
# whole on Recurring ("Count as one $2,400 payment", `parts_offer`). The other
# person's Zelle of the full rent is on their own account: not in Safe to spend.

PART_DAYS = 3       # the parts of one payment go out within this many days of the first
MAX_PARTS = 6       # past this many payments in a few days, no search for which add up


def _get(row: Any, key: str) -> Any:
    try:
        return row[key]
    except (KeyError, IndexError):
        return None


def _parts(item: Any) -> List[Any]:
    return item["_parts"] if isinstance(item, dict) and "_parts" in item else [item]


def _whole(parts: List[Any]) -> Dict[str, Any]:
    """Parts as one payment: the largest part's row (rent's $1,500, which the
    bank labels rent, where the $900 may say transfer), on the first part's
    day, for their sum, carrying the parts."""
    d = dict(max(parts, key=lambda p: p["amount"]))
    d["date"], d["authorized_date"] = parts[0]["date"], parts[0]["authorized_date"]
    d["amount"] = round(sum(p["amount"] for p in parts), 2)
    d["_parts"] = list(parts)
    return d


def bundle(charges: List[Any], days: int = PART_DAYS) -> List[Dict[str, Any]]:
    """Payments within `days` of the first of them, as one each (a payment
    alone is one of one), oldest first."""
    out: List[Dict[str, Any]] = []
    run: List[Any] = []
    for c in sorted(charges, key=lambda c: (_day(c), c["id"])):
        if run and (_day(c) - _day(run[0])).days > days:
            out.append(_whole(run))
            run = []
        run.append(c)
    if run:
        out.append(_whole(run))
    return out


def _fit(parts: List[Any], stream: Any) -> Optional[List[Any]]:
    """The parts that make this stream's whole: of the sets of them whose sum
    is in its band, the one nearest its amount (rent, not rent and the $40
    dinner paid the same day), the more parts on a tie; None when none add
    up."""
    if len(parts) > MAX_PARTS:
        return parts if in_band(stream, sum(p["amount"] for p in parts)) else None
    fits = [list(c) for n in range(len(parts), 0, -1) for c in itertools.combinations(parts, n)
            if in_band(stream, sum(p["amount"] for p in c))]
    if not fits:
        return None
    return min(fits, key=lambda c: (round(abs(sum(p["amount"] for p in c) - stream["last_amount"]), 2), -len(c)))


def _together(stream: Any, charges: List[Any]) -> List[Any]:
    """The charges a stream in parts takes: each whole payment on its rhythm,
    every part of it, and the next one's first parts while the rest are still
    to come (so the $1,500 is filed as rent before the $900 arrives)."""
    wholes = [_whole(f) for f in (_fit(b["_parts"], stream) for b in bundle(charges)) if f]
    kept = chain(wholes, stream["cadence"], window(stream), date.fromisoformat(stream["last_date"]))
    taken = [p for w in kept for p in w["_parts"]]
    ids = {p["id"] for p in taken}
    expected = _next(_day(kept[-1]) if kept else date.fromisoformat(stream["last_date"]), stream["cadence"])
    for b in bundle([c for c in charges if c["id"] not in ids]):
        if abs((_day(b) - expected).days) <= window(stream) and b["amount"] < stream["last_amount"] \
                and not in_band(stream, b["amount"]):
            taken += b["_parts"]
    return taken


def person(group: Tuple[str, str, str], last: Any, apps: Dict[str, str]) -> bool:
    """Payments to a person: keyed by payee (Zelle from a bank), on a payment
    app's own account (Venmo linked), or a bank line naming only the app."""
    return bool(store.p2p_label(group[0]) or group[1] in apps or store.app_only(last))


def default_name(last: Any) -> str:
    """A stream's name from its latest charge. A payment to a person by app
    is named for the payee, not the app or the bank's line with its
    reference ("Zelle payment to ... Conf# ...")."""
    paid = store.p2p(last)
    return paid[2] if paid else (_get(last, "merchant_name") or _get(last, "name") or "")


def stream_name(conn: sqlite3.Connection, key: str, last: Any) -> str:
    """The name you gave the shop (migration 018), or the one shop's it is
    merged into (023), else `default_name`."""
    return store.shop_shown_name(conn, key) or default_name(last)


def due_name(conn: sqlite3.Connection, stream: Any) -> str:
    """The name a stream should have now: its shop's name of yours (merges
    included, as they count now), else its latest charge's. A stream with
    no charge left keeps its name unless the shop has one of yours."""
    last = _last_charge(conn, stream) or _last_charge(conn, stream, removed=True)
    return store.shop_shown_name(conn, stream["merchant_key"]) or (
        default_name(last) if last is not None else stream["name"])


def rename_streams(conn: sqlite3.Connection, key: str) -> int:
    """Every stream at a shop takes its name again, after you rename the
    shop or take its name back, merge or part it, or a shop it is merged
    with turns private or ordinary. With every charge removed, the bank's
    words on a removed one: never a name from before."""
    n = 0
    for stream in conn.execute("SELECT * FROM recurring WHERE merchant_key = ?", (key,)).fetchall():
        name = due_name(conn, stream)
        if name and name != stream["name"]:
            n += conn.execute("UPDATE recurring SET name = ? WHERE id = ?", (name, stream["id"])).rowcount
    return n


def merged_keys(conn: sqlite3.Connection) -> List[str]:
    """Every shop on either side of a merge (migration 023)."""
    try:
        return [r[0] for r in conn.execute("SELECT merchant_key FROM shop_merges UNION SELECT into_key FROM shop_merges")]
    except sqlite3.OperationalError:
        return []                # a database from before migration 023


def rename_merged(conn: sqlite3.Connection) -> int:
    """`rename_streams` for every merged shop, after privacy changes: a merge
    whose shop turns private stops counting (store.MERGED), so its partner's
    streams must stop carrying the private shop's name, and take it again
    when it is ordinary once more (review, Nov 8)."""
    return sum(rename_streams(conn, key) for key in merged_keys(conn))


def _last_charge(conn: sqlite3.Connection, stream: Any, removed: bool = False) -> Optional[sqlite3.Row]:
    """The latest charge at a stream's shop and account, either way the money
    goes; with `removed`, one the bank took back counts too."""
    return conn.execute(
        "SELECT * FROM transactions WHERE merchant_key = ? AND account_id = ? AND removed = " + ("1" if removed else "0") + " AND "
        + ("amount < 0" if stream["direction"] == "in" else "amount > 0") +
        " ORDER BY date DESC, id DESC LIMIT 1", (stream["merchant_key"], stream["account_id"])).fetchone()


def bank_name(conn: sqlite3.Connection, stream: Any) -> str:
    """A stream's name from the bank's words, whatever you renamed its shop:
    what Claude reads (agent.recurring_for_claude), so a name you typed never
    goes to Claude."""
    if not store.shop_shown_name(conn, stream["merchant_key"]):
        return stream["name"]
    last = _last_charge(conn, stream)
    return default_name(last) if last is not None else "A recurring payment"


def _latest(conn: sqlite3.Connection, stream: Any) -> Optional[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM transactions WHERE merchant_key = ? AND account_id = ? AND amount > 0 AND removed = 0 "
        "ORDER BY date DESC, id DESC LIMIT 1", (stream["merchant_key"], stream["account_id"])).fetchone()


def top_up(conn: sqlite3.Connection, stream: Any, apps: Optional[Dict[str, str]] = None) -> bool:
    """A transfer out of the bank that only tops up a payment app you've
    linked too ("Venmo" on checking, the day after Venmo paid the partner): the
    payments themselves are on the app's account."""
    if stream["direction"] != "out" or stream["kind"] != "transfer":
        return False
    apps = store.app_accounts(conn) if apps is None else apps
    if stream["account_id"] in apps:
        return False
    last = _latest(conn, stream)
    only = store.app_only(last) if last is not None else None
    return bool(only and only in apps.values())


def parts_offer(conn: sqlite3.Connection, stream: Any) -> Optional[Dict[str, Any]]:
    """For a stream of yours that takes one part of a payment to a person
    ($900, with $1,500 to the same person the same day each month): the
    parts and the whole, to offer it as one payment. None otherwise."""
    if _get(stream, "together") or stream["direction"] != "out" or stream["status"] != "established" \
            or stream["answer"] in ("not_one", "cancelled") or stream["cadence"] == "yearly":
        return None
    charges = group_charges(conn, stream["merchant_key"], stream["account_id"], "out")
    if not charges or not person(_group(stream), charges[-1], store.app_accounts(conn)):
        return None
    here = conn.execute("SELECT * FROM recurring WHERE merchant_key = ? AND account_id = ? AND direction = 'out'",
                        (stream["merchant_key"], stream["account_id"])).fetchall()
    taken = claims(here, charges)
    own = taken.get(stream["id"]) or []
    # Another bill of yours there is its own payment, not a part of this one.
    theirs = {c["id"] for s in here if s["id"] != stream["id"] and _rank(s)[0] == 0 for c in taken[s["id"]]}
    mine = {c["id"] for c in own}
    recent = [c for c in own if not c["pending"]][-3:]
    if len(recent) < 2:
        return None
    wholes = []
    for c in recent:
        with_it = [x for x in charges if x["id"] not in mine and x["id"] not in theirs and not x["pending"]
                   and abs((_day(x) - _day(c)).days) <= PART_DAYS]
        if not with_it:
            return None
        wholes.append(sorted([c] + with_it, key=lambda p: (_day(p), p["id"])))
    totals = [sum(p["amount"] for p in w) for w in wholes]
    if not all(_within_band(t, totals[-1]) for t in totals):
        return None
    return {"parts": sorted((round(p["amount"], 2) for p in wholes[-1]), reverse=True),
            "total": round(totals[-1], 2), "date": _day(wholes[-1][0]).isoformat()}


# What an Undo's snapshot (sent to the screen and back) may hold, field by field (review, Nov 15): a
# date that will not parse or an amount that is not a number would break every later forecast,
# Safe to spend and calendar read of the stream. The CHECKs in migrations 001/009 cover the rest.
_DATE_FIELDS = ("first_date", "last_date", "next_date", "price_changed_on")
_NUMBER_FIELDS = ("average", "last_amount", "previous_amount", "amount_min", "amount_max")
_COUNT_FIELDS = ("count", "parts", "day_window")
_NEEDED = ("first_date", "last_date", "average", "last_amount", "count", "parts")


def _check_snapshot(before: Dict[str, Any]) -> None:
    import math

    for f, v in before.items():
        if v is None:
            if f in _NEEDED:
                raise ValueError("the payment as it was is not one Money made")
            continue
        if f in _DATE_FIELDS:
            try:
                if not isinstance(v, str) or len(v) != 10:
                    raise ValueError
                date.fromisoformat(v)
            except ValueError:
                raise ValueError("the payment as it was is not one Money made")
        elif f in _NUMBER_FIELDS:
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                raise ValueError("the payment as it was is not one Money made")
        elif f in _COUNT_FIELDS:
            if isinstance(v, bool) or not isinstance(v, int) or v < 0:
                raise ValueError("the payment as it was is not one Money made")
        elif f == "answered_at" or f == "name":
            if not isinstance(v, str):
                raise ValueError("the payment as it was is not one Money made")
        elif isinstance(v, (dict, list)):
            raise ValueError("the payment as it was is not one Money made")


def _not_private(conn: sqlite3.Connection, row: Any, stream_id: int) -> None:
    """A private shop's stream is hidden from Recurring (privacy.StreamsApart), so no Undo sent from
    the screen may change it: its "before" came from the client (review, Nov 15, F1/F3)."""
    from apps.money import privacy

    if privacy.StreamsApart(conn).hides(row):
        raise LookupError("no recurring payment {}".format(stream_id))


TOGETHER_FIELDS = ("together", "parts", "average", "last_amount", "previous_amount", "price_changed_on",
                   "variable", "amount_min", "amount_max", "last_date", "next_date")


def count_together(conn: sqlite3.Connection, stream_id: int) -> Dict[str, Any]:
    """"Count as one payment", from Recurring: the stream becomes the whole
    of a payment in parts, so it takes every part and its amount is their
    sum. A range you set was for the one part, so it goes. Returns what its
    Undo needs."""
    from apps.money import privacy

    stream = conn.execute("SELECT * FROM recurring WHERE id = ?", (stream_id,)).fetchone()
    if stream is None or privacy.StreamsApart(conn).hides(stream):
        raise LookupError("no recurring payment {}".format(stream_id))
    offer = parts_offer(conn, stream)
    if offer is None:
        raise ValueError("those payments don't come in parts")
    undo = {"stream_id": stream_id, "before": {f: stream[f] for f in TOGETHER_FIELDS}}
    day = date.fromisoformat(offer["date"])
    conn.execute("UPDATE recurring SET together = 1, parts = ?, average = ?, last_amount = ?, previous_amount = NULL, "
                 "price_changed_on = NULL, variable = 0, amount_min = NULL, amount_max = NULL, last_date = ?, "
                 "next_date = ? WHERE id = ?",
                 (len(offer["parts"]), offer["total"], offer["total"], day.isoformat(),
                  _next(day, stream["cadence"]).isoformat(), stream_id))
    return undo


def undo_together(conn: sqlite3.Connection, stream_id: int, undo: Any) -> None:
    """Puts the stream back as it was before "Count as one payment"."""
    if not isinstance(undo, dict):
        raise ValueError("nothing to undo")
    try:
        if int(undo.get("stream_id")) != stream_id:
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError("that undo is for another payment")
    before = undo.get("before")
    if not isinstance(before, dict) or set(before) != set(TOGETHER_FIELDS):
        raise ValueError("the payment as it was is missing from the undo")
    row = conn.execute("SELECT * FROM recurring WHERE id = ?", (stream_id,)).fetchone()
    if row is None:
        raise LookupError("no recurring payment {}".format(stream_id))
    _not_private(conn, row, stream_id)
    if not row["together"]:
        # Only a stream "Count as one payment" made whole: nothing else is this Undo's to change.
        raise ValueError("that payment isn't counted as one")
    _check_snapshot(before)
    conn.execute("UPDATE recurring SET {} WHERE id = ?".format(", ".join("{} = ?".format(f) for f in TOGETHER_FIELDS)),
                 [before[f] for f in TOGETHER_FIELDS] + [stream_id])


def _follow(conn: sqlite3.Connection, mine: Any, charges: List[Any]) -> bool:
    """A stream you said recurs, moved on by the charges that are its own
    (`claims`), by its own rhythm, so the forecast and Coming up keep it.
    Without this one the rules no longer find (too few charges yet, a shop
    you also buy from whenever) would end once its date passed."""
    if _get(mine, "together"):
        # Whole payments only: a first part with the rest still to come
        # (`_together` takes it, so it is filed) doesn't move the stream on.
        charges = [b for b in bundle(charges) if in_band(mine, b["amount"])]
    newer = [c for c in charges if (c["authorized_date"] or c["date"]) > mine["last_date"]]
    if not newer:
        return False
    amounts = [abs(c["amount"]) for c in charges]
    last_day = _day(newer[-1])
    previous, changed_on = mine["previous_amount"], mine["price_changed_on"]
    if not mine["variable"] and abs(amounts[-1] - mine["last_amount"]) >= 0.01:
        previous, changed_on = mine["last_amount"], last_day.isoformat()
    recent = amounts[-3:]
    conn.execute(
        "UPDATE recurring SET last_amount=?, average=?, previous_amount=?, price_changed_on=?, last_date=?, "
        "next_date=?, count=?, parts=?, status='established' WHERE id=?",
        (round(amounts[-1], 2), round(sum(recent) / len(recent), 2), previous, changed_on, last_day.isoformat(),
         _next(last_day, mine["cadence"], anchor_day([_day(c) for c in newer[-3:]] if len(newer) > 1
                                                      else [date.fromisoformat(mine["last_date"]), last_day])
               ).isoformat(), mine["count"] + len(newer), len(_parts(newer[-1])),
         mine["id"]))
    return True


YOUR_KINDS = ("subscription", "bill")


def shop_charges(conn: sqlite3.Connection, tx: Any) -> List[Any]:
    """Every charge at this purchase's shop on its account, one a day, oldest
    first, pending ones too (the purchase you are looking at may be one)."""
    return _one_a_day(group_charges(conn, tx["merchant_key"], tx["account_id"], "out"))


def suggest(charges: List[Any]) -> str:
    """How often a shop charges, from the middle gap between its charges:
    the nearest cadence, or monthly with only one charge to go on."""
    days = [_day(c) for c in charges]
    gaps = [(b - a).days for a, b in zip(days, days[1:])]
    if not gaps:
        return "monthly"
    gap = median(gaps)
    return min(CADENCES, key=lambda name: abs(CADENCES[name][0] - gap) / CADENCES[name][0])


def suggest_for(conn: sqlite3.Connection, tx: Any) -> str:
    """How often a purchase like this one comes: from the shop's charges at
    about its amount, so Amazon's $14.99 is not timed by every other order."""
    if not tx["merchant_key"]:
        return "monthly"
    alike = [c for c in group_charges(conn, tx["merchant_key"], tx["account_id"], "out")
             if _within_band(abs(c["amount"]), abs(tx["amount"])) and not (c["private"] and access.is_partner())]
    return suggest(_one_a_day(alike))


def at_shop(conn: sqlite3.Connection, tx: Any) -> List[sqlite3.Row]:
    """Every stream at this purchase's shop on its account, money going out."""
    if not tx["merchant_key"] or tx["amount"] <= 0:
        return []
    return conn.execute("SELECT * FROM recurring WHERE merchant_key = ? AND account_id = ? AND direction = 'out' "
                        "ORDER BY id", (tx["merchant_key"], tx["account_id"])).fetchall()


def belongs(conn: sqlite3.Connection, tx: Any) -> Optional[sqlite3.Row]:
    """The stream this purchase is a charge of, if any: Prime's $14.99 is
    Prime's; a $40 order from the same shop is nobody's."""
    here = at_shop(conn, tx)
    if not here:
        return None
    taken = claims(here, group_charges(conn, tx["merchant_key"], tx["account_id"], "out"))
    for s in sorted(here, key=_rank):
        if any(c["id"] == tx["id"] for c in taken[s["id"]]):
            return s
    return None


def _amount(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        out = round(float(value), 2)
    except (TypeError, ValueError):
        raise ValueError("the amount range must be dollar amounts")
    if out != out or out in (float("inf"), float("-inf")):
        raise ValueError("the amount range must be dollar amounts")
    return out


def check_range(low: Any, high: Any, amount: float) -> Tuple[Optional[float], Optional[float]]:
    """An amount range you set: both ends or neither, above zero, low to
    high, and holding the purchase it was set from."""
    lo, hi = _amount(low), _amount(high)
    if lo is None and hi is None:
        return None, None
    if lo is None or hi is None:
        raise ValueError("give both ends of the amount range, or neither")
    if lo <= 0:
        raise ValueError("the amount range must be above $0")
    if lo > hi:
        raise ValueError("the amount range runs from the smaller amount to the larger")
    if not lo - 0.005 <= abs(amount) <= hi + 0.005:
        raise ValueError("this purchase (${:,.2f}) is outside that range".format(abs(amount)))
    return lo, hi


def check_window(value: Any, cadence: str) -> Optional[int]:
    """Days early or late you allow: a whole number under half the cycle (or
    two charges a cycle could both be its own)."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("within how many days must be a whole number")
    try:
        days = float(value)
    except (TypeError, ValueError):
        raise ValueError("within how many days must be a whole number")
    if days != int(days):
        raise ValueError("within how many days must be a whole number")
    most = int((CADENCES[cadence][0] - 0.01) // 2)
    if not 0 <= days <= most:
        raise ValueError("within how many days must be from 0 to {} for one {}".format(
            most, {"weekly": "a week", "biweekly": "every 2 weeks", "semimonthly": "twice a month",
                   "monthly": "a month", "yearly": "a year"}[cadence]))
    return int(days)


def _whole_of(conn: sqlite3.Connection, stream: Any, tx: Any) -> float:
    """The whole payment a part belongs to, of a stream paid in parts: the
    sum of the parts the stream took with it, else of those within a few
    days of it (the purchase alone when there are none)."""
    for charges in (charges_of(conn, stream["id"]),
                    group_charges(conn, tx["merchant_key"], tx["account_id"], "out")):
        for b in bundle(charges):
            if any(p["id"] == tx["id"] for p in b["_parts"]):
                return b["amount"]
    return tx["amount"]


def mark(conn: sqlite3.Connection, tx: Any, cadence: str, kind: str, today: date,
         amount_min: Any = None, amount_max: Any = None, day_window: Any = None) -> int:
    """"This repeats", from one purchase: a subscription or bill at its shop,
    on its account, as often as you say. If the purchase is already a charge
    of a stream, that stream becomes yours as you describe it; otherwise a
    new stream starts beside any the shop has ("Another one from this
    shop"). Its history is the shop's charges within its range and window,
    through this purchase. Its next date is the last charge's plus that
    rhythm, moved past today if it has already gone by, since you have just
    said it still comes."""
    if cadence not in CADENCES:
        raise ValueError("how often must be one of: {}".format(", ".join(CADENCES)))
    if kind not in YOUR_KINDS:
        raise ValueError("what it is must be a subscription or a bill")
    if not tx["merchant_key"]:
        raise ValueError("that purchase has no shop to follow")
    if tx["amount"] <= 0:
        raise ValueError("only money going out can be a subscription or a bill")
    target = belongs(conn, tx)
    # A range for a payment in parts is the whole's ($2,400 of rent), so it
    # holds the whole this purchase is a part of, not the part.
    lo, hi = check_range(amount_min, amount_max, _whole_of(conn, target, tx) if target is not None
                         and _get(target, "together") else tx["amount"])
    days = check_window(day_window, cadence)
    probe: Dict[str, Any] = dict(target) if target is not None else {
        "last_amount": abs(tx["amount"]), "previous_amount": None, "variable": 0}
    probe.update(cadence=cadence, amount_min=lo, amount_max=hi, day_window=days)
    # The charges your other streams here already take are theirs.
    others = [s for s in at_shop(conn, tx) if s["source"] == "you" and s["answer"] != "not_one"
              and (target is None or s["id"] != target["id"])]
    charges = group_charges(conn, tx["merchant_key"], tx["account_id"], "out")
    theirs = {c["id"] for t in claims(others, charges).values() for c in t}
    if probe.get("together"):
        # A part of a payment in parts: the stream stays the whole.
        free = [_whole(f) for f in (_fit(b["_parts"], probe) for b in bundle(
            [c for c in charges if c["id"] not in theirs])) if f]
    else:
        free = [c for c in charges if c["id"] not in theirs and in_band(probe, c["amount"])]
    history = chain(free, cadence, window(probe), _day(tx)) or [tx]
    days_seen = [_day(c) for c in history]
    amounts = [abs(c["amount"]) for c in history]
    recent = amounts[-3:]
    # A range wider than the usual band says it varies (a utility at $80 to
    # $140): run forward at its average, and no "price change" each month.
    variable = (lo is not None and not _within_band(lo, hi)) or variable_without_last(amounts) \
        or (lo is None and bool(probe["variable"]))
    anchor = anchor_day(days_seen[-3:])
    next_date = _next(days_seen[-1], cadence, anchor)
    while next_date < today:
        next_date = _next(next_date, cadence, anchor)
    last = history[-1]
    values = (cadence, kind, round(sum(recent) / len(recent), 2), round(amounts[-1], 2), 1 if variable else 0,
              days_seen[0].isoformat(), days_seen[-1].isoformat(), next_date.isoformat(), len(history), store.now(),
              lo, hi, days)
    if target is not None:
        conn.execute(
            "UPDATE recurring SET cadence=?, kind=?, average=?, last_amount=?, variable=?, first_date=?, "
            "last_date=?, next_date=?, count=?, answered_at=?, amount_min=?, amount_max=?, day_window=?, "
            "status='established', answer='yes', source='you' WHERE id=?", values + (target["id"],))
        return target["id"]
    return conn.execute(
        "INSERT INTO recurring (cadence, kind, average, last_amount, variable, first_date, last_date, next_date, "
        "count, answered_at, amount_min, amount_max, day_window, merchant_key, account_id, direction, name, "
        "status, answer, source) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'out',?,'established','yes','you')",
        values + (tx["merchant_key"], tx["account_id"], stream_name(conn, tx["merchant_key"], last))).lastrowid


# What "This repeats" may change on a stream, and so what its Undo puts back.
# Nothing here names the shop: the snapshot travels to the sheet and back,
# and a private purchase's sheet asks too.
UNDO_FIELDS = ("cadence", "kind", "average", "last_amount", "previous_amount", "price_changed_on", "variable",
               "first_date", "last_date", "next_date", "count", "status", "answer", "answered_at", "source",
               "amount_min", "amount_max", "day_window")


def mark_with_undo(conn: sqlite3.Connection, tx: Any, cadence: str, kind: str, today: date,
                   amount_min: Any = None, amount_max: Any = None, day_window: Any = None) -> Dict[str, Any]:
    """`mark`, and what its Undo needs: the stream it changed as it was
    before, or that it made a new one."""
    target = belongs(conn, tx)
    before = {f: target[f] for f in UNDO_FIELDS} if target is not None else None
    stream_id = mark(conn, tx, cadence, kind, today, amount_min, amount_max, day_window)
    return {"stream_id": stream_id, "created": target is None, "before": before}


def undo_mark(conn: sqlite3.Connection, tx: Any, undo: Any) -> None:
    """Puts back exactly what "This repeats" changed: a stream it made goes;
    one it changed (found or yours, answered or not) gets back its source,
    answer, rhythm, kind, range, window and history. Only a stream at this
    purchase's shop and account can be touched."""
    if not isinstance(undo, dict):
        raise ValueError("nothing to undo")
    try:
        stream_id = int(undo.get("stream_id"))
    except (TypeError, ValueError):
        raise ValueError("nothing to undo")
    row = conn.execute("SELECT * FROM recurring WHERE id = ? AND merchant_key = ? AND account_id = ? "
                       "AND direction = 'out'", (stream_id, tx["merchant_key"], tx["account_id"])).fetchone()
    if row is None:
        raise LookupError("no recurring charge {} at this purchase's shop".format(stream_id))
    if undo.get("created"):
        if row["source"] != "you":
            raise ValueError("that stream isn't one this made")
        conn.execute("DELETE FROM recurring WHERE id = ?", (stream_id,))
        return
    before = undo.get("before")
    if not isinstance(before, dict) or set(before) != set(UNDO_FIELDS):
        raise ValueError("the stream as it was is missing from the undo")
    _check_snapshot(before)
    try:
        conn.execute("UPDATE recurring SET {} WHERE id = ?".format(", ".join("{} = ?".format(f) for f in UNDO_FIELDS)),
                     [before[f] for f in UNDO_FIELDS] + [stream_id])
    except sqlite3.IntegrityError as exc:
        if "UNIQUE" not in str(exc):
            raise
        # Its place as the shop's found stream was taken by a sync since.
        raise ValueError("it changed since; change it from Recurring instead")


def _end_quiet(conn: sqlite3.Connection, today: date, seen: set) -> None:
    """A stream this pass neither found nor moved on (an off-rhythm charge
    broke its run, its amounts started to swing, or its charges stopped)
    ends once its next charge is well overdue, as classify ends one it still
    finds. Otherwise it stayed 'established' forever and the forecast kept
    projecting it (review, Nov 5). `seen` holds stream ids."""
    for r in conn.execute("SELECT id, cadence, next_date, day_window FROM recurring "
                          "WHERE status != 'ended' AND next_date IS NOT NULL").fetchall():
        if r["id"] in seen or r["cadence"] not in CADENCES:
            continue
        if today > date.fromisoformat(r["next_date"]) + timedelta(days=max(window(r), CADENCES[r["cadence"]][1]) * 2):
            conn.execute("UPDATE recurring SET status = 'ended' WHERE id = ?", (r["id"],))


def answer(conn: sqlite3.Connection, stream_id: int, value: str) -> None:
    if value not in ("", "yes", "not_one", "cancelled"):
        raise ValueError("answer must be yes, not_one or cancelled")
    if conn.execute("UPDATE recurring SET answer=?, answered_at=? WHERE id=?",
                    (value, store.now(), stream_id)).rowcount == 0:
        raise LookupError("no recurring charge {}".format(stream_id))


def active(conn: sqlite3.Connection, direction: str = "out") -> List[sqlite3.Row]:
    """What recurs and is still live. Never a payment app topping itself up
    from checking when the app is linked too (`top_up`): its payments are
    there, and Safe to spend and the forecast would count rent twice."""
    rows = conn.execute(
        "SELECT r.*, a.role AS account_role, a.name AS account_name, a.mask AS account_mask "
        "FROM recurring r JOIN accounts a ON a.id = r.account_id "
        "WHERE r.direction = ? AND r.status != 'ended' AND r.answer NOT IN ('not_one', 'cancelled') "
        "ORDER BY r.next_date", (direction,)).fetchall()
    apps = store.app_accounts(conn) if direction == "out" else {}
    return [r for r in rows if not (apps and top_up(conn, r, apps))]


# ── Payments to a person by app, as bills ────────────────────────────────────
#
# 2026-11-06: "Zelle we can just use the bank account with a notice
# for recurring transactions (rent)." Zelle has no API, so rent paid by Zelle
# is a line on the checking account that Plaid labels a transfer out, and
# Money files every transfer out as money between your own accounts: it
# never reached Coming up, Safe to spend's bills, the forecast's bills or
# Spending's Bills. That mapping stays. Instead the detector's stream for the
# payee (store.p2p keys it by payee, so a changing confirmation number does
# not break the rhythm) is offered on Recurring: "Count it as a bill" turns
# the stream into a bill of yours, its payments into bills in the category
# chosen (with a shop rule on the payee for the category), and each later
# payment the stream takes is filed the same way as it arrives
# (sorting.sort_new, `p2p_bill`). A payment to the same person off the
# stream's amount or day ($40 for dinner) stays a transfer. "Not a bill"
# answers the stream not_one, as anywhere on Recurring.

RENT_LIKE = 500.0       # a monthly payment this size or more is offered as rent


def p2p_of(conn: sqlite3.Connection, stream: Any) -> Optional[Dict[str, Any]]:
    """For a stream of payments to a person by app: the app's name (None
    when Plaid says it is one but the bank's words don't say which) and the
    payee. None for any other stream."""
    if stream["direction"] != "out":
        return None
    label = store.p2p_label(stream["merchant_key"])
    if label:
        return {"app": label, "payee": stream["name"]}
    last = conn.execute(
        "SELECT * FROM transactions WHERE merchant_key = ? AND account_id = ? AND amount > 0 AND removed = 0 "
        "ORDER BY date DESC, id DESC LIMIT 1", (stream["merchant_key"], stream["account_id"])).fetchone()
    if last is None:
        return None
    paid = store.p2p(last)
    if paid:
        return {"app": paid[0], "payee": paid[2]}
    only = store.app_only(last)
    if only:
        # "Venmo" and no one named: with Venmo linked it is Venmo topping
        # itself up, and its payments are on Venmo's own account; without,
        # it is all Money sees of them.
        if top_up(conn, stream):
            return None
        return {"app": only, "payee": only}
    if (last["pfc_detailed"] or "") in store.P2P_DETAILED:
        return {"app": None, "payee": stream["name"]}
    return None


def suggested_category(conn: sqlite3.Connection, stream: Any) -> str:
    """Bills › Rent for a payment the size of rent once a month or more
    often, else Bills (or whichever of them is there and shown)."""
    shown = {r["id"] for r in conn.execute("SELECT id FROM categories WHERE kind = 'bills' AND hidden = 0")}
    amount = stream["average"] if stream["variable"] else stream["last_amount"]
    if "rent" in shown and stream["cadence"] in ("weekly", "biweekly", "semimonthly", "monthly") \
            and amount >= RENT_LIKE:
        return "rent"
    if "bills" in shown:
        return "bills"
    top = conn.execute("SELECT id FROM categories WHERE kind = 'bills' AND parent IS NULL ORDER BY sort LIMIT 1"
                       ).fetchone()
    return top["id"] if top else "bills"


def p2p_bill(conn: sqlite3.Connection, tx: Any) -> Optional[sqlite3.Row]:
    """The bill of yours a new payment by app belongs to, if any: a stream
    counted as a bill from Recurring's notice takes it when it comes on the
    stream's day at its amount. Used by sorting to file it as a bill."""
    if tx["amount"] <= 0 or not tx["merchant_key"]:
        return None
    if not (store.p2p(tx) or (tx["pfc_detailed"] or "") in store.P2P_DETAILED
            or tx["account_id"] in store.app_accounts(conn)):
        return None
    stream = belongs(conn, tx)
    if stream is not None and stream["kind"] == "bill" and stream["source"] == "you" and stream["answer"] == "yes":
        return stream
    return None


BILL_TX_FIELDS = ("kind", "kind_source", "category", "category_source", "category_reason", "guess")


def bill_reason(app: Optional[str]) -> str:
    return "Your rule: a bill paid by {}".format(app or "app")


def count_as_bill(conn: sqlite3.Connection, stream_id: int, category: str) -> Dict[str, Any]:
    """"Count it as a bill", from Recurring's notice: the stream becomes a
    bill of yours, its payments become bills in `category`, and a shop rule
    on the payee files later ones there. Returns what its Undo needs: the
    stream, the payments and the rule as they were. Nothing in it names the
    payee beyond the stream's own name, which Recurring already shows."""
    from apps.money import sorting

    stream = conn.execute("SELECT * FROM recurring WHERE id = ?", (stream_id,)).fetchone()
    if stream is None:
        raise LookupError("no recurring payment {}".format(stream_id))
    # A private shop's stream first: "isn't a payment by app" for one would say it exists (Neon
    # review, Nov 22), where Recurring lists none.
    _not_private(conn, stream, stream_id)
    paid = p2p_of(conn, stream)
    if paid is None or stream["kind"] != "transfer":
        raise ValueError("that isn't a repeating payment by app")
    cat = conn.execute("SELECT id, kind FROM categories WHERE id = ?", (category,)).fetchone()
    if cat is None or cat["kind"] != "bills":
        raise ValueError("choose Bills or one of its types")
    here = conn.execute("SELECT * FROM recurring WHERE merchant_key = ? AND account_id = ? AND direction = 'out'",
                        (stream["merchant_key"], stream["account_id"])).fetchall()
    taken = claims(here, group_charges(conn, stream["merchant_key"], stream["account_id"], "out"))[stream_id]
    # Only what Money filed on its own: a payment you sorted by hand stays yours.
    moving = [c for c in taken if c["kind_source"] == "auto"]
    rule = conn.execute("SELECT * FROM rules WHERE merchant_key = ?", (stream["merchant_key"],)).fetchone()
    undo = {
        "stream_id": stream_id,
        "stream": {f: stream[f] for f in UNDO_FIELDS + ("name",)},
        "transactions": [dict({"id": c["id"]}, **{f: c[f] for f in BILL_TX_FIELDS}) for c in moving],
        "rule": ({f: rule[f] for f in ("label", "category", "private", "private_label")} if rule else None),
    }
    conn.execute("UPDATE recurring SET kind = 'bill', source = 'you', answer = 'yes', answered_at = ?, name = ? "
                 "WHERE id = ?", (store.now(), paid["payee"], stream_id))
    stamp = store.now()
    for c in moving:
        conn.execute("UPDATE transactions SET kind = 'spend', kind_source = 'you', category = ?, "
                     "category_source = 'rule', category_reason = ?, guess = 0, updated_at = ? WHERE id = ?",
                     (category, bill_reason(paid["app"]), stamp, c["id"]))
    # The payee's rule keeps the category; a private rule stays private.
    sorting.make_rule(conn, stream["merchant_key"], category, label=paid["payee"],
                      private=bool(rule and rule["private"]), private_label=rule["private_label"] if rule else "",
                      apply_to_past=False)
    return undo


def undo_bill(conn: sqlite3.Connection, stream_id: int, undo: Any) -> None:
    """Puts back exactly what "Count it as a bill" changed: the stream, its
    payments and the payee's rule."""
    if not isinstance(undo, dict):
        raise ValueError("nothing to undo")
    try:
        if int(undo.get("stream_id")) != stream_id:
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError("that undo is for another payment")
    row = conn.execute("SELECT * FROM recurring WHERE id = ?", (stream_id,)).fetchone()
    if row is None:
        raise LookupError("no recurring payment {}".format(stream_id))
    # "Count it as a bill" refuses a private shop's stream, so its Undo does too: every value here
    # came back from the screen, and a private shop's rule is what keeps its purchases private.
    _not_private(conn, row, stream_id)
    if row["kind"] != "bill" or row["source"] != "you":
        raise ValueError("that payment isn't counted as a bill")
    before = undo.get("stream")
    fields = UNDO_FIELDS + ("name",)
    if not isinstance(before, dict) or set(before) != set(fields):
        raise ValueError("the payment as it was is missing from the undo")
    _check_snapshot(before)
    try:
        conn.execute("UPDATE recurring SET {} WHERE id = ?".format(", ".join("{} = ?".format(f) for f in fields)),
                     [before[f] for f in fields] + [stream_id])
    except sqlite3.IntegrityError as exc:
        if "UNIQUE" not in str(exc):
            raise
        raise ValueError("it changed since; change it from Recurring instead")
    for t in undo.get("transactions") or []:
        if not isinstance(t, dict) or set(t) != {"id"} | set(BILL_TX_FIELDS):
            raise ValueError("a payment as it was is missing from the undo")
        # Only the stream's own payments, as "Count it as a bill" left them (filed by hand as a bill
        # by its rule), and never a private one: an id from anywhere else is refused.
        conn.execute("UPDATE transactions SET {} WHERE id = ? AND merchant_key = ? AND account_id = ? "
                     "AND private = 0 AND kind_source = 'you' AND category_source = 'rule'".format(
                         ", ".join("{} = ?".format(f) for f in BILL_TX_FIELDS)),
                     [t[f] for f in BILL_TX_FIELDS] + [t["id"], row["merchant_key"], row["account_id"]])
    rule = undo.get("rule")
    # An Undo never changes a rule's privacy: "Count it as a bill" kept it as it was, so there is
    # nothing of it to put back, and the values here came from the screen. Raising it made an
    # ordinary shop private from her Undo (Neon review, Nov 22); only he, with Face ID, does that.
    if rule is None:
        conn.execute("DELETE FROM rules WHERE merchant_key = ? AND private = 0", (row["merchant_key"],))
    elif isinstance(rule, dict):
        conn.execute("UPDATE rules SET label = ?, category = ? WHERE merchant_key = ? AND private = 0",
                     (str(rule.get("label") or ""), rule.get("category"), row["merchant_key"]))
