"""Everything the tracker's first screen draws, in one answer.

The tracker waits for five things before it draws anything: the months, the
planned nights, the calendar sync's status, the drop alarms and the drop
checks still to confirm. Drawing them as they arrived pushed the calendar
down when the sync bar landed above it (a 0.71 layout shift on a throttled
phone), so it waits for all five. Asked separately, that was five requests
the browser could start only once the section's code had run.

One request can start before that, from the page itself (web/build/
section-preload.js), and on the preview server's HTTP/1.1 it takes one
connection where five queued the code behind them (tried and taken out,
Oct 22). Each part is the same function its own endpoint calls, so the two
can never disagree; the five endpoints stay for the reloads after a change.
"""

from typing import Any, Dict, List

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.routers import alarms, calendar, drop_checks, planned_nights
from app.schemas import AlarmStatus, MonthOut, PlannedNightRead

router = APIRouter(prefix="/first-screen", tags=["first screen"])


class FirstScreen(BaseModel):
    months: List[MonthOut]
    plans: List[PlannedNightRead]
    status: Dict[str, Any]
    alarms: AlarmStatus
    drop_checks: List[drop_checks.PendingCheck]
    drop_proposals: List[drop_checks.VerdictOut] = []


@router.get("", response_model=FirstScreen)
def first_screen(db: Session = Depends(get_db)) -> FirstScreen:
    return FirstScreen(
        months=calendar.month_grid(db, start=None, count=None),
        plans=[PlannedNightRead.model_validate(n)
               for n in planned_nights.list_nights(db, include_past=False, include_canceled=False)],
        status=calendar.sync_status(db),
        alarms=alarms.list_alarms(db),
        drop_checks=drop_checks.pending(db),
        drop_proposals=drop_checks.proposals(db),
    )
