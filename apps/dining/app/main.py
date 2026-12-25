"""FastAPI application: routers, the sync job, and the built frontend."""

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import access, shadow
from app.config import settings
from app.database import SessionLocal, engine
from app.jobs import scheduler
from app.migrations import migrate
from app.routers import (
    added_by,
    alarms,
    auth,
    backups,
    board,
    calendar,
    discoveries,
    drop_checks,
    first_screen,
    partner_calendar,
    planned_nights,
    restaurants,
    scans,
)
from app.routers import settings as settings_router
from app.seed import seed_all
from core import two_way

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
)
log = logging.getLogger("date-night")

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Creates missing tables and applies any outstanding column changes. See
    # app/migrations.py for why create_all() alone isn't enough.
    migrate(engine)

    if settings.seed_on_startup:
        db = SessionLocal()
        try:
            # An empty list that has synced with Notion before is a lost database, not a first
            # boot: the next pass brings the owner's restaurants back, and the demo ones would
            # go to Notion among them (Recipe Box has the same guard).
            seed_all(db, restaurants=two_way.known("dining", "restaurants") == 0)
        finally:
            db.close()

    if settings.access_enforced:
        log.info(
            "access control on — emails: %s; trusted networks: %s",
            ", ".join(settings.allowed_emails),
            ", ".join(settings.trusted_network_list) or "none",
        )
        if not settings.trusted_network_list:
            log.warning(
                "no TRUSTED_NETWORKS set: anything not carrying a Cloudflare Access "
                "email will be refused, including LAN and Tailscale."
            )
    else:
        log.info("no access control configured — whatever can reach the port gets in")

    if settings.access_shadow_mode:
        cfg = shadow.access_config()
        if cfg.access_configured:
            log.info(
                "shadow access check on — core/access.py is observing, not deciding. "
                "GET /api/access-shadow for the comparison."
            )
        else:
            log.warning(
                "shadow access check on but CF_TEAM_DOMAIN/CF_ACCESS_AUD are unset, so "
                "it cannot verify a token. Set both, or the comparison means nothing."
            )
    else:
        log.info("shadow access check off")

    scheduler.start()
    try:
        yield
    finally:
        scheduler.shutdown()


app = FastAPI(
    title="Date Night Tracker",
    description=(
        "Which evenings are free, which restaurants you can still get, and what "
        "a real 6-8 PM check actually found. Availability enters this app through "
        "a scan: logged by a person, or asked of the platform by Check now "
        "(read-only, anonymous, on request) — see README.md."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

# The `/api` prefix is applied here rather than baked into each router, so the
# merged app in Phase 4 can mount exactly these under `/api/dining` without any
# router knowing where it ended up. `API_ROUTERS` is what that app imports.
API_ROUTERS = (
    restaurants.router,
    calendar.router,
    calendar.nights_router,
    planned_nights.router,
    scans.router,
    scans.prime_router,
    alarms.router,
    alarms.launchpad_router,
    board.router,
    partner_calendar.router,
    drop_checks.router,
    first_screen.router,
    added_by.router,
    backups.router,
    discoveries.router,
    settings_router.router,
    auth.router,
)

for _router in API_ROUTERS:
    app.include_router(_router, prefix="/api")

# Not under /api, and not under a section prefix either. These are the two
# browser-facing halves of the Google consent round-trip, and the callback is
# registered with Google as an authorized redirect URI — it has to stay at
# exactly /auth/google/callback wherever this app is mounted.
app.include_router(auth.oauth_router)
# HER calendar's consent (2026-11-14), beside his and for the same reason.
app.include_router(partner_calendar.oauth_router)


@app.middleware("http")
async def access_control(request, call_next):
    """Allow a request with an approved Cloudflare Access email, or one from a
    trusted network. See app/access.py for why both, and why not the other
    obvious things."""
    if request.url.path in access.EXEMPT_PATHS:
        return await call_next(request)

    allowed, why = access.evaluate(request)

    # The shared gate in core/access.py gets a look at the same request and
    # records where it would have disagreed. It decides nothing — see
    # app/shadow.py for why the switchover is staged rather than direct.
    #
    # UNOBSERVED_PATHS rather than EXEMPT_PATHS: /api/access-shadow stays gated
    # above, because it reports the allow-list, but reading the report must not
    # be counted in the report. Otherwise every check adds an observation and
    # the instrument measures itself.
    if request.url.path not in access.UNOBSERVED_PATHS:
        shadow.observe(request, legacy_allowed=allowed)

    if not allowed:
        log.warning("403 %s %s — %s", request.method, request.url.path, why)
        return JSONResponse(
            {
                "detail": (
                    "Not authorized. Reach this through Cloudflare Access, or from a "
                    "trusted network. /api/whoami shows what the app sees."
                )
            },
            status_code=403,
        )
    return await call_next(request)


@app.get("/api/whoami", include_in_schema=False)
def whoami(request: Request) -> JSONResponse:
    """What the app sees about this request.

    Exists because the failure mode it diagnoses is otherwise opaque: a 403
    with no way to tell whether the Access header never arrived, arrived with
    the wrong address, or the source IP isn't what you assumed once Docker has
    finished rewriting it. Exempt from the check, so it still answers when
    everything else is refusing.
    """
    allowed, why = access.evaluate(request)
    body = {
        "client_ip": access.client_ip(request),
        "access_email": access.access_email(request),
        "allowed": allowed,
        "reason": why,
        "enforcement_on": settings.access_enforced,
    }
    # The configuration itself is only shown to someone already through.
    if allowed and settings.access_enforced:
        body["allowed_emails"] = settings.allowed_emails
        body["trusted_networks"] = settings.trusted_network_list
    return JSONResponse(body)


@app.get("/api/access-shadow", include_in_schema=False)
def access_shadow() -> JSONResponse:
    """What the shared access gate would have decided, over real traffic.

    Deliberately *not* in EXEMPT_PATHS: it reports the allow-list and the
    trusted networks, so it sits behind the same gate as everything else. While
    shadow mode is on the legacy check is what governs, so a trusted network
    still reaches this even if token verification is misconfigured — which is
    exactly the situation it exists to diagnose.

    `would_refuse` is the number to watch. Each one is a request that works
    today and would stop working the moment shadow mode is turned off.
    """
    return JSONResponse(shadow.report())


@app.get("/healthz", include_in_schema=False)
def healthz() -> JSONResponse:
    return JSONResponse({"ok": True})


# The Vite build is copied here by the Dockerfile. Mounted last so every API
# route above wins the match.
if os.path.isdir(STATIC_DIR):
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
else:

    @app.get("/", include_in_schema=False)
    def no_frontend() -> HTMLResponse:
        log.warning("no built frontend at %s", STATIC_DIR)
        return HTMLResponse(
            "<h1>Date Night Tracker</h1>"
            "<p>The API is running, but no frontend build is present at "
            "<code>{}</code>.</p>"
            "<p>Run <code>npm install &amp;&amp; npm run build</code> in "
            "<code>frontend/</code>, or use the dev server on port 5173. "
            "The API docs are at <a href='/docs'>/docs</a>.</p>".format(STATIC_DIR),
            status_code=200,
        )
