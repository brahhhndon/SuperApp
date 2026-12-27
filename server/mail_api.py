"""The owner's Gmail routes (core/mail.py).

    GET  /api/mail/status              connected, expired, or what is missing
    POST /api/mail/run                 check the label now
    GET  /api/mail/items?status=draft  what was read (never a body)
    POST /api/mail/items/{id}/apply    a model-read draft, confirmed
    POST /api/mail/items/{id}/ignore
    POST /api/mail/disconnect          forget the token (and revoke it, unless Calendar shares it)
    GET  /auth/gmail/start             Google's consent, for gmail.readonly only
    GET  /auth/gmail/callback          its return; registered with Google

None is on the partner's allow-list (core/access.py PARTNER_RULES), so the gate
refuses her every one; each also refuses her itself, in case a rule is ever
widened by a pattern that happens to match.
"""

from __future__ import annotations

import html
import logging
import threading
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from core import access
from core import mail

log = logging.getLogger(__name__)


def owner_only() -> None:
    if access.is_partner():
        raise HTTPException(status_code=403, detail="Not available.")


router = APIRouter(prefix="/api/mail", tags=["mail"], dependencies=[Depends(owner_only)])
oauth_router = APIRouter(prefix="/auth/gmail", tags=["mail"], dependencies=[Depends(owner_only)])

# One consent at a time, one owner: the state and the PKCE verifier survive the
# round-trip here, as dining's do (apps/dining/app/routers/auth.py).
_pending: Dict[str, Optional[str]] = {"state": None, "verifier": None}
_pending_lock = threading.Lock()


@router.get("/status")
def mail_status() -> Dict[str, Any]:
    return mail.status()


@router.post("/run")
def mail_run() -> Dict[str, Any]:
    if not mail.enabled():
        raise HTTPException(status_code=409, detail="Checking Gmail is off: set MAIL_ENABLED=true.")
    try:
        with access.as_the_app():
            note = mail.run_once()
    except mail.MailError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return {"note": note, "status": mail.status()}


@router.get("/items")
def mail_items(status: str = Query(default=""), limit: int = Query(default=50)) -> Dict[str, Any]:
    if status and status not in mail.STATUSES:
        raise HTTPException(status_code=422, detail="status is one of {}".format(", ".join(mail.STATUSES)))
    return {"items": mail.items(status, limit)}


@router.post("/items/{message_id}/apply")
def mail_apply(message_id: str) -> Dict[str, Any]:
    try:
        with access.as_the_app():
            return mail.apply_draft(message_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="No such message.")


@router.post("/items/{message_id}/ignore")
def mail_ignore(message_id: str) -> Dict[str, Any]:
    try:
        return mail.ignore(message_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="No such message.")


@router.post("/disconnect")
def mail_disconnect() -> Dict[str, Any]:
    return {**mail.disconnect(), "status": mail.status()}


@oauth_router.get("/start")
def gmail_start():
    try:
        url, state, verifier = mail.authorization_url()
    except mail.MailError as exc:
        return _page("Gmail can't be connected yet", str(exc), ok=False)
    with _pending_lock:
        _pending.update(state=state, verifier=verifier)
    return RedirectResponse(url)


@oauth_router.get("/callback", response_class=HTMLResponse)
def gmail_callback(request: Request):
    with _pending_lock:
        expected, verifier = _pending["state"], _pending["verifier"]
        _pending.update(state=None, verifier=None)
    returned = request.query_params.get("state")
    if not expected or returned != expected:
        return _page("Gmail not connected", "That sign-in had expired or was not started here. "
                     "Press Connect Gmail again.", ok=False)
    error = request.query_params.get("error")
    if error:
        return _page("Gmail not connected", "Google said: {}".format(error), ok=False)
    code = request.query_params.get("code") or ""
    try:
        result = mail.finish(code, verifier or "")
    except mail.MailError as exc:
        return _page("Gmail not connected", str(exc), ok=False)
    except Exception as exc:                          # noqa: BLE001 — shown, not a stack trace
        log.exception("gmail callback failed")
        return _page("Gmail not connected", type(exc).__name__, ok=False)
    who = " as {}".format(result["email"]) if result.get("email") else ""
    tail = "" if mail.enabled() else " Checking starts once MAIL_ENABLED=true is set."
    return _page("Gmail connected", "Connected{}. The app reads only mail labeled “{}”.{}".format(
        who, mail.label_name(), tail), ok=True)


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
  <p><a href="/today">Back to the app</a></p>
</main>""".format(title=html.escape(title), message=html.escape(message))
    return HTMLResponse(content=body, status_code=200 if ok else 400)
