"""Booking-window state and decayed-confidence verdicts.

A direct port of windowFor() and verdictFor() from the v9 artifact
(date-night-tracker-v9.jsx, lines 379-426). The wording of every verdict is
carried over unchanged — those sentences are the product.

One deliberate change from the artifact, and it is the reason prime_speed_tier
exists: verdicts and the "winnable" count are computed from a restaurant's
*effective* speed, which is prime_speed_tier when real 6-8 PM scans have
established one, and speed_tier otherwise. The artifact only ever knew the
whole-night number. Raoul's and Borgo rate "holds a while" for the night as a
whole and scanned gone at 6-8 PM every single time, and this app exists to plan
6-8 PM. When the two disagree, the verdict says so out loud rather than
quietly picking one — see `prime_override`.

Times are naive datetimes in the app's timezone (New York). Every drop hour in
the data is a New York wall-clock time, so that is the only frame in which the
arithmetic means anything.
"""

from dataclasses import dataclass, field
from datetime import date as date_type
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Sequence

from zoneinfo import ZoneInfo

from app.config import settings

MONTH_NAMES = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]
# Sunday-first, matching JavaScript's Date.getDay().
DOW_NAMES = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]

SPEED_NAMES = {
    0: "Gone in seconds",
    1: "Gone in minutes",
    2: "Holds a while",
    3: "Usually available",
}


def app_tz() -> ZoneInfo:
    return ZoneInfo(settings.app_timezone)


def now_local() -> datetime:
    """Wall-clock now in New York, as a naive datetime."""
    return datetime.now(app_tz()).replace(tzinfo=None)


def today_local() -> date_type:
    return now_local().date()


def js_weekday(d: date_type) -> int:
    """Sunday = 0, to match the open_days arrays carried over from the JS."""
    return (d.weekday() + 1) % 7


def fmt_short(d: date_type) -> str:
    """'Thu Aug 6' — the artifact's fmtShort()."""
    return "{} {} {}".format(DOW_NAMES[js_weekday(d)], MONTH_NAMES[d.month - 1][:3], d.day)


def days_between(a: datetime, b: datetime) -> int:
    """Whole days from a to b, both truncated to midnight. The artifact's
    daysBetween(), which is why a 23-hour gap across midnight counts as 1."""
    return (b.date() - a.date()).days


def _at_time(d: date_type, hour: Optional[int], minute: Optional[int]) -> datetime:
    return datetime(d.year, d.month, d.day, hour or 0, minute or 0)


def _previous_month_day(target: date_type, day: int) -> date_type:
    """The Nth of the month before `target`, rolling the year at January."""
    year = target.year
    month = target.month - 1
    if month == 0:
        month = 12
        year -= 1
    return date_type(year, month, day)


@dataclass
class Window:
    """The state of a restaurant's booking window for one target night."""

    # 'unknown': the place releases tables and the app has no rule to say when.
    state: str  # 'upcoming' | 'open' | 'closed' | 'guestlist' | 'unknown'
    opens: Optional[datetime] = None
    lead_days: Optional[int] = None   # days from now until the window opens
    since_days: Optional[int] = None  # days since the window opened

    def as_dict(self) -> Dict[str, Any]:
        return {
            "state": self.state,
            "opens": self.opens.isoformat() if self.opens else None,
            "opens_label": fmt_short(self.opens.date()) if self.opens else None,
            "lead_days": self.lead_days,
            "since_days": self.since_days,
        }


@dataclass
class Verdict:
    cls: str   # 'hot' | 'ok' | 'cold' | '' — drives the card's accent color
    head: str
    sub: str
    speed_used: Optional[int] = None
    prime_override: Optional[str] = None

    def as_dict(self) -> Dict[str, Any]:
        return {
            "cls": self.cls,
            "head": self.head,
            "sub": self.sub,
            "speed_used": self.speed_used,
            "speed_used_label": SPEED_NAMES.get(self.speed_used, None)
            if self.speed_used is not None
            else None,
            "prime_override": self.prime_override,
        }


def has_release_rule(restaurant: Any) -> bool:
    """Whether the app knows when this place releases a night: a rolling count
    of days or a monthly day, and the hour. Without one a starred place was 21
    alarms at midnight (review 2026-12-23, 2.3), and its card said "Opens Fri
    at 12:00am", so `window_for` answers 'unknown' for it. Everything that alerts asks this first."""
    if getattr(restaurant, "drop_hour", None) is None:
        return False
    if restaurant.drop_type == "rolling":
        return restaurant.days_out is not None
    return restaurant.drop_type in ("monthly_1", "monthly_15")


def window_for(restaurant: Any, target: date_type, now: datetime) -> Window:
    """Port of windowFor(r, target, now).

    `restaurant` is anything exposing drop_type, days_out, drop_hour,
    drop_minute and open_days_list — the ORM model, or a stub in tests —
    and optionally `open_dates_set`.

    Open dates (2026-10-21) are for a place no weekday rule describes: in a
    month where any date is listed, only the listed dates are open, whatever
    the weekday; a month with none listed falls back to Open days, so a
    month not yet published is not shown as closed. Tock's own list ends at
    its last released night (`open_dates_from_tock`): a night after it is not
    released, not closed, and is read by Open days and the release rule too.
    """
    if restaurant.drop_type == "none":
        return Window(state="guestlist")

    listed = getattr(restaurant, "open_dates_set", None)
    past_tocks_list = bool(listed) and target > max(listed) and getattr(restaurant, "open_dates_from_tock", False)
    if listed and not past_tocks_list and any((d.year, d.month) == (target.year, target.month) for d in listed):
        if target not in listed:
            return Window(state="closed")
    else:
        open_days = restaurant.open_days_list
        if open_days is not None and js_weekday(target) not in open_days:
            return Window(state="closed")

    if restaurant.drop_type not in ("monthly_1", "monthly_15") and restaurant.days_out is None:
        return Window(state="unknown")

    if restaurant.drop_type == "monthly_1":
        opens = _at_time(
            _previous_month_day(target, 1), restaurant.drop_hour, restaurant.drop_minute
        )
    elif restaurant.drop_type == "monthly_15":
        opens = _at_time(
            _previous_month_day(target, 15), restaurant.drop_hour, restaurant.drop_minute
        )
    else:  # rolling
        opens = _at_time(
            target - timedelta(days=restaurant.days_out), restaurant.drop_hour, restaurant.drop_minute
        )

    # The day is known and the hour is not: open if that day has passed.
    if restaurant.drop_hour is None and opens.date() >= now.date():
        return Window(state="unknown")

    return Window(
        state="upcoming" if opens > now else "open",
        opens=opens,
        lead_days=days_between(now, opens),
        since_days=days_between(opens, now),
    )


def _plural_days(n: int) -> str:
    return "{} day{}".format(n, "" if n == 1 else "s")


def verdict_for(
    restaurant: Any, window: Window, speed: Optional[int] = None
) -> Verdict:
    """Port of verdictFor(r, w).

    `speed` overrides which tier to judge by; it defaults to the restaurant's
    effective (prime-aware) tier. Pass speed_tier explicitly for whole-night
    reasoning or to check parity with the artifact.
    """
    if speed is None:
        speed = getattr(restaurant, "effective_speed_tier", None)
        if speed is None:
            speed = restaurant.speed_tier
    if speed is None:
        speed = 2

    platform = getattr(restaurant, "platform_name", None) or "the platform"
    override = _prime_override_note(restaurant, speed)

    if window.state == "upcoming":
        when = "{} at {}".format(fmt_short(window.opens.date()), restaurant.drop_label)
        if speed == 0:
            return Verdict(
                "hot",
                "Your only real shot — {}".format(when),
                "Be on {} with the date loaded and card saved. This one clears in seconds.".format(platform),
                speed,
                override,
            )
        if speed == 1:
            return Verdict(
                "hot",
                "Opens {}".format(when),
                "Book inside the first few minutes on {} and you'll get it.".format(platform),
                speed,
                override,
            )
        return Verdict(
            "hot",
            "Opens {}".format(when),
            "No alarm needed — just book sometime that day on {}.".format(platform),
            speed,
            override,
        )

    if window.state == "open":
        since = window.since_days or 0
        when_opened = "today" if since == 0 else "{} ago".format(_plural_days(since))
        ago = "opened " + when_opened

        if speed == 0:
            return Verdict(
                "cold",
                "Gone — window {}".format(ago),
                "Set a {} alert for cancellations, or plan on the walk-in bar.".format(platform),
                speed,
                override,
            )

        if speed == 1:
            if since <= 1:
                return Verdict(
                    "",
                    "Window {} — a slim chance remains".format(ago),
                    "Minutes-fast sellout, so even this fresh it's realistically cancellations only.",
                    speed,
                    override,
                )
            return Verdict(
                "cold",
                "Long gone — window {}".format(ago),
                "Past the point where anything but a cancellation would show up. Don't plan around this one.",
                speed,
                override,
            )

        if speed == 2:
            if since <= 7:
                return Verdict(
                    "ok",
                    "Opened {} — good odds".format(when_opened),
                    "Still inside the window where prime times are usually there.",
                    speed,
                    override,
                )
            if since <= 21:
                return Verdict(
                    "",
                    "Opened {} — thinning out".format(when_opened),
                    "Weeknights more likely than weekends at this point. Check specific times rather than assuming.",
                    speed,
                    override,
                )
            return Verdict(
                "cold",
                "Opened {} — likely tight".format(when_opened),
                "This far past the drop, treat it as a long shot except weekday off-peak. Worth a quick check, not a plan.",
                speed,
                override,
            )

        return Verdict(
            "ok",
            "Open on {} — should just be there".format(platform),
            "{}{}, and this tier rarely fills up regardless.".format(ago[0].upper(), ago[1:]),
            speed,
            override,
        )

    if window.state == "guestlist":
        return Verdict(
            "cold",
            "Guest list only, no public drop",
            "Get in once and ask your server to add you. Otherwise: walk-in bar, 30-45 min before open.",
            speed,
            override,
        )

    if window.state == "unknown":
        return Verdict(
            "",
            "Release time not known",
            "Nothing saved says when {} releases this night, so no alarm can be set for it. "
            "Fill in its drop on the Restaurants screen.".format(platform),
            speed,
            override,
        )

    return Verdict("cold", "Closed this night", "", speed, override)


def _prime_override_note(restaurant: Any, speed_used: Optional[int]) -> Optional[str]:
    """Say out loud when the 6-8 PM evidence disagrees with the reputation."""
    prime = getattr(restaurant, "prime_speed_tier", None)
    whole = getattr(restaurant, "speed_tier", None)
    if prime is None or whole is None or prime == whole or speed_used != prime:
        return None

    direction = "worse" if prime < whole else "better"
    return (
        "Whole-night reputation is “{}”, but live 6-8 PM scans came back {} "
        "(“{}”). Judged on the scans.".format(
            SPEED_NAMES.get(whole, whole), direction, SPEED_NAMES.get(prime, prime)
        )
    )


# ── Night assembly ───────────────────────────────────────────────────────────


@dataclass
class NightRow:
    restaurant: Any
    window: Window
    verdict: Verdict


@dataclass
class Night:
    date: date_type
    alarm: List[NightRow] = field(default_factory=list)
    open_now: List[NightRow] = field(default_factory=list)
    out: List[NightRow] = field(default_factory=list)
    clashes: List[List[NightRow]] = field(default_factory=list)


def _effective(restaurant: Any) -> int:
    speed = getattr(restaurant, "effective_speed_tier", None)
    if speed is None:
        speed = restaurant.speed_tier
    return 2 if speed is None else speed


_BY_ODDS = {"ok": 0, "": 1, "cold": 2}


def by_odds(verdict: Dict[str, Any], window: Dict[str, Any]) -> tuple:
    """Where a place whose window has opened goes in the night's list: the ones
    you can probably still get first, the ones that are gone last (2026-12-28;
    it was fastest-selling first, which opened every night on a list of
    refusals). Within a group, a table the platform just said is there leads,
    then the slower a place sells and the fresher its window, the better."""
    group = _BY_ODDS.get(verdict["cls"], 1)
    return (group, not (group == 0 and verdict.get("live")), -(verdict["speed_used"] or 0), window["since_days"] or 0)


def build_night(
    restaurants: Sequence[Any], target: date_type, now: Optional[datetime] = None
) -> Night:
    """Group every restaurant into the artifact's three buckets for one night."""
    now = now or now_local()
    rows = []
    for r in restaurants:
        w = window_for(r, target, now)
        rows.append(NightRow(restaurant=r, window=w, verdict=verdict_for(r, w)))

    alarm = sorted(
        [row for row in rows if row.window.state == "upcoming"],
        key=lambda row: (_effective(row.restaurant), row.window.lead_days or 0),
    )

    # Two fast-selling places dropping at the same minute is a real conflict:
    # you cannot chase both, so the UI asks you to pick one in advance.
    by_moment: Dict[str, List[NightRow]] = {}
    for row in alarm:
        if _effective(row.restaurant) > 1:
            continue
        opens = row.window.opens
        moment = "{}|{}:{}".format(opens.date().isoformat(), opens.hour, opens.minute)
        by_moment.setdefault(moment, []).append(row)
    clashes = [group for group in by_moment.values() if len(group) > 1]

    return Night(
        date=target,
        alarm=alarm,
        open_now=sorted(
            [row for row in rows if row.window.state == "open"],
            key=lambda row: by_odds(row.verdict.as_dict(), row.window.as_dict()),
        ),
        out=[row for row in rows if row.window.state in ("closed", "guestlist", "unknown")],
        clashes=clashes,
    )


def winnable_count(
    restaurants: Sequence[Any], target: date_type, now: Optional[datetime] = None
) -> int:
    """How many fast-selling places haven't dropped yet for this night.

    The number on a calendar cell. "Winnable" means you can still get it by
    being there at the drop, rather than by luck with a cancellation.
    """
    now = now or now_local()
    count = 0
    for r in restaurants:
        if _effective(r) > 1:
            continue
        if window_for(r, target, now).state == "upcoming":
            count += 1
    return count
