"""Date Night's mail consumer: a booking confirmation marks its night booked.

A Resy or OpenTable confirmation (schema.org FoodEstablishmentReservation, or
the sender's own wording, core/mail_extract.py) names a restaurant, a date and
a time. When a planned night on that date is at that restaurant, the night is
marked confirmed with the time, exactly what pressing Confirm in Date Night
records (apps/dining/app/routers/planned_nights.py `confirm_night`), and Notion's
Planned nights hears of it the same way.

Deliberately narrow, because it writes without a press:

* **Only an existing night.** Nothing is planned from an email; a booking for
  a date with no night, or a night at another place, is `no_match` and asked
  again on later runs (core/mail.py RETRY_DAYS), in case the night is planned
  after the booking.
* **Same place, by name.** The same rule Money uses to tie a charge to its
  night (server/nights.py `same_place`), in both directions.
* **The latest email wins.** One older than another already read about the
  same night (it waited for the night to be planned) changes nothing.
* **A cancellation changes nothing.** It is noted for the owner to act on.
* **The calendar hold is not moved.** Writing to his Google Calendar stays a
  press (planned_nights.py: "Creating a real Google Calendar event is always a
  button press"); the note says to press Confirm to move the hold.
* **A surprise stays a surprise.** Only `status` and `reservation_time` are
  written, the two fields Confirm writes; `viewer.night` still serves the
  partner a bare "Busy" for the night, and none of these routes are hers.

Lives in server/ because only the merged app reads both core/mail.py and
dining's database, like server/nights.py.
"""

from __future__ import annotations

import re
from datetime import date as date_type
from typing import Any, Callable, Optional

from core import mail
from server.nights import same_place

NAME = "dining"


def _matches(night: Any, restaurant: str) -> bool:
    name = night.display_name or ""
    return bool(name) and (same_place(name, restaurant) or same_place(restaurant, name))


def handle(item: mail.Item, session_factory: Optional[Callable[[], Any]] = None) -> mail.Outcome:
    fields = item.fields
    restaurant = (fields.get("restaurant") or "").strip()
    try:
        day = date_type.fromisoformat(fields.get("date") or "")
    except ValueError:
        return mail.Outcome("skipped", "no date in the booking")
    clock = fields.get("time") or ""
    if clock and not re.fullmatch(r"\d{2}:\d{2}", clock):
        clock = ""

    from sqlalchemy import select

    from app.models import PlannedNight

    if session_factory is None:
        from app.database import SessionLocal as session_factory  # noqa: N813
    session = session_factory()
    try:
        nights = session.scalars(select(PlannedNight).where(
            PlannedNight.date == day, PlannedNight.status != "cancelled")).all()
        night = next((n for n in nights if _matches(n, restaurant)), None)
        if night is None:
            return mail.Outcome("no_match", "no night planned at {} on {}".format(restaurant or "that place", day))
        if mail.superseded(item, lambda other: other.get("date") == day.isoformat()
                           and _matches(night, (other.get("restaurant") or "").strip())):
            return mail.Outcome("skipped", "a later email about {}'s night on {} was read already: "
                                "nothing changed".format(night.display_name, day))
        if (fields.get("status") or "confirmed") == "cancelled":
            return mail.Outcome("skipped", "a cancellation for {}'s night on {}: nothing changed; "
                                "unplan it in Date Night if it's off".format(night.display_name, day))
        if night.status == "confirmed" and (not clock or night.reservation_time == clock):
            return mail.Outcome("skipped", "already booked")
        night.status = "confirmed"
        if clock:
            night.reservation_time = clock
        session.commit()
        night_id = night.id
        held = bool(night.calendar_event_id)
        try:
            from core import attribution

            with attribution.as_person("me", "import"):
                attribution.note(session, attribution.edited, "night", night_id, commit=True)
        except Exception:                             # noqa: BLE001 — attribution never fails the write
            pass
    finally:
        session.close()

    try:
        from app.services import planned_nights_sync

        planned_nights_sync.after_change()
    except Exception:                                 # noqa: BLE001 — the five-minute pass carries it
        pass
    try:
        # A booked night is no longer chased: the drop alarms (his calendar's
        # and hers) follow in seconds, not at the next scheduled sync. These
        # are the alarm events, never the hold.
        from app.services import drop_alarms, partner_calendar

        drop_alarms.after_change()
        partner_calendar.after_change()
    except Exception:                                 # noqa: BLE001 — the scheduled sync carries it
        pass
    note = "night {} marked booked{}".format(night_id, " at " + clock if clock else "")
    if held and clock:
        note += "; the calendar hold still has its old time: press Confirm in Date Night to move it"
    return mail.Outcome("applied", note)


def register() -> None:
    mail.register("reservation", NAME, handle)
