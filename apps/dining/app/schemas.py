"""Pydantic request/response models.

Written for Python 3.9: Optional[X], never `X | None`, because the container
runs 3.12 but the dev machine here is 3.9 and the tests have to run on both.
"""

import json
from datetime import date as date_type
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models import (
    BLOCK_TYPES,
    DIFFICULTIES,
    DROP_TYPES,
    MEALS,
    PLAN_STATUSES,
    PLATFORMS,
    SCAN_RESULTS,
    web_url,
)
from app import viewer
from app.services import taste


def _check(value: Optional[str], allowed, label: str) -> Optional[str]:
    if value is None or value == "":
        return value
    if value not in allowed:
        raise ValueError("{} must be one of {}".format(label, ", ".join(allowed)))
    return value


def _link(value):
    """A link someone will open: absolute http(s) or nothing ("" clears it).
    A javascript: or other value is refused, never stored (models.web_url)."""
    if value is None or not str(value).strip():
        return None
    url = web_url(value)
    if url is None:
        raise ValueError("booking_url must be a full http:// or https:// address")
    return url


# ── Restaurants ──────────────────────────────────────────────────────────────


class RestaurantBase(BaseModel):
    name: str
    neighborhood: Optional[str] = None
    borough: Optional[str] = None
    cuisine: Optional[str] = None
    price_tier: Optional[str] = None
    michelin: Optional[str] = None
    difficulty: Optional[str] = None
    platform: Optional[str] = None
    drop_type: Optional[str] = None
    days_out: Optional[int] = None
    drop_hour: Optional[int] = Field(default=None, ge=0, le=23)
    drop_minute: Optional[int] = Field(default=0, ge=0, le=59)
    open_days: Optional[List[int]] = None
    meals: Optional[List[str]] = None
    speed_tier: Optional[int] = Field(default=None, ge=0, le=3)
    speed_note: Optional[str] = None
    prime_speed_tier: Optional[int] = Field(default=None, ge=0, le=3)
    booking_url: Optional[str] = None
    link_verified: bool = False
    tip: Optional[str] = None
    flag_note: Optional[str] = None
    starred: bool = False
    closed: bool = False
    open_dates: Optional[str] = None

    @field_validator("difficulty")
    @classmethod
    def _difficulty(cls, v):
        return _check(v, DIFFICULTIES, "difficulty")

    @field_validator("booking_url")
    @classmethod
    def _booking_url(cls, v):
        return _link(v)

    @field_validator("platform")
    @classmethod
    def _platform(cls, v):
        return _check(v, PLATFORMS, "platform")

    @field_validator("drop_type")
    @classmethod
    def _drop_type(cls, v):
        return _check(v, DROP_TYPES, "drop_type")

    @field_validator("meals")
    @classmethod
    def _meals(cls, v):
        return _meals_list(v)

    @field_validator("open_days")
    @classmethod
    def _open_days(cls, v):
        if v is None:
            return v
        if any(d < 0 or d > 6 for d in v):
            raise ValueError("open_days must be weekday ints 0-6, Sunday = 0")
        return sorted(set(v))

    @model_validator(mode="after")
    def _rolling_needs_days_out(self):
        if self.drop_type == "rolling" and self.days_out is None:
            raise ValueError("days_out is required when drop_type is 'rolling'")
        return self


class RestaurantCreate(RestaurantBase):
    pass


class RestaurantUpdate(BaseModel):
    """Every field optional — PATCH semantics.

    Unknown fields are refused (a typo must not be a silent no-op), but the
    fields only the server computes — every field of RestaurantRead that is
    not one of these — are dropped instead. The edit screen sends back the
    row it was given; it used to delete the computed ones from a list kept by
    hand, and the day `live_check` was added the list didn't know it and every
    save failed with "Extra inputs are not permitted".
    """

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def _drop_computed(cls, data):
        if not isinstance(data, dict):
            return data
        computed = set(RestaurantRead.model_fields) - set(cls.model_fields)
        return {k: v for k, v in data.items() if k not in computed}

    name: Optional[str] = None
    neighborhood: Optional[str] = None
    borough: Optional[str] = None
    cuisine: Optional[str] = None
    price_tier: Optional[str] = None
    michelin: Optional[str] = None
    difficulty: Optional[str] = None
    platform: Optional[str] = None
    drop_type: Optional[str] = None
    days_out: Optional[int] = None
    drop_hour: Optional[int] = Field(default=None, ge=0, le=23)
    drop_minute: Optional[int] = Field(default=None, ge=0, le=59)
    open_days: Optional[List[int]] = None
    meals: Optional[List[str]] = None
    speed_tier: Optional[int] = Field(default=None, ge=0, le=3)
    speed_note: Optional[str] = None
    prime_speed_tier: Optional[int] = Field(default=None, ge=0, le=3)
    booking_url: Optional[str] = None
    link_verified: Optional[bool] = None
    tip: Optional[str] = None
    flag_note: Optional[str] = None
    starred: Optional[bool] = None
    closed: Optional[bool] = None
    open_dates: Optional[str] = None

    @field_validator("difficulty")
    @classmethod
    def _difficulty(cls, v):
        return _check(v, DIFFICULTIES, "difficulty")

    @field_validator("booking_url")
    @classmethod
    def _booking_url(cls, v):
        return _link(v)

    @field_validator("platform")
    @classmethod
    def _platform(cls, v):
        return _check(v, PLATFORMS, "platform")

    @field_validator("drop_type")
    @classmethod
    def _drop_type(cls, v):
        return _check(v, DROP_TYPES, "drop_type")

    @field_validator("meals")
    @classmethod
    def _meals(cls, v):
        return _meals_list(v)


class RestaurantRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    neighborhood: Optional[str] = None
    borough: Optional[str] = None
    cuisine: Optional[str] = None
    price_tier: Optional[str] = None
    michelin: Optional[str] = None
    difficulty: Optional[str] = None
    difficulty_name: Optional[str] = None
    platform: Optional[str] = None
    platform_name: Optional[str] = None
    drop_type: Optional[str] = None
    days_out: Optional[int] = None
    drop_hour: Optional[int] = None
    drop_minute: Optional[int] = None
    drop_label: Optional[str] = None
    open_days: Optional[List[int]] = None
    meals: Optional[List[str]] = None
    daytime_only: bool = False
    needs_measure: bool = False
    measurable: bool = False
    speed_tier: Optional[int] = None
    speed_note: Optional[str] = None
    prime_speed_tier: Optional[int] = None
    effective_speed_tier: Optional[int] = None
    booking_url: Optional[str] = None
    link_verified: bool = False
    live_check: bool = False
    tip: Optional[str] = None
    flag_note: Optional[str] = None
    # The person asking's own star (2026-11-14: his and hers are apart).
    starred: bool = False
    # Each person's say on going: "yes" (Want to go), "no" (Not for me) or
    # None. `vote` is the person asking's, `their_vote` the other person's;
    # `both_want` is both saying yes.
    vote: Optional[str] = None
    their_vote: Optional[str] = None
    both_want: bool = False
    closed: bool = False
    open_dates: Optional[str] = None
    # The research jobs' evidence and last check, from Notion (read-only here).
    sources: Optional[str] = None
    researched_on: Optional[str] = None
    updated_at: Optional[datetime] = None
    # Derived from the fields above (services/taste.py), never stored.
    cuisine_families: List[str] = []
    occasion: Optional[str] = None

    @model_validator(mode="before")
    @classmethod
    def _from_orm(cls, value):
        # open_days is a JSON string in the column and a list in the API.
        if isinstance(value, dict) or value is None:
            return value
        mine, theirs = viewer.votes_of(value)
        data = {
            "id": value.id,
            "name": value.name,
            "neighborhood": value.neighborhood,
            "borough": value.borough,
            "cuisine": value.cuisine,
            "price_tier": value.price_tier,
            "michelin": value.michelin,
            "difficulty": value.difficulty,
            "difficulty_name": value.difficulty_name,
            "platform": value.platform,
            "platform_name": value.platform_name,
            "drop_type": value.drop_type,
            "days_out": value.days_out,
            "drop_hour": value.drop_hour,
            "drop_minute": value.drop_minute,
            "drop_label": value.drop_label,
            "open_days": value.open_days_list,
            "meals": value.meals_list,
            "daytime_only": value.daytime_only,
            "needs_measure": value.needs_measure,
            "measurable": value.measurable,
            "speed_tier": value.speed_tier,
            "speed_note": value.speed_note,
            "prime_speed_tier": value.prime_speed_tier,
            "effective_speed_tier": value.effective_speed_tier,
            "booking_url": value.booking_url,
            "link_verified": bool(value.link_verified),
            "live_check": bool(value.live_check),
            "tip": value.tip,
            "flag_note": value.flag_note,
            "starred": viewer.star_of(value),
            "vote": mine,
            "their_vote": theirs,
            "both_want": mine == "yes" and theirs == "yes",
            "closed": bool(value.closed),
            "open_dates": value.open_dates,
            "sources": value.sources,
            "researched_on": value.researched_on,
            # Not hers (2026-11-14 mirror review): a live check, a link check or Measure
            # moves it, so on the restaurant of a surprise it would date his checking.
            "updated_at": None if viewer.partner() else value.updated_at,
            "cuisine_families": taste.families(value.cuisine),
            "occasion": taste.occasion(value.price_tier, value.difficulty, value.michelin),
        }
        return data


def _meals_list(v: Optional[List[str]]) -> Optional[List[str]]:
    """Meals in the order of the day; none at all is None (not checked)."""
    if v is None:
        return None
    wrong = [m for m in v if m not in MEALS]
    if wrong:
        raise ValueError("meals must be among {}".format(", ".join(MEALS)))
    kept = [m for m in MEALS if m in v]
    return kept or None


def open_days_to_column(open_days: Optional[List[int]]) -> Optional[str]:
    return None if open_days is None else json.dumps(open_days)


# ── Calendar blocks ──────────────────────────────────────────────────────────


class CalendarBlockBase(BaseModel):
    date: date_type
    block_type: str
    label: Optional[str] = None

    @field_validator("block_type")
    @classmethod
    def _block_type(cls, v):
        return _check(v, BLOCK_TYPES, "block_type")


class CalendarBlockCreate(CalendarBlockBase):
    source: str = "manual"


class CalendarBlockUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    block_type: Optional[str] = None
    label: Optional[str] = None

    @field_validator("block_type")
    @classmethod
    def _block_type(cls, v):
        return _check(v, BLOCK_TYPES, "block_type")


class CalendarBlockRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    date: date_type
    block_type: str
    label: Optional[str] = None
    source: str
    origins: List[str] = []
    synced_at: Optional[datetime] = None

    @model_validator(mode="before")
    @classmethod
    def _from_orm(cls, value):
        if isinstance(value, dict) or value is None:
            return value
        return {
            "id": value.id,
            "date": value.date,
            "block_type": value.block_type,
            "label": value.label,
            "source": value.source,
            "origins": value.origins_list,
            "synced_at": value.synced_at,
        }


# ── Planned nights ───────────────────────────────────────────────────────────


class PlannedNightCreate(BaseModel):
    date: date_type
    restaurant_id: Optional[int] = None
    custom_name: Optional[str] = None
    status: str = "planned"
    notes: Optional[str] = None
    surprise: bool = False
    # A night already booked when it is put in: Undo of a removed one.
    reservation_time: Optional[str] = None

    @field_validator("status")
    @classmethod
    def _status(cls, v):
        return _check(v, PLAN_STATUSES, "status")

    @field_validator("reservation_time")
    @classmethod
    def _time(cls, value):
        if value is None or value == "":
            return None
        return _time_of_day(value)

    @model_validator(mode="after")
    def _needs_a_subject(self):
        if self.restaurant_id is None and not (self.custom_name or "").strip():
            raise ValueError("give either restaurant_id or custom_name")
        return self


def _time_of_day(value: str) -> str:
    """"HH:MM", 24-hour, or ValueError: what Confirm takes, and what the
    planned-nights sync and the hold read back with int() (a "7:30pm" stopped
    every night's Notion sync)."""
    try:
        hour, minute = (int(part) for part in value.split(":")[:2])
    except (ValueError, AttributeError):
        raise ValueError("reservation_time must look like 19:30")
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("reservation_time must be a real time of day")
    return "{:02d}:{:02d}".format(hour, minute)


class PlannedNightLeft(BaseModel):
    """A night as an action left it, sent with that action's Undo."""

    model_config = ConfigDict(extra="forbid")

    restaurant_id: Optional[int] = None
    custom_name: Optional[str] = None
    status: str
    notes: Optional[str] = None
    reservation_time: Optional[str] = None


class PlannedNightUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    restaurant_id: Optional[int] = None
    custom_name: Optional[str] = None
    status: Optional[str] = None
    notes: Optional[str] = None
    reservation_time: Optional[str] = None
    surprise: Optional[bool] = None
    # With an Undo: refused (409) when the night is no longer what it undoes.
    left_as: Optional[PlannedNightLeft] = None

    @field_validator("status")
    @classmethod
    def _status(cls, v):
        return _check(v, PLAN_STATUSES, "status")

    @field_validator("reservation_time")
    @classmethod
    def _time(cls, value):
        if value is None or value == "":
            return None
        return _time_of_day(value)


class PlannedNightRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    date: date_type
    date_label: str
    restaurant_id: Optional[int] = None
    custom_name: Optional[str] = None
    display_name: str
    status: str
    calendar_event_id: Optional[str] = None
    reservation_time: Optional[str] = None
    notes: Optional[str] = None
    surprise: bool = False
    # True only for the partner looking at a surprise: a bare "Busy" holding its
    # date that she cannot open, change or plan over (app/viewer.py).
    locked: bool = False
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class HoldRequest(BaseModel):
    """Creating a real calendar event is always an explicit act."""

    start_time: str = "19:00"
    end_time: str = "21:00"
    title: Optional[str] = None
    description: Optional[str] = None


class ConfirmRequest(BaseModel):
    """The time you actually got."""

    reservation_time: str = Field(description="HH:MM, 24-hour")
    duration_minutes: int = Field(default=120, ge=15, le=480)
    notes: Optional[str] = None

    @field_validator("reservation_time")
    @classmethod
    def _time(cls, value):
        return _time_of_day(value)


class RestaurantOpportunity(BaseModel):
    date: date_type
    date_label: str
    state: str
    opens: Optional[datetime] = None
    opens_label: Optional[str] = None
    drop_label: Optional[str] = None
    verdict_head: str
    verdict_cls: str
    block_type: Optional[str] = None
    block_label: Optional[str] = None
    already_planned: bool = False


class VoteIn(BaseModel):
    """The person asking's say on a restaurant: "yes" (Want to go), "no" (Not
    for me), or null to take it back."""

    vote: Optional[str] = None

    @field_validator("vote")
    @classmethod
    def _vote(cls, v):
        return _check(v, viewer.VOTES, "vote")


class RestaurantOpportunities(BaseModel):
    restaurant_id: int
    restaurant_name: str
    starred: bool
    message: str
    nights: List[RestaurantOpportunity] = []


# ── Scans ────────────────────────────────────────────────────────────────────


class ScanCreate(BaseModel):
    date: date_type
    restaurant_id: int
    window_start: str = "18:00"
    window_end: str = "20:00"
    result: str
    detail: Optional[str] = None
    checked_by: str = "manual"

    @field_validator("result")
    @classmethod
    def _result(cls, v):
        return _check(v, SCAN_RESULTS, "result")


class LiveCheckRequest(BaseModel):
    restaurant_id: int
    date: date_type
    party_size: int = Field(default=2, ge=1, le=20)


class ScanRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    date: date_type
    restaurant_id: Optional[int] = None
    restaurant_name: Optional[str] = None
    window_start: str
    window_end: str
    result: Optional[str] = None
    detail: Optional[str] = None
    checked_at: Optional[datetime] = None
    checked_by: str

    @model_validator(mode="before")
    @classmethod
    def _from_orm(cls, value):
        if isinstance(value, dict) or value is None:
            return value
        return {
            "id": value.id,
            "date": value.date,
            "restaurant_id": value.restaurant_id,
            "restaurant_name": value.restaurant.name if value.restaurant else None,
            "window_start": value.window_start,
            "window_end": value.window_end,
            "result": value.result,
            "detail": value.detail,
            "checked_at": value.checked_at,
            "checked_by": value.checked_by,
        }


class ScanQueueRequest(BaseModel):
    """Dates to build a manual checklist for.

    `restaurant_ids` overrides the automatic candidate picking when you want to
    check something specific.
    """

    dates: List[date_type]
    restaurant_ids: Optional[List[int]] = None
    platform: Optional[str] = "resy"
    include_unambiguous: bool = False
    # How long a previous check stands. None uses SCAN_MEMORY_DAYS.
    memory_days: Optional[int] = Field(default=None, ge=0, le=365)
    # Ask again anyway — for when you know something has changed.
    recheck: bool = False


class ScanQueueEntry(BaseModel):
    date: date_type
    date_label: str
    candidates: List[Dict[str, Any]]
    # Already checked recently — listed so the queue can show its working
    # rather than silently dropping them.
    remembered: List[Dict[str, Any]] = []


class ScanQueueResponse(BaseModel):
    entries: List[ScanQueueEntry]
    total_checks: int
    remembered_count: int = 0
    memory_days: int = 7
    checklist: str


class ScanSummary(BaseModel):
    restaurant_id: int
    restaurant_name: str
    scan_count: int
    nights_checked: int
    last_checked_at: Optional[datetime] = None
    last_result: Optional[str] = None
    last_date: Optional[date_type] = None
    results: Dict[str, int] = {}
    summary_line: str


# ── Nights and months ────────────────────────────────────────────────────────


class NightRowOut(BaseModel):
    restaurant: RestaurantRead
    window: Dict[str, Any]
    verdict: Dict[str, Any]


class ClashOut(BaseModel):
    opens_label: str
    drop_label: str
    names: List[str]
    note: str


class NightOut(BaseModel):
    date: date_type
    date_label: str
    days_out: int
    block: Optional[CalendarBlockRead] = None
    plan: Optional[PlannedNightRead] = None
    scans: List[ScanRead] = []
    alarm: List[NightRowOut] = []
    open_now: List[NightRowOut] = []
    out: List[NightRowOut] = []
    clashes: List[ClashOut] = []


class DayCell(BaseModel):
    date: date_type
    day: int
    is_past: bool
    is_today: bool
    block_type: Optional[str] = None
    block_label: Optional[str] = None
    planned_name: Optional[str] = None
    winnable: int = 0
    selectable: bool = True


class MonthOut(BaseModel):
    year: int
    month: int
    month_name: str
    # Blank leading cells before the 1st, so the client doesn't redo the math.
    lead_blanks: int
    days: List[DayCell]


# ── Settings ─────────────────────────────────────────────────────────────────


class CalendarChoice(BaseModel):
    id: str
    label: str


class CalendarOption(CalendarChoice):
    """A calendar Google says the account can see."""

    primary: bool = False
    access_role: Optional[str] = None
    selected: bool = False
    is_write_target: bool = False


class SettingsOut(BaseModel):
    # Kept for compatibility with installs that predate multi-calendar; the
    # list below is what sync actually reads.
    google_calendar_id: str = "primary"
    calendars: List[CalendarChoice] = []
    write_calendar_id: str = "primary"
    party_size: int = 2
    prime_window_start: str = "18:00"
    prime_window_end: str = "20:00"
    months_ahead: int = 4


class SettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    google_calendar_id: Optional[str] = None
    calendars: Optional[List[CalendarChoice]] = None
    write_calendar_id: Optional[str] = None
    party_size: Optional[int] = Field(default=None, ge=1, le=20)
    prime_window_start: Optional[str] = None
    prime_window_end: Optional[str] = None
    months_ahead: Optional[int] = Field(default=None, ge=1, le=12)


# ── Sync / auth status ───────────────────────────────────────────────────────


class SyncResult(BaseModel):
    ok: bool
    message: str
    created: int = 0
    updated: int = 0
    removed: int = 0
    synced_at: Optional[datetime] = None
    range_start: Optional[date_type] = None
    range_end: Optional[date_type] = None


class MeasureWindowRequest(BaseModel):
    """The booking link to measure, and the drop fields as the form has them,
    to say whether today's release has happened yet."""

    booking_url: str
    drop_type: Optional[str] = None
    drop_hour: Optional[int] = Field(default=None, ge=0, le=23)
    drop_minute: Optional[int] = Field(default=0, ge=0, le=59)


class MeasureWindowOut(BaseModel):
    """What one Measure found: the last bookable day, and the Days out it
    means. `days_out` is None when it doesn't apply (a monthly release) or
    the calendar didn't look like a window."""

    ok: bool
    platform_name: str = "Resy"
    last_day: Optional[date_type] = None
    days_ahead: Optional[int] = None
    days_out: Optional[int] = None
    message: str


class CheckedNight(BaseModel):
    """One free evening and what Resy's calendar says of it: "table" (at a time it never gives), "sold_out",
    "closed", "not_yet" (not released) or "unknown" (no clear answer, which is never "no table")."""

    date: date_type
    date_label: str
    says: str
    block_type: Optional[str] = None


class CheckNightsOut(BaseModel):
    """What one press of Check our nights found, in a sentence and by evening. `rest` counts the evenings
    without a table by why, so none goes missing without a word."""

    message: str
    rest: str = ""
    nights: List[CheckedNight] = []
    # False when there was no free evening to ask about, and Resy wasn't asked.
    asked: bool = True
    checked_label: str = ""


class MeasureAllItem(BaseModel):
    """One place Measure all read: its Days out now, and what Resy's calendar
    says it should be. `ok` is false when there's no number to save."""

    id: int
    name: str
    days_out: Optional[int] = None
    measured: Optional[int] = None
    last_day: Optional[date_type] = None
    ok: bool = False
    message: str = ""
    # The place's last measure, when Days out still holds it: what it read
    # and when. A new read that disagrees means one of the two was taken
    # between the release time on file and the real one.
    before: Optional[int] = None
    before_at: Optional[datetime] = None


class MeasureAllRequest(BaseModel):
    """Which places to read: those still marked Measure, or every rolling
    Resy place, measured or not, to check the measures against each other."""

    scope: Literal["to_measure", "resy"] = "to_measure"


class MeasureAllProgress(BaseModel):
    """Measure all as it goes, and once it's over, the whole list to review."""

    running: bool
    scope: str = "to_measure"
    done: int = 0
    total: int = 0
    results: List[MeasureAllItem] = []
    stopped: Optional[str] = None
    error: Optional[str] = None
    started_at: Optional[str] = None


class WindowPreviewRequest(BaseModel):
    """Enough of a restaurant to compute when its books open.

    Deliberately not RestaurantCreate: the form calls this while you're still
    typing, long before the record would validate.
    """

    drop_type: Optional[str] = None
    days_out: Optional[int] = None
    drop_hour: Optional[int] = None
    drop_minute: Optional[int] = 0
    open_days: Optional[List[int]] = None
    speed_tier: Optional[int] = None
    prime_speed_tier: Optional[int] = None
    platform: Optional[str] = None
    count: int = Field(default=3, ge=1, le=10)


class WindowPreviewEntry(BaseModel):
    target_date: date_type
    target_label: str
    opens: datetime
    opens_label: str
    drop_label: str
    verdict_head: str


class WindowPreviewResponse(BaseModel):
    ok: bool
    message: str
    entries: List[WindowPreviewEntry] = []


class ImportRequest(BaseModel):
    restaurants: List[Dict[str, Any]]
    # Previewing is the default: an import that silently rewrote 24 rows would
    # be a bad thing to discover afterwards.
    dry_run: bool = True
    delete_missing: bool = False


class ImportChange(BaseModel):
    name: str
    action: str  # 'create' | 'update' | 'unchanged' | 'delete' | 'error'
    fields: List[str] = []
    detail: Optional[str] = None


class ImportReport(BaseModel):
    ok: bool
    dry_run: bool
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    deleted: int = 0
    errors: int = 0
    changes: List[ImportChange] = []
    message: str


class AlarmInfo(BaseModel):
    id: int
    restaurant_id: int
    restaurant_name: str
    drop_at: datetime
    drop_label: str
    target_dates: List[date_type]
    target_labels: List[str]
    calendar_event_id: Optional[str] = None
    summary: str
    # So the UI can point out that alarming a restaurant which holds tables for
    # days means a reminder most mornings, for no particular reason.
    effective_speed_tier: Optional[int] = None
    # `drop_at` as a UTC instant ("…Z"), as LaunchpadEntry has it: Next up read the
    # zoneless New York time as the phone's own, an hour off in Mexico City (2026-11-15).
    drop_at_utc: str = ""
    # Whether there is a booking page to go to: the Launch countdown has only those
    # (`_launchpad_entries`), so Next up offers it for no other (2027-01-01).
    has_link: bool = True


class AlarmStatus(BaseModel):
    enabled: bool
    authorized: bool
    # Whether the person asking can write these to a calendar of theirs: the
    # owner's token.json, or the partner's own connected calendar (2026-11-14,
    # services/partner_calendar.py). Not connected, hers reach her phone as
    # release pushes only.
    can_sync: bool = True
    # Whether a written alarm may be removed by hand here. His only: hers are
    # reconciled from her stars, and one removed would be back on the next sync.
    can_remove: bool = True
    # The partner's own calendar connection (partner_calendar.status): state
    # not_connected | connected | expired, the account, whether Connect can
    # run, and where it starts. None for the owner.
    own_calendar: Optional[Dict[str, Any]] = None
    horizon_days: int
    reminder_minutes: int
    starred_count: int
    # Nothing starred and no planned night to chase: no alarm, Launch pad
    # countdown or release push is armed (2026-11-14).
    idle: bool = False
    message: str
    alarms: List[AlarmInfo] = []
    pending: List[AlarmInfo] = []


class LaunchpadEntry(BaseModel):
    restaurant_id: int
    restaurant_name: str
    drop_at: datetime
    drop_label: str
    booking_url: str
    target_dates: List[date_type]
    target_labels: List[str]
    seconds_until: float
    # The same moments as UTC instants ("…Z"), for a browser (2026-11-15):
    # `drop_at` and `server_time` are New York wall-clock times with no zone,
    # which a phone in another zone reads as its own, so a countdown made of
    # them, and the app's clock offset learned from them, were off by the
    # difference. The launchpad daemon still reads the plain ones.
    drop_at_utc: str = ""


class LaunchpadNext(BaseModel):
    entry: Optional[LaunchpadEntry] = None
    server_time: datetime
    server_now: str = ""
    message: str


class LaunchpadUpcoming(BaseModel):
    entries: List[LaunchpadEntry] = []
    server_time: datetime
    server_now: str = ""
    message: str


class AlarmSyncOut(BaseModel):
    ok: bool
    message: str
    # The person asking has no calendar of their own connected (the partner):
    # nothing was written, and the screen says to connect one (or reconnect).
    connect_calendar: bool = False
    created: int = 0
    updated: int = 0
    removed: int = 0


class BackupInfo(BaseModel):
    name: str
    size_bytes: int
    created_at: datetime


class BackupStatus(BaseModel):
    enabled: bool
    directory: str
    keep: int
    schedule: str
    last_run: Optional[Dict[str, Any]] = None
    backups: List[BackupInfo] = []


class AuthStatus(BaseModel):
    configured: bool
    authorized: bool
    calendar_id: str
    message: str
    scopes: List[str] = []
    can_start_web_flow: bool = False


# ── Prime speed recompute ────────────────────────────────────────────────────


class PrimeSpeedProposal(BaseModel):
    restaurant_id: int
    restaurant_name: str
    current_prime_speed_tier: Optional[int] = None
    proposed_prime_speed_tier: Optional[int] = None
    whole_night_speed_tier: Optional[int] = None
    sample_size: int
    window_days: int
    breakdown: Dict[str, int]
    confidence: str
    reason: str
    would_change: bool


class ScanGap(BaseModel):
    """A restaurant whose tier is waiting on scans that have not happened."""

    restaurant_id: int
    restaurant_name: str
    starred: bool
    scans: int
    needed: int
    reason: str


class PrimeSpeedReport(BaseModel):
    applied: bool
    proposals: List[PrimeSpeedProposal]
    changed: int = 0
    note: str
    # Where a scan would actually buy something. Empty list rather than absent
    # so an older client sees a field it can ignore.
    gaps: List[ScanGap] = []


# ── Discoveries ──────────────────────────────────────────────────────────────


class DiscoveryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    neighborhood: Optional[str] = None
    borough: Optional[str] = None
    cuisine: Optional[str] = None
    summary: Optional[str] = None
    source_url: Optional[str] = None
    source_name: Optional[str] = None
    priority_tier: str
    status: str
    opening_date: Optional[date_type] = None
    opening_date_precision: Optional[str] = None
    opening_status: Optional[str] = None
    source_published_at: Optional[date_type] = None
    times_seen: int = 1
    buzz_note: Optional[str] = None
    # Surfaced so a card with an unconfirmed date can say whether anything
    # has actually gone looking for one yet, and how hard.
    research_attempts: int = 0
    snoozed_until: Optional[datetime] = None
    matched_restaurant_id: Optional[int] = None
    first_seen_at: Optional[datetime] = None
    last_seen_at: Optional[datetime] = None


class DiscoveryApprove(BaseModel):
    restaurant_id: int


class DiscoveryPrefill(BaseModel):
    """What AdminScreen's create form gets pre-filled with. A subset of
    RestaurantCreate's fields — only what a news article could plausibly
    know. Everything else (drop timing, platform, speed tier) is exactly what
    adding a restaurant by hand already leaves blank."""

    name: str
    neighborhood: Optional[str] = None
    borough: Optional[str] = None
    cuisine: Optional[str] = None
    tip: Optional[str] = None


class DiscoveryTierResult(BaseModel):
    tier: str
    query: str
    articles_found: int
    candidates_extracted: int
    created: int
    updated: int
    skipped_dedup: int
    skipped_premature: int = 0
    # National sources (Resy's blog) surface other cities' openings — these
    # were extracted fine, just aren't in NYC.
    skipped_out_of_area: int = 0
    # Nothing in the source names it: a description, or a name made up for a
    # headline that never gave one.
    skipped_unnamed: int = 0
    # Events, pop-ups and residencies: only places meant to last are kept.
    skipped_temporary: int = 0
    # Created by extraction, then withdrawn by the validation pass before
    # ever reaching the queue.
    removed_by_validation: int = 0
    provider_used: Optional[str] = None
    error: Optional[str] = None


class DiscoveryRunResult(BaseModel):
    ok: bool
    message: str
    started_at: datetime
    tiers: List[DiscoveryTierResult] = []
    errors: List[str] = []


class DiscoveryStatus(BaseModel):
    enabled: bool
    scheduled_hour: int
    last_run_at: Optional[datetime] = None
    last_run_message: Optional[str] = None
    last_run_filtered: Optional[str] = None
    active_count: int
    by_tier: Dict[str, int] = {}


class DiscoveryProgress(BaseModel):
    """What a run is doing, and — once it is over — how it went.

    `result` is here rather than on POST /run because the POST no longer waits
    for the pipeline. The answer has to be retrievable afterwards or
    backgrounding the work just moves the lost answer somewhere else: a phone
    that locked mid-run must still be able to ask.
    """

    running: bool
    tier: Optional[str] = None
    tier_index: Optional[int] = None
    tier_total: Optional[int] = None
    elapsed_seconds: Optional[float] = None
    # None until a run has finished in this process.
    result: Optional[DiscoveryRunResult] = None
    error: Optional[str] = None


class LiveCheckOut(BaseModel):
    """What one Check now found: the scan it recorded, and the times.

    No scan when the platform won't book the listing or that date (`listed` is
    False), or when nothing is there because the night is not released yet or
    the place is closed: not an empty night, so it must not become a "gone" one.
    """

    scan: Optional[ScanRead] = None
    listed: bool = True
    note: str = ""
    platform: str
    platform_name: str
    party: int
    slots: List[Dict[str, str]] = []
    prime: List[str] = []
    summary: str
    message: str
