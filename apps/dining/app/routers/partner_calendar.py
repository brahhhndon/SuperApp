"""HER Google Calendar (services/partner_calendar.py): connect, status, disconnect.

    GET  /api/dining/alarms/calendar             her connection's state (never a token)
    POST /api/dining/alarms/calendar/disconnect  take her alarms off, revoke, forget
    GET  /auth/my-calendar/start                 Google's consent, calendar.events only
    GET  /auth/my-calendar/callback              its return; registered with Google

Hers alone: each route refuses the owner (his calendar is token.json and the
/auth/google/... round-trip, untouched), and the four are on her allow-list
(core/access.py PARTNER_RULES). The consent's state and PKCE verifier are her
own, apart from his and from Gmail's, and bound to the address she signed in
with.
"""

import html
import logging
import threading
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.services import partner_calendar

log = logging.getLogger(__name__)


def partner_only() -> None:
    from app import viewer

    if not viewer.partner():
        raise HTTPException(status_code=403, detail="This connects the partner's own calendar. "
                                                    "Yours is connected under Settings.")


router = APIRouter(prefix="/alarms/calendar", tags=["alarms"], dependencies=[Depends(partner_only)])
oauth_router = APIRouter(prefix="/auth/my-calendar", tags=["alarms"], dependencies=[Depends(partner_only)])

# One consent at a time, one partner: the state, the PKCE verifier and who
# started it survive the round-trip here (as mail_api's and auth.py's do,
# each in its own place).
_pending: Dict[str, Optional[str]] = {"state": None, "verifier": None, "email": None}
_pending_lock = threading.Lock()


@router.get("")
def calendar_status(db: Session = Depends(get_db)) -> Dict[str, Any]:
    return partner_calendar.status(db)


@router.post("/disconnect")
def calendar_disconnect(db: Session = Depends(get_db)) -> Dict[str, Any]:
    out = partner_calendar.disconnect(db)
    out["status"] = partner_calendar.status(db)
    return out


@oauth_router.get("/start")
def my_calendar_start():
    from core import access

    email = access.viewer_email()
    try:
        url, state, verifier = partner_calendar.authorization_url(login_hint=email)
    except partner_calendar.PartnerCalendarError as exc:
        return _page("Your calendar can't be connected yet", str(exc), ok=False)
    with _pending_lock:
        _pending.update(state=state, verifier=verifier, email=email)
    return RedirectResponse(url)


@oauth_router.get("/callback", response_class=HTMLResponse)
def my_calendar_callback(request: Request, db: Session = Depends(get_db)):
    from core import access

    with _pending_lock:
        expected, verifier, started_by = _pending["state"], _pending["verifier"], _pending["email"]
        _pending.update(state=None, verifier=None, email=None)
    returned = request.query_params.get("state")
    if not expected or returned != expected or (started_by or "") != access.viewer_email():
        return _page("Calendar not connected", "That sign-in had expired or was not started here. "
                     "Press Connect my Google Calendar again.", ok=False)
    error = request.query_params.get("error")
    if error:
        return _page("Calendar not connected", "Google said: {}".format(error), ok=False)
    code = request.query_params.get("code") or ""
    try:
        result = partner_calendar.finish(db, code, verifier or "")
    except partner_calendar.PartnerCalendarError as exc:
        return _page("Calendar not connected", str(exc), ok=False)
    except Exception as exc:                          # noqa: BLE001 — shown, not a stack trace
        log.exception("partner calendar callback failed")
        return _page("Calendar not connected", type(exc).__name__, ok=False)

    # Her alarms go on at once, rather than at the next scheduled sync.
    from app.services import drop_alarms

    synced = drop_alarms.sync_partner_alarms(db)
    who = " as {}".format(result["email"]) if result.get("email") else ""
    tail = synced.message if synced.ok else "The first sync did not finish: {} Press Sync alarms to try again.".format(
        synced.message)
    return _page("Calendar connected", "Connected{}. Your drop alarms go on your own calendar, private, "
                 "and nothing of anyone else's does. {}".format(who, tail), ok=True)


def _page(title: str, message: str, ok: bool) -> HTMLResponse:
    body = """<!doctype html>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
  :root {{ color-scheme: light dark; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; padding: 48px 16px;
         line-height: 1.5; background: Canvas; color: CanvasText; }}
  main {{ max-width: 34rem; margin: 0 auto; }}
</style>
<main>
  <h1>{title}</h1>
  <p>{message}</p>
  <p><a href="/dining">Back to Date Night</a></p>
</main>""".format(title=html.escape(title), message=html.escape(message))
    return HTMLResponse(content=body, status_code=200 if ok else 400)
