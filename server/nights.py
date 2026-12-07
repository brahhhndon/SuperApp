"""Date Night and Money together: what a night really cost, and surprises.

Only the merged server can read both sections, so the tie between them lives
here, and each section keeps knowing nothing of the other:

  * **A charge to its night.** Money asks every plan finder about each new
    purchase (apps/money/sorting.py PLAN_LINKS); this one answers when the
    shop is a restaurant the owner planned a night at, on that night or in the
    three days after (a bill can post late). Money records the tie.
  * **Surprises.** A night marked a surprise (Date Night, "Surprise") has its
    charge made private as it lands, under "Surprise date night", so the shop
    never shows in Money. The calendar side is Date Night's own.
  * **What a place costs.** `costs()` gives Date Night each night's charge and
    each place's usual bill, from the ties, and what is safe to spend until
    payday, so picking a place can show one against the other.

A private charge's amount is never given to Date Night: what Money hides it
does not hand to another screen or to the device's saved copy of it.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

PREFIX = "dining:"
SURPRISE_LABEL = "Surprise date night"
# A bill posts on the night or within three days of it.
POSTS_WITHIN_DAYS = 3

# Words in a card statement's merchant name that say nothing about which
# restaurant: payment processors' prefixes and legal suffixes.
NOISE = {"tst", "sq", "toast", "sp", "pp", "the", "restaurant", "rest", "nyc", "ny", "llc", "inc", "co",
         "bar", "and", "cafe", "kitchen", "new", "york"}


def words(text: Optional[str]) -> List[str]:
    return [w for w in re.findall(r"[a-z0-9]+", (text or "").lower().replace("'", "").replace("’", ""))
            if w not in NOISE]


def same_place(restaurant: str, merchant: str) -> bool:
    """Whether a statement line names the restaurant: every word of the
    restaurant's name among the merchant's ("TST* LE BERNARDIN NEW YORK" is Le
    Bernardin), or, for a name run together ("LEBERNARDIN"), the letters of
    one inside the other's when the name is long enough not to be a common
    word.

    A one-word name must be the whole line but for numbers and the words
    above: "Lilia" is not "LILIA NAILS", a different business on the same
    night (a store number, "LILIA 0412", is fine)."""
    mine, theirs = words(restaurant), words(merchant)
    if not mine or not theirs:
        return False
    extra = [w for w in theirs if w not in mine and not w.isdigit()]
    if len(set(mine)) == 1 and extra:
        return False
    if all(w in theirs for w in mine):
        return True
    joined_mine, joined_theirs = "".join(mine), "".join(theirs)
    return len(joined_mine) >= 6 and joined_mine in joined_theirs


def _nights(on_or_after: date, on_or_before: date) -> List[Dict[str, Any]]:
    from sqlalchemy import select

    from app.database import SessionLocal
    from app.models import PlannedNight

    session = SessionLocal()
    try:
        rows = session.scalars(select(PlannedNight).where(
            PlannedNight.date >= on_or_after, PlannedNight.date <= on_or_before,
            PlannedNight.status != "cancelled")).all()
        return [{"id": n.id, "date": n.date, "name": n.display_name, "surprise": bool(n.surprise),
                 "restaurant_id": n.restaurant_id} for n in rows]
    finally:
        session.close()


def find_night(_conn: sqlite3.Connection, row: Any) -> Optional[Dict[str, Any]]:
    """Money's plan finder: the planned night a purchase paid for, if any."""
    if row["amount"] <= 0:
        return None
    day = date.fromisoformat(row["authorized_date"] or row["date"])
    # Plaid's cleaned merchant name and the statement's own line, each on its
    # own: run together, "Lilia" + "LILIA NAILS" would read as one longer name.
    lines = [line for line in (row["merchant_name"], row["name"]) if line]
    nights = [n for n in _nights(day - timedelta(days=POSTS_WITHIN_DAYS), day)
              if any(same_place(n["name"], line) for line in lines)]
    if not nights:
        return None
    night = max(nights, key=lambda n: n["date"])   # the nearest night before the charge
    return {"key": "{}{}".format(PREFIX, night["id"]), "private": night["surprise"],
            "label": SURPRISE_LABEL if night["surprise"] else ""}


def register() -> None:
    """Called once at startup (server/main.py)."""
    from apps.money import sorting

    if find_night not in sorting.PLAN_LINKS:
        sorting.PLAN_LINKS.append(find_night)


def costs(conn: sqlite3.Connection, today: Optional[date] = None) -> Dict[str, Any]:
    """{nights: {night id: {amount, date} or {private: true}},
        places: {restaurant id: {usual, visits}}, safe: {...} or None}."""
    from apps.money import safe as money_safe

    today = today or date.today()
    links = conn.execute(
        "SELECT l.plan_key, t.amount, t.date, t.private FROM plan_links l "
        "JOIN transactions t ON t.id = l.transaction_id WHERE l.plan_key LIKE ? AND t.removed = 0",
        (PREFIX + "%",)).fetchall()
    by_night: Dict[int, Dict[str, Any]] = {}
    for link in links:
        night_id = int(link["plan_key"][len(PREFIX):])
        entry = by_night.setdefault(night_id, {"amount": 0.0, "date": link["date"], "private": False})
        entry["amount"] += float(link["amount"])
        entry["date"] = max(entry["date"], link["date"])
        entry["private"] = entry["private"] or bool(link["private"])

    places: Dict[int, List[float]] = {}
    if by_night:
        from sqlalchemy import select

        from app.database import SessionLocal
        from app.models import PlannedNight

        session = SessionLocal()
        try:
            for night in session.scalars(select(PlannedNight).where(PlannedNight.id.in_(list(by_night)))).all():
                spent = by_night[night.id]
                if night.restaurant_id and not spent["private"]:
                    places.setdefault(night.restaurant_id, []).append(spent["amount"])
        finally:
            session.close()

    nights = {
        str(k): ({"private": True} if v["private"] else {"amount": round(v["amount"], 2), "date": v["date"]})
        for k, v in by_night.items()
    }
    usual = {str(k): {"usual": round(sum(v) / len(v), 2), "visits": len(v)} for k, v in places.items()}

    stand = money_safe.compute(conn, today)
    safe = None
    if stand.get("connected"):
        safe = {"safe": stand["safe"], "payday": stand["payday"]["date"], "per_day": stand.get("per_day")}
    return {"nights": nights, "places": usual, "safe": safe}
