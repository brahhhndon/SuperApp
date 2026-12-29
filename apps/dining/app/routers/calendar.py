"""Calendar blocks, the month grid, one night's detail, and the sync trigger.

The month grid and night detail are computed here rather than in the browser so
that the booking-window logic has exactly one implementation. The frontend does
no date maths beyond rendering what it's given.
"""

from datetime import date as date_type
from datetime import timedelta
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from core import clock

from app import viewer
from app.database import get_db
from app.jobs import calendar_sync_job, scheduler
from app.models import CalendarBlock, PlannedNight, Restaurant, Scan
from app.schemas import (
    CalendarBlockCreate,
    CalendarBlockRead,
    CalendarBlockUpdate,
    CalendarOption,
    ClashOut,
    DayCell,
    MonthOut,
    NightOut,
    NightRowOut,
    RestaurantRead,
    SyncResult,
)
from app.services import drop_alarms, google_calendar, settings_store
from app.services.google_calendar import GoogleCalendarError
from app.services.booking_window import (
    MONTH_NAMES,
    build_night,
    by_odds,
    fmt_short,
    js_weekday,
    now_local,
    today_local,
    winnable_count,
)
from app.updates import apply_update

router = APIRouter(prefix="/calendar", tags=["calendar"])
nights_router = APIRouter(prefix="/nights", tags=["nights"])


# ── Blocks ───────────────────────────────────────────────────────────────────


@router.get("/blocks", response_model=List[CalendarBlockRead])
def list_blocks(
    db: Session = Depends(get_db),
    start: Optional[date_type] = None,
    end: Optional[date_type] = None,
) -> List[CalendarBlock]:
    stmt = select(CalendarBlock)
    if start:
        stmt = stmt.where(CalendarBlock.date >= start)
    if end:
        stmt = stmt.where(CalendarBlock.date <= end)
    return [viewer.block(row) for row in db.scalars(stmt.order_by(CalendarBlock.date)).all()]


@router.post("/blocks", response_model=CalendarBlockRead, status_code=201)
def upsert_block(payload: CalendarBlockCreate, db: Session = Depends(get_db)) -> CalendarBlock:
    """One row per date, so posting an existing date edits it."""
    existing = db.scalar(select(CalendarBlock).where(CalendarBlock.date == payload.date))
    if viewer.partner():
        # The partner marks an evening busy or maybe, and changes or clears a mark typed in the
        # app; not a day from his Google Calendar (the next pull would undo it) and not a
        # surprise's evening (2026-11-13). A title she cannot read is kept, never blanked.
        if payload.date in viewer.held_dates(db) or (existing is not None and existing.source == "google_sync"):
            raise HTTPException(status_code=409, detail=viewer.LOCKED)
        payload.source = "manual"        # hers is typed, never passed off as his calendar's
        if existing is not None and not payload.label:
            payload.label = existing.label
    if existing is not None:
        existing.block_type = payload.block_type
        existing.label = payload.label
        existing.source = payload.source
        db.commit()
        db.refresh(existing)
        drop_alarms.drops_changed()          # a taken evening is not chased, a freed one is
        return viewer.block(existing)        # her answer leaves out his title, as her reads do

    block = CalendarBlock(
        date=payload.date,
        block_type=payload.block_type,
        label=payload.label,
        source=payload.source,
    )
    db.add(block)
    db.commit()
    db.refresh(block)
    drop_alarms.drops_changed()
    return viewer.block(block)


@router.patch("/blocks/{block_id}", response_model=CalendarBlockRead)
def update_block(
    block_id: int, payload: CalendarBlockUpdate, db: Session = Depends(get_db)
) -> CalendarBlock:
    block = db.get(CalendarBlock, block_id)
    if block is None:
        raise HTTPException(status_code=404, detail="No calendar block with id {}".format(block_id))

    changes = payload.model_dump(exclude_unset=True)
    apply_update(block, changes)

    # Editing a synced row makes it yours — otherwise the next sync would
    # silently undo the edit.
    if changes and block.source == "google_sync":
        block.source = "manual"

    db.commit()
    db.refresh(block)
    drop_alarms.drops_changed()
    return block


@router.delete("/blocks/{block_id}", status_code=204)
def delete_block(block_id: int, db: Session = Depends(get_db)) -> None:
    block = db.get(CalendarBlock, block_id)
    # The partner removes a block she could have made: not one from his Google Calendar (the next
    # pull would bring it back) and not one on a surprise's evening (it would say one is there).
    if block is not None and viewer.partner() and (
            block.source == "google_sync" or block.date in viewer.held_dates(db)):
        block = None
    if block is None:
        raise HTTPException(status_code=404, detail="No calendar block with id {}".format(block_id))
    db.delete(block)
    db.commit()
    drop_alarms.drops_changed()


# ── Month grid ───────────────────────────────────────────────────────────────


@router.get("/months", response_model=List[MonthOut])
def month_grid(
    db: Session = Depends(get_db),
    start: Optional[str] = Query(default=None, description="YYYY-MM, defaults to this month"),
    count: Optional[int] = Query(default=None, ge=1, le=12),
) -> List[MonthOut]:
    today = today_local()
    now = now_local()

    if start:
        # The range check is the half that was missing. "2026-13-45" splits and
        # parses perfectly into (2026, 13) and only fails four lines down inside
        # `date_type(year, month, 1)` — outside this try, so it surfaced as a
        # 500 on a URL the client builds from user input. Same shape as the one
        # in ics_export._parse_time: parsing succeeded, the value was absurd,
        # and nothing looked at the range.
        try:
            year, month = (int(part) for part in start.split("-")[:2])
            first_of_first = date_type(year, month, 1)
        except ValueError:
            raise HTTPException(status_code=422, detail="start must look like 2026-08")
    else:
        year, month = today.year, today.month
        first_of_first = date_type(year, month, 1)

    if count is None:
        # Settings are edited through a schema that bounds this 1..12, but the
        # store reads a text row and an old or hand-edited value could be
        # anything. A zero or a negative walks `last_month` out of 1..12 and
        # raises in the same constructor.
        count = settings_store.get_all(db).months_ahead
        count = min(12, max(1, count))

    restaurants = list(db.scalars(select(Restaurant).where(Restaurant.closed.is_(False))).all())

    last_month_year, last_month = year, month + count - 1
    last_month_year += (last_month - 1) // 12
    last_month = (last_month - 1) % 12 + 1
    horizon = _end_of_month(date_type(last_month_year, last_month, 1))

    blocks = {
        row.date: row
        for row in db.scalars(
            select(CalendarBlock).where(
                CalendarBlock.date >= first_of_first, CalendarBlock.date <= horizon
            )
        ).all()
    }
    plans = {
        row.date: row
        for row in db.scalars(
            select(PlannedNight).where(
                PlannedNight.date >= first_of_first,
                PlannedNight.date <= horizon,
                PlannedNight.status != "cancelled",
            )
        ).all()
    }

    months: List[MonthOut] = []
    cursor_year, cursor_month = year, month
    for _ in range(count):
        first = date_type(cursor_year, cursor_month, 1)
        last = _end_of_month(first)

        days: List[DayCell] = []
        day = first
        while day <= last:
            block = blocks.get(day)
            plan = plans.get(day)
            is_past = day < today
            unavailable = block is not None and block.block_type in ("busy", "booked")

            days.append(
                DayCell(
                    date=day,
                    day=day.day,
                    is_past=is_past,
                    is_today=day == today,
                    block_type=block.block_type if block else None,
                    block_label=viewer.block_label(block.label) if block else None,
                    planned_name=viewer.night(plan).display_name if plan else None,
                    winnable=0
                    if (is_past or unavailable)
                    else winnable_count(restaurants, day, now),
                    selectable=not (is_past or unavailable),
                )
            )
            day += timedelta(days=1)

        months.append(
            MonthOut(
                year=cursor_year,
                month=cursor_month,
                month_name=MONTH_NAMES[cursor_month - 1],
                lead_blanks=js_weekday(first),
                days=days,
            )
        )

        cursor_month += 1
        if cursor_month == 13:
            cursor_month = 1
            cursor_year += 1

    return months


def _end_of_month(first: date_type) -> date_type:
    if first.month == 12:
        return date_type(first.year, 12, 31)
    return date_type(first.year, first.month + 1, 1) - timedelta(days=1)


LIVE_FRESH_HOURS = 6


def _fresh(scan: Scan, now) -> bool:
    if scan.checked_at is None:
        return False
    checked = scan.checked_at
    reference = now.replace(tzinfo=None) if checked.tzinfo is None else now
    return (reference - checked).total_seconds() <= LIVE_FRESH_HOURS * 3600


def _live_verdict(scan: Scan, estimate: Dict) -> Dict:
    """The card's verdict from a live check rather than from the pattern."""
    cls = {"open": "ok", "partial": "", "gone": "cold", "sold_out": "cold"}.get(scan.result or "", "")
    at = clock.at(scan.checked_at) if scan.checked_at else ""
    head = "Live: {}".format(scan.detail or scan.result or "checked")
    sub = "Checked {}. Tables move — check again before you count on it.".format(at).replace("Checked .", "Checked.")
    return dict(estimate, cls=cls, head=head, sub=sub, prime_override=None, live=True)


# ── One night ────────────────────────────────────────────────────────────────


@nights_router.get("/{target}", response_model=NightOut)
def night_detail(target: date_type, db: Session = Depends(get_db)) -> NightOut:
    now = now_local()
    restaurants = list(db.scalars(select(Restaurant).where(Restaurant.closed.is_(False))).all())
    night = build_night(restaurants, target, now)

    block = db.scalar(select(CalendarBlock).where(CalendarBlock.date == target))
    plan = db.scalar(select(PlannedNight).where(PlannedNight.date == target))
    # An availability check on a surprise's evening says which restaurant it is, so the partner has
    # none of them: not here, and not as "Live: 2 tables" on one card while the night says Busy
    # (security review F9), nor once that surprise is removed or moved.
    hidden = viewer.hidden_scans(db)
    scans = [s for s in db.scalars(select(Scan).where(Scan.date == target).order_by(Scan.checked_at.desc())).all()
             if not hidden(s)]

    # A Check now from the last few hours replaces the estimate: it is what
    # the platform said, not what the drop pattern suggests. Older than that
    # it is history, shown on the card's "Checked this night" line only.
    live: Dict[int, Scan] = {}
    for scan in scans:          # newest first
        if scan.checked_by == "live" and scan.restaurant_id not in live and _fresh(scan, now):
            live[scan.restaurant_id] = scan

    def rows(items) -> List[NightRowOut]:
        return [
            NightRowOut(
                restaurant=RestaurantRead.model_validate(row.restaurant),
                window=row.window.as_dict(),
                verdict=_live_verdict(live[row.restaurant.id], row.verdict.as_dict())
                if row.restaurant.id in live else row.verdict.as_dict(),
            )
            for row in items
        ]

    clashes = []
    for group in night.clashes:
        first = group[0]
        names = [row.restaurant.name for row in group]
        clashes.append(
            ClashOut(
                opens_label=fmt_short(first.window.opens.date()),
                drop_label=first.restaurant.drop_label,
                names=names,
                note=(
                    "{} both drop {} at {}, and both clear too fast to chase in "
                    "sequence. Choose your target before that morning.".format(
                        " and ".join(names),
                        fmt_short(first.window.opens.date()),
                        first.restaurant.drop_label,
                    )
                    if len(names) == 2
                    else "{} all drop {} at {}. Pick one — you can't chase them in "
                    "sequence.".format(
                        ", ".join(names),
                        fmt_short(first.window.opens.date()),
                        first.restaurant.drop_label,
                    )
                ),
            )
        )

    return NightOut(
        date=target,
        date_label=fmt_short(target),
        days_out=(target - now.date()).days,
        block=viewer.block(block),
        plan=None if viewer.called_off(plan) else viewer.night(plan),
        scans=scans,
        alarm=rows(night.alarm),
        # Again, now that a check has replaced some estimates.
        open_now=sorted(rows(night.open_now), key=lambda row: by_odds(row.verdict, row.window)),
        out=rows(night.out),
        clashes=clashes,
    )


# ── Sync ─────────────────────────────────────────────────────────────────────


@router.post("/sync", response_model=SyncResult)
def trigger_sync(
    db: Session = Depends(get_db),
    lookahead_days: Optional[int] = Query(default=None, ge=1, le=400),
) -> SyncResult:
    """Pull Google Calendar now. The same work the scheduled job does, run as the app
    whoever asks (the partner's pull reads his calendar as the schedule would)."""
    from core import access
    with access.as_the_app():
        result = google_calendar.sync_calendar(db, lookahead_days=lookahead_days)
    # A night that turned busy or came free moves the alarms, as the scheduled sync's do.
    drop_alarms.drops_changed()
    return result


@router.get("/available", response_model=List[CalendarOption])
def available_calendars(db: Session = Depends(get_db)) -> List[CalendarOption]:
    """Every calendar the authorized account can see, for the picker."""
    try:
        entries = google_calendar.list_available_calendars(db)
    except GoogleCalendarError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Google Calendar refused: {}".format(exc))
    return [CalendarOption(**entry) for entry in entries]


@router.get("/sync/status")
def sync_status(db: Session = Depends(get_db)) -> dict:
    last = calendar_sync_job.last_result()
    auth = google_calendar.auth_status(db)
    latest_row = db.scalar(
        select(CalendarBlock)
        .where(CalendarBlock.source == "google_sync")
        .order_by(CalendarBlock.synced_at.desc())
    )
    if viewer.partner():
        # Her status bar draws whether the calendar is connected, whether the schedule runs
        # and when it last synced. Which jobs exist, when each runs next, how his Google
        # authorization stands and what the last run said are his (security review F12).
        return {
            "authorized": auth.authorized,
            "scheduler_running": scheduler.is_running(),
            "last_synced_row_at": latest_row.synced_at if latest_row else None,
        }
    jobs = scheduler.jobs()
    sync_job = next((job for job in jobs if job["id"] == "google_calendar_sync"), None)
    return {
        "authorized": auth.authorized,
        "message": auth.message,
        "scheduler_running": scheduler.is_running(),
        "sync_scheduled": sync_job is not None,
        "next_sync": sync_job["next_run"] if sync_job else None,
        "jobs": jobs,
        "last_run": last.model_dump() if last is not None else None,
        "last_synced_row_at": latest_row.synced_at if latest_row else None,
    }
