"""New restaurant openings, surfaced from news search — never from Resy,
OpenTable or Tock. Nothing in this router, or anything it calls
(app/services/discoveries.py, news_search.py, llm_providers.py), makes a
request to a reservation platform. Sources are news search and free-tier LLM
extraction of what that search turns up — the same category of thing as
reading a restaurant blog by hand, not the automated-availability-checking
SPEC §6 rules out (see app/routers/scans.py for that boundary in full).

A discovery is never written into `restaurants` by this router. Approve only
records which restaurant a discovery turned into, after the fact — the actual
row is created through the ordinary POST /api/restaurants flow, same as
adding one by hand, just pre-filled with what the news said.
"""

import logging
from datetime import timedelta
from typing import Dict, List

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from core import tasks

from app.config import settings
from app.database import SessionLocal, get_db
from app.models import Discovery, Restaurant
from app.schemas import (
    DiscoveryApprove,
    DiscoveryProgress,
    DiscoveryRead,
    DiscoveryRunResult,
    DiscoveryStatus,
)
from app.services import discoveries
from app.services.booking_window import now_local

log = logging.getLogger(__name__)

router = APIRouter(prefix="/discoveries", tags=["discoveries"])


def _load(db: Session, discovery_id: int) -> Discovery:
    row = db.get(Discovery, discovery_id)
    if row is None:
        raise HTTPException(status_code=404, detail="No discovery with id {}".format(discovery_id))
    return row


@router.get("", response_model=List[DiscoveryRead])
def list_discoveries(
    db: Session = Depends(get_db),
    include_all: bool = Query(default=False, description="Include dismissed/approved/snoozed"),
) -> List[Discovery]:
    """The active queue by default: status='new' and not currently snoozed."""
    rows = list(db.scalars(select(Discovery).order_by(Discovery.priority_tier, Discovery.name)).all())
    if include_all:
        return rows
    return [row for row in rows if row.is_active]


@router.get("/status", response_model=DiscoveryStatus)
def discovery_status(db: Session = Depends(get_db)) -> DiscoveryStatus:
    active = [row for row in db.scalars(select(Discovery)).all() if row.is_active]
    by_tier: Dict[str, int] = {}
    for row in active:
        by_tier[row.priority_tier] = by_tier.get(row.priority_tier, 0) + 1

    last_run_at, last_run_message, last_run_filtered = discoveries.last_run_info(db)

    return DiscoveryStatus(
        enabled=settings.discovery_enabled,
        scheduled_hour=settings.discovery_hour,
        last_run_at=last_run_at,
        last_run_message=last_run_message,
        last_run_filtered=last_run_filtered,
        active_count=len(active),
        by_tier=by_tier,
    )


DISCOVERY_TASK = "dining:discovery"


def _discovery_state() -> DiscoveryProgress:
    """Whether a run is going, which tier it is on, and how the last one went.

    Two sources, because they answer different questions and neither is
    redundant. `core.tasks` knows whether *this* process has a run in flight
    and what it returned; `discoveries.current_progress()` knows which tier is
    being fetched, and is written by the pipeline itself so it works the same
    for the scheduled run, which no request ever started.
    """
    state = tasks.state(DISCOVERY_TASK)
    if state is None:
        return DiscoveryProgress(running=False)

    tier = discoveries.current_progress() or {}
    return DiscoveryProgress(
        running=state["running"],
        tier=tier.get("tier"),
        tier_index=tier.get("tier_index"),
        tier_total=tier.get("tier_total"),
        elapsed_seconds=state["elapsed_seconds"],
        result=state["result"],
        error=state["error"],
    )


@router.post("/run", response_model=DiscoveryProgress, status_code=202)
def run_now() -> DiscoveryProgress:
    """Start the pipeline and answer immediately.

    It used to run inside this request, which took minutes — several tiers of
    web search and model extraction. Cloudflare's proxy abandons a request
    after 100 seconds, so through the tunnel this answered 524 while the
    pipeline carried on and succeeded, and pressing the button again started a
    second run that deduplicated against the first one's half-written rows.

    No `Depends(get_db)`: the work outlives this request, and a request-scoped
    session is closed the moment the response is sent. The pipeline opens its
    own, exactly as the scheduled half does in jobs/discovery_job.py.
    """
    def pipeline():
        db = SessionLocal()
        try:
            return discoveries.run_discovery_pipeline(db)
        finally:
            db.close()

    # Two guards, because there are two doors and neither sees the other.
    # `tasks` refuses a second press; this refuses a press that arrives while
    # the *scheduled* run is going, which `tasks` knows nothing about.
    if discoveries.pipeline_running():
        raise HTTPException(
            status_code=409,
            detail="a discovery run is already in progress — the nightly one, "
                   "most likely. Its progress is on this screen.")
    try:
        tasks.start(DISCOVERY_TASK, pipeline)
    except tasks.AlreadyRunning as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return _discovery_state()


@router.get("/run/progress", response_model=DiscoveryProgress)
def run_progress() -> DiscoveryProgress:
    """Polled by the frontend after POST /run has returned.

    Carries the result once the run is over, so a browser that was closed
    mid-run can still find out how it went."""
    return _discovery_state()


@router.get("/{discovery_id}", response_model=DiscoveryRead)
def get_discovery(discovery_id: int, db: Session = Depends(get_db)) -> Discovery:
    return _load(db, discovery_id)


@router.post("/{discovery_id}/dismiss", response_model=DiscoveryRead)
def dismiss(discovery_id: int, db: Session = Depends(get_db)) -> Discovery:
    """Permanent from the pipeline's perspective — a dismissed discovery is
    never resurfaced by a later run, even if the same restaurant turns up in
    a fresh search. A human can still reverse a specific misclick via
    /restore below; that's a deliberate second action, not something the
    pipeline itself would ever do."""
    row = _load(db, discovery_id)
    row.status = "dismissed"
    db.commit()
    db.refresh(row)
    return row


@router.post("/{discovery_id}/restore", response_model=DiscoveryRead)
def restore(discovery_id: int, db: Session = Depends(get_db)) -> Discovery:
    """Undoes a dismiss — the row was never deleted, just marked. Also
    clears any snooze, so a restored row is immediately active again rather
    than silently reappearing hidden."""
    row = _load(db, discovery_id)
    row.status = "new"
    row.snoozed_until = None
    db.commit()
    db.refresh(row)
    return row


@router.post("/{discovery_id}/research", response_model=DiscoveryRead)
def research_now(discovery_id: int, db: Session = Depends(get_db)) -> Discovery:
    """Chase this one restaurant's opening date right now, harder than the
    scheduled pass does — several search phrasings and a wider net of
    articles, ignoring its place in the backoff queue.

    Synchronous and slow by design (several searches plus a provider call),
    because a human asked and is waiting for the answer. Returns the row as
    it stands afterwards, whether or not anything was found."""
    row = _load(db, discovery_id)
    if not discoveries.research_one_now(db, row):
        raise HTTPException(
            status_code=503,
            detail="Couldn't reach any source to research this right now — try again shortly.",
        )
    db.refresh(row)
    return row


@router.post("/{discovery_id}/snooze", response_model=DiscoveryRead)
def snooze(discovery_id: int, db: Session = Depends(get_db)) -> Discovery:
    row = _load(db, discovery_id)
    row.snoozed_until = now_local() + timedelta(days=settings.discovery_snooze_days)
    db.commit()
    db.refresh(row)
    return row


@router.post("/{discovery_id}/approve", response_model=DiscoveryRead)
def approve(
    discovery_id: int, payload: DiscoveryApprove, db: Session = Depends(get_db)
) -> Discovery:
    """Records which restaurant this discovery became. Called once the
    restaurant has actually been saved through the normal admin form — not
    when the Approve button is clicked. Canceling that form never calls
    this, so the discovery just stays in the queue untouched."""
    row = _load(db, discovery_id)
    if db.get(Restaurant, payload.restaurant_id) is None:
        raise HTTPException(
            status_code=422, detail="No restaurant with id {}".format(payload.restaurant_id)
        )
    row.status = "approved"
    row.matched_restaurant_id = payload.restaurant_id
    db.commit()
    db.refresh(row)
    return row
