"""CRUD on the tracked restaurant list, plus the admin screen's tools:
JSON export/import and a live preview of what the drop fields actually mean.
"""

from datetime import date as date_type, datetime, timedelta
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import viewer
from core import attribution

from app.database import get_db
from app.models import CalendarBlock, PlannedNight, Restaurant
from app.schemas import (
    CheckedNight,
    CheckNightsOut,
    ImportChange,
    ImportReport,
    ImportRequest,
    MeasureAllProgress,
    MeasureAllRequest,
    MeasureWindowOut,
    MeasureWindowRequest,
    RestaurantCreate,
    RestaurantOpportunities,
    RestaurantOpportunity,
    RestaurantRead,
    RestaurantUpdate,
    VoteIn,
    WindowPreviewEntry,
    WindowPreviewRequest,
    WindowPreviewResponse,
    open_days_to_column,
)
from app.services import drop_alarms, notion_sync, removals
from app.services.booking_window import fmt_short, now_local, verdict_for, window_for
from app.updates import apply_update

router = APIRouter(prefix="/restaurants", tags=["restaurants"])

# Everything an export needs to reconstruct a row. Excludes id and updated_at,
# which belong to this database rather than to the restaurant.
EXPORT_FIELDS = (
    "name", "neighborhood", "borough", "cuisine", "price_tier", "michelin",
    "difficulty", "platform", "drop_type", "days_out", "drop_hour",
    "drop_minute", "speed_tier", "speed_note", "prime_speed_tier",
    "booking_url", "link_verified", "tip", "flag_note", "starred", "closed", "open_dates",
)


@router.get("", response_model=List[RestaurantRead])
def list_restaurants(
    db: Session = Depends(get_db),
    platform: Optional[str] = None,
    drop_type: Optional[str] = None,
    q: Optional[str] = Query(default=None, description="Name / neighborhood search"),
    both_want: bool = Query(default=False, description="Only the places both people said Want to go"),
) -> List[Restaurant]:
    stmt = select(Restaurant)
    if both_want:
        stmt = stmt.where(Restaurant.owner_vote == "yes", Restaurant.partner_vote == "yes")
    if platform:
        stmt = stmt.where(Restaurant.platform == platform)
    if drop_type:
        stmt = stmt.where(Restaurant.drop_type == drop_type)
    if q:
        like = "%{}%".format(q)
        stmt = stmt.where(Restaurant.name.ilike(like) | Restaurant.neighborhood.ilike(like))
    return list(db.scalars(stmt.order_by(Restaurant.name)).all())


# What Measure on Resy answered, by booking link, until the form is saved. One
# worker (ARCHITECTURE §1), so a dict is the whole store; a restart between
# measuring and saving only means measuring again.
_measured: Dict[str, Tuple[int, datetime]] = {}
MEASURE_KEEPS = timedelta(hours=12)

# A change to one of these moves, adds or ends a drop alarm.
DECIDES_DROPS = {"starred", "closed", "drop_type", "days_out", "drop_hour", "drop_minute", "open_days", "open_dates"}


def _link_key(url: Optional[str]) -> str:
    return (url or "").split("?")[0].split("#")[0].rstrip("/").replace("://www.", "://").casefold()


def _keep_measure(restaurant: Restaurant) -> None:
    """A saved Days out that Measure on Resy gave for this link becomes the
    measured one: Notion's "Days out measured" shows the date, and research
    jobs don't overwrite it (the research rules, 2026-11-03)."""
    found = _measured.get(_link_key(restaurant.booking_url))
    if found is None or restaurant.days_out is None:
        return
    days, at = found
    if days == restaurant.days_out and now_local() - at <= MEASURE_KEEPS:
        restaurant.measured_days_out, restaurant.measured_at = days, at


@router.post("", response_model=RestaurantRead, status_code=201)
def create_restaurant(payload: RestaurantCreate, db: Session = Depends(get_db)) -> Restaurant:
    data = payload.model_dump()
    data["open_days"] = open_days_to_column(data.get("open_days"))
    restaurant = Restaurant(**data)
    _keep_measure(restaurant)
    db.add(restaurant)
    db.commit()
    db.refresh(restaurant)
    # Who added it (2026-11-11): the person making the request.
    attribution.note(db, attribution.added, "restaurant", restaurant.id, commit=True)
    # To Notion first, as the trip does — the record of the list lives there.
    notion_sync.after_change(restaurant)
    drop_alarms.drops_changed()
    return restaurant


@router.get("/export")
def export_restaurants(db: Session = Depends(get_db)) -> Dict[str, Any]:
    """The whole list as JSON — a backup you can read, diff and hand-edit."""
    rows = db.scalars(select(Restaurant).order_by(Restaurant.name)).all()
    out = []
    for row in rows:
        record = {field: getattr(row, field) for field in EXPORT_FIELDS}
        record["open_days"] = row.open_days_list
        record["meals"] = row.meals_list
        out.append(record)
    return {"version": 1, "count": len(out), "restaurants": out}


def _comparable(row: Restaurant) -> Dict[str, Any]:
    values = {field: getattr(row, field) for field in EXPORT_FIELDS}
    values["open_days"] = row.open_days_list
    values["meals"] = row.meals_list
    return values


@router.post("/import", response_model=ImportReport)
def import_restaurants(payload: ImportRequest, db: Session = Depends(get_db)) -> ImportReport:
    """Load an exported list back in. Previews by default.

    Matching is by name, because ids belong to whichever database they came
    from — re-importing an export into a rebuilt file should update the
    restaurants, not duplicate them.
    """
    existing = {row.name.strip().lower(): row for row in db.scalars(select(Restaurant)).all()}
    seen = set()
    fresh: List[Restaurant] = []                # added by this import, attributed once they have ids
    touched: List[Tuple[Restaurant, List[str]]] = []
    changes: List[ImportChange] = []
    created = updated = unchanged = errors = deleted = 0

    for record in payload.restaurants:
        name = str(record.get("name", "")).strip()
        if not name:
            errors += 1
            changes.append(ImportChange(name="(unnamed)", action="error", detail="No name"))
            continue

        try:
            validated = RestaurantCreate(**{k: v for k, v in record.items() if k in RestaurantCreate.model_fields})
        except ValidationError as exc:
            errors += 1
            first = exc.errors()[0]
            changes.append(
                ImportChange(
                    name=name,
                    action="error",
                    detail="{}: {}".format(".".join(str(p) for p in first["loc"]), first["msg"]),
                )
            )
            continue

        key = name.lower()
        seen.add(key)
        incoming = validated.model_dump()
        row = existing.get(key)

        if row is None:
            created += 1
            changes.append(ImportChange(name=name, action="create"))
            if not payload.dry_run:
                data = dict(incoming)
                data["open_days"] = open_days_to_column(data.get("open_days"))
                row = Restaurant(**data)
                db.add(row)
                fresh.append(row)
            continue

        # Only what the file holds: a record with a name and a tip changes the
        # tip, and does not put the form's defaults over the rest.
        current = _comparable(row)
        differing = [
            field
            for field in EXPORT_FIELDS + ("open_days", "meals")
            if field in validated.model_fields_set and incoming[field] != current.get(field)
        ]

        if not differing:
            unchanged += 1
            changes.append(ImportChange(name=name, action="unchanged"))
            continue

        updated += 1
        changes.append(ImportChange(name=name, action="update", fields=differing))
        if not payload.dry_run:
            for field in differing:
                value = incoming[field]
                setattr(row, field, open_days_to_column(value) if field == "open_days" else value)
            touched.append((row, differing))

    gone: List[int] = []
    if payload.delete_missing:
        for key, row in existing.items():
            if key in seen:
                continue
            deleted += 1
            changes.append(ImportChange(name=row.name, action="delete"))
            if not payload.dry_run:
                gone.append(row.id)
                removals.forget_restaurant(db, row)

    if not payload.dry_run and (created or updated or deleted):
        db.commit()
        # To Notion too, or the next hourly sync ("Notion wins") puts the old
        # values back and re-imports a deleted row as a new restaurant.
        for row in fresh:
            notion_sync.after_change(row)
        for row, differing in touched:
            notion_sync.after_change(row, fields=notion_sync.columns_of(differing))
        for gone_id in gone:
            notion_sync.after_change(SimpleNamespace(id=gone_id, meals=None), deleted=True)
        drop_alarms.drops_changed()
        # An import is how these came, by whoever ran it.
        with attribution.as_person(attribution.current_person(), "import"):
            for row in fresh:
                attribution.note(db, attribution.added, "restaurant", row.id)
            for row, _ in touched:
                attribution.note(db, attribution.edited, "restaurant", row.id)
        db.commit()

    verb = "Would apply" if payload.dry_run else "Applied"
    message = "{}: {} new, {} changed, {} unchanged{}{}.".format(
        verb,
        created,
        updated,
        unchanged,
        ", {} deleted".format(deleted) if deleted else "",
        ", {} rejected".format(errors) if errors else "",
    )

    return ImportReport(
        ok=errors == 0,
        dry_run=payload.dry_run,
        created=created,
        updated=updated,
        unchanged=unchanged,
        deleted=deleted,
        errors=errors,
        changes=changes,
        message=message,
    )


@router.post("/measure-window", response_model=MeasureWindowOut)
def measure_window(payload: MeasureWindowRequest) -> MeasureWindowOut:
    """Measure: how far ahead the booking page is taking reservations, read
    from its own calendar (`core/availability.py`). Read-only, one press one
    check, and nothing is saved: the form shows the number and you save it.

    Days out counts from the release (`booking_window.window_for`: a night
    opens Days out before it, at the drop time). Before today's release the
    calendar ends a day short, so that day is added back.
    """
    from core import availability

    try:
        window = availability.measure_window(payload.booking_url, now_local().date())
    except availability.CannotCheck as exc:
        return MeasureWindowOut(ok=False, message=str(exc))
    except availability.CheckFailed as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return _read_window(payload.booking_url, window.last_day, payload.drop_type,
                        payload.drop_hour, payload.drop_minute)


def _read_window(booking_url: Optional[str], last_day: date_type, drop_type: Optional[str],
                 drop_hour: Optional[int], drop_minute: Optional[int]) -> MeasureWindowOut:
    """The Days out a calendar's last bookable day means, and the sentence
    that says so. Remembered by link, so saving that number marks it measured."""
    from core import clock

    now = now_local()
    today = now.date()
    ahead = (last_day - today).days
    through = "Resy has tables through {}".format(fmt_short(last_day))
    out = dict(last_day=last_day, days_ahead=ahead)
    if ahead < 1 or ahead > 366:
        return MeasureWindowOut(ok=False, **out, message="{}, which isn't a booking window: it may not be "
                                "taking reservations now.".format(through))
    if drop_type in ("monthly_1", "monthly_15"):
        return MeasureWindowOut(ok=True, **out, message="{}. It releases monthly, so Days out doesn't "
                                "apply.".format(through))
    if drop_hour is None:
        return _remember(booking_url, MeasureWindowOut(ok=True, **out, days_out=ahead, message="{}: {} days ahead. If today's tables "
                                "come out later today, it's {}.".format(through, ahead, ahead + 1)))
    release = now.replace(hour=drop_hour, minute=drop_minute or 0, second=0, microsecond=0)
    if now < release:
        return _remember(booking_url, MeasureWindowOut(
            ok=True, **out, days_out=ahead + 1, message="{}. Today's {} release hasn't happened yet, so that's "
            "{} days ahead.".format(through, clock.twelve(drop_hour, drop_minute or 0, words=False),
                                    ahead + 1)))
    return _remember(booking_url, MeasureWindowOut(ok=True, **out, days_out=ahead,
                                                   message="{}: {} days ahead.".format(through, ahead)))


def _remember(booking_url: Optional[str], out: MeasureWindowOut) -> MeasureWindowOut:
    _measured[_link_key(booking_url)] = (out.days_out, now_local())
    return out


# ── Measure all ──────────────────────────────────────────────────────────────
#
# 2026-11-05: "can you automate this for the remaining measure
# items?" — chosen over one tap per place. One press reads the Resy calendar
# of every place still marked Measure, one after another and a few seconds
# apart, then stops. Read-only, anonymous, never on a schedule, and nothing is
# saved: the list comes back for him to review and save, and a saved number
# is marked measured exactly as one from the single button is.

MEASURE_ALL_TASK = "dining:measure-all"
# Between two places' calendars. 62 places is about three minutes.
MEASURE_ALL_PAUSE = 3.0
# Resy refusing several in a row is Resy saying stop, not 62 separate errors.
MEASURE_ALL_GIVE_UP = 3


def _measure_all(targets: List[Dict[str, Any]], scope: str = "to_measure") -> Dict[str, Any]:
    import time

    from core import availability, tasks

    results: List[Dict[str, Any]] = []
    failed_in_a_row = 0
    stopped = None
    for index, place in enumerate(targets):
        if index:
            time.sleep(MEASURE_ALL_PAUSE)
        item = dict(id=place["id"], name=place["name"], days_out=place["days_out"],
                    measured=None, last_day=None, ok=False, message="",
                    before=place["before"], before_at=place["before_at"])
        try:
            window = availability.measure_window(place["booking_url"], now_local().date())
            read = _read_window(place["booking_url"], window.last_day, place["drop_type"],
                                place["drop_hour"], place["drop_minute"])
            item.update(measured=read.days_out, last_day=read.last_day.isoformat() if read.last_day else None,
                        ok=read.ok and read.days_out is not None, message=read.message)
            failed_in_a_row = 0
        except availability.CannotCheck as exc:
            item["message"] = str(exc)
            failed_in_a_row = 0
        except availability.CheckFailed as exc:
            item["message"] = str(exc)
            failed_in_a_row += 1
        results.append(item)
        tasks.report(MEASURE_ALL_TASK, done=len(results), total=len(targets), results=list(results), scope=scope)
        if failed_in_a_row >= MEASURE_ALL_GIVE_UP:
            stopped = ("Stopped after {} places: Resy refused {} in a row. The rest are left for "
                       "later.".format(len(results), failed_in_a_row))
            break
    return {"done": len(results), "total": len(targets), "results": results, "stopped": stopped, "scope": scope}


def _measure_all_state() -> MeasureAllProgress:
    from core import tasks

    state = tasks.state(MEASURE_ALL_TASK)
    if state is None:
        return MeasureAllProgress(running=False)
    body = state["result"] or state["progress"] or {}
    return MeasureAllProgress(
        running=state["running"], scope=body.get("scope", "to_measure"),
        done=body.get("done", 0), total=body.get("total", 0),
        results=body.get("results") or [], stopped=body.get("stopped"), error=state["error"],
        started_at=state["started_at"])


@router.post("/measure-all", response_model=MeasureAllProgress, status_code=202)
def measure_all(payload: Optional[MeasureAllRequest] = None, db: Session = Depends(get_db)) -> MeasureAllProgress:
    """Start Measure all and answer at once; the screen polls GET. The places
    are read here, so the run's thread never touches this request's session.

    `scope` "resy" reads every rolling Resy place, measured or not (owner,
    2026-11-05: "what if one is off by a day because of when I measured?").
    Each result carries the place's last measure, so the two can be compared.
    """
    from core import tasks

    scope = payload.scope if payload else "to_measure"
    wanted = (lambda r: r.measurable) if scope == "resy" else (lambda r: r.needs_measure)
    rows = [r for r in db.scalars(select(Restaurant).order_by(Restaurant.name)).all() if wanted(r)]
    if not rows:
        raise HTTPException(status_code=409, detail="Nothing is waiting to be measured." if scope == "to_measure"
                            else "No rolling Resy places to measure.")

    def last_measure(r: Restaurant) -> Tuple[Optional[int], Optional[datetime]]:
        if r.measured_at is None or r.days_out is None or r.measured_days_out != r.days_out:
            return None, None
        return r.measured_days_out, r.measured_at

    targets = [dict(id=r.id, name=r.name, booking_url=r.booking_url, days_out=r.days_out,
                    drop_type=r.drop_type, drop_hour=r.drop_hour, drop_minute=r.drop_minute,
                    before=last_measure(r)[0], before_at=last_measure(r)[1]) for r in rows]
    try:
        tasks.start(MEASURE_ALL_TASK, lambda: _measure_all(targets, scope))
    except tasks.AlreadyRunning:
        raise HTTPException(status_code=409, detail="Measure all is already running; its progress is on this screen.")
    tasks.report(MEASURE_ALL_TASK, done=0, total=len(targets), results=[], scope=scope)
    return _measure_all_state()


@router.get("/measure-all", response_model=MeasureAllProgress)
def measure_all_progress() -> MeasureAllProgress:
    """Where Measure all has got to, and once it's over, everything it read.
    Kept after the run, so a phone that slept can come back to the list."""
    return _measure_all_state()


@router.post("/window-preview", response_model=WindowPreviewResponse)
def window_preview(payload: WindowPreviewRequest) -> WindowPreviewResponse:
    """What the drop fields you're typing actually mean.

    The point is catching data entry that is wrong but plausible — a 30-day
    window on a restaurant that releases six days out looks perfectly fine in a
    form and sets your alarm three weeks early.
    """
    if not payload.drop_type:
        return WindowPreviewResponse(ok=False, message="Pick a drop type to see a preview.")
    if payload.drop_type == "none":
        return WindowPreviewResponse(
            ok=True, message="Guest list only — no public release to be early for."
        )
    if payload.drop_type == "rolling" and not payload.days_out:
        return WindowPreviewResponse(ok=False, message="A rolling window needs a days-out value.")

    if payload.drop_hour is None:
        return WindowPreviewResponse(ok=False, message="Add the drop hour to see when books open.")

    # A transient row: never added to the session, just something the window
    # logic can read.
    stub = Restaurant(
        name="Preview",
        drop_type=payload.drop_type,
        days_out=payload.days_out,
        drop_hour=payload.drop_hour or 0,
        drop_minute=payload.drop_minute or 0,
        open_days=open_days_to_column(payload.open_days),
        speed_tier=payload.speed_tier,
        prime_speed_tier=payload.prime_speed_tier,
        platform=payload.platform or "resy",
    )

    now = now_local()
    entries: List[WindowPreviewEntry] = []
    night = now.date()
    for _ in range(400):
        night += timedelta(days=1)
        if len(entries) >= payload.count:
            break
        window = window_for(stub, night, now)
        if window.state != "upcoming" or window.opens is None:
            continue
        verdict = verdict_for(stub, window)
        entries.append(
            WindowPreviewEntry(
                target_date=night,
                target_label=fmt_short(night),
                opens=window.opens,
                opens_label=fmt_short(window.opens.date()),
                drop_label=stub.drop_label,
                verdict_head=verdict.head,
            )
        )

    if not entries:
        return WindowPreviewResponse(
            ok=True,
            message="Nothing upcoming — every night in the next year is already past its drop.",
        )

    first = entries[0]
    return WindowPreviewResponse(
        ok=True,
        message="For a {} dinner, books open {} at {}.".format(
            first.target_label, first.opens_label, first.drop_label
        ),
        entries=entries,
    )


def _coming_nights(db: Session, restaurant: Restaurant, now: datetime, horizon: int,
                   include_unavailable: bool = False) -> List[RestaurantOpportunity]:
    """Every night from tomorrow that the restaurant is open for and nobody is busy, each marked when it
    is already planned. With `include_unavailable`, the busy and booked ones too."""
    blocks = {
        row.date: row
        for row in db.scalars(select(CalendarBlock).where(CalendarBlock.date >= now.date())).all()
    }
    planned = {
        row.date
        for row in db.scalars(
            select(PlannedNight).where(
                PlannedNight.date >= now.date(), PlannedNight.status != "cancelled"
            )
        ).all()
    }

    candidates: List[RestaurantOpportunity] = []
    night = now.date()
    for _ in range(horizon):
        night += timedelta(days=1)

        block = blocks.get(night)
        unavailable = block is not None and block.block_type in ("busy", "booked")
        if unavailable and not include_unavailable:
            continue

        window = window_for(restaurant, night, now)
        if window.state == "closed":
            continue  # the restaurant isn't open that night at all

        verdict = verdict_for(restaurant, window)
        candidates.append(
            RestaurantOpportunity(
                date=night,
                date_label=fmt_short(night),
                state=window.state,
                opens=window.opens,
                opens_label=fmt_short(window.opens.date()) if window.opens else None,
                drop_label=restaurant.drop_label if window.opens else None,
                verdict_head=verdict.head,
                verdict_cls=verdict.cls,
                block_type=block.block_type if block else None,
                # His calendar's own title is not hers (security review F8): the partner
                # sees that the day is taken (block_type), never what it is.
                block_label=viewer.block_label(block.label) if block else None,
                already_planned=night in planned,
            )
        )
    return candidates


@router.post("/{restaurant_id}/check-nights", response_model=CheckNightsOut)
def check_nights(restaurant_id: int, db: Session = Depends(get_db)) -> CheckNightsOut:
    """Check our nights: which free evenings have a table for two, from one read of Resy's calendar
    (`core/availability.py`). Read-only and anonymous, one press one check, and nothing is saved: no scan
    either, since a day with a table may only have one at 10:30pm.
    """
    from core import availability, clock

    restaurant = db.get(Restaurant, restaurant_id)
    if restaurant is None:
        raise HTTPException(status_code=404, detail="No restaurant with id {}".format(restaurant_id))
    if restaurant.closed:
        raise HTTPException(status_code=422, detail="{} is marked Closed.".format(restaurant.name))
    now = now_local()
    free = [n for n in _coming_nights(db, restaurant, now, availability.CALENDAR_DAYS) if not n.already_planned]
    if not free:
        return CheckNightsOut(asked=False, message="You have no free evening in the next {} days that {} is open "
                              "for, so Resy wasn’t asked.".format(availability.CALENDAR_DAYS, restaurant.name))
    try:
        found = availability.days_with_tables(restaurant.booking_url, now.date(),
                                              venue_id=restaurant.platform_venue_id)
    except availability.CannotCheck as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except availability.CheckFailed as exc:
        raise HTTPException(status_code=502, detail=str(exc))

    by: Dict[str, List[RestaurantOpportunity]] = {"table": [], "sold_out": [], "closed": [], "not_yet": [], "unknown": []}
    for night in free:
        said = found.days.get(night.date, "unknown")
        # Nothing there before the release is not "sold out", as in Check now: past the last day Resy says
        # it is booking or, when it doesn't say, not released yet by what is saved for the place.
        released = night.date <= found.last_day if found.last_day else night.state != "upcoming"
        if said != "table" and not released:
            said = "not_yet"
        by[said].append(night)
    tables, answered = len(by["table"]), len(by["table"]) + len(by["sold_out"]) + len(by["closed"])
    evenings = "{} free evening{}".format(len(free), "" if len(free) == 1 else "s")
    through = "through {}".format(fmt_short(free[-1].date))
    if tables:
        message = "Resy has a table for 2 on {} of your {} {}.".format(tables, evenings, through)
    elif answered == len(free):
        message = "Resy has no table for 2 on your {} {}.".format(evenings, through)
    elif answered:
        message = "Resy has no table for 2 on the {} of your {} it {}.".format(
            answered, evenings, "answered for" if by["unknown"] else "is booking")
    elif len(by["not_yet"]) == len(free):
        message = "Resy isn’t booking any of your {} yet.".format(evenings)
    else:
        message = "Resy didn’t say whether your {} have a table.".format(evenings)
    rest = [words.format(len(by[key])) for key, words in (
        ("sold_out", "{} sold out"), ("closed", "{} closed"), ("not_yet", "{} not released yet"),
        ("unknown", "{} without an answer")) if by[key]]
    return CheckNightsOut(
        message=message, rest=", ".join(rest),
        nights=sorted((CheckedNight(date=n.date, date_label=n.date_label, says=says, block_type=n.block_type)
                       for says, those in by.items() for n in those), key=lambda n: n.date),
        checked_label=clock.moment(now))


@router.get("/{restaurant_id}/nights", response_model=RestaurantOpportunities)
def restaurant_nights(
    restaurant_id: int,
    db: Session = Depends(get_db),
    limit: int = Query(default=8, ge=1, le=40),
    include_unavailable: bool = False,
    soonest: bool = Query(default=False, description="The next nights in order, open or not (to plan one)"),
) -> RestaurantOpportunities:
    """"I want Torrisi — when do I set an alarm?"

    The tracker answers night-by-night: pick a date, see every restaurant. This
    is the question asked the other way round, which otherwise means opening
    each night in turn until you find one whose window hasn't dropped.
    """
    restaurant = db.get(Restaurant, restaurant_id)
    if restaurant is None:
        raise HTTPException(status_code=404, detail="No restaurant with id {}".format(restaurant_id))

    now = now_local()
    horizon = (restaurant.days_out or 0) + 75

    candidates = _coming_nights(db, restaurant, now, horizon, include_unavailable)

    # The question being asked is "when do I set an alarm", so nights whose
    # window hasn't dropped come first — taking the next `limit` dates
    # chronologically would answer a 30-day restaurant with a month of nights
    # you've already missed. Open nights fill any remaining room, since a
    # cancellation check is still worth offering.
    # Only nights you could actually take are ranked. A night marked busy or
    # booked is context — it explains a gap — and letting one compete for a
    # place means asking to see your commitments costs you an opportunity.
    #
    # `maybe` is deliberately not in that set: a maybe night is still bookable,
    # which is the whole difference between the three kinds of block.
    def is_unavailable(entry):
        return entry.block_type in ("busy", "booked")

    bookable = [entry for entry in candidates if not is_unavailable(entry)]
    upcoming = [entry for entry in bookable if entry.state == "upcoming"]
    already_open = [entry for entry in bookable if entry.state != "upcoming"]

    chosen = bookable[:limit] if soonest else upcoming[:limit]
    if len(chosen) < limit and not soonest:
        chosen += already_open[: limit - len(chosen)]

    # Nights you are busy on are context, not candidates.
    #
    # Asking for them and being handed none is indistinguishable from having
    # none, and that is what happened: with forty un-dropped nights to offer,
    # `upcoming[:limit]` filled the answer and every blocked night was ranked
    # out. The parameter did nothing and said nothing, which is the worst way
    # for a control to fail.
    #
    # They are added back inside the span already chosen rather than competing
    # for the limit. A blocked night is not an opportunity — it is the reason
    # a gap in the list is a gap — so it should not displace one, and showing
    # blocked nights from outside the range would answer a question nobody
    # asked.
    if include_unavailable:
        blocked = [entry for entry in candidates if is_unavailable(entry)]
        if chosen:
            span = {entry.date for entry in chosen}
            span_first, span_last = min(span), max(span)
            chosen += [
                entry for entry in blocked
                if entry.date not in span and span_first <= entry.date <= span_last
            ]
        else:
            # No bookable night at all, so there is no span for the blocked ones
            # to sit inside — and requiring one reintroduced the exact failure
            # the paragraph above describes. A restaurant open two nights a week,
            # during a fortnight you are away, answered "no free nights coming
            # up that it is even open for" while being open on every one of
            # them. `candidates` is built in date order, so this is the nearest.
            chosen = blocked[:limit]

    nights = sorted(chosen, key=lambda entry: entry.date)
    upcoming_count = len(upcoming)

    if not nights:
        message = "No free nights coming up that {} is even open for.".format(restaurant.name)
    elif not bookable:
        # Only reachable with include_unavailable on: without it there would be
        # no nights to report. Saying "past its drop" here would blame the
        # restaurant for a fortnight that is your own calendar.
        message = "Every night {} is open for is one you are busy or booked on.".format(
            restaurant.name)
    elif all(entry.state == "unknown" for entry in bookable):
        message = "When {} releases its tables is not known, so there is no alarm to set.".format(restaurant.name)
    elif upcoming_count == 0:
        message = (
            "Every free night in range is already past its drop — cancellations "
            "or the walk-in bar."
        )
    else:
        first = upcoming[0]          # may lie past the nights shown, when the soonest were asked for
        message = "Next winnable: {} — set an alarm for {} at {}.".format(
            first.date_label, first.opens_label, first.drop_label
        )

    return RestaurantOpportunities(
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        starred=viewer.star_of(restaurant),
        message=message,
        nights=nights,
    )


@router.get("/{restaurant_id}", response_model=RestaurantRead)
def get_restaurant(restaurant_id: int, db: Session = Depends(get_db)) -> Restaurant:
    restaurant = db.get(Restaurant, restaurant_id)
    if restaurant is None:
        raise HTTPException(status_code=404, detail="No restaurant with id {}".format(restaurant_id))
    return restaurant


@router.patch("/{restaurant_id}", response_model=RestaurantRead)
def update_restaurant(
    restaurant_id: int, payload: RestaurantUpdate, db: Session = Depends(get_db)
) -> Restaurant:
    restaurant = db.get(Restaurant, restaurant_id)
    if restaurant is None:
        raise HTTPException(status_code=404, detail="No restaurant with id {}".format(restaurant_id))

    changes = payload.model_dump(exclude_unset=True)
    if viewer.partner():
        if set(changes) - {"starred"}:
            # Closed and everything the app measures are the owner's.
            raise HTTPException(status_code=403, detail="Only the star on a restaurant is yours to change.")
        # Her star is her own (2026-11-14, "Split"): her pushes and Launch pad,
        # never his alarms, his calendar or Notion's Starred (Notion is his), so
        # nothing is written to Notion for it.
        if changes.get("starred") is None:
            raise HTTPException(status_code=422, detail="starred must be true or false")
        restaurant.partner_starred = bool(changes["starred"])
        db.commit()
        db.refresh(restaurant)
        # Her own calendar, if she connected one, follows her star in seconds.
        from app.services import partner_calendar

        partner_calendar.after_change()
        return restaurant
    if "open_days" in changes:
        changes["open_days"] = open_days_to_column(changes["open_days"])

    # An explicit null for a NOT NULL column is a 422, not an IntegrityError at
    # flush time — see app/updates.py. Four of this endpoint's fields are
    # NOT NULL: name, drop_minute, link_verified, starred.
    before = {name: getattr(restaurant, name) for name in changes}
    apply_update(restaurant, changes)
    _keep_measure(restaurant)
    # What this edit changed, not what it sent: a client may send the whole row.
    changed = [name for name, value in before.items() if getattr(restaurant, name) != value]

    # Only a change to the window itself is held to it. 33 of the owner's
    # places came from Notion as rolling with no days out, and refusing every
    # change to them refused the star (`{"starred": true}`) too: none of his
    # 102 was starred (found 2026-11-03).
    touches_window = "drop_type" in changes or "days_out" in changes
    if touches_window and restaurant.drop_type == "rolling" and restaurant.days_out is None:
        raise HTTPException(
            status_code=422, detail="days_out is required when drop_type is 'rolling'"
        )

    db.commit()
    db.refresh(restaurant)
    attribution.note(db, attribution.edited, "restaurant", restaurant.id, commit=True)
    notion_sync.after_change(restaurant, fields=notion_sync.columns_of(changed))
    if DECIDES_DROPS & set(changed):
        drop_alarms.drops_changed()
    return restaurant


@router.put("/{restaurant_id}/vote", response_model=RestaurantRead)
def vote(restaurant_id: int, payload: VoteIn, db: Session = Depends(get_db)) -> Restaurant:
    """The person asking's say on going: Want to go, Not for me, or neither
    (the owner, 2026-11-14: partner voting, "Yes").

    Each person has one vote and changes only their own; both see both. A vote
    names a restaurant and no night, and nothing about a surprise changes what
    she sees of his: hiding his vote on a restaurant the day he planned a
    surprise there would be the very sign it is meant to keep from her.
    Never written to Notion (its columns are his and the research jobs').
    """
    restaurant = db.get(Restaurant, restaurant_id)
    if restaurant is None:
        raise HTTPException(status_code=404, detail="No restaurant with id {}".format(restaurant_id))
    said = payload.vote or None
    if viewer.partner():
        restaurant.partner_vote = said
    else:
        restaurant.owner_vote = said
    db.commit()
    db.refresh(restaurant)
    return restaurant


@router.delete("/{restaurant_id}", status_code=204)
def delete_restaurant(restaurant_id: int, db: Session = Depends(get_db)) -> None:
    restaurant = db.get(Restaurant, restaurant_id)
    if restaurant is None:
        raise HTTPException(status_code=404, detail="No restaurant with id {}".format(restaurant_id))
    # Its alarms and its Notion page are written down with the delete and taken
    # away after it, off this request: either service may be down, and the
    # leftovers are tried again at each sync (services/removals.py).
    removals.forget_restaurant(db, restaurant)
    db.commit()
    notion_sync.after_change(restaurant, deleted=True)
    drop_alarms.drops_changed()
