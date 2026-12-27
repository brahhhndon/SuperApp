"""ORM models — the tables described in SPEC §5.

Vocabulary, so the strings below aren't guesswork:

  difficulty   how hard the restaurant is in general    very_hard|hard|medium|easy
  drop_type    when reservations are released           monthly_1|monthly_15|rolling|none
  speed_tier   how fast a release sells out, whole night
                 0 gone in seconds   1 gone in minutes
                 2 holds a while     3 usually available
  prime_speed_tier
               the same scale, but for 6-8 PM only, learned from real scans.
               NULL means "no evidence yet, fall back to speed_tier". This is
               the column that exists because Raoul's and Borgo rate 2 for the
               night as a whole and 0 for the hours actually worth having.
"""

import json
import re
from datetime import date as date_type
from datetime import datetime
from typing import List, Optional

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy import event
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from app.database import Base


def web_url(value) -> Optional[str]:
    """A link the app may store for a person to open: an absolute http: or
    https: address with a host, trimmed, or None. Anything else (javascript:,
    data:, a bare path, a typo) is never stored, by any path: the API refuses
    it, the Notion pull and capture drop it, and the model's own validator
    below is the backstop (2026-11-15)."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    from urllib.parse import urlparse

    try:
        parts = urlparse(text)
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc or any(c in text for c in "\r\n\t "):
        return None
    return text


def now_stamp() -> datetime:
    """Default for every timestamp column, in the app's timezone.

    Not `func.now()`: SQLite evaluates that as UTC, while every comparison in
    this app — "checked 2 days ago", the prime-speed recency window, whether a
    drop has passed — is against New York local time. Mixing the two makes a
    check logged after 8 PM look like it happened tomorrow.
    """
    from app.services.booking_window import now_local

    return now_local()


DIFFICULTIES = ("very_hard", "hard", "medium", "easy")
PLATFORMS = ("resy", "opentable", "tock", "sevenrooms")
DROP_TYPES = ("monthly_1", "monthly_15", "rolling", "none")
BLOCK_TYPES = ("busy", "booked", "maybe")
PLAN_STATUSES = ("planned", "confirmed", "cancelled")
SCAN_RESULTS = ("open", "partial", "gone", "sold_out", "unknown")

SPEED_NAMES = {
    0: "Gone in seconds",
    1: "Gone in minutes",
    2: "Holds a while",
    3: "Usually available",
}
DIFFICULTY_NAMES = {
    "very_hard": "Very hard",
    "hard": "Hard",
    "medium": "Medium",
    "easy": "Easy",
}
PLATFORM_NAMES = {
    "resy": "Resy",
    "opentable": "OpenTable",
    "tock": "Tock",
    "sevenrooms": "SevenRooms",
}
# Notion's Meals (2026-11-04), in the order of the day.
MEAL_NAMES = {
    "breakfast": "Breakfast",
    "brunch": "Brunch",
    "lunch": "Lunch",
    "dinner": "Dinner",
}
MEALS = tuple(MEAL_NAMES)
_RESY_VENUE = re.compile(r"resy\.com/cities/", re.IGNORECASE)


def meals_to_column(value) -> Optional[str]:
    """Meals as the column keeps them: "brunch,lunch", in the order of the
    day. A list or a comma string goes in; anything that isn't a meal is
    dropped, and none at all is NULL (not checked)."""
    if value is None:
        return None
    items = value.split(",") if isinstance(value, str) else list(value)
    said = {str(item).strip().casefold() for item in items}
    kept = [meal for meal in MEALS if meal in said]
    return ",".join(kept) or None


class Restaurant(Base):
    __tablename__ = "restaurants"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    neighborhood: Mapped[Optional[str]] = mapped_column(String)
    borough: Mapped[Optional[str]] = mapped_column(String)
    cuisine: Mapped[Optional[str]] = mapped_column(String)
    price_tier: Mapped[Optional[str]] = mapped_column(String)
    michelin: Mapped[Optional[str]] = mapped_column(String)
    difficulty: Mapped[Optional[str]] = mapped_column(String)
    platform: Mapped[Optional[str]] = mapped_column(String)
    drop_type: Mapped[Optional[str]] = mapped_column(String)

    # Only meaningful when drop_type == 'rolling'.
    days_out: Mapped[Optional[int]] = mapped_column(Integer)

    drop_hour: Mapped[Optional[int]] = mapped_column(Integer)
    drop_minute: Mapped[int] = mapped_column(Integer, default=0)

    # JSON array of weekday ints, Sunday = 0, matching JS getDay().
    # NULL means the restaurant serves dinner every day.
    open_days: Mapped[Optional[str]] = mapped_column(Text)
    # Which meals it serves, from its own hours (Notion's Meals): "brunch,lunch".
    # NULL means nobody has checked, and the app keeps assuming dinner, as it
    # did before the field existed. Set through `meals_to_column`.
    meals: Mapped[Optional[str]] = mapped_column(Text)

    speed_tier: Mapped[Optional[int]] = mapped_column(Integer)
    speed_note: Mapped[Optional[str]] = mapped_column(Text)
    prime_speed_tier: Mapped[Optional[int]] = mapped_column(Integer)

    booking_url: Mapped[Optional[str]] = mapped_column(String)
    # A person's judgment: is this the actual reservation page, or a search
    # page? It decides whether the card offers "Reserve on Resy" or "Search
    # Resy", so it is never written by anything automatic.
    link_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    # Whether it still *answers*, which is a different question and is written
    # by the nightly check. A dead link found at 9:00:00 on drop morning is the
    # worst possible moment to find it.
    link_checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    link_status: Mapped[Optional[str]] = mapped_column(String)
    # From Check now: the restaurant's id on its platform, and the latest live
    # answer as a sentence (written through to Notion). History is in scans.
    platform_venue_id: Mapped[Optional[str]] = mapped_column(String)
    last_live_check: Mapped[Optional[str]] = mapped_column(Text)
    # From Measure on Resy: the Days out its calendar gave and when, kept only
    # once that number is saved. While Days out still equals it, Notion shows
    # the date in "Days out measured", and research jobs leave Days out alone.
    measured_days_out: Mapped[Optional[int]] = mapped_column(Integer)
    measured_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    tip: Mapped[Optional[str]] = mapped_column(Text)

    # Shortlist. Drop alarms fire for starred restaurants only — everything
    # else would be a dozen notifications a week.
    starred: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Per person (2026-11-14, the owner: "Split"). `starred` above is the
    # OWNER's star: it drives his drop alarms, his Google Calendar, his release
    # pushes, his Launch pad and Notion's Starred (Notion is his). The partner's
    # star is this one: her own release pushes, Launch pad and Needs-you, never
    # his calendar or Notion (services/drop_alarms.plan_alarms, person=).
    partner_starred: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    # Each person's vote on going ("yes" Want to go, "no" Not for me, NULL not
    # said), seen by both of them on the restaurant (routers/restaurants.py, vote).
    owner_vote: Mapped[Optional[str]] = mapped_column(String)
    partner_vote: Mapped[Optional[str]] = mapped_column(String)
    # Closed for good, kept for the record (Ilis, 2026-10-21): out of the
    # nights, the scan queue, Check now, drop alarms and the link check.
    closed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    # Specific dates for a place that opens on dates, not weekdays (Blue
    # Hill at Stone Barns), as typed: "2026-11-04, 2026-11-05". See
    # `open_dates_set` and booking_window.window_for.
    open_dates: Mapped[Optional[str]] = mapped_column(Text)

    # Known conflicts in the source data. Rendered as a ⚠ on the card, so it
    # should read as a warning to a human, not a machine code.
    flag_note: Mapped[Optional[str]] = mapped_column(Text)

    # The research jobs' columns in Notion (2026-11-06): the evidence
    # behind this row's facts, one line per field ("Field: value — source
    # (date) \"quote\""), and the day a job last checked the row. Read from
    # Notion and shown; never written by the app (notion_sync.RESEARCH).
    sources: Mapped[Optional[str]] = mapped_column(Text)
    researched_on: Mapped[Optional[str]] = mapped_column(Text)

    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime, default=now_stamp, onupdate=now_stamp
    )

    scans: Mapped[List["Scan"]] = relationship(back_populates="restaurant")

    @validates("booking_url")
    def _booking_url(self, _key, value):
        return web_url(value)

    @validates("meals")
    def _meals_column(self, _key, value):
        # The API and Notion hand over a list; the column keeps a string.
        return meals_to_column(value)

    # ── Derived, not stored ──────────────────────────────────────────────────

    @property
    def meals_list(self) -> Optional[List[str]]:
        return self.meals.split(",") if self.meals else None

    @property
    def daytime_only(self) -> bool:
        """Its meals are known and dinner isn't one (Ramen by Ra: breakfast
        and lunch, Friday to Sunday). Unknown meals still mean dinner."""
        meals = self.meals_list
        return meals is not None and "dinner" not in meals

    @property
    def measurable(self) -> bool:
        """A rolling Resy place, whose Days out Measure on Resy can read."""
        return (
            not self.closed
            and self.drop_type == "rolling"
            and bool(_RESY_VENUE.search(self.booking_url or ""))
        )

    @property
    def needs_measure(self) -> bool:
        """A rolling Resy place whose Days out Measure on Resy hasn't read:
        the research rules leave its window to the button (2026-11-03), so
        the Restaurants list marks it until it's measured."""
        measured = (
            self.measured_at is not None
            and self.days_out is not None
            and self.measured_days_out == self.days_out
        )
        return self.measurable and not measured

    @property
    def open_days_list(self) -> Optional[List[int]]:
        if not self.open_days:
            return None
        try:
            parsed = json.loads(self.open_days)
        except (ValueError, TypeError):
            return None
        if not isinstance(parsed, list):
            return None
        return [int(d) for d in parsed]

    @property
    def open_dates_set(self) -> Optional[set]:
        """The dates in Open dates, or None when it lists none. Anything that
        isn't a YYYY-MM-DD date is skipped rather than guessed at."""
        return parse_open_dates(self.open_dates)

    @property
    def open_dates_from_tock(self) -> bool:
        """Whether Open dates are Tock's own (Check now copies them when the
        link names one experience). Tock lists only what it has released, so
        its list says nothing about a night after its last date."""
        from core import availability

        return bool((availability.tock_page(self.booking_url) or {}).get("experience"))

    @property
    def drop_label(self) -> str:
        """"9:00am", "12:00am": the app's one way of writing a time."""
        from core import clock

        return clock.twelve(self.drop_hour or 0, self.drop_minute or 0)

    @property
    def live_check(self) -> bool:
        """Whether "Check now" can ask the platform about this restaurant —
        a booking link to the restaurant's own page on a platform
        `core/availability.py` knows how to read."""
        from core import availability

        return not self.closed and availability.supported(self.booking_url)

    @property
    def platform_name(self) -> str:
        return PLATFORM_NAMES.get(self.platform or "", self.platform or "the platform")

    @property
    def difficulty_name(self) -> str:
        return DIFFICULTY_NAMES.get(self.difficulty or "", "")

    @property
    def effective_speed_tier(self) -> Optional[int]:
        """What to judge a 6-8 PM plan by.

        Real scan evidence beats the published whole-night reputation whenever
        we have it, which is the entire point of prime_speed_tier.
        """
        if self.prime_speed_tier is not None:
            return self.prime_speed_tier
        return self.speed_tier


def parse_open_dates(text: Optional[str]) -> Optional[set]:
    found = set()
    for token in re.split(r"[\s,;]+", text or ""):
        try:
            found.add(date_type.fromisoformat(token))
        except ValueError:
            continue
    return found or None


@event.listens_for(Restaurant.booking_url, "set", active_history=True)
def _link_changed(target: Restaurant, value, old, _initiator) -> None:
    """A new booking link starts with no facts from the old one.

    The venue id, the live verdict on the link and the last live answer all
    describe the page they were found on. Rezdôra moved from Resy to
    SevenRooms (2026-10-21) and kept a Resy venue number, which Check now
    would have sent to the wrong platform; a "(live check)" verdict also
    blocks the nightly check from ever looking at the new link. Every path
    that changes the link — the Notion pull, an edit, an import — goes
    through here.
    """
    if not isinstance(old, str) or (old or None) == (value or None):
        return
    target.platform_venue_id = None
    target.last_live_check = None
    target.measured_days_out = None
    target.measured_at = None
    target.link_status = None
    target.link_checked_at = None


class CalendarBlock(Base):
    __tablename__ = "calendar_blocks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    date: Mapped[date_type] = mapped_column(Date, nullable=False, unique=True, index=True)
    block_type: Mapped[str] = mapped_column(String, nullable=False)
    label: Mapped[Optional[str]] = mapped_column(String)

    # 'google_sync' rows are replaced wholesale on every sync; 'manual' rows are
    # yours and the sync leaves them alone.
    source: Mapped[str] = mapped_column(String, default="manual")

    # JSON array of calendar labels that contributed to this day. One row per
    # date regardless of how many calendars are synced, so this is how a day
    # says it came from both of you.
    origins: Mapped[Optional[str]] = mapped_column(Text)

    synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime, default=now_stamp)

    @property
    def origins_list(self) -> List[str]:
        if not self.origins:
            return []
        try:
            parsed = json.loads(self.origins)
        except (ValueError, TypeError):
            return []
        return [str(value) for value in parsed] if isinstance(parsed, list) else []


class PlannedNight(Base):
    __tablename__ = "planned_nights"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    date: Mapped[date_type] = mapped_column(Date, nullable=False, unique=True, index=True)
    restaurant_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("restaurants.id", ondelete="SET NULL")
    )
    custom_name: Mapped[Optional[str]] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default="planned")

    # Set once a real Google Calendar event exists for this night.
    calendar_event_id: Mapped[Optional[str]] = mapped_column(String)
    # The calendar that event was written to (the write calendar can change in
    # Settings since; the event stays where it was made). NULL: the current one.
    calendar_id: Mapped[Optional[str]] = mapped_column(String)

    # 'HH:MM' once you've actually booked. Until then a hold is a 7-9 PM
    # placeholder, and saying so is more honest than guessing.
    reservation_time: Mapped[Optional[str]] = mapped_column(String)

    notes: Mapped[Optional[str]] = mapped_column(Text)

    # A surprise: the calendar hold says only "Busy" (google_calendar.hold_body)
    # and Money makes the charge private when it lands (server/nights.py).
    surprise: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, server_default="0")

    created_at: Mapped[Optional[datetime]] = mapped_column(DateTime, default=now_stamp)
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime, default=now_stamp, onupdate=now_stamp
    )

    restaurant: Mapped[Optional[Restaurant]] = relationship()

    @property
    def display_name(self) -> str:
        if self.restaurant is not None:
            return self.restaurant.name
        return self.custom_name or "Date night"

    @property
    def date_label(self) -> str:
        """'Fri Aug 7' — the same phrasing the cards and calendar use."""
        from app.services.booking_window import fmt_short

        return fmt_short(self.date)


class Scan(Base):
    __tablename__ = "scans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    date: Mapped[date_type] = mapped_column(Date, nullable=False, index=True)
    restaurant_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("restaurants.id", ondelete="CASCADE")
    )
    window_start: Mapped[str] = mapped_column(String, default="18:00")
    window_end: Mapped[str] = mapped_column(String, default="20:00")
    result: Mapped[Optional[str]] = mapped_column(String)

    # Raw slot times as seen, free text. The evidence behind the verdict.
    detail: Mapped[Optional[str]] = mapped_column(Text)

    checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime, default=now_stamp)
    checked_by: Mapped[str] = mapped_column(String, default="manual")

    restaurant: Mapped[Optional[Restaurant]] = relationship(back_populates="scans")


class DropObservation(Base):
    """What actually happened when you sat down for a drop.

    The one source that cannot be wrong. `flag_note` exists because sources
    disagree — Tock's own FAQ and its own infobox give different release times
    for the same restaurant — and no amount of re-reading those sources settles
    it, because re-reading them is what produced the disagreement. Watching the
    inventory appear settles it.

    This is deliberately not a scraper, and Check now (which can read a
    night's availability on request) does not watch drops either: the
    observer here is the person the alarm woke up.

    `dropped_at` is null for a real outcome, not a missing one: "I watched and
    nothing appeared" is evidence about the configured time being wrong, and
    discarding it would leave only the confirmations.
    """

    __tablename__ = "drop_observations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    restaurant_id: Mapped[int] = mapped_column(
        ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False, index=True
    )

    # The moment the alarm was set for — what was expected.
    expected_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)

    # "HH:MM" as observed, or null for "watched, nothing dropped".
    dropped_at: Mapped[Optional[str]] = mapped_column(String)

    # already_open | on_time | late | early | no_drop
    outcome: Mapped[str] = mapped_column(String, nullable=False)

    note: Mapped[Optional[str]] = mapped_column(Text)
    observed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, default=now_stamp)

    restaurant: Mapped[Optional[Restaurant]] = relationship()


class DropAlarm(Base):
    """A calendar event that tells you when to be at a keyboard.

    Keyed on (restaurant, drop moment) rather than (restaurant, night), because
    a monthly release opens a whole month at once — Le Bernardin's 7 AM on the
    1st unlocks every night in September, and that is one alarm, not thirty.
    `target_dates` records which free nights that moment actually unlocks.
    """

    __tablename__ = "drop_alarms"
    __table_args__ = (UniqueConstraint("restaurant_id", "drop_at", name="uq_alarm_moment"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    restaurant_id: Mapped[int] = mapped_column(
        ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False
    )
    drop_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)

    # When a push went out for this alarm, so the nudge is sent once.
    #
    # In the database rather than in `core.notify`'s in-memory state: that state
    # is per-process and a restart would re-send every alarm still inside the
    # lead window. A restart loop at 6:55 AM would push the same alarm every
    # time the container came up.
    pushed_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    # The last call, T−2 (`release-t2`), sent once like the early push above
    # (`pushed_at`, T−15). Added 2026-11-06: the kind existed and nothing sent it.
    pushed_t2_at: Mapped[Optional[datetime]] = mapped_column(DateTime)

    # JSON array of ISO dates.
    target_dates: Mapped[str] = mapped_column(Text, nullable=False, default="[]")

    calendar_event_id: Mapped[Optional[str]] = mapped_column(String)
    # The calendar the event was written to; NULL: the current write calendar.
    calendar_id: Mapped[Optional[str]] = mapped_column(String)
    # What was last written to the event (drop_alarms._digest); NULL: check it.
    digest: Mapped[Optional[str]] = mapped_column(String)
    created_at: Mapped[Optional[datetime]] = mapped_column(DateTime, default=now_stamp)
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime, default=now_stamp, onupdate=now_stamp
    )

    restaurant: Mapped[Optional[Restaurant]] = relationship()

    @property
    def target_dates_list(self) -> List[date_type]:
        try:
            parsed = json.loads(self.target_dates or "[]")
        except (ValueError, TypeError):
            return []
        out = []
        for value in parsed:
            try:
                out.append(date_type.fromisoformat(value))
            except (ValueError, TypeError):
                continue
        return out


class PartnerReleasePush(Base):
    """A release push sent to the partner for one of HER drops, so it goes once.

    Her drops are computed, not written (no calendar of hers to write to yet:
    drop_alarms.plan_alarms with person="partner"), so the once-only marks that
    DropAlarm keeps for his live here, keyed on the same (restaurant, moment).
    """

    __tablename__ = "partner_release_pushes"
    __table_args__ = (UniqueConstraint("restaurant_id", "drop_at", name="uq_partner_push_moment"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    restaurant_id: Mapped[int] = mapped_column(
        ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False
    )
    drop_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    pushed_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    pushed_t2_at: Mapped[Optional[datetime]] = mapped_column(DateTime)


class OwnerReleasePush(Base):
    """A release push sent to the owner for a drop of his that has no row in
    the calendar ledger (DropAlarm), so it goes once (2026-11-15).

    DropAlarm rows are written only by a calendar reconcile that succeeded, so
    with his Google token expired or revoked a drop starred since had no row
    and no push: the fallback shared the failure it is for. Those drops are
    computed each minute (plan_alarms) and their sent marks kept here, keyed
    on (restaurant, moment) as hers are."""

    __tablename__ = "owner_release_pushes"
    __table_args__ = (UniqueConstraint("restaurant_id", "drop_at", name="uq_owner_push_moment"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    restaurant_id: Mapped[int] = mapped_column(
        ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False
    )
    drop_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    pushed_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    pushed_t2_at: Mapped[Optional[datetime]] = mapped_column(DateTime)


BOARD_OUTCOMES = ("booked", "missed")


class BoardTarget(Base):
    """What a person said about one drop on the board (docs/specs/date-night.md,
    "Target"): its party and window when changed from the defaults, a skip, the
    outcome (Booked or Missed, with the time asked or the moment it was gone),
    and whether Notify is on at the platform after a miss.

    The targets themselves are derived (services/board.py: planned nights,
    stars and release rules); a row exists only once someone changes one, and
    a row with an outcome is an attempt in the history. Kept per person: his
    rows are never hers and hers never his (2026-11-14, the partner's board is
    her own drops).
    """

    __tablename__ = "board_targets"
    __table_args__ = (UniqueConstraint("person", "restaurant_id", "drop_at", name="uq_board_target"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    person: Mapped[str] = mapped_column(String, nullable=False, default="owner")
    restaurant_id: Mapped[int] = mapped_column(
        ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    drop_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    # The nights the drop was for when the row was written, so an attempt still
    # says what it was for after the night has passed. JSON array of ISO dates.
    nights: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    party: Mapped[Optional[int]] = mapped_column(Integer)
    window_start: Mapped[Optional[str]] = mapped_column(String)   # "HH:MM"
    window_end: Mapped[Optional[str]] = mapped_column(String)
    skipped: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    outcome: Mapped[Optional[str]] = mapped_column(String)        # booked | missed
    outcome_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    outcome_night: Mapped[Optional[date_type]] = mapped_column(Date)
    booked_time: Mapped[Optional[str]] = mapped_column(String)     # "HH:MM"
    gone_at: Mapped[Optional[str]] = mapped_column(String)         # "HH:MM:SS", as seen
    notify_on_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    # What Booked did to the planned night, so Undo can put it back (2026-11-15):
    # JSON {"night_id", "created"} and, when it changed one already there, that
    # night's "restaurant_id", "status" and "reservation_time" from before.
    booked_change: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[Optional[datetime]] = mapped_column(DateTime, default=now_stamp)
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime, default=now_stamp, onupdate=now_stamp
    )

    restaurant: Mapped[Optional[Restaurant]] = relationship()

    @property
    def nights_list(self) -> List[date_type]:
        return _iso_dates(self.nights)


def _iso_dates(raw: Optional[str]) -> List[date_type]:
    try:
        parsed = json.loads(raw or "[]")
    except (ValueError, TypeError):
        return []
    out = []
    for value in parsed if isinstance(parsed, list) else []:
        try:
            out.append(date_type.fromisoformat(value))
        except (ValueError, TypeError):
            continue
    return out


class PartnerDropAlarm(Base):
    """One of HER drop alarms, written to HER own Google Calendar (2026-11-14:
    "Let her sync to her own calendar, not mine").

    The ledger DropAlarm keeps for his events, kept apart so that nothing of
    his is ever reconciled against her calendar or hers against his: her sync
    reads and writes only these rows, through her own token
    (services/partner_calendar.py), and his only DropAlarm, through token.json.
    """

    __tablename__ = "partner_drop_alarms"
    __table_args__ = (UniqueConstraint("restaurant_id", "drop_at", name="uq_partner_alarm_moment"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    restaurant_id: Mapped[int] = mapped_column(
        ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False
    )
    drop_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    target_dates: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    calendar_event_id: Mapped[Optional[str]] = mapped_column(String)
    # What was last written to the event (drop_alarms._digest); NULL: check it.
    digest: Mapped[Optional[str]] = mapped_column(String)
    created_at: Mapped[Optional[datetime]] = mapped_column(DateTime, default=now_stamp)
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime, default=now_stamp, onupdate=now_stamp
    )

    restaurant: Mapped[Optional[Restaurant]] = relationship()

    @property
    def target_dates_list(self) -> List[date_type]:
        return DropAlarm.target_dates_list.fget(self)  # type: ignore[attr-defined]


class PartnerCalendarAccount(Base):
    """HER Google Calendar connection: one row, id "partner".

    The refresh token is AES-GCM sealed (services/partner_calendar.py, the
    scheme core/mail.py uses for the owner's Gmail), so a copied dining.db or
    backup cannot write to her calendar. His token is token.json, untouched.
    """

    __tablename__ = "partner_calendar_account"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    sealed: Mapped[str] = mapped_column(Text, nullable=False)
    email: Mapped[str] = mapped_column(String, nullable=False, default="")
    scopes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # connected | expired
    state: Mapped[str] = mapped_column(String, nullable=False, default="connected")
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    connected_at: Mapped[Optional[datetime]] = mapped_column(DateTime, default=now_stamp)
    refreshed_at: Mapped[Optional[datetime]] = mapped_column(DateTime)


class PendingEventDelete(Base):
    """A calendar event still to be removed: an alarm of a deleted restaurant,
    or a removed night's hold (services/removals.py). No foreign key: the row
    it came from has gone, which is why the event's id is kept here."""

    __tablename__ = "pending_event_deletes"
    __table_args__ = (UniqueConstraint("person", "event_id", name="uq_pending_event"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    person: Mapped[str] = mapped_column(String, nullable=False)          # owner | partner: whose calendar
    event_id: Mapped[str] = mapped_column(String, nullable=False)
    calendar_id: Mapped[Optional[str]] = mapped_column(String)           # his only; NULL: the write calendar
    day: Mapped[Optional[date_type]] = mapped_column(Date)               # the day the event is on
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[Optional[datetime]] = mapped_column(DateTime, default=now_stamp)


class DeletedRestaurant(Base):
    """A restaurant deleted in the app, by its App id (services/removals.py):
    the Notion pass trashes its page once rather than importing it. Written
    only by a delete, so a lost or emptied database never holds one."""

    __tablename__ = "deleted_restaurants"

    app_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    name: Mapped[Optional[str]] = mapped_column(String)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, default=now_stamp)
    # Set once the page is in Notion's trash (or was not there).
    page_gone_at: Mapped[Optional[datetime]] = mapped_column(DateTime)


class EndedSurprise(Base):
    """A surprise that no longer holds its evening: deleted, moved, or planned
    over (services/surprises.py `keep_ended`). The night's own row is gone or
    another night's by then, and with it the only record that the owner's checks
    of that evening, and a late charge from that place, are not the partner's to
    see. Never sent anywhere, and read only to hide."""

    __tablename__ = "ended_surprises"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    date: Mapped[date_type] = mapped_column(Date, nullable=False, index=True)
    name: Mapped[Optional[str]] = mapped_column(String)
    planned_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    ended_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=now_stamp)


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[Optional[str]] = mapped_column(Text)


DISCOVERY_TIERS = ("greenpoint", "brooklyn", "manhattan")
DISCOVERY_STATUSES = ("new", "dismissed", "approved")


def normalize_name(name: str) -> str:
    """The dedup key: lowercase, punctuation stripped, whitespace collapsed.

    "Chez Ma Tante" and "chez ma tante!!" should be the same row; a news
    article's title-cased "The Corner Store" and this app's own "The Corner
    Store" restaurant should be recognized as the same place too.
    """
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


class Discovery(Base):
    """A candidate restaurant opening, surfaced from news/press — never from
    Resy/OpenTable/Tock (see app/routers/scans.py and app/routers/discoveries.py
    for why that boundary exists and stays put).

    Never auto-added to `restaurants`. A human reviews each one: Approve routes
    through the same manual add-restaurant form as typing one in by hand,
    Dismiss is permanent, Snooze hides it until `snoozed_until`.
    """

    __tablename__ = "discoveries"
    __table_args__ = (UniqueConstraint("normalized_name", name="uq_discovery_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)

    # The dedup key. Indexed and unique — the pipeline does get-or-create by
    # this, and the constraint is a second line of defense if it ever doesn't.
    normalized_name: Mapped[str] = mapped_column(String, nullable=False, unique=True, index=True)

    neighborhood: Mapped[Optional[str]] = mapped_column(String)
    borough: Mapped[Optional[str]] = mapped_column(String)
    cuisine: Mapped[Optional[str]] = mapped_column(String)

    # What the extraction step wrote about it. Becomes the `tip` prefill on
    # approval — the one piece of real information a news article can offer
    # that a blank restaurant row can't.
    summary: Mapped[Optional[str]] = mapped_column(Text)

    source_url: Mapped[Optional[str]] = mapped_column(String)
    source_name: Mapped[Optional[str]] = mapped_column(String)  # "Eater NY", etc.

    @validates("source_url")
    def _source_url(self, _key, value):
        # From a feed or a model: the screen links to it, so only http(s).
        return web_url(value)

    # Best-guess date extracted from the article, day-of-month defaulted to
    # the 1st when the source only gave a month/year — see discoveries.py's
    # _parse_opening_date. Null when the headline gave no timing signal at
    # all; that's common and never excludes a candidate on its own.
    opening_date: Mapped[Optional[date_type]] = mapped_column(Date)

    # already_open | opening_soon, as the article itself stated — null when
    # the extraction had to guess (a defaulted guess isn't knowledge worth
    # persisting). Lets the UI say "Opens soon" for a dateless announcement,
    # where opening_date alone can't. Only ever moves forward: an
    # opening_soon row can become already_open on a later read, never the
    # reverse. future_announcement rows aren't stored at all (filtered or
    # snoozed before this matters).
    opening_status: Mapped[Optional[str]] = mapped_column(String)

    # When the article making the above claim was published. Without this an
    # "opening soon" has no expiry: a March "will open next month" piece
    # still reads as imminent in August, because nothing records how old the
    # claim is. Distinct from opening_date (when the restaurant opens) and
    # from first_seen_at (when this pipeline found it, which can be much
    # later than publication).
    source_published_at: Mapped[Optional[date_type]] = mapped_column(Date)

    # How much opening_date is actually worth, in descending trust:
    # stated (the source named the day) | relative (a day computed from
    # wording like "this weekend") | month (day-of-month is fabricated as
    # the 1st) | year (month and day both fabricated) | inferred (not an
    # opening date at all — the article's own publish date, standing in).
    # Null means either no date, or a legacy row whose provenance predates
    # this column; see PRECISION_RANK in services/discoveries.py, where null
    # ranks *above* inferred so a real stored date is never overwritten by
    # a publish-date guess.
    opening_date_precision: Mapped[Optional[str]] = mapped_column(String)

    # Bookkeeping for the research loop that chases a real opening date —
    # see _process_research in services/discoveries.py. next_at null means
    # "never scheduled"; rows are seeded with a real first due date at
    # creation so a brand-new find isn't re-searched tomorrow against the
    # same articles that just produced it.
    research_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    research_next_at: Mapped[Optional[datetime]] = mapped_column(DateTime)

    # Which query found it — greenpoint | brooklyn | manhattan. Determines
    # which section of the Discoveries screen it's grouped under.
    priority_tier: Mapped[str] = mapped_column(String, nullable=False)

    status: Mapped[str] = mapped_column(String, nullable=False, default="new")
    snoozed_until: Mapped[Optional[datetime]] = mapped_column(DateTime)

    # Set once Approve actually results in a saved restaurant — not when the
    # button is clicked. Canceling the pre-filled form leaves this NULL and
    # the row exactly as it was, still active in the queue.
    matched_restaurant_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("restaurants.id", ondelete="SET NULL")
    )

    extraction_provider: Mapped[Optional[str]] = mapped_column(String)
    first_seen_at: Mapped[Optional[datetime]] = mapped_column(DateTime, default=now_stamp)
    # "When news last mentioned this", set explicitly by the pipeline's
    # update branch. Deliberately *not* onupdate=now_stamp: that fires on
    # any UPDATE to the row, so dismissing one, snoozing it, or recording a
    # research attempt would silently redefine this as "when we last
    # touched the record" — a different fact wearing the same name.
    last_seen_at: Mapped[Optional[datetime]] = mapped_column(DateTime, default=now_stamp)

    # How many separate runs have turned this restaurant up (across either
    # source path) — a free, already-available proxy for "being talked
    # about": one that keeps resurfacing across independent searches/feeds
    # is more likely genuinely buzzy than a one-off mention. Starts at 1 on
    # creation; a within-run duplicate (the same restaurant found twice in
    # one run) doesn't double-count — see discoveries.py's seen_this_run.
    times_seen: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    # A quotable signal of anticipation *from the article's own language* —
    # "highly anticipated," "from the team behind [known hit]," "sold out
    # its first week" — never invented; null when nothing in the source
    # actually supports one. See discoveries.py's extraction prompt.
    buzz_note: Mapped[Optional[str]] = mapped_column(Text)

    matched_restaurant: Mapped[Optional["Restaurant"]] = relationship()

    @property
    def is_snoozed(self) -> bool:
        if self.snoozed_until is None:
            return False
        return now_stamp() < self.snoozed_until

    @property
    def is_active(self) -> bool:
        """Shows up in the queue: still new, and not currently snoozed."""
        return self.status == "new" and not self.is_snoozed
