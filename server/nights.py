"""Date Night and Money together: what a night really cost, and surprises.

Only the merged server can read both sections, so the tie between them lives
here, and each section keeps knowing nothing of the other:

  * **A charge to its night.** Money asks every plan finder about each new
    purchase (apps/money/sorting.py PLAN_LINKS); this one answers when the
    shop is a restaurant the owner planned a night at, on that night or in the
    three days after (a bill can post late). Money records the tie.
  * **Surprises.** A night marked a surprise (Date Night, "Surprise") has its
    charge made private as it lands, under "Surprise date night", so the shop
    never shows in Money. Tickets and deposits are paid ahead, so a surprise
    claims a charge at its restaurant from the day it was planned, and one
    already in Money is hidden when Surprise is switched on (`hide_surprise`).
    One called off or removed still claims a late fee or deposit (`_called_off`).
    The calendar side is Date Night's own.
  * **What a place costs.** `costs()` gives Date Night each night's charge and
    each place's usual bill, from the ties, and what is safe to spend until
    payday, so picking a place can show one against the other.

A private charge's amount is never given to Date Night: what Money hides it
does not hand to another screen or to the device's saved copy of it.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

log = logging.getLogger(__name__)

PREFIX = "dining:"
ENDED_PREFIX = "surprise:"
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


def _nights(day: date) -> List[Dict[str, Any]]:
    """The nights a charge of `day` may have paid for: one on that day or the
    three before it, or a surprise still ahead that was planned by then."""
    from sqlalchemy import and_, or_, select

    from app.database import SessionLocal
    from app.models import PlannedNight

    session = SessionLocal()
    try:
        rows = session.scalars(select(PlannedNight).where(
            PlannedNight.date >= day - timedelta(days=POSTS_WITHIN_DAYS), PlannedNight.status != "cancelled",
            or_(PlannedNight.date <= day, and_(
                PlannedNight.surprise.is_(True),
                PlannedNight.created_at < datetime.combine(day + timedelta(days=1), datetime.min.time()))))).all()
        return [{"id": n.id, "date": n.date, "name": n.display_name, "surprise": bool(n.surprise)} for n in rows]
    finally:
        session.close()


def _called_off(day: date) -> List[Dict[str, Any]]:
    """The surprises that are not on any more, a charge of `day` may still be from: called off, or
    deleted, moved or planned over (EndedSurprise). A late fee or a deposit names the place as the bill
    would have. The same days as a live one's: from when it was planned to three after its evening."""
    from sqlalchemy import select

    from app.database import SessionLocal
    from app.models import EndedSurprise, PlannedNight

    since, by = day - timedelta(days=POSTS_WITHIN_DAYS), datetime.combine(day + timedelta(days=1), datetime.min.time())
    session = SessionLocal()
    try:
        off = session.scalars(select(PlannedNight).where(
            PlannedNight.surprise.is_(True), PlannedNight.status == "cancelled", PlannedNight.date >= since,
            PlannedNight.created_at < by)).all()
        ended = session.scalars(select(EndedSurprise).where(
            EndedSurprise.date >= since, EndedSurprise.planned_at < by)).all()
        return ([{"key": "{}{}".format(PREFIX, n.id), "name": n.display_name} for n in off]
                # Its own prefix: the night's id is another plan's by now, or may be, and this charge isn't that one's.
                + [{"key": "{}{}".format(ENDED_PREFIX, e.id), "name": e.name} for e in ended if e.name])
    finally:
        session.close()


def surprises_since(today: date) -> Optional[date]:
    """The day the oldest surprise a charge may still be from was planned, called off or not."""
    from sqlalchemy import func, select

    from app.database import SessionLocal
    from app.models import EndedSurprise, PlannedNight

    still = today - timedelta(days=POSTS_WITHIN_DAYS)
    session = SessionLocal()
    try:
        firsts = [session.scalar(select(func.min(PlannedNight.created_at)).where(
            PlannedNight.surprise.is_(True), PlannedNight.date >= still)),
            session.scalar(select(func.min(EndedSurprise.planned_at)).where(EndedSurprise.date >= still))]
        return min((f.date() for f in firsts if f), default=None)
    finally:
        session.close()


def _her_own(conn: sqlite3.Connection, row: Any) -> bool:
    """Whether a purchase is on the partner's own account."""
    owner = conn.execute("SELECT owner FROM accounts WHERE id = ?", (row["account_id"],)).fetchone()
    return owner is not None and owner[0] == "partner"


def _names(night_name: str, row: Any) -> bool:
    # Plaid's cleaned merchant name and the statement's own line, each on its
    # own: run together, "Lilia" + "LILIA NAILS" would read as one longer name.
    return any(same_place(night_name, line) for line in (row["merchant_name"], row["name"]) if line)


def find_night(conn: sqlite3.Connection, row: Any) -> Optional[Dict[str, Any]]:
    """Money's plan finder: the planned night a purchase paid for, if any."""
    if row["amount"] <= 0:
        return None
    day = date.fromisoformat(row["authorized_date"] or row["date"])
    nights = [n for n in _nights(day) if _names(n["name"], row)]
    if not nights:
        # Only when no plan that is on claims it, so dinner on a night they did go is never hidden by one
        # that was called off; and never on her own card, whose bill is not his surprise's.
        off = [] if _her_own(conn, row) else [n for n in _called_off(day) if _names(n["name"], row)]
        return {"key": off[0]["key"], "private": True, "label": SURPRISE_LABEL} if off else None
    been = [n for n in nights if n["date"] <= day]
    # The nearest night before the charge, else the next surprise it was paid ahead for.
    night = max(been, key=lambda n: n["date"]) if been else min(nights, key=lambda n: n["date"])
    # Dinner somewhere a surprise is also planned may be either one's bill: hidden, not guessed.
    private = any(n["surprise"] for n in nights)
    return {"key": "{}{}".format(PREFIX, night["id"]), "private": private,
            "label": SURPRISE_LABEL if private else ""}


def hide_surprise(night_id: int, switched_on: bool) -> None:
    """A surprise was planned, changed or switched on: hide what was already
    paid for it now, not at the next bank sync. Switching it on hides even a
    charge you had shown again. The next sync does the same work, so a failure
    here (Money busy or not set up) is logged and the night is saved anyway."""
    from apps.money import db as money_db
    from apps.money import sorting

    try:
        conn = money_db.connect()
        try:
            if switched_on:
                conn.execute("UPDATE plan_links SET hid = 0 WHERE plan_key = ?", ("{}{}".format(PREFIX, night_id),))
            sorting.link_recent(conn, date.today())
            if switched_on:
                # What it hid itself is marked so again: shown once more, it stays shown.
                conn.execute("UPDATE plan_links SET hid = (SELECT private FROM transactions t WHERE t.id = "
                             "transaction_id) WHERE plan_key = ?", ("{}{}".format(PREFIX, night_id),))
            conn.commit()
        finally:
            conn.close()
    except Exception:                              # noqa: BLE001
        log.exception("nights: a surprise's charges could not be hidden now; the next bank sync will try again")


def register() -> None:
    """Called once at startup (server/main.py)."""
    from app.services import surprises
    from apps.money import sorting

    for hooks, mine in ((sorting.PLAN_LINKS, find_night), (sorting.PLAN_SINCE, surprises_since),
                        (surprises.CHANGED, hide_surprise)):
        if mine not in hooks:
            hooks.append(mine)


def _made_since(night: Any, linked_at: str) -> bool:
    """Whether the night was made after the tie: SQLite gives a deleted night's
    id to the next one planned, which would take over the old dinner's cost."""
    from app.services.booking_window import app_tz

    if night.created_at is None:
        return False
    tied = datetime.strptime(linked_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return night.created_at.replace(tzinfo=app_tz(), microsecond=0) > tied


def costs(conn: sqlite3.Connection, today: Optional[date] = None) -> Dict[str, Any]:
    """{nights: {night id: {amount, date} or {private: true}},
        places: {restaurant id: {usual, visits}}, safe: {...} or None}."""
    from apps.money import safe as money_safe

    today = today or date.today()
    links = conn.execute(
        "SELECT l.plan_key, l.linked_at, t.amount, t.date, t.private, t.name, t.merchant_name FROM plan_links l "
        "JOIN transactions t ON t.id = l.transaction_id WHERE l.plan_key LIKE ? AND t.removed = 0",
        (PREFIX + "%",)).fetchall()
    by_night: Dict[int, Dict[str, Any]] = {}
    places: Dict[int, List[float]] = {}
    if links:
        from sqlalchemy import select

        from app.database import SessionLocal
        from app.models import PlannedNight

        session = SessionLocal()
        try:
            ids = {int(link["plan_key"][len(PREFIX):]) for link in links}
            planned = {n.id: n for n in session.scalars(select(PlannedNight).where(PlannedNight.id.in_(ids)))}
            for link in links:
                night = planned.get(int(link["plan_key"][len(PREFIX):]))
                # The name saves a night put back from Notion, which is newer than its own dinner's tie.
                if night is None or (_made_since(night, link["linked_at"]) and not _names(night.display_name, link)):
                    continue
                entry = by_night.setdefault(night.id, {"amount": 0.0, "date": link["date"], "private": False})
                entry["amount"] += float(link["amount"])
                entry["date"] = max(entry["date"], link["date"])
                entry["private"] = entry["private"] or bool(link["private"])
            for night_id, spent in by_night.items():
                place = planned[night_id].restaurant_id
                if place and not spent["private"]:
                    places.setdefault(place, []).append(spent["amount"])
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
