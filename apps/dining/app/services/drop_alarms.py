"""Drop alarms: calendar events that tell you when to be at a keyboard.

The app already knows Torrisi's 30-day window opens Tuesday at 10:00 AM and
that you have nothing on the Saturday it unlocks. This is the part that says so
out loud, by writing a short event at the drop time with a popup reminder.
Google pushes it to the phone, and it lands in Apple Calendar too via the sync
that's already there — no extra service, no extra credentials.

Three rules keep it from becoming noise, all of them chosen deliberately:

  1. **Starred restaurants, and planned nights.** Every trackable drop would be
     about a dozen alarms a week. The shortlist is the filter, and a night
     planned but not booked yet adds its own restaurant's drop (2026-11-14).
  2. **Free nights only.** An alarm for a night you're in Santa Clara is worse
     than no alarm.
  3. **One alarm per drop moment, not per night.** A monthly release opens a
     whole month at once — Le Bernardin at 7 AM on the 1st unlocks all of
     September. That is one event listing the nights it unlocks, not thirty
     identical ones.

Reconciliation is a full diff every run: alarms appear when you star something,
and disappear when you unstar it, when the night fills up, or when the drop has
passed. Re-running changes nothing, which matters because it runs after every
calendar sync.
"""

import json
import logging
import math
import threading
from dataclasses import dataclass, field
from datetime import date as date_type
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from core import clock

from app.config import settings
from app.models import CalendarBlock, DropAlarm, PartnerDropAlarm, PlannedNight, Restaurant
from app.services import google_calendar
from app.services.booking_window import fmt_short, now_local, window_for
from app.services.google_calendar import ALARM_TAG_VALUE, APP_TAG_KEY, GoogleCalendarError

log = logging.getLogger(__name__)

# Nights that are already spoken for. 'maybe' is deliberately not here — a
# maybe night is exactly the kind you might still want to chase.
UNAVAILABLE_BLOCKS = ("busy", "booked")


@dataclass
class DesiredAlarm:
    restaurant: Restaurant
    drop_at: datetime
    target_dates: List[date_type] = field(default_factory=list)
    # The target nights that are surprises: never shown or pushed to the partner.
    surprise_dates: List[date_type] = field(default_factory=list)

    @property
    def key(self) -> Tuple[int, datetime]:
        return (self.restaurant.id, self.drop_at)

    def summary(self) -> str:
        if len(self.target_dates) == 1:
            return "Books open: {} — for {}".format(
                self.restaurant.name, fmt_short(self.target_dates[0])
            )
        return "Books open: {} — {} nights".format(
            self.restaurant.name, len(self.target_dates)
        )

    def description(self) -> str:
        lines = [
            "{} releases reservations now.".format(self.restaurant.name),
            "",
            "Free nights this unlocks:",
        ]
        lines.extend("  · {}".format(fmt_short(d)) for d in self.target_dates)
        lines.append("")

        speed = self.restaurant.effective_speed_tier
        if speed == 0:
            lines.append(
                "This one clears in seconds — be logged in on {} with the date "
                "loaded and a card saved before the drop.".format(
                    self.restaurant.platform_name
                )
            )
        elif speed == 1:
            lines.append(
                "Book inside the first few minutes on {}.".format(
                    self.restaurant.platform_name
                )
            )
        else:
            lines.append("No rush — book sometime today on {}.".format(
                self.restaurant.platform_name
            ))

        if self.restaurant.flag_note:
            lines.extend(["", "⚠ {}".format(self.restaurant.flag_note)])
        if self.restaurant.booking_url:
            lines.extend(["", self.restaurant.booking_url])
        lines.extend(["", "— Date Night Tracker"])
        return "\n".join(lines)


@dataclass
class AlarmSyncResult:
    ok: bool
    message: str
    created: int = 0
    updated: int = 0
    removed: int = 0
    skipped_unauthorized: bool = False


def _event_body(desired: DesiredAlarm) -> dict:
    start = desired.drop_at
    end = start + timedelta(minutes=15)
    return {
        "summary": desired.summary(),
        "description": desired.description(),
        "start": {"dateTime": start.isoformat(), "timeZone": settings.app_timezone},
        "end": {"dateTime": end.isoformat(), "timeZone": settings.app_timezone},
        "reminders": {
            "useDefault": False,
            "overrides": [
                {"method": "popup", "minutes": settings.alarm_reminder_minutes},
                {"method": "popup", "minutes": 0},
            ],
        },
        "transparency": "transparent",  # doesn't make you look busy
        # Anyone the calendar is shared with sees only that something is there:
        # an alarm can be for a surprise night, and names the restaurant.
        "visibility": "private",
        "extendedProperties": {"private": {APP_TAG_KEY: ALARM_TAG_VALUE}},
    }


def booked(night: PlannedNight) -> bool:
    """A night with a table: confirmed, or a reservation time written down.
    The same test the calendar hold uses (google_calendar.surprise_fields)."""
    return night.status == "confirmed" or bool(night.reservation_time)


OWNER, PARTNER = "owner", "partner"


def plan_alarms(db: Session, now: Optional[datetime] = None, person: str = OWNER) -> List[DesiredAlarm]:
    """What alarms *should* exist right now. Pure computation, no writes.

    `person` is whose drops (2026-11-14: his star and hers are apart). The
    owner's are the ones written to his Google Calendar and pushed to his
    phones: his stars, and every planned night. The partner's are hers alone,
    pushed to her phones and shown on her Launch pad and Needs-you: her stars,
    and the planned nights she can see. Hers never chase a surprise's night:
    it is "Busy" to her, so it is spoken for, the same as any busy evening, for
    every restaurant of hers alike. Her star on the surprise's restaurant is
    left exactly as it was (2026-11-15): her drops there vanishing the day he
    planned one was itself the tell. Only the surprise's own date is gone, and
    a busy night is gone from every drop of hers, so that says nothing.

    Which restaurants: the starred ones, and (2026-11-14) the restaurant of
    every planned night not booked yet, starred or not. Planning "Torrisi, Sat
    Dec 13" before its drop is the clearest way there is of saying that drop
    matters; until then the planning *removed* the one alarm the night needed.

    Which nights: a starred restaurant's free nights, as before. A planned
    night that is booked, or planned with no restaurant the app can chase, is
    spoken for and gets no alarm. One planned but not booked gets its own
    restaurant's alarm and only that one, even when the calendar reads it as
    taken: the hold the app put there for it reads back as "booked".

    A night that is a surprise is in `surprise_dates`, so nothing that reaches
    the partner (the release pushes, the Launch pad, Needs-you) names it:
    `for_viewer` and `push_due_alarms` leave it out for her.
    """
    now = now or now_local()
    horizon = now + timedelta(days=settings.alarm_horizon_days)
    hers = person == PARTNER

    open_planned = list(
        db.scalars(select(PlannedNight).where(PlannedNight.status != "cancelled")).all()
    )
    spoken_for = set()
    chasing: Dict[date_type, int] = {}
    surprises = set()
    for row in open_planned:
        if row.surprise:
            surprises.add(row.date)
        if booked(row) or row.restaurant_id is None or (hers and row.surprise):
            # Her drops never chase a surprise's night: it is "Busy" to her.
            spoken_for.add(row.date)
        else:
            chasing[row.date] = row.restaurant_id

    star = Restaurant.partner_starred if hers else Restaurant.starred
    restaurants = list(
        db.scalars(
            select(Restaurant).where(
                Restaurant.closed.is_(False),
                or_(star.is_(True), Restaurant.id.in_(sorted(set(chasing.values())) or [-1])),
            )
        ).all()
    )
    if not restaurants:
        return []

    # Look far enough ahead in target nights to cover the longest window: a
    # 30-day drop happening tomorrow is for a night 31 days out.
    max_days_out = max((r.days_out or 0) for r in restaurants)
    night_horizon = horizon + timedelta(days=max(max_days_out, 62))

    blocked = {
        row.date
        for row in db.scalars(
            select(CalendarBlock).where(CalendarBlock.block_type.in_(UNAVAILABLE_BLOCKS))
        ).all()
    }

    grouped: Dict[Tuple[int, datetime], DesiredAlarm] = {}

    def add(restaurant: Restaurant, night: date_type) -> None:
        window = window_for(restaurant, night, now)
        if window.state != "upcoming" or window.opens is None or window.opens > horizon:
            return
        key = (restaurant.id, window.opens)
        if key not in grouped:
            grouped[key] = DesiredAlarm(restaurant=restaurant, drop_at=window.opens)
        grouped[key].target_dates.append(night)

    by_id = {r.id: r for r in restaurants}
    first_night = now.date() + timedelta(days=1)
    for night, restaurant_id in chasing.items():
        if night >= first_night and restaurant_id in by_id:
            add(by_id[restaurant_id], night)

    for restaurant in restaurants:
        if not (restaurant.partner_starred if hers else restaurant.starred):
            continue
        night = first_night
        last_night = night_horizon.date()
        while night <= last_night:
            if night not in blocked and night not in spoken_for and night not in chasing:
                add(restaurant, night)
            night += timedelta(days=1)

    for alarm in grouped.values():
        alarm.target_dates.sort()
        alarm.surprise_dates = [d for d in alarm.target_dates if d in surprises]

    return sorted(grouped.values(), key=lambda a: (a.drop_at, a.restaurant.name))


def planned_for_viewer(db: Session, now: Optional[datetime] = None,
                       partner: Optional[bool] = None) -> List[DesiredAlarm]:
    """The drops of the person asking: his, or (the partner) hers. What the
    Launch pad, the Alarms panel's list and Needs-you show."""
    if partner is None:
        from app import viewer

        partner = viewer.partner()
    if partner:
        return plan_alarms(db, now, person=PARTNER)
    return plan_alarms(db, now)


def for_viewer(alarms: List[DesiredAlarm], partner: Optional[bool] = None) -> List[DesiredAlarm]:
    """The alarms as the person asking may see them. The owner sees them all;
    the partner never sees a surprise's night, so an alarm loses those dates
    and one that was only for a surprise is not there at all."""
    if partner is None:
        from app import viewer

        partner = viewer.partner()
    if not partner:
        return alarms
    out = []
    for alarm in alarms:
        hidden = set(alarm.surprise_dates)
        if not hidden:
            out.append(alarm)
            continue
        left = [d for d in alarm.target_dates if d not in hidden]
        if left:
            out.append(DesiredAlarm(restaurant=alarm.restaurant, drop_at=alarm.drop_at, target_dates=left))
    return out


def sync_alarms(db: Session, now: Optional[datetime] = None) -> AlarmSyncResult:
    """Make Google Calendar match what plan_alarms() says it should be."""
    if not settings.alarms_enabled:
        return AlarmSyncResult(ok=True, message="Drop alarms are disabled.")

    if not google_calendar.token_available():
        return AlarmSyncResult(
            ok=False,
            message=(
                "Drop alarms need Google Calendar. Authorize first — see "
                "scripts/authorize.py."
            ),
            skipped_unauthorized=True,
        )

    now = now or now_local()
    desired = {alarm.key: alarm for alarm in plan_alarms(db, now)}
    return _reconcile(db, desired, DropAlarm, google_calendar.insert_event,
                      google_calendar.patch_event, google_calendar.delete_event,
                      (GoogleCalendarError,), "Google Calendar request failed: {}")


# A night booked (the board's Booked, Confirm, a confirmation email) stops
# being chased, but his calendar's alarms for it stayed until the six-hourly
# sync, so the alarm still woke him for a table he had (2026-11-15). A change
# to a night now reconciles his calendar a few seconds later, as hers does.
AFTER_EDIT_SECONDS = 5
_owner_pending: Dict[str, Optional[threading.Timer]] = {"timer": None}
_owner_pending_lock = threading.Lock()


def after_change() -> None:
    """Reconcile HIS calendar's alarms a few seconds from now (debounced: a run
    of edits makes one sync). Nothing to do without his token. Never raises."""
    try:
        if not settings.alarms_enabled or not google_calendar.token_available():
            return
    except Exception:                                 # noqa: BLE001
        return

    def run() -> None:
        from app.database import SessionLocal

        session = SessionLocal()
        try:
            result = sync_alarms(session)
            log.info("drop alarms after an edit: %s", result.message)
        except Exception:                             # noqa: BLE001 — a thread must not die silently
            log.exception("drop alarms: the sync after an edit failed")
        finally:
            session.close()

    try:
        with _owner_pending_lock:
            old = _owner_pending.get("timer")
            if old is not None:
                old.cancel()
            timer = threading.Timer(AFTER_EDIT_SECONDS, run)
            timer.daemon = True
            _owner_pending["timer"] = timer
            timer.start()
    except Exception:                                 # noqa: BLE001
        log.exception("drop alarms: could not schedule the sync after an edit")


# One reconcile per ledger at a time (2026-11-15). Her calendar is reconciled
# by the scheduled job, the sync a few seconds after an edit (a Timer, which a
# cancel does not stop once it has started), the connect callback and her Sync
# button; two at once each inserted the same events, the second commit hit the
# ledger's unique key and rolled back, and its events were left on her calendar
# with no row to ever remove them. The app runs one process (Dockerfile:
# --workers 1), so a lock in it is enough.
_RECONCILE_LOCKS: Dict[str, threading.Lock] = {}
_LOCKS_LOCK = threading.Lock()


def _lock_for(ledger) -> threading.Lock:
    with _LOCKS_LOCK:
        return _RECONCILE_LOCKS.setdefault(ledger.__tablename__, threading.Lock())


def _reconcile(db: Session, desired: Dict[Tuple[int, datetime], DesiredAlarm], ledger, insert, patch, delete,
               known_errors: tuple, failure: str) -> AlarmSyncResult:
    """Make one calendar match `desired`: create, update and delete against
    `ledger`'s rows (DropAlarm for his calendar, PartnerDropAlarm for hers),
    each with its own calendar's three calls. Nothing is shared between the
    two but this code: his rows never meet her calendar, nor hers his.

    One at a time per ledger (_lock_for), reading the ledger once the lock is
    held, so a run that waited sees what the one before it wrote. A run that
    fails after inserting events (the commit included) removes them again, so
    no event is ever left without a ledger row."""
    with _lock_for(ledger):
        return _reconcile_locked(db, desired, ledger, insert, patch, delete, known_errors, failure)


def _reconcile_locked(db: Session, desired, ledger, insert, patch, delete, known_errors: tuple,
                      failure: str) -> AlarmSyncResult:
    existing = {
        (row.restaurant_id, row.drop_at): row
        for row in db.scalars(select(ledger)).all()
    }

    created = updated = removed = 0
    inserted: List[str] = []

    def undo_inserts() -> None:
        for event_id in inserted:
            try:
                delete(db, event_id)
            except Exception as exc:                  # noqa: BLE001 — best effort, said in the log
                log.warning("alarm sync: could not remove an event it had just made: %s", type(exc).__name__)

    # His ledger keeps which calendar each event went to (hers is always her
    # primary): an event made on a calendar he has since stopped writing to is
    # reached there, and an alarm still wanted moves to the current one.
    keeps_calendar = hasattr(ledger, "calendar_id")
    current = google_calendar.calendar_id(db) if keeps_calendar else None

    def elsewhere(row) -> dict:
        return google_calendar.event_calendar(db, row) if keeps_calendar else {}

    def fresh(row, alarm) -> None:
        row.calendar_event_id = insert(db, _event_body(alarm))
        inserted.append(row.calendar_event_id)
        if keeps_calendar:
            row.calendar_id = current

    try:
        for key, alarm in desired.items():
            row = existing.get(key)
            dates_json = json.dumps([d.isoformat() for d in alarm.target_dates])

            if row is None:
                event_id = insert(db, _event_body(alarm))
                inserted.append(event_id)
                made = ledger(
                    restaurant_id=alarm.restaurant.id,
                    drop_at=alarm.drop_at,
                    target_dates=dates_json,
                    calendar_event_id=event_id,
                )
                if keeps_calendar:
                    made.calendar_id = current
                db.add(made)
                created += 1
            elif row.calendar_event_id and elsewhere(row):
                # Written to the calendar he wrote to before: off that one,
                # onto the current one.
                delete(db, row.calendar_event_id, **elsewhere(row))
                fresh(row, alarm)
                row.target_dates = dates_json
                updated += 1
            elif row.target_dates != dates_json or not row.calendar_event_id:
                # The set of free nights this drop unlocks has changed — a night
                # filled up, or one came free. Same alarm, new contents.
                if row.calendar_event_id:
                    try:
                        patch(db, row.calendar_event_id, _event_body(alarm))
                    except Exception as exc:
                        if not getattr(exc, "event_gone", False):
                            raise
                        # Removed from the calendar by hand: one 404 stopped
                        # every later run. Written again instead.
                        fresh(row, alarm)
                else:
                    fresh(row, alarm)
                row.target_dates = dates_json
                updated += 1

        for key, row in existing.items():
            if key in desired:
                continue
            # Unstarred, the night filled up, or the drop has been and gone.
            if row.calendar_event_id:
                delete(db, row.calendar_event_id, **elsewhere(row))
            db.delete(row)
            removed += 1

        db.commit()
    except known_errors as exc:
        db.rollback()
        undo_inserts()
        return AlarmSyncResult(ok=False, message=str(exc))
    except Exception as exc:
        db.rollback()
        undo_inserts()
        log.exception("alarm sync failed")
        return AlarmSyncResult(ok=False, message=failure.format(exc))

    if not (created or updated or removed):
        message = "Alarms already up to date ({} scheduled).".format(len(desired))
    else:
        message = "Alarms updated: {} new, {} changed, {} cleared.".format(
            created, updated, removed
        )

    return AlarmSyncResult(
        ok=True, message=message, created=created, updated=updated, removed=removed
    )


def her_desired(db: Session, now: Optional[datetime] = None) -> Dict[Tuple[int, datetime], DesiredAlarm]:
    """HER drops, keyed as the ledger is: her stars and the planned nights she
    can see, never a surprise's night (plan_alarms person="partner"), and
    for_viewer's filter on top of that, so a surprise date could not reach her
    calendar even if plan_alarms erred."""
    mine = for_viewer(plan_alarms(db, now, person=PARTNER), partner=True)
    return {alarm.key: alarm for alarm in mine}


def sync_partner_alarms(db: Session, now: Optional[datetime] = None) -> AlarmSyncResult:
    """Make HER own Google Calendar match her drops (2026-11-14: "Let her sync
    to her own calendar, not mine").

    The same reconciliation as his, against her ledger (PartnerDropAlarm) and
    her calendar (services/partner_calendar.py: her token, her primary
    calendar). His DropAlarm rows and token.json are never touched."""
    from app.services import partner_calendar

    if not settings.alarms_enabled:
        return AlarmSyncResult(ok=True, message="Drop alarms are disabled.")
    if not partner_calendar.connected(db):
        return AlarmSyncResult(ok=False, message="Your own calendar is not connected.",
                               skipped_unauthorized=True)
    now = now or now_local()
    return _reconcile(db, her_desired(db, now), PartnerDropAlarm, partner_calendar.insert_event,
                      partner_calendar.patch_event, partner_calendar.delete_event,
                      (partner_calendar.PartnerCalendarError,), "Your calendar's request failed: {}")


# ── A push, beside the calendar event ────────────────────────────────────────

# The two release pushes (PRODUCT.md, "T−15 and T−2 before a release"; the
# notification budget allows exactly these two). The early one is "be ready":
# long enough to get to a keyboard. The last call is "be on the page now": a
# window that clears in seconds is not helped by an hour's warning.
#
# The early push went out at T−10 until 2026-11-06 while its kind was named
# `release-t15`; every doc, the settings screen's choices and the smart-states
# spec say T−15, so the timing moved to match the name.
PUSH_LEAD_MINUTES = 15
LAST_CALL_MINUTES = 2

# The job runs on the minute (jobs/scheduler.py), and a drop is on a minute, so
# T−2 is due at a tick to the second. A few seconds of slack covers a tick
# that lands a moment early by the clock's reckoning.
SLACK = timedelta(seconds=5)


def _minutes_to(drop_at: datetime, now: datetime) -> int:
    """Whole minutes to the drop, rounded up: 1:59.9 out is "2 min"."""
    return max(1, int(math.ceil((drop_at - now).total_seconds() / 60.0)))


def _for_nights(dates: List[str]) -> str:
    shown = []
    for raw in dates[:6]:
        try:
            shown.append(fmt_short(date_type.fromisoformat(str(raw))))
        except ValueError:
            shown.append(str(raw))
    line = ", ".join(shown)
    if len(dates) > 6:
        line += " and {} more".format(len(dates) - 6)
    return line


def _push_partner(title: str, body: str, url: str, kind: str, tag: str) -> bool:
    """A release push of hers: her phones only, not ntfy (his record). Whether
    it reached a phone; never raises."""
    try:
        from core import push

        result = push.send(title, body, url=url, tag=tag, kind=kind, person=push.PARTNER)
        return bool(isinstance(result, dict) and result.get("sent"))
    except Exception as exc:                          # noqa: BLE001 — her push never stops his
        log.warning("drop push: the partner's push failed (%s: %s)", type(exc).__name__, exc)
        return False


def push_due_alarms(db: Session, now: Optional[datetime] = None) -> str:
    """Push the drops about to happen: once at T−15, once at T−2.

    Drop alarms have only ever reached you as Google Calendar events. That is
    the right primary channel — it is a thing at a time, and Google's own
    reminders do the work — but it is a single point of failure: if the token
    has expired, the alarms are rows in a database and nothing else.

    This file used to say that failure was something the app "cannot see". It
    can: `sync_calendar` returns `ok=False` and says why. The sync job was
    logging that as a warning and returning normally, so the scheduler recorded
    a clean run — the information existed and was being thrown away. It raises
    now. This push is still worth having, as a second and independent path to
    the same fact, but it is no longer covering for something invisible.

    `core.notify` is already wired for job failures and goes straight to a
    phone, so this is a second, independent path to the same fact. It does not
    replace the calendar event; a drop worth being at a keyboard for is worth
    being told about twice.

    Each push is marked in the database rather than in `notify`'s in-memory
    state, which is per-process: a restart would re-send every alarm still
    inside the window, and a restart loop at 6:55 AM would push the same one
    every time the container came up. `pushed_at` is the early push (it was
    sent at T−10 under the same kind before 2026-11-06, so an alarm already
    told is not told again), `pushed_t2_at` the last call.

    Inside the last two minutes only the last call is sent: an early push that
    was missed (the server was down at T−15) would arrive saying "be ready"
    beside the one saying "now".
    """
    from core import notify

    now = now or now_local()
    early_by = now + timedelta(minutes=PUSH_LEAD_MINUTES) + SLACK
    last_by = now + timedelta(minutes=LAST_CALL_MINUTES) + SLACK

    due = list(
        db.scalars(
            select(DropAlarm)
            .where(
                DropAlarm.drop_at > now,
                DropAlarm.drop_at <= early_by,
                or_(
                    and_(DropAlarm.pushed_at.is_(None), DropAlarm.drop_at > last_by),
                    and_(DropAlarm.pushed_t2_at.is_(None), DropAlarm.drop_at <= last_by),
                ),
            )
            .order_by(DropAlarm.drop_at)
        ).all()
    )
    off_ledger = _off_the_ledger(db, now, early_by)
    if not due and not off_ledger:
        return "nothing dropping in the next {} minutes".format(PUSH_LEAD_MINUTES)

    sent = 0
    for alarm in due:
        last_call = alarm.drop_at <= last_by
        restaurant = db.get(Restaurant, alarm.restaurant_id)
        if restaurant is None:
            # The alarm outlived its restaurant. Marked so it is not
            # reconsidered every minute for the rest of the day.
            alarm.pushed_at = alarm.pushed_at or now
            alarm.pushed_t2_at = alarm.pushed_t2_at or now
            continue

        try:
            dates = json.loads(alarm.target_dates or "[]")
        except ValueError:
            dates = []
        title, body, kind, url = _release_words(restaurant, alarm.drop_at, now, last_call, dates)

        # One per alarm and push: two drops in the same minute are two
        # notifications, and the last call is a new one that alerts rather
        # than a quiet replacement of "be ready".
        tag = "{}-{}".format(kind, alarm.id)
        # His alarms are his alone (2026-11-14): they come from his stars, and a
        # star can be the start of a surprise not planned yet. Hers come from
        # her own stars, below (push_partner_drops).
        delivered = notify.send(title, body, priority="high", tags="alarm_clock",
                                url=url, kind=kind, tag=tag, person="owner")
        if delivered:
            # Only on delivery. An undelivered push that marked itself sent
            # would be the alarm silently not happening, which is the whole
            # failure this exists to cover for.
            if last_call:
                alarm.pushed_t2_at = now
            else:
                alarm.pushed_at = now
            # Kept as each one goes, not once at the end: a restart between
            # two deliveries would otherwise send the first one again.
            db.commit()
            sent += 1

    sent += _push_off_the_ledger(db, off_ledger, now, last_by)
    db.commit()
    total = len(due) + len(off_ledger)
    if sent == 0:
        return "{} due, none delivered — is NOTIFY_URL set?".format(total)
    return "pushed {} of {} due".format(sent, total)


def _off_the_ledger(db: Session, now: datetime, early_by: datetime) -> List[DesiredAlarm]:
    """His drops about to happen that the calendar ledger has no row for (the
    reconcile has not run since, or cannot: no token, an expired one, a
    failing run). Never raises: the ledger's pushes go out regardless."""
    from app.models import OwnerReleasePush

    try:
        known = {(row.restaurant_id, row.drop_at) for row in db.scalars(
            select(DropAlarm).where(DropAlarm.drop_at > now, DropAlarm.drop_at <= early_by))}
        stale = list(db.scalars(select(OwnerReleasePush).where(
            OwnerReleasePush.drop_at < now - timedelta(days=PUSH_MARKS_KEPT_DAYS))))
        for row in stale:
            db.delete(row)
        if stale:
            db.commit()
        return [a for a in plan_alarms(db, now) if now < a.drop_at <= early_by and a.key not in known]
    except Exception:                                 # noqa: BLE001
        log.exception("drop pushes: could not work out the drops off the calendar ledger")
        db.rollback()
        return []


def _push_off_the_ledger(db: Session, alarms: List[DesiredAlarm], now: datetime, last_by: datetime) -> int:
    from app.models import OwnerReleasePush
    from core import notify

    sent = 0
    for alarm in alarms:
        last_call = alarm.drop_at <= last_by
        mark = db.scalar(select(OwnerReleasePush).where(
            OwnerReleasePush.restaurant_id == alarm.restaurant.id,
            OwnerReleasePush.drop_at == alarm.drop_at))
        if mark is not None and (mark.pushed_t2_at if last_call else mark.pushed_at) is not None:
            continue
        title, body, kind, url = _release_words(
            alarm.restaurant, alarm.drop_at, now, last_call, [d.isoformat() for d in alarm.target_dates])
        tag = "{}-o{}-{}".format(kind, alarm.restaurant.id, int(alarm.drop_at.timestamp()))
        if notify.send(title, body, priority="high", tags="alarm_clock", url=url, kind=kind, tag=tag,
                       person="owner"):
            if mark is None:
                mark = OwnerReleasePush(restaurant_id=alarm.restaurant.id, drop_at=alarm.drop_at)
                db.add(mark)
            if last_call:
                mark.pushed_t2_at = now
            else:
                mark.pushed_at = now
            db.commit()
            sent += 1
    return sent


def _release_words(restaurant: Restaurant, drop_at: datetime, now: datetime, last_call: bool,
                   dates: List[str]) -> Tuple[str, str, str, str]:
    """(title, body, kind, url) of a release push, his or hers."""
    at = clock.at(drop_at)
    minutes = _minutes_to(drop_at, now)
    if last_call:
        # PRODUCT.md: "Be ready, then Drop mode". A tap opens Drop mode on
        # this restaurant's drop (the board, web/src/sections/dining/
        # components/DropMode.jsx): the countdown, then its booking page with
        # the night and party filled in at the release second.
        title = "{} opens in {} min".format(restaurant.name, minutes)
        body = "Books open at {} on {}. Be on the page now.".format(at, restaurant.platform_name)
        kind = "release-t2"
        url = "/dining#board?drop={}".format(restaurant.id)
    else:
        title = "Be ready: {} opens at {}".format(restaurant.name, at)
        body = "Books open in {} min on {}.".format(minutes, restaurant.platform_name)
        kind = "release-t15"
        url = "/dining#board"
    if dates:
        body += "\nFor {}".format(_for_nights([str(d) for d in dates]))
    return title, body, kind, url


PUSH_MARKS_KEPT_DAYS = 2


def push_partner_drops(db: Session, now: Optional[datetime] = None) -> str:
    """Her release pushes, at T−15 and T−2, for HER drops (2026-11-14).

    Her drops are plan_alarms(person="partner"): her stars and the planned
    nights she can see, never a surprise's night. They are worked out each minute rather than
    written, as there is no calendar of hers to write them to; what was sent
    is kept in partner_release_pushes so each goes once (the same reasons as
    DropAlarm.pushed_at). Her phones only, never ntfy, which is his record.
    """
    from app.models import PartnerReleasePush

    now = now or now_local()
    # A mark is needed only until its drop has passed: the table stays small.
    stale = list(db.scalars(select(PartnerReleasePush).where(
        PartnerReleasePush.drop_at < now - timedelta(days=PUSH_MARKS_KEPT_DAYS))))
    for row in stale:
        db.delete(row)
    if stale:
        db.commit()
    early_by = now + timedelta(minutes=PUSH_LEAD_MINUTES) + SLACK
    last_by = now + timedelta(minutes=LAST_CALL_MINUTES) + SLACK
    due = [a for a in plan_alarms(db, now, person=PARTNER) if now < a.drop_at <= early_by]
    if not due:
        return "nothing of hers dropping in the next {} minutes".format(PUSH_LEAD_MINUTES)

    sent = 0
    for alarm in due:
        last_call = alarm.drop_at <= last_by
        mark = db.scalar(select(PartnerReleasePush).where(
            PartnerReleasePush.restaurant_id == alarm.restaurant.id,
            PartnerReleasePush.drop_at == alarm.drop_at))
        if mark is not None and (mark.pushed_t2_at if last_call else mark.pushed_at) is not None:
            continue
        title, body, kind, url = _release_words(
            alarm.restaurant, alarm.drop_at, now, last_call, [d.isoformat() for d in alarm.target_dates])
        tag = "{}-p{}-{}".format(kind, alarm.restaurant.id, int(alarm.drop_at.timestamp()))
        if _push_partner(title, body, url, kind, tag):
            if mark is None:                       # written only once something was sent
                mark = PartnerReleasePush(restaurant_id=alarm.restaurant.id, drop_at=alarm.drop_at)
                db.add(mark)
            if last_call:
                mark.pushed_t2_at = now
            else:
                mark.pushed_at = now
            db.commit()
            sent += 1
    db.commit()
    return "pushed her {} of {} due".format(sent, len(due))
