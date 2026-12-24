"""The airport board (docs/specs/date-night.md, "Statuses", "Phone", "Metrics").

A **target** is a restaurant × a release × the nights it is for × a party and a
time window: one line on the board. Targets are derived, not entered:

  * the person's drops (drop_alarms.plan_alarms: their stars, and every
    planned night not booked yet, for the partner never a surprise's), looked
    at from LOOKBACK before now, so a drop that has just happened is still on
    the board to be answered;
  * the nights already booked (a planned night confirmed by a tap, by Confirm,
    or by a confirmation email, server/mail_nights.py), shown as Booked;
  * and the person's own BoardTarget rows: a changed window, a skip, an
    outcome, Notify on.

`status_of` is the status machine, pure and tested on its own. Nothing here
asks a platform anything or books: the board links out (booking_links), and a
person says what happened.
"""

import json
from dataclasses import dataclass, field
from datetime import date as date_type
from datetime import datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from core import clock

from app.models import (
    BoardTarget,
    CalendarBlock,
    DropObservation,
    PlannedNight,
    Restaurant,
    Scan,
)
from app.services import booking_links, drop_alarms, settings_store
from app.services.booking_window import SPEED_NAMES, app_tz, fmt_short, has_release_rule, now_local, window_for

# ── The status machine ───────────────────────────────────────────────────────

PLANNED, UPCOMING, BE_READY, LIVE = "planned", "upcoming", "be_ready", "live"
BOOKED, MISSED, NOTIFY_ON, CHECK_RULE = "booked", "missed", "notify_on", "check_rule"
STATUSES = (PLANNED, UPCOMING, BE_READY, LIVE, BOOKED, MISSED, NOTIFY_ON, CHECK_RULE)
STATUS_LABELS = {
    PLANNED: "Planned", UPCOMING: "Upcoming", BE_READY: "Be ready", LIVE: "Live",
    BOOKED: "Booked", MISSED: "Missed", NOTIFY_ON: "Notify on", CHECK_RULE: "Check rule",
}

UPCOMING_WITHIN = timedelta(days=7)
BE_READY_WITHIN = timedelta(minutes=15)
LIVE_FOR = timedelta(minutes=10)
RULE_STALE = timedelta(days=60)
# How far back the board still shows a drop nobody has answered.
LOOKBACK = timedelta(hours=12)
# How long an answered drop stays on the board (it is in the history for good).
ANSWERED_FOR = timedelta(days=2)
# How recent a live check must be to say a night "has slots".
LIVE_CHECK_FRESH = timedelta(hours=3)
DROP_MODE_LEAD = timedelta(minutes=2)


def status_of(now: datetime, drop_at: Optional[datetime], *, booked: bool = False,
              outcome: Optional[str] = None, notify_on: bool = False, live_slots: bool = False,
              rule_problem: Optional[str] = None) -> str:
    """One target's status (the spec's table), in this order:

    1. **Booked**: confirmed, by a tap or a confirmation email.
    2. **Live** when a live check finds slots (after a miss too: that is a
       cancellation showing, and the board says so).
    3. **Notify on**: watching for cancellations after a miss.
    4. **Missed**: said so, or nobody answered by T+10 (gone after the drop).
    5. Before the drop: **Be ready** inside T−15 (being at the page beats
       doubting the rule then; the doubt is still said), else **Check rule**
       when the release rule is in doubt, **Upcoming** inside 7 days, else
       **Planned**.
    6. From the drop to T+10: **Live**.
    """
    if booked or outcome == BOOKED:
        return BOOKED
    if live_slots:
        return LIVE
    if notify_on:
        return NOTIFY_ON
    if outcome == MISSED:
        return MISSED
    if drop_at is None:
        return CHECK_RULE
    if now < drop_at:
        ahead = drop_at - now
        if ahead <= BE_READY_WITHIN:
            return BE_READY
        if rule_problem:
            return CHECK_RULE
        if ahead <= UPCOMING_WITHIN:
            return UPCOMING
        return PLANNED
    if now < drop_at + LIVE_FOR:
        return LIVE
    return MISSED


def rule_problem(restaurant: Any, now: datetime, verified_at: Optional[datetime] = None) -> Optional[str]:
    """Why a restaurant's release rule is in doubt, or None. Pure: reads the
    restaurant's fields and the last time the rule was seen to hold.

    "Unverified for 60 days" counts only a rule that was verified once
    (measured on Resy, or a drop watched and recorded): a rule never checked is
    every rule the research wrote, and flagging all of them would be noise.
    Sources that disagree (flag_note) are not a failed check: the card already
    says so with its ⚠, and a drop check settles it.
    """
    kind = getattr(restaurant, "drop_type", None)
    if kind in ("rolling", "monthly_1", "monthly_15"):
        if getattr(restaurant, "drop_hour", None) is None:
            return "No release time on file."
        if kind == "rolling" and getattr(restaurant, "days_out", None) is None:
            return "No days out on file."
    status = (getattr(restaurant, "link_status", None) or "").lower()
    if status.startswith(("dead", "unbookable", "error", "broken")):
        return "The booking link failed its last check."
    if verified_at is not None and now - verified_at > RULE_STALE:
        return "Release rule last verified {}.".format(fmt_short(verified_at.date()))
    return None


# ── Targets ──────────────────────────────────────────────────────────────────


def person_of(partner: bool) -> str:
    return drop_alarms.PARTNER if partner else drop_alarms.OWNER


def key_of(restaurant_id: int, drop_at: datetime) -> str:
    return "{}-{}".format(restaurant_id, drop_at.strftime("%Y%m%dT%H%M"))


def _hm(text: Optional[str]) -> Optional[Tuple[int, int]]:
    try:
        hour, minute = (int(part) for part in str(text).split(":")[:2])
    except (ValueError, TypeError):
        return None
    if not (0 <= hour < 24 and 0 <= minute < 60):
        return None
    return hour, minute


def window_label(start: Optional[str], end: Optional[str]) -> str:
    """"6:00–8:00pm", one half of the day said once when both share it."""
    a, b = _hm(start), _hm(end)
    if a is None or b is None:
        return ""
    left, right = clock.twelve(*a, words=False), clock.twelve(*b, words=False)
    if (a[0] < 12) == (b[0] < 12):
        left = left[:-2]
    return "{}–{}".format(left, right)


def valid_window(start: str, end: str) -> bool:
    a, b = _hm(start), _hm(end)
    return a is not None and b is not None and a < b


@dataclass
class Target:
    restaurant: Restaurant
    drop_at: datetime
    nights: List[date_type] = field(default_factory=list)
    planned: bool = False
    booked: bool = False
    row: Optional[BoardTarget] = None
    # Nights of this drop already booked while others are still to win (a
    # monthly release opens a month; one night booked is not the month).
    booked_nights: List[date_type] = field(default_factory=list)

    @property
    def key(self) -> str:
        return key_of(self.restaurant.id, self.drop_at)


def _blocked(db: Session) -> set:
    return {row.date for row in db.scalars(select(CalendarBlock).where(
        CalendarBlock.block_type.in_(drop_alarms.UNAVAILABLE_BLOCKS))).all()}


def _verified(db: Session, ids: List[int]) -> Dict[int, datetime]:
    """When each restaurant's rule was last seen to hold: Measure on Resy, or a
    drop watched and recorded as happening (drop checks)."""
    out: Dict[int, datetime] = {}
    if not ids:
        return out
    for row in db.scalars(select(DropObservation).where(
            DropObservation.restaurant_id.in_(ids),
            DropObservation.outcome.in_(("on_time", "already_open", "late", "early")))).all():
        if row.observed_at and (row.restaurant_id not in out or row.observed_at > out[row.restaurant_id]):
            out[row.restaurant_id] = row.observed_at
    for r in db.scalars(select(Restaurant).where(Restaurant.id.in_(ids))).all():
        if r.measured_at and (r.id not in out or r.measured_at > out[r.id]):
            out[r.id] = r.measured_at
    return out


def _live_slots(db: Session, now: datetime, ids: List[int]) -> set:
    """(restaurant id, night) pairs a check in the last few hours found open.
    Not, for the partner, on a surprise's date, a called-off one included: a
    Scan records no person, so his check of the place he had planned would
    light her target (viewer.surprise_dates; Neon review 2026-11-22, #24)."""
    if not ids:
        return set()
    from app import viewer

    hidden = viewer.surprise_dates(db)
    rows = db.scalars(select(Scan).where(
        Scan.restaurant_id.in_(ids), Scan.result.in_(("open", "partial")),
        Scan.checked_at >= now - LIVE_CHECK_FRESH)).all()
    return {(row.restaurant_id, row.date) for row in rows if row.date not in hidden}


def derive(db: Session, now: Optional[datetime] = None, partner: bool = False) -> Dict[str, Target]:
    """Every target of the person, keyed. Hers never name a surprise's night
    (drop_alarms.her_desired). Her own star on a surprise's restaurant, and
    her own rows for it, are hers as they were (2026-11-15: a restaurant gone
    from her board the day he planned a surprise there was the tell)."""
    now = now or now_local()
    person = person_of(partner)
    since = now - LOOKBACK
    if partner:
        desired = list(drop_alarms.her_desired(db, since, skipped=True).values())
    else:
        desired = drop_alarms.plan_alarms(db, since, skipped=True)

    planned_dates = {}
    hidden = set()                              # the partner's: a surprise's evening
    for night in db.scalars(select(PlannedNight).where(PlannedNight.status != "cancelled",
                                                       PlannedNight.date >= now.date())).all():
        if partner and night.surprise:
            hidden.add(night.date)
            continue
        planned_dates[night.date] = night

    out: Dict[str, Target] = {}
    for alarm in desired:
        nights = sorted(alarm.target_dates)
        planned = any(planned_dates.get(d) is not None and planned_dates[d].restaurant_id == alarm.restaurant.id
                      for d in nights)
        target = Target(restaurant=alarm.restaurant, drop_at=alarm.drop_at, nights=nights, planned=planned)
        out[target.key] = target

    # Nights booked: Booked, whichever way they were confirmed.
    for night in planned_dates.values():
        if night.restaurant_id is None or not drop_alarms.booked(night):
            continue
        restaurant = night.restaurant or db.get(Restaurant, night.restaurant_id)
        if restaurant is None:
            continue
        window = window_for(restaurant, night.date, now)
        opens = window.opens
        if window.state == "unknown":
            # No saved release rule: the table is booked all the same, so it stays here, on its own night.
            opens = datetime.combine(night.date, time())
        if opens is None:
            continue
        key = key_of(restaurant.id, opens)
        held = out.get(key)
        if held is None or not held.nights or held.nights == [night.date]:
            out[key] = Target(restaurant=restaurant, drop_at=opens, nights=[night.date], planned=True,
                              booked=True, row=held.row if held else None)
        else:
            # The drop is still open for its other nights: only this one is booked.
            held.booked_nights.append(night.date)
            held.booked_nights.sort()

    # The person's own rows: what they changed or said.
    for row in db.scalars(select(BoardTarget).where(BoardTarget.person == person)).all():
        if row.restaurant is None:
            continue
        key = key_of(row.restaurant_id, row.drop_at)
        if key in out:
            out[key].row = row
            continue
        # A row keeps the nights it was written with; one that became a
        # surprise's since is not hers to see lit up (a live check there).
        nights = [d for d in row.nights_list if d not in hidden]
        watching = row.notify_on_at is not None and any(d >= now.date() for d in nights)
        recent = row.outcome is not None and row.drop_at >= now - ANSWERED_FOR
        if watching or recent:
            out[key] = Target(restaurant=row.restaurant, drop_at=row.drop_at, nights=nights, row=row,
                              planned=any(d in planned_dates for d in nights))
    return out


def _defaults(db: Session) -> Tuple[int, str, str]:
    prefs = settings_store.get_all(db)
    return prefs.party_size, prefs.prime_window_start, prefs.prime_window_end


def utc_iso(local: datetime) -> str:
    """A New York wall-clock moment as a UTC instant, to the millisecond: the
    shape /api/sync's `now` has (core/mirror.iso), so the board's countdown
    and the app's clock offset (shared/store/clock.js) speak the same time,
    on a phone in Mexico City as in New York."""
    utc = local.replace(tzinfo=app_tz()).astimezone(timezone.utc)
    return utc.strftime("%Y-%m-%dT%H:%M:%S.") + "{:03d}Z".format(utc.microsecond // 1000)


def _drop_label(at: datetime) -> str:
    return "{} at {}".format(fmt_short(at.date()), clock.at(at))


def _booked_nights(target: Target, row: Optional[BoardTarget]) -> List[date_type]:
    """The nights of a target that are booked: all of them for a Booked
    target, else the ones booked beside it and the night a Booked answer names."""
    if target.booked:
        return list(target.nights)
    nights = set(target.booked_nights)
    if row is not None and row.outcome == BOOKED and row.outcome_night:
        nights.add(row.outcome_night)
    return sorted(nights)


def describe(target: Target, now: datetime, defaults: Tuple[int, str, str], verified: Dict[int, datetime],
             live: set) -> Dict[str, Any]:
    """One target as the board draws it."""
    r, row = target.restaurant, target.row
    party = (row.party if row and row.party else None) or defaults[0]
    start = (row.window_start if row and row.window_start else None) or defaults[1]
    end = (row.window_end if row and row.window_end else None) or defaults[2]
    problem = rule_problem(r, now, verified.get(r.id))
    has_slots = any((r.id, night) in live for night in target.nights)
    status = status_of(now, target.drop_at, booked=target.booked, outcome=row.outcome if row else None,
                       notify_on=bool(row and row.notify_on_at), live_slots=has_slots, rule_problem=problem)
    first = (row.outcome_night if row and row.outcome_night else None) or (target.nights[0] if target.nights else None)
    links = []
    for night in target.nights:
        url, filled = booking_links.filled_link(r.booking_url, night, party, start)
        links.append({"date": night.isoformat(), "label": fmt_short(night), "url": url, "filled": filled})
    primary = next((link for link in links if first and link["date"] == first.isoformat()), links[0] if links else None)
    speed = r.effective_speed_tier
    return {
        "key": target.key,
        "restaurant_id": r.id,
        "restaurant_name": r.name,
        "platform": r.platform,
        "platform_name": r.platform_name if r.platform else None,
        "speed_tier": speed,
        "speed_label": SPEED_NAMES.get(speed) if speed is not None else None,
        "drop_at": target.drop_at.isoformat(),
        "drop_at_utc": utc_iso(target.drop_at),
        "drop_label": _drop_label(target.drop_at),
        "nights": [{"date": d.isoformat(), "label": fmt_short(d)} for d in target.nights],
        "booked_nights": [{"date": d.isoformat(), "label": fmt_short(d)} for d in _booked_nights(target, row)],
        "night": first.isoformat() if first else None,
        "planned": target.planned,
        "party": party,
        "window_start": start,
        "window_end": end,
        "window_label": window_label(start, end),
        "status": status,
        "status_label": STATUS_LABELS[status],
        "rule_problem": problem,
        "answered": bool(row and row.outcome) or target.booked,
        "outcome": row.outcome if row else (BOOKED if target.booked else None),
        "booked_time": row.booked_time if row else None,
        "gone_at": row.gone_at if row else None,
        "notify_on": bool(row and row.notify_on_at),
        "skipped": bool(row and row.skipped),
        "link": primary,
        "links": links,
        "open_label": booking_links.open_label(r.booking_url),
        "seconds_until": (target.drop_at - now).total_seconds(),
    }


def describe_one(db: Session, target: Target, now: datetime) -> Dict[str, Any]:
    rid = target.restaurant.id
    out = describe(target, now, _defaults(db), _verified(db, [rid]), _live_slots(db, now, [rid]))
    out["next_steps"] = []
    return out


def find(db: Session, restaurant_id: int, drop_at: datetime, now: Optional[datetime] = None,
         partner: bool = False) -> Optional[Target]:
    targets = derive(db, now, partner)
    return targets.get(key_of(restaurant_id, drop_at))


def row_for(db: Session, target: Target, partner: bool) -> BoardTarget:
    row = target.row
    if row is None:
        row = BoardTarget(person=person_of(partner), restaurant_id=target.restaurant.id, drop_at=target.drop_at,
                          nights=json.dumps([d.isoformat() for d in target.nights]))
        db.add(row)
        target.row = row
    return row


# ── The Missed flow ──────────────────────────────────────────────────────────


def later_drops(db: Session, target: Target, night: Optional[date_type], now: datetime, partner: bool,
                shown: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Drops still ahead for this night: the board's own, and the person's
    starred restaurants' (a planned night chases only its own restaurant, so
    the board alone would never offer another for it)."""
    if night is None:
        return []
    out = [d for d in shown if d["key"] != target.key and d["seconds_until"] > 0
           and any(n["date"] == night.isoformat() for n in d["nights"])]
    seen = {d["restaurant_id"] for d in out} | {target.restaurant.id}
    star = Restaurant.partner_starred if partner else Restaurant.starred
    for r in db.scalars(select(Restaurant).where(star.is_(True), Restaurant.closed.is_(False))).all():
        if r.id in seen or not has_release_rule(r):
            continue
        window = window_for(r, night, now)
        if window.state == "upcoming" and window.opens is not None:
            out.append({"key": key_of(r.id, window.opens), "restaurant_name": r.name,
                        "drop_label": _drop_label(window.opens), "seconds_until": (window.opens - now).total_seconds(),
                        "nights": [{"date": night.isoformat()}]})
    return out


def next_steps(target: Target, described: Dict[str, Any], others: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """At most three, in the spec's order: the platform's notify for your
    window (a link out), the next drop for this night, a fallback."""
    steps: List[Dict[str, Any]] = []
    night = date_type.fromisoformat(described["night"]) if described.get("night") else None
    if night is not None:
        where = "{}, {}".format(fmt_short(night), described["window_label"])
        notify = booking_links.notify_step(target.restaurant.booking_url, night, described["party"], where,
                                           described["window_start"])
        if notify:
            steps.append(notify)
        later = sorted((o for o in others if o["key"] != described["key"] and o["seconds_until"] > 0
                        and any(n["date"] == night.isoformat() for n in o["nights"])),
                       key=lambda o: (o["seconds_until"], o["restaurant_name"]))
        if later:
            nxt = later[0]
            steps.append({"kind": "next_drop", "key": nxt["key"],
                          "label": "Next drop for {}: {}, {}".format(fmt_short(night), nxt["restaurant_name"],
                                                                      nxt["drop_label"])})
    steps.append({"kind": "fallback",
                  "label": "Call {} on the day about cancellations, or try the bar early.".format(
                      target.restaurant.name)})
    return steps[:3]


# ── History and metrics ──────────────────────────────────────────────────────

SEASONS = (("Winter", (12, 1, 2)), ("Spring", (3, 4, 5)), ("Summer", (6, 7, 8)), ("Fall", (9, 10, 11)))


def season_of(day: date_type) -> Tuple[str, date_type]:
    """("Fall", its first day): meteorological seasons, winter from Dec 1."""
    for name, months in SEASONS:
        if day.month in months:
            start_month = months[0]
            year = day.year - 1 if (start_month == 12 and day.month != 12) else day.year
            return name, date_type(year, start_month, 1)
    raise ValueError(day)


def _gone_seconds(row: BoardTarget) -> Optional[int]:
    parts = (row.gone_at or "").split(":")
    try:
        hour, minute = int(parts[0]), int(parts[1])
        second = int(parts[2]) if len(parts) > 2 else 0
    except (ValueError, IndexError):
        return None
    gone = row.drop_at.replace(hour=hour, minute=minute, second=second, microsecond=0)
    seconds = int((gone - row.drop_at).total_seconds())
    return seconds if seconds >= 0 else None


def _speed_bucket(seconds: int) -> str:
    if seconds < 60:
        return "gone in under a minute"
    if seconds < 300:
        return "gone within five minutes"
    return "gone later than five minutes"


def history(db: Session, now: Optional[datetime] = None, partner: bool = False) -> Dict[str, Any]:
    """The person's attempts (every outcome said), newest first, and the
    spec's numbers: date nights this month, tables booked this season, and a
    pattern per restaurant. No win rate, no streaks."""
    now = now or now_local()
    rows = list(db.scalars(select(BoardTarget).where(
        BoardTarget.person == person_of(partner), BoardTarget.outcome.isnot(None))
        .order_by(BoardTarget.drop_at.desc())).all())
    attempts = []
    for row in rows:
        name = row.restaurant.name if row.restaurant else "A restaurant"
        night = row.outcome_night or (row.nights_list[0] if row.nights_list else None)
        attempts.append({
            "id": row.id, "restaurant_id": row.restaurant_id, "restaurant_name": name,
            "drop_at": row.drop_at.isoformat(), "drop_label": _drop_label(row.drop_at),
            "night": night.isoformat() if night else None, "night_label": fmt_short(night) if night else None,
            "outcome": row.outcome, "booked_time": row.booked_time, "gone_at": row.gone_at,
            "notify_on": row.notify_on_at is not None,
        })

    # Date nights this month: the booked nights of this month, a surprise his
    # alone (for her it is a "Busy" evening, not a date night she can count).
    month_start = now.date().replace(day=1)
    next_month = (month_start + timedelta(days=32)).replace(day=1)
    nights = db.scalars(select(PlannedNight).where(
        PlannedNight.status != "cancelled", PlannedNight.date >= month_start, PlannedNight.date < next_month)).all()
    this_month = sum(1 for n in nights if drop_alarms.booked(n) and not (partner and n.surprise))

    season, season_start = season_of(now.date())
    booked_season = sum(1 for row in rows if row.outcome == BOOKED and row.drop_at.date() >= season_start)

    patterns = []
    by_place: Dict[int, List[BoardTarget]] = {}
    for row in rows:
        by_place.setdefault(row.restaurant_id, []).append(row)
    for rid, mine in by_place.items():
        timed = [s for s in (_gone_seconds(r) for r in mine if r.outcome == MISSED) if s is not None]
        if not timed:
            continue
        buckets: Dict[str, int] = {}
        for seconds in timed:
            buckets[_speed_bucket(seconds)] = buckets.get(_speed_bucket(seconds), 0) + 1
        words, count = max(buckets.items(), key=lambda kv: kv[1])
        name = mine[0].restaurant.name if mine[0].restaurant else "A restaurant"
        patterns.append({"restaurant_id": rid, "restaurant_name": name,
                         "line": "{}: {}, {} of {}".format(name, words, count, len(timed))})
    patterns.sort(key=lambda p: p["restaurant_name"])

    return {
        "attempts": attempts,
        "metrics": {
            "date_nights_this_month": this_month,
            "date_nights_line": "{} date night{} this month".format(this_month, "" if this_month == 1 else "s"),
            "tables_booked_this_season": booked_season,
            "season": season,
            "tables_line": "Tables booked this {}: {}".format(season.lower(), booked_season),
        },
        "patterns": patterns,
    }


def unknown_rules(db: Session, now: datetime, partner: bool = False) -> List[Dict[str, Any]]:
    """The places this person is waiting on whose release the app doesn't know:
    starred, or planned and not booked. One line each, since there is no drop
    to list and no alarm will come. A guest list has no release to know, and
    the partner's never comes from a surprise."""
    star = Restaurant.partner_starred if partner else Restaurant.starred
    planned = {n.restaurant_id for n in db.scalars(select(PlannedNight).where(
        PlannedNight.status != "cancelled", PlannedNight.date > now.date())).all()
        if n.restaurant_id is not None and not drop_alarms.booked(n) and not (partner and n.surprise)}
    rows = db.scalars(select(Restaurant).where(
        Restaurant.closed.is_(False), or_(star.is_(True), Restaurant.id.in_(sorted(planned) or [-1])))
        .order_by(Restaurant.name)).all()
    return [{"restaurant_id": r.id, "restaurant_name": r.name,
             "problem": rule_problem(r, now) or "No release rule on file."}
            for r in rows if r.drop_type != "none" and not has_release_rule(r)]


# ── The board ────────────────────────────────────────────────────────────────


def board(db: Session, now: Optional[datetime] = None, partner: bool = False) -> Dict[str, Any]:
    now = now or now_local()
    targets = derive(db, now, partner)
    ids = sorted({t.restaurant.id for t in targets.values()})
    defaults = _defaults(db)
    verified = _verified(db, ids)
    live = _live_slots(db, now, ids)
    described = [describe(t, now, defaults, verified, live) for t in targets.values()]
    described.sort(key=lambda d: (d["drop_at"], d["restaurant_name"]))
    # The Missed flow's steps ride on every missed target, so the board can
    # show them again after a reload, not only on the answer to Missed.
    for d in described:
        d["next_steps"] = []
        if d["outcome"] == MISSED:
            target = targets[d["key"]]
            night = date_type.fromisoformat(d["night"]) if d["night"] else None
            d["next_steps"] = next_steps(target, d, later_drops(db, target, night, now, partner, described))
    shown = [d for d in described if not d["skipped"]]
    skipped = [d for d in described if d["skipped"]]

    ahead = [d for d in shown if d["seconds_until"] > 0 and d["status"] != BOOKED]
    nxt = ahead[0] if ahead else None

    blocked = _blocked(db)
    by_night: Dict[str, Dict[str, Any]] = {}
    for d in shown:
        booked_here = {n["date"] for n in d["booked_nights"]}
        listed = {n["date"] for n in d["nights"]}
        for n in d["nights"] + [b for b in d["booked_nights"] if b["date"] not in listed]:
            day = date_type.fromisoformat(n["date"])
            if day < now.date():
                continue
            entry = by_night.setdefault(n["date"], {
                "date": n["date"], "label": n["label"],
                "week_of": (day - timedelta(days=(day.weekday() + 1) % 7)).isoformat(),
                "free": day not in blocked or d["planned"] or n["date"] in booked_here,
                "winnable": 0, "booked": False, "targets": []})
            entry["targets"].append(d["key"])
            if n["date"] in booked_here:
                entry["booked"] = True
            elif d["status"] != BOOKED and (d["seconds_until"] > 0 or d["status"] == LIVE):
                entry["winnable"] += 1
    nights = sorted(by_night.values(), key=lambda e: e["date"])

    return {
        "server_time": now.isoformat(),
        "server_now": utc_iso(now),
        "drop_mode_lead_seconds": int(DROP_MODE_LEAD.total_seconds()),
        "next": nxt,
        "targets": shown,
        "skipped": skipped,
        "unknown_rules": unknown_rules(db, now, partner),
        "nights": nights,
        "metrics": history(db, now, partner)["metrics"],
        "defaults": {"party": defaults[0], "window_start": defaults[1], "window_end": defaults[2]},
    }
