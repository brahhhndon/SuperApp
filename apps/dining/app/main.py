"""Date Night's routers, its startup, and an app the tests run them in.

`server/main.py` is what serves this section: it includes `API_ROUTERS`, runs
`lifespan`, and puts its own gate (core/access.py) in front of every request.
`app` below has no gate, so it is for the tests and never for a network.
"""

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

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
