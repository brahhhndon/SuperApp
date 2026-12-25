"""kitchen on FastAPI.

Phase 2 of the migration. The Express server still runs in production; this is
built alongside it and proven against it — `pytests/test_parity.py` compares the
ported validator and matcher, and `pytests/test_api.py` covers the routes.

Two things that look like small choices and are not:

**Access uses `core/access.py` directly, not shadow mode.** dining and city both
had a gate already, so replacing one carried a lockout risk worth staging. This
app is not serving anyone yet — it has no deployment to lock anyone out of — so
it adopts the verified gate from the start and there is nothing to compare
against.

**Python owns the schema now.** It deliberately did not while both servers were
live — two migration runners against one file is a way to lose data — but the
Express server is gone, so `kitchen/migrate.py` runs at startup. It uses the
same `schema_migrations` table and the same filenames, so an existing database
skips all four steps and nothing is re-run.
"""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from core.access import EXEMPT_PATHS, AccessConfig, decide, warn_if_open

from core.backup import BackupStore, BackupTarget, SQLITE, default_directory
from core import schedules as coreschedules
from core import two_way
from core.scheduler import Scheduler

from kitchen import db as _db
from kitchen import deps, migrate, notion_sync
from kitchen.routers import added_by, ai, cooklog, generate, pantry, planner, recipes, shopping

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s"
)
log = logging.getLogger("kitchen")

FEATURE = "kitchen"
PUBLIC_DIR = os.environ.get("PUBLIC_DIR") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "public"
)


def access_config() -> AccessConfig:
    return AccessConfig.from_env()


def backup_store() -> BackupStore:
    db_path = _db.db_path()
    return BackupStore(
        directory=os.environ.get("BACKUP_DIR") or default_directory(db_path),
        targets=[
            BackupTarget("recipes", SQLITE, db_path, keep=_env_int("BACKUP_KEEP", 14))
        ],
    )


def _env_int(name: str, default: int) -> int:
    try:
        return int((os.environ.get(name) or "").strip())
    except (TypeError, ValueError):
        return default


def _env_flag(name: str, default: bool) -> bool:
    raw = (os.environ.get(name) or "").strip().lower()
    return default if not raw else raw in ("1", "true", "yes", "on")


scheduler: Scheduler = coreschedules.register(
    Scheduler(timezone=os.environ.get("TZ") or "America/New_York"))


class BackupIncomplete(RuntimeError):
    """At least one target did not get archived. See apps/city/backups.py."""


def run_backup_job() -> str:
    """Back up, say what happened in a sentence, and fail when it did not.

    Was `lambda: backup_store().create_all()`, which had two problems sharing a
    root. It returned the raw results dict, so the schedules screen printed a
    Python repr where every other job prints a line; and `core/scheduler.py`
    decides success by whether the body *raised*, so a target that failed was
    recorded as a clean run and announced nothing.
    """
    results = backup_store().create_all()
    if not results:
        return "nothing to back up yet"
    ok = sorted(name for name, r in results.items() if r["ok"])
    failed = {name: r["message"] for name, r in results.items() if not r["ok"]}
    message = "backed up: {}{}".format(
        ", ".join(ok) or "none",
        "; failed: {}".format(", ".join(sorted(failed))) if failed else "",
    )
    if failed:
        log.warning("kitchen backup: %s ok, failures: %s", len(ok), failed)
        raise BackupIncomplete(message)
    return message


@asynccontextmanager
async def lifespan(_app: FastAPI):
    engine = deps.ensure_configured()

    # Migrations first, then the shape check. On an existing database every step
    # is already recorded and this is a no-op; on a fresh one it builds the
    # schema the check is about to verify.
    factory = _db.make_session_factory(engine)
    session = factory()
    try:
        applied = migrate.run_migrations(session)
        if applied:
            log.info("applied migrations: %s", ", ".join(applied))
        # Seeding is separable from migrating: a fresh database needs the
        # schema either way, but only a first boot wants 61 recipes in it.
        # Tests turn this off so an empty box stays empty.
        # An empty box that has synced with Notion before is a lost database, not
        # a first boot: the next pass brings the owner's recipes back, and 61
        # demo recipes would go to Notion among them (review 2026-12-23, 2.6).
        lost = two_way.known("kitchen", "recipes") > 0
        if _env_flag("SEED_ON_STARTUP", True) and not lost:
            seeded = migrate.seed_recipes_if_empty(session)
            pantry = migrate.seed_pantry_if_empty(session)
            if seeded:
                log.info("seeded %s recipes", seeded)
            if pantry:
                log.info("seeded %s pantry staples", pantry)
        # Who added each pantry item: every one already here is the owner's (once).
        notion_sync.attribution_backfill(session)
    finally:
        session.close()

    # Refuses to serve against a database that is not the shape these models
    # expect — a loud failure at boot rather than a quiet one on the first
    # query that touches a missing column.
    _db.verify_schema(engine)
    warn_if_open(access_config())

    # Nightly at 03:00, matching the node-cron line it replaces. dining backs up
    # at 03:15 and city at 04:45, so the three do not spike together once they
    # share a process.
    if _env_flag("BACKUP_ENABLED", True) and not scheduler.jobs:
        hour = _env_int("BACKUP_HOUR", 3)
        scheduler.add(
            "kitchen_backup",
            FEATURE,
            run_backup_job,
            "cron",
            description="nightly at {:02d}:00, keeping {}".format(
                hour, _env_int("BACKUP_KEEP", 14)
            ),
            hour=hour,
            minute=0,
            catch_up=60,
        )
    # Recipes, This Week and Pantry, both ways with Notion (notion_sync.py).
    # Edits in the app also start a pass of their own a few seconds later.
    # Quiet without NOTION_TOKEN.
    if notion_sync.enabled() and "kitchen_notion_sync" not in scheduler.jobs:
        scheduler.add(
            "kitchen_notion_sync",
            FEATURE,
            notion_sync.run_sync_job,
            "interval",
            description="every {} minutes: recipes, this week and the pantry, both ways with Notion".format(
                notion_sync.EVERY_MINUTES),
            quiet=True,
            minutes=notion_sync.EVERY_MINUTES,
        )
    if _env_flag("WEEKLY_SHOPPING_LIST", False):
        # Sunday evening, for the week that starts tomorrow. Off by default
        # like every job that talks to the outside world — this one only sends
        # a notification, but a push nobody asked for is still a push.
        scheduler.add(
            "kitchen_weekly_shopping_list",
            FEATURE,
            run_weekly_shopping_list,
            "cron",
            description="Sundays at 17:00, for the week ahead",
            day_of_week="sun",
            hour=_env_int("WEEKLY_SHOPPING_LIST_HOUR", 17),
            minute=0,
        )

    if scheduler.jobs:
        # Any schedule set on screen, over the default above.
        coreschedules.apply_saved(scheduler)
        scheduler.start()

    try:
        yield
    finally:
        scheduler.shutdown()


app = FastAPI(
    title="Recipe Box",
    description="Self-hosted recipe box for two cooks, one kitchen.",
    version="1.0.0",
    lifespan=lifespan,
)

# The `/api` prefix is applied here rather than baked into each router, so the
# same routers can be mounted under `/api/kitchen` by the merged app in Phase 4
# without any of them knowing. `API_ROUTERS` is what that app imports.
#
# Order matters: the cook-log prefix is more specific than the recipes one, and
# ai.py shares the recipes prefix with distinct sub-paths.
API_ROUTERS = (
    cooklog.router,
    ai.router,
    recipes.router,
    pantry.router,
    generate.router,
    planner.router,
    shopping.router,
    added_by.router,
)

for _router in API_ROUTERS:
    app.include_router(_router, prefix="/api")


@app.middleware("http")
async def access_gate(request: Request, call_next):
    if request.url.path in EXEMPT_PATHS or request.url.path == "/whoami":
        return await call_next(request)

    result = decide(
        ip=request.client.host if request.client else None,
        token=request.headers.get("Cf-Access-Jwt-Assertion"),
        config=access_config(),
    )
    if not result.allowed:
        log.warning("403 %s %s — %s", request.method, request.url.path, result.why)
        return JSONResponse(
            {
                "error": "forbidden",
                "rule": result.rule,
                "hint": "GET /whoami explains what the server saw for this request.",
            },
            status_code=403,
        )
    return await call_next(request)


@app.get("/healthz", include_in_schema=False)
def healthz() -> JSONResponse:
    """Shape preserved from the Express server: `{ok, recipes}`.

    The count is not decoration — it is the difference between "the process is
    up" and "the process can read its database", which is the failure this
    actually catches.
    """
    from sqlalchemy import text

    try:
        with deps.engine().connect() as connection:
            count = connection.execute(text("SELECT COUNT(*) FROM recipes")).scalar_one()
        return JSONResponse({"ok": True, "recipes": count})
    except Exception as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=500)


@app.get("/whoami", include_in_schema=False)
@app.get("/api/whoami", include_in_schema=False)
def whoami(request: Request) -> JSONResponse:
    """Exists specifically to make a 403 debuggable.

    Exempt from the gate, so it still answers when everything else is refusing —
    which is the only moment anybody ever wants it.
    """
    config = access_config()
    result = decide(
        ip=request.client.host if request.client else None,
        token=request.headers.get("Cf-Access-Jwt-Assertion"),
        config=config,
    )
    body = result.as_dict()
    body["enforcement_on"] = config.enforced
    # The configuration itself is only shown to someone already through.
    if result.allowed and config.enforced:
        body["allowed_emails"] = list(config.allowed_emails)
        body["trusted_networks"] = list(config.trusted_networks)
    return JSONResponse(body)


# The Vite build. Mounted last so every API route wins the match first.
#
# The catch-all below it replaces Express's `app.get('*')` fallback. StaticFiles
# serves index.html for "/" but 404s any deeper path, and the client is a single
# page — so without this, a reload on any route the app pushes would 404 instead
# of loading the app.
if os.path.isdir(PUBLIC_DIR):
    app.mount("/assets", StaticFiles(directory=os.path.join(PUBLIC_DIR, "assets")), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        from fastapi.responses import FileResponse

        # A real file wins; anything else is a client route and gets the app.
        candidate = os.path.normpath(os.path.join(PUBLIC_DIR, path))
        if (
            path
            and candidate.startswith(PUBLIC_DIR)   # no ../ escaping the directory
            and os.path.isfile(candidate)
        ):
            return FileResponse(candidate)
        return FileResponse(os.path.join(PUBLIC_DIR, "index.html"))


def run_weekly_shopping_list(today=None) -> str:
    """What the coming week's planned meals need that the pantry has not got.

    The shopping-list screen, pushed to a phone on the evening you would do
    something about it. No model call and nothing outbound — it reads two
    tables the app already keeps.

    `planner.shopping_list` is called directly rather than reimplemented. It is
    a plain function over a session; `Depends(get_session)` only means
    something when FastAPI is the caller, and a second implementation of "what
    is already in the pantry" is exactly the drift that makes two screens
    disagree.

    `today` is the scheduler's today when not given; a test passes its own, so it can't read a different
    day from the job's when the two straddle midnight.
    """
    from datetime import date, timedelta

    from core import notify

    from kitchen import deps
    from kitchen.routers import planner

    # Tomorrow through the following Sunday: the week you are shopping *for*,
    # not the one ending today.
    first = (today or date.today()) + timedelta(days=1)
    last = first + timedelta(days=6)

    session = next(deps.get_session())
    try:
        result = planner.shopping_list(
            start=first.isoformat(), end=last.isoformat(), session=session)
    finally:
        session.close()

    # The route's own shape: `items`, each `{"item": line, "forMeals": [...]}`,
    # and `meals` for how many were planned. Read as written rather than with
    # fallbacks — a fallback would quietly paper over a rename and send an
    # empty list that looks like a quiet week.
    needed = result["items"]
    planned_count = result["meals"]

    if not needed:
        # Said rather than sent. Nothing to buy is a fine answer, and a
        # notification that arrives every Sunday saying "nothing" is one you
        # stop reading — which is the notification you needed on the week it
        # mattered.
        return "nothing to buy for {} – {}".format(first, last)

    lines = []
    for entry in needed[:20]:
        # Which meals wanted it is the useful half standing in the shop —
        # quantities are deliberately never summed, see the route's docstring.
        wanted_by = ", ".join(entry.get("forMeals") or [])
        lines.append("• {}{}".format(
            entry["item"], "  ({})".format(wanted_by) if wanted_by else ""))
    if len(needed) > 20:
        lines.append("… and {} more".format(len(needed) - 20))

    notify.send(
        "Shopping for {} – {}".format(first.strftime("%a %-d %b"), last.strftime("%a %-d %b")),
        "\n".join(lines),
        tags="shopping_cart",
        url="/kitchen",
    )
    return "{} item(s) for {} planned meal(s)".format(len(needed), planned_count)
