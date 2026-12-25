"""Live-availability scans: the queue, the log, what they teach, and Check now.

Availability enters this app two ways. A person works the queue's checklist
and logs what they saw (`POST /scans`); or a person presses **Check now** on
one restaurant's night and the app asks the platform itself (`POST
/scans/live`, through `core/availability.py`). Both land as a scan, so the
6-8 PM ratings learn from both.

The rule (rewritten 2026-10-21, at the owner's request — it used to forbid any
contact): the app may *read* a platform's availability, anonymously, one
click at a time. It never books, never signs in, never sends the owner's
account or cookies, and nothing here runs on a schedule.
"""

from datetime import date as date_type
from datetime import datetime, timedelta
from itertools import islice
from typing import Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from core import clock

from app import viewer
from app.config import settings
from app.database import get_db
from app.models import Restaurant, Scan
from app.schemas import (
    LiveCheckOut,
    LiveCheckRequest,
    PrimeSpeedReport,
    ScanCreate,
    ScanQueueEntry,
    ScanQueueRequest,
    ScanQueueResponse,
    ScanRead,
    ScanSummary,
)
from app.services import drop_alarms, notion_sync, prime_speed, settings_store
from app.services.booking_window import fmt_short, now_local, window_for

router = APIRouter(prefix="/scans", tags=["scans"])
prime_router = APIRouter(prefix="/prime-speed", tags=["prime speed"])


@router.get("", response_model=List[ScanRead])
def list_scans(
    db: Session = Depends(get_db),
    target: Optional[date_type] = Query(default=None, alias="date"),
    restaurant_id: Optional[int] = None,
    limit: int = Query(default=200, ge=1, le=2000),
) -> List[Scan]:
    stmt = select(Scan)
    if target:
        stmt = stmt.where(Scan.date == target)
    if restaurant_id:
        stmt = stmt.where(Scan.restaurant_id == restaurant_id)
    hidden = viewer.hidden_scans(db)          # the partner's: not the scans of a surprise's evening
    # Left out before the limit, so a short list never says something was.
    rows = (s for s in db.scalars(stmt.order_by(Scan.checked_at.desc())).all() if not hidden(s))
    return list(islice(rows, limit))


@router.post("", response_model=ScanRead, status_code=201)
def log_scan(payload: ScanCreate, db: Session = Depends(get_db)) -> Scan:
    """Record what a human saw. The only way availability data enters this app."""
    if db.get(Restaurant, payload.restaurant_id) is None:
        raise HTTPException(
            status_code=422, detail="No restaurant with id {}".format(payload.restaurant_id)
        )
    scan = Scan(**payload.model_dump())
    db.add(scan)
    db.commit()
    db.refresh(scan)
    return scan


# What a live check counts as. The window is the one every scan uses; a
# night with two or more prime times is "open", one or only off-peak times is
# "partial", none at all is "gone" — the same scale a person types in.
PRIME = ("18:00", "20:00")
# A place with no dinner (Meals, 2026-11-04) is checked across its day
# instead: 6:00–8:00pm would always read "gone" there.
DAYTIME = ("09:00", "16:00")


def _check_window(restaurant: Restaurant) -> tuple:
    return DAYTIME if restaurant.daytime_only else PRIME


def _live_result(prime: int, total: int) -> str:
    if prime >= 2:
        return "open"
    if prime == 1 or total:
        return "partial"
    return "gone"


def _not_on_sale(restaurant: Restaurant, night: date_type, now: datetime) -> str:
    """Why an empty answer for this night is no news, or "": its tables are not
    released yet, or the place is closed then, by what is saved for it."""
    window = window_for(restaurant, night, now)
    if window.state == "upcoming" and window.opens is not None:
        return "its tables are released {} at {}".format(fmt_short(window.opens.date()), restaurant.drop_label)
    if window.state == "closed":
        return "it is closed that night"
    return ""


@router.post("/live", response_model=LiveCheckOut)
def live_check(payload: LiveCheckRequest, db: Session = Depends(get_db)) -> LiveCheckOut:
    """Check now: ask the platform what one restaurant has on one night.

    Read-only and anonymous (see `core/availability.py`). The answer is kept
    as a scan by "live", so the card's verdict and the 6-8 PM ratings use it.
    """
    from core import availability

    restaurant = db.get(Restaurant, payload.restaurant_id)
    if restaurant is None:
        raise HTTPException(status_code=404, detail="No restaurant with id {}".format(payload.restaurant_id))
    if payload.date < now_local().date():
        raise HTTPException(status_code=422, detail="That night has already happened.")
    if restaurant.closed:
        raise HTTPException(status_code=422, detail="{} is marked Closed.".format(restaurant.name))
    platform = availability.PLATFORM_NAMES.get(availability.platform_of(restaurant.booking_url) or "", "the platform")
    try:
        found = availability.check(restaurant.booking_url, payload.date, payload.party_size,
                                   venue_id=restaurant.platform_venue_id)
    except availability.LinkUnknown as exc:
        # The platform itself says the link is wrong: worth keeping on the
        # restaurant (and in Notion), where the nightly check can't see it —
        # a booking site's page shell answers 200 whatever the slug.
        restaurant.link_status = "dead (live check): {} doesn't know this page".format(platform)
        restaurant.link_checked_at = now_local()
        restaurant.platform_venue_id = None
        db.commit()
        notion_sync.after_change(restaurant, fields=notion_sync.APP_OWNED)
        raise HTTPException(status_code=422, detail=str(exc))
    except availability.CannotCheck as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except availability.CheckFailed as exc:
        raise HTTPException(status_code=502, detail=str(exc))

    span = _check_window(restaurant)
    prime = list(dict.fromkeys(s.time for s in found.between(*span)))
    name = availability.PLATFORM_NAMES.get(found.platform, found.platform)
    checked = now_local()
    stamp = clock.moment(checked)
    restaurant.platform_venue_id = found.venue_id or restaurant.platform_venue_id
    # Tock's own calendar says which dates the linked experience is open:
    # Date Night's Open dates, filled from the platform rather than typed —
    # only when the link names one experience, so a farm's cafeteria or a
    # workshop never decides when its restaurant is open.
    # Only the app's own columns go to Notion after a check (and Open dates
    # when Tock just filled them), never the rest of an hour-old copy.
    sent = notion_sync.APP_OWNED
    drops_moved = False
    if found.open_dates and found.platform == "tock" and (availability.tock_page(restaurant.booking_url) or {}).get("experience"):
        restaurant.open_dates = ", ".join(found.open_dates)
        sent = notion_sync.APP_OWNED + ("Open dates",)
        drops_moved = True
    release = " · next Tock release {}".format(found.next_release) if found.next_release else ""
    if not found.listed:
        # The platform won't book this listing (or this date) at all. That is
        # said as itself and records no scan: a "gone" night would claim the
        # tables were taken when they were never offered there.
        restaurant.last_live_check = "{} for {}: {} · checked {}{}".format(
            fmt_short(payload.date), payload.party_size, found.note, stamp,
            "" if "releases" in found.note else release)
        # "unbookable" is about the listing, and turns every coming drop on the
        # Board to "Check rule". A night not released yet, or closed, is about
        # the date: the platform knows the page, so the link is good.
        restaurant.link_status = (
            "ok (live check): {} knows this page" if found.date_only
            else "unbookable (live check): {} won't book this listing").format(name)
        restaurant.link_checked_at = checked
        db.commit()
        if drops_moved:
            drop_alarms.drops_changed()
        notion_sync.after_change(restaurant, fields=sent)
        return LiveCheckOut(
            platform=found.platform, platform_name=name, party=payload.party_size,
            summary=found.summary(), listed=False, note=found.note,
            message=("{}: {}".format(restaurant.name, found.note) if found.date_only
                     else "{} isn't bookable on {}: {}".format(restaurant.name, name, found.note)),
        )
    not_yet = "" if found.slots else _not_on_sale(restaurant, payload.date, checked)
    said = found.note or not_yet
    restaurant.last_live_check = "{} for {}: {}{} · checked {}{}".format(
        fmt_short(payload.date), payload.party_size, found.summary(8),
        " — {}".format(said) if said else "", stamp, release)
    restaurant.link_status = "ok (live check): {} knows this page".format(name)
    restaurant.link_checked_at = checked
    # Nothing there before the release, or on a night it is closed, is not
    # "gone": no scan, so the card keeps its release and the rating its record.
    scan = None if not_yet else Scan(
        date=payload.date,
        restaurant_id=restaurant.id,
        window_start=span[0],
        window_end=span[1],
        result=_live_result(len(prime), len(found.slots)),
        detail="{} for {} on {}".format(found.summary(), payload.party_size, name),
        checked_by="live",
    )
    if scan is not None:
        db.add(scan)
    db.commit()
    if drops_moved:
        drop_alarms.drops_changed()
    # To Notion: the latest answer, the venue id and the link's health. The
    # write runs on its own thread; a Notion outage never fails the check.
    notion_sync.after_change(restaurant, fields=sent)
    if span == PRIME:
        between, span_words = "6:00–8:00pm", "between 6:00 and 8:00pm"
    else:
        between = "{}–{}".format(clock.twelve_hour(span[0]), clock.twelve_hour(span[1]))
        span_words = "between {} and {}".format(clock.twelve_hour(span[0]), clock.twelve_hour(span[1]))
    if prime:
        message = "{}: {} {}".format(restaurant.name, ", ".join(clock.twelve_hour(t) for t in prime), span_words)
    elif found.slots:
        message = "{}: nothing {}, but {}".format(restaurant.name, between, found.summary(6))
    elif not_yet:
        message = "{}: nothing {}: {}".format(restaurant.name, "yet" if "released" in not_yet else "that night", not_yet)
    else:
        message = "{}: nothing for {} that night".format(restaurant.name, payload.party_size)
    if found.next_release:
        message += ". Next Tock release: {}".format(found.next_release)
    return LiveCheckOut(
        scan=ScanRead.model_validate(scan) if scan is not None else None,
        platform=found.platform,
        platform_name=name,
        party=payload.party_size,
        slots=[s.as_dict() for s in found.slots],
        prime=prime,
        summary=found.summary(),
        note=found.note,
        message=message,
    )


@router.delete("/{scan_id}", status_code=204)
def delete_scan(scan_id: int, db: Session = Depends(get_db)) -> None:
    scan = db.get(Scan, scan_id)
    # A surprise's evening has no scans to the partner (`list_scans`), so none to remove.
    if scan is not None and viewer.hidden_scans(db)(scan):
        scan = None
    if scan is None:
        raise HTTPException(status_code=404, detail="No scan with id {}".format(scan_id))
    db.delete(scan)
    db.commit()


# ── The queue ────────────────────────────────────────────────────────────────


def _pretty_window(value: str) -> str:
    """'18:00' → '6:00pm'."""
    try:
        hour, minute = (int(part) for part in value.split(":")[:2])
    except ValueError:
        return value
    return clock.twelve(hour, minute)


@router.get("/summary", response_model=List[ScanSummary])
def scan_summary(db: Session = Depends(get_db)) -> List[ScanSummary]:
    """What's already been investigated, per restaurant.

    The scans table is the app's memory; this is how the UI reads it back
    without re-deriving it every time a card opens.
    """
    restaurants = {r.id: r for r in db.scalars(select(Restaurant)).all()}
    grouped: Dict[int, List[Scan]] = {}
    hidden = viewer.hidden_scans(db)
    for scan in db.scalars(select(Scan).order_by(Scan.checked_at)).all():
        if hidden(scan):
            continue
        if scan.restaurant_id is not None:
            grouped.setdefault(scan.restaurant_id, []).append(scan)

    out: List[ScanSummary] = []
    for restaurant_id, rows in grouped.items():
        restaurant = restaurants.get(restaurant_id)
        if restaurant is None:
            continue

        results: Dict[str, int] = {}
        for scan in rows:
            if scan.result:
                results[scan.result] = results.get(scan.result, 0) + 1

        latest = max(rows, key=lambda s: (s.checked_at or datetime.min))
        nights = len({scan.date for scan in rows})

        line = "Checked {} time{} across {} night{}".format(
            len(rows), "" if len(rows) == 1 else "s", nights, "" if nights == 1 else "s"
        )
        if latest.result:
            line += " · last {}: {}".format(fmt_short(latest.date), latest.result)

        out.append(
            ScanSummary(
                restaurant_id=restaurant_id,
                restaurant_name=restaurant.name,
                scan_count=len(rows),
                nights_checked=nights,
                last_checked_at=latest.checked_at,
                last_result=latest.result,
                last_date=latest.date,
                results=results,
                summary_line=line,
            )
        )

    out.sort(key=lambda entry: entry.restaurant_name)
    return out


@router.post("/queue", response_model=ScanQueueResponse)
def build_queue(payload: ScanQueueRequest, db: Session = Depends(get_db)) -> ScanQueueResponse:
    """Turn queued dates into a plain-text checklist to run by hand.

    Which restaurants make the list: the genuinely ambiguous ones. The artifact
    skipped anything already assumed gone (speed 0) or assumed fine (speed 3),
    on the grounds that a check with a foregone conclusion is a wasted check.
    That rule is kept, with one addition — a restaurant whose prime_speed_tier
    rests on fewer scans than the recompute needs is still worth confirming,
    otherwise a tier set from two checks could never be revised.
    """
    prefs = settings_store.get_all(db)
    restaurants = list(db.scalars(select(Restaurant).where(Restaurant.closed.is_(False))).all())
    now = now_local()

    scan_counts: Dict[int, int] = {}
    # Memory: the most recent check for each (restaurant, night) pair, so the
    # queue never asks twice for something you just looked at.
    last_scan: Dict[Tuple[int, date_type], Scan] = {}
    hidden = viewer.hidden_scans(db)          # the partner's: not the scans of a surprise's evening
    for scan in db.scalars(select(Scan)).all():
        if scan.restaurant_id is None or hidden(scan):
            continue
        scan_counts[scan.restaurant_id] = scan_counts.get(scan.restaurant_id, 0) + 1
        key = (scan.restaurant_id, scan.date)
        seen = last_scan.get(key)
        if seen is None or (scan.checked_at or datetime.min) > (seen.checked_at or datetime.min):
            last_scan[key] = scan

    memory_days = payload.memory_days if payload.memory_days is not None else settings.scan_memory_days
    stale_before = now - timedelta(days=memory_days)
    remembered_total = 0

    chosen = None
    if payload.restaurant_ids:
        chosen = set(payload.restaurant_ids)

    entries: List[ScanQueueEntry] = []
    total = 0

    for target in sorted(set(payload.dates)):
        candidates = []
        remembered = []
        for restaurant in restaurants:
            if chosen is not None and restaurant.id not in chosen:
                continue
            if (
                chosen is None
                and payload.platform
                and restaurant.platform != payload.platform
            ):
                continue

            if restaurant.daytime_only:
                continue  # the queue is for 6:00–8:00pm, which it doesn't serve
            window = window_for(restaurant, target, now)
            if window.state != "open":
                continue  # nothing to check before the window even opens

            thin_evidence = (
                restaurant.prime_speed_tier is not None
                and scan_counts.get(restaurant.id, 0) < prime_speed.MIN_SAMPLES
            )
            ambiguous = restaurant.speed_tier in (1, 2)

            if chosen is None and not (
                payload.include_unambiguous or ambiguous or thin_evidence
            ):
                continue

            # Already looked at this exact night recently? Say so and move on.
            previous = last_scan.get((restaurant.id, target))
            if previous is not None and not payload.recheck:
                checked_at = previous.checked_at or datetime.min
                if checked_at >= stale_before:
                    days_ago = (now.date() - checked_at.date()).days
                    remembered.append(
                        {
                            "restaurant_id": restaurant.id,
                            "name": restaurant.name,
                            "result": previous.result,
                            "detail": previous.detail,
                            "checked_days_ago": days_ago,
                            "reason": "checked {} — found {}".format(
                                "today" if days_ago == 0 else "{}d ago".format(days_ago),
                                previous.result or "nothing recorded",
                            ),
                        }
                    )
                    continue

            reason = "mid-tier — could go either way"
            if previous is not None:
                reason = "last checked {}d ago — result may be stale".format(
                    (now.date() - (previous.checked_at or datetime.min).date()).days
                )
            elif thin_evidence and not ambiguous:
                reason = "prime tier rests on {} scan{} — worth confirming".format(
                    scan_counts.get(restaurant.id, 0),
                    "" if scan_counts.get(restaurant.id, 0) == 1 else "s",
                )
            elif thin_evidence:
                reason = "mid-tier, and its prime tier rests on thin evidence"

            candidates.append(
                {
                    "restaurant_id": restaurant.id,
                    "name": restaurant.name,
                    "platform": restaurant.platform,
                    "platform_name": restaurant.platform_name,
                    "booking_url": restaurant.booking_url,
                    "speed_tier": restaurant.speed_tier,
                    "prime_speed_tier": restaurant.prime_speed_tier,
                    "scans_on_record": scan_counts.get(restaurant.id, 0),
                    "reason": reason,
                }
            )

        total += len(candidates)
        remembered_total += len(remembered)
        entries.append(
            ScanQueueEntry(
                date=target,
                date_label=fmt_short(target),
                candidates=candidates,
                remembered=remembered,
            )
        )

    window_label = "{}–{}".format(
        _pretty_window(prefs.prime_window_start), _pretty_window(prefs.prime_window_end)
    )
    platform_label = "Resy only" if payload.platform == "resy" else "All platforms"
    if chosen is not None:
        platform_label = "Chosen restaurants"

    lines = [
        "DATE SCAN REQUEST",
        "Party of {} · Window: {} · {}".format(prefs.party_size, window_label, platform_label),
        "",
    ]
    for entry in entries:
        if not entry.candidates:
            reason = (
                "already checked within {} days".format(memory_days)
                if entry.remembered
                else "nothing ambiguous to check"
            )
            lines.append("{} — {} (skip)".format(entry.date_label, reason))
        else:
            lines.append("{}:".format(entry.date_label))
            for candidate in entry.candidates:
                lines.append("- {} ({})".format(candidate["name"], candidate["reason"]))

        # Carried into the brief so a session working the list knows what's
        # already been established, rather than re-checking it.
        for skipped in entry.remembered:
            lines.append(
                "  (already know: {} — {})".format(skipped["name"], skipped["reason"])
            )
        lines.append("")

    lines.append(
        "For each: check whether {} specifically is open, not just any table that "
        "night.".format(window_label)
    )
    lines.append(
        "Post results to /api/scans as "
        '{"date": "YYYY-MM-DD", "restaurant_id": N, "result": '
        '"open|partial|gone|sold_out|unknown", "detail": "raw slot times"}.'
    )

    return ScanQueueResponse(
        entries=entries,
        total_checks=total,
        remembered_count=remembered_total,
        memory_days=memory_days,
        checklist="\n".join(lines).strip(),
    )


# ── What the scans teach ─────────────────────────────────────────────────────


@prime_router.get("", response_model=PrimeSpeedReport)
def preview_prime_speed(
    db: Session = Depends(get_db),
    window_days: int = Query(default=prime_speed.DEFAULT_WINDOW_DAYS, ge=1, le=3650),
) -> PrimeSpeedReport:
    """What the scan history would change, without changing anything. The partner's leaves out a
    surprise's evening, as her list of scans does."""
    return prime_speed.recompute(db, window_days=window_days, apply=False, skip=viewer.hidden_scans(db))


@prime_router.post("/recompute", response_model=PrimeSpeedReport)
def recompute_prime_speed(
    db: Session = Depends(get_db),
    window_days: int = Query(default=prime_speed.DEFAULT_WINDOW_DAYS, ge=1, le=3650),
    apply: bool = Query(default=False, description="Actually write the new tiers"),
    restaurant_id: Optional[int] = None,
) -> PrimeSpeedReport:
    return prime_speed.recompute(
        db, window_days=window_days, apply=apply, restaurant_id=restaurant_id
    )
