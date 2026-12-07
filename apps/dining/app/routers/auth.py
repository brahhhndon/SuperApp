"""Google OAuth: status, and the in-app consent flow.

The bootstrap path is scripts/authorize.py on a machine with a browser. These
routes exist for the case where the refresh token is revoked and you're not at
that machine — they need the *Web* OAuth client and OAUTH_REDIRECT_URI set.
"""

import html
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.schemas import AuthStatus
from app.services import google_calendar
from app.services.google_calendar import GoogleCalendarError

log = logging.getLogger(__name__)

# Two routers, because these routes live at different depths on purpose.
#
# `router` holds the API endpoint and is mounted under whatever `/api` prefix the
# app chooses — `/api/...` standalone, `/api/dining/...` merged.
#
# `oauth_router` holds the two browser-facing halves of the Google consent
# round-trip, and is mounted at the root either way. Its callback URL is
# registered with Google as an authorized redirect URI: moving it does not break
# a test, it breaks calendar sync in production, silently, the next time anyone
# reconnects.
router = APIRouter(prefix="/auth/google", tags=["auth"])
oauth_router = APIRouter(prefix="/auth/google", tags=["auth"])

# Consent is a browser round-trip; the state has to survive it. One user, one
# process, so a module-level value is enough — but it's checked, not ignored.
#
# The PKCE verifier has to survive it too, and for a less obvious reason: it is
# generated when the consent URL is built and never sent to Google, only its
# hash is. Losing it fails the exchange with "Missing code verifier" at the very
# end, after the user has already approved everything.
_pending_state = None
_pending_verifier = None


@router.get("/status", response_model=AuthStatus)
def google_status(db: Session = Depends(get_db)) -> AuthStatus:
    return google_calendar.auth_status(db)


@oauth_router.get("/start")
def google_start():
    global _pending_state, _pending_verifier
    try:
        url, state, verifier = google_calendar.web_authorization_url()
    except GoogleCalendarError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    _pending_state = state
    _pending_verifier = verifier
    return RedirectResponse(url)


def _authorization_response(request: Request) -> str:
    """The URL Google actually sent the browser to.

    Deliberately not `str(request.url)`. Behind a TLS-terminating proxy —
    cloudflared, in this deployment — the browser's request was https and the
    hop into the container is plain http, so the URL the app reconstructs says
    `http://`. oauthlib refuses that outright:

        (insecure_transport) OAuth 2 MUST utilize https.

    The configured redirect URI is the truthful source. It is the value
    registered on the OAuth client, the value `flow.redirect_uri` is set to in
    `build_web_flow`, and the URL the browser was actually sent to.

    Rebuilding from it also avoids the alternative fix, which is worse here:
    running uvicorn with `--forwarded-allow-ips` wide enough to honor
    `X-Forwarded-Proto` would also make it honor `X-Forwarded-For`, and
    `core/access.py` reads the client address to decide whether a request came
    from a trusted network. That would let anything able to reach the port
    claim a Tailscale address once the gate is enforced.
    """
    configured = (settings.oauth_redirect_uri or "").strip()
    if not configured:
        # Nothing configured means the flow could not have started (see
        # build_web_flow), but a direct hit on this route still lands here.
        return str(request.url)
    query = str(request.url.query)
    return configured + ("?" + query if query else "")


@oauth_router.get("/callback", response_class=HTMLResponse)
def google_callback(request: Request):
    global _pending_state, _pending_verifier

    # One use: whatever this callback carries, the pending flow is spent, and a
    # callback nobody started here (nothing pending) is refused outright, so a
    # link minted elsewhere can never swap token.json for another account.
    expected, verifier = _pending_state, _pending_verifier
    _pending_state = None
    _pending_verifier = None
    returned_state = request.query_params.get("state")
    if not expected or returned_state != expected:
        return _page(
            "Authorization not started here",
            "That sign-in had expired or was not started from this app. Start again at /auth/google/start.",
            ok=False,
        )

    error = request.query_params.get("error")
    if error:
        return _page("Authorization declined", "Google said: {}".format(error), ok=False)

    try:
        google_calendar.finish_web_flow(
            _authorization_response(request),
            state=returned_state,
            code_verifier=verifier,
        )
    except GoogleCalendarError as exc:
        return _page("Authorization failed", str(exc), ok=False)
    except Exception as exc:
        log.exception("oauth callback failed")
        return _page("Authorization failed", str(exc), ok=False)

    return _page(
        "Google Calendar connected",
        "The token is stored. Restart the container to start the scheduled sync, "
        "or trigger one now from the app.",
        ok=True,
    )


def _page(title: str, message: str, ok: bool) -> HTMLResponse:
    accent = "#7FCB9E" if ok else "#E07A57"
    page = """<!doctype html>
<meta charset="utf-8">
<title>{title}</title>
<body style="background:#10231B;color:#F0EADB;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;padding:60px 24px;">
  <div style="max-width:34rem;margin:0 auto;">
    <p style="font-family:monospace;font-size:11px;letter-spacing:.22em;text-transform:uppercase;color:{accent};margin:0 0 8px;">Date Night Tracker</p>
    <h1 style="font-size:32px;margin:0 0 12px;">{title}</h1>
    <p style="color:#93A99B;line-height:1.6;">{message}</p>
    <p style="margin-top:28px;"><a href="/" style="color:#D9A93C;">Back to the tracker</a></p>
  </div>
</body>""".format(title=html.escape(title), message=html.escape(message), accent=accent)
    return HTMLResponse(content=page, status_code=200 if ok else 400)
