"""Planned nights and saved events, as the person asking may see them.

Every screen that is not Date Night or NYC Today itself (the day, the week
strip, Home, Today, the weekly check-in, search) reads both through here, so the
rules on what the partner sees are applied in one place and a new reader cannot
leave one out:

  * a surprise night is "Busy" to the partner, and one the owner called off is
    not mentioned at all;
  * saved events are each person's own.

`server/tests/test_seen.py` fails if another file in this folder names either
table, apart from the few it lists: the owner's own jobs, and the writers.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional, Sequence, Tuple

import city
from core import access

PARTNER_BUSY = "Busy"


def night_view(session, night) -> Dict[str, Any]:
    """A planned night as /api/day and /api/home show it, its name resolved."""
    from app.models import Restaurant

    if access.is_partner() and bool(getattr(night, "surprise", False)):
        # Not hers to read (the owner, 2026-11-11): the date is taken, and that is all.
        # Not even whether he has confirmed it: "planned", as viewer.night draws it.
        return {
            "id": night.id,
            "date": str(night.date)[:10] if night.date else None,
            "name": PARTNER_BUSY,
            "status": "planned",
            "time": None,
            "notes": "",
            "surprise": False,
            "locked": True,
        }
    name = night.custom_name
    if not name and night.restaurant_id:
        restaurant = session.get(Restaurant, night.restaurant_id)
        name = restaurant.name if restaurant else None
    return {
        "id": night.id,
        "date": str(night.date)[:10] if night.date else None,
        "name": name or "Planned",
        "status": night.status,
        "time": night.reservation_time,
        "notes": night.notes or "",
        "surprise": bool(getattr(night, "surprise", False)),
    }


def nights(session, first: date, last: Optional[date] = None, *,
           cancelled: bool = True, limit: Optional[int] = None) -> List[Dict[str, Any]]:
    """The planned nights from `first` to `last` (no `last`: every one after),
    in date order. For the partner, not a surprise the owner called off, which
    Date Night's own routes leave out too (viewer.called_off): to her that
    evening is simply free (Neon review of 2026-11-22, #9: /api/day drew it as a
    cancelled "Busy")."""
    from app import viewer
    from app.models import PlannedNight
    from sqlalchemy import select

    query = select(PlannedNight).where(PlannedNight.date >= first).order_by(PlannedNight.date)
    if last is not None:
        query = query.where(PlannedNight.date <= last)
    if not cancelled:
        query = query.where(PlannedNight.status != "cancelled")
    if limit is not None:
        query = query.limit(limit)
    return [night_view(session, n) for n in session.scalars(query).all() if not viewer.called_off(n)]


def saved_scope(person: Optional[str] = None) -> Tuple[str, List[str]]:
    """Whose saved events (and follows) are read, as an SQL clause and its arguments.

    NYC Today keeps them per verified email (`user_key`). The owner's are
    everyone's but the partner's, as it always was with one user; the partner's
    are hers and nothing of his. With no partner email known she has none.
    `person="owner"` is for what only the owner has, whoever is asking."""
    if person is None and access.is_partner():
        key = city.access_gate.user_key_for_email(access.viewer_email())
        return (" AND user_key = ?", [key]) if key else (" AND 0", [])
    return city.access_gate.saved_scope("owner")


def saved_events(columns: str, where: str, args: Sequence[Any], *, then: str = "",
                 then_args: Sequence[Any] = (), person: Optional[str] = None) -> Optional[List[tuple]]:
    """`columns` of the saved events matching `where`, only ever this person's.
    None when the file cannot be opened. The SQL is the caller's own text; a
    value from outside goes in `args`."""
    conn = city._saved_conn()
    if conn is None:
        return None
    try:
        scope, scope_args = saved_scope(person)
        return conn.execute(
            "SELECT {} FROM saved_events WHERE ({}){} {}".format(columns, where, scope, then),
            [*args, *scope_args, *then_args]).fetchall()
    finally:
        conn.close()


def saved_between(first: date, last: date, person: Optional[str] = None) -> List[Dict[str, Any]]:
    """The saved events between two dates, as Home, Today and the review list them."""
    from server import home

    rows = saved_events("event_date, title, venue, time", "event_date BETWEEN ? AND ?",
                        [first.isoformat(), last.isoformat()], person=person)
    return home.by_clock([{"date": d, "title": t, "venue": v or "", "time": tm or ""}
                          for d, t, v, tm in rows or []])
