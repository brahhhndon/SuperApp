"""The super app: three sections, one process, one hostname.

Phase 4. Until now the merge was structural — shared `core/`, one frontend, one
access gate implementation — while production still ran three containers on
three ports. This is the app that actually puts them together.

**Why one process rather than three behind a proxy.** A reverse proxy would give
one hostname just as well, and would be less work. What it would not give is the
thing the shared layer was built for: `core/budget.py` keeps its window **in
memory**, so three processes mean three windows, and dining and kitchen each
believe they have the whole free tier — exactly the double-spend the shared
budget was written to stop. It has been fixed in code since Phase 1 and is only
fixed in production here.

The same goes for the caches city runs on purpose (the search cache, the 6MB
Dice sitemap): one process, one copy.

## What is mounted where

    /api/dining/...     dining's routers
    /api/kitchen/...    kitchen's routers
    /api/city/...       city's routers
    /auth/google/...    dining's OAuth round-trip, at the root deliberately
    /healthz            this app's own
    /                   web/dist, with a SPA fallback

No router knows any of this. Each app applies `/api` to its own routers when it
runs standalone and exposes them as `API_ROUTERS` for this file to mount under a
section prefix instead — see the commit that lifted those prefixes out.

## Names

`sys.path` gets all three app directories, which is why `apps/city/app.py` had to
become `city.py`: dining's package is also called `app`, and two modules cannot
share a name in one interpreter. dining's is the one that stayed, because
renaming it means touching 224 imports across 57 files rather than eight.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
from contextlib import AsyncExitStack, asynccontextmanager

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _path in (
    REPO,                              # core/
    os.path.join(REPO, "apps", "dining"),   # the `app` package
    os.path.join(REPO, "apps", "kitchen"),  # the `kitchen` package
    os.path.join(REPO, "apps", "city"),     # the `city` module
):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from fastapi import Body, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile  # noqa: E402
from pydantic import BaseModel                             # noqa: E402
from typing import Any, Dict, List, Optional, Tuple         # noqa: E402
from fastapi.middleware.gzip import GZipMiddleware   # noqa: E402
from fastapi.responses import FileResponse, JSONResponse   # noqa: E402
from fastapi.staticfiles import StaticFiles                # noqa: E402

from core import access as access_core                    # noqa: E402
from core import schedules as coreschedules               # noqa: E402

from core.access import (  # noqa: E402
    GATED_PREFIXES,
    CSRF_HEADER,
    CSRF_VALUE,
    DIAGNOSTIC_HEADER,
    EXEMPT_PATHS,
    OWNER,
    PARTNER,
    PERSON_NOT_ALLOWED,
    UNOBSERVED_PATHS,
    AccessConfig,
    ShadowGate,
    csrf_ok,
    decide,
    host_allowed,
    partner_allows,
    reset_viewer,
    sections_for,
    set_viewer,
    wide_networks,
)

import app.main as dining                                  # noqa: E402
import kitchen.main as kitchen                             # noqa: E402
import city                                                # noqa: E402
from apps import career                                    # noqa: E402
from apps import trip                                      # noqa: E402
from apps.trip import rating as trip_rating                # noqa: E402
from apps import money                                     # noqa: E402
from app.routers import auth as dining_auth                # noqa: E402
from app.routers import partner_calendar as dining_partner_calendar  # noqa: E402

log = logging.getLogger("super")
# httpx logs "HTTP Request: GET <full URL>" at INFO, and dining and kitchen set
# the root logger to INFO, so every outbound URL (an ntfy topic, a key in a
# query string, Notion page ids) went to `docker logs` (sweep, Nov 5).
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

STATIC_DIR = os.environ.get("STATIC_DIR") or os.path.join(REPO, "web", "dist")

SECTIONS = {
    "dining": dining.API_ROUTERS,
    "kitchen": kitchen.API_ROUTERS,
    "city": (city.api_router,),
    "career": career.API_ROUTERS,
    "trip": trip.API_ROUTERS,
    "money": money.API_ROUTERS,
}


def _assert_separate_databases() -> None:
    """Refuse to start if dining and kitchen resolve to the same file.

    This is not hypothetical — it is the first thing that broke when the two
    were put in one process, and it broke in the worst available way. Both apps
    read `DB_PATH`, so one variable pointed both at one file; both then create a
    table called `schema_migrations`, with **incompatible schemas** (dining keys
    on an integer `version` with a NOT NULL `applied_at`, kitchen on the
    filename with a defaulted one). Whichever migrated first won the
    `CREATE TABLE IF NOT EXISTS`, and the other failed on its first insert.

    The env vars are separate now (`DINING_DB_PATH`, `KITCHEN_DB_PATH`), which
    makes it hard to do by accident. This makes it impossible to do silently:
    the failure mode is two apps writing their tables into each other's database,
    and that is worth a refusal to boot rather than a puzzling error later.
    """
    from app.config import get_settings
    from kitchen.db import db_path as kitchen_db_path

    dining_db = os.path.realpath(get_settings().db_path)
    kitchen_db = os.path.realpath(kitchen_db_path())
    if dining_db == kitchen_db:
        raise RuntimeError(
            "dining and kitchen are both pointed at {}.\n"
            "They are separate databases and both define a `schema_migrations` "
            "table with incompatible schemas, so sharing a file corrupts both.\n"
            "Set DINING_DB_PATH and KITCHEN_DB_PATH to different files "
            "(DB_PATH alone is read by both).".format(dining_db)
        )


def _connect_city_to_dining() -> None:
    """Let NYC Today's searches feed Date Night's discoveries.

    The cheapest signal in the estate, and only reachable here. city parses
    hundreds of venues per search and spends no tokens doing it; dining pays a
    model to find restaurant names in prose. So a completed city search hands
    its events to dining's seeder, which creates candidates for the food places
    dining has never heard of — with no model call anywhere in the path.

    Wired in this file rather than in either app, because neither should import
    the other. Standalone, `EVENT_LISTENERS` stays empty and nothing changes.

    Turn it off with `CITY_SEEDS_DINING=false` if the candidates are not worth
    the review: it is additive, and dining's news pipeline is unaffected either
    way.
    """
    if os.environ.get("CITY_SEEDS_DINING", "true").strip().lower() not in (
        "1", "true", "yes", "on",
    ):
        log.info("city -> dining seeding is off")
        return

    from app.database import SessionLocal
    from app.services.city_seed import seed_from_events

    def on_city_events(events, _date_str):
        # `_date_str` is unread: the signature is city's, and every listener
        # takes it. Underscored so it reads as "imposed from outside" rather
        # than as a filter somebody forgot to apply.
        #
        # Its own session: this runs inside a city request, and borrowing that
        # request's session would tie a dining write to a city transaction.
        session = SessionLocal()
        try:
            result = seed_from_events(session, events)
            if result.created:
                log.info("city search seeded %s discovery candidate(s)", result.created)
        finally:
            session.close()

    city.EVENT_LISTENERS.append(on_city_events)
    log.info("city -> dining discovery seeding is on")


@asynccontextmanager
async def lifespan(merged: FastAPI):
    """Run every section's startup, in order, and unwind them in reverse.

    An `AsyncExitStack` rather than three `async with` blocks so that a section
    failing to start still tears down the ones already up. Each app's lifespan is
    reused verbatim — migrations, seeding, schema verification, its scheduler —
    because those are the parts most likely to differ subtly from what a
    reimplementation here would do.

    city has no lifespan to run: it starts its scheduler at import, the way it
    did under Gunicorn.
    """
    _assert_separate_databases()
    _connect_city_to_dining()
    # A push carries the Home Screen badge's count as it leaves (core/push.py):
    # what Needs-you says is waiting now, the same number the app sets.
    from core import push as _push_core
    from server import attention as _needs
    _push_core.set_badge_source(lambda: _needs.collect().get("badge"))
    # Money asks Date Night which night a dinner's charge paid for (server/nights.py).
    from server import nights as _nights
    _nights.register()
    # Money keeps the Trip section's dates, to say what a trip cost (server/money_trips.py).
    from server import money_trips as _money_trips
    _money_trips.register()
    # Date Night reads booking confirmations from the owner's labeled Gmail (server/mail_nights.py).
    from server import mail_nights as _mail_nights
    _mail_nights.register()
    # Disconnecting Gmail must not end the Calendar's connection: Google revokes per account, not per token.
    from app.services import google_calendar as _google_calendar
    from core import mail as _mail
    _mail.shares_grant = _google_calendar.token_available
    # Trip reads flight and hotel confirmations from the same label: its Bookings and Unfiled tray (apps/trip/bookings.py).
    from apps.trip import bookings as _trip_bookings
    _trip_bookings.register()

    global _shadow
    config = AccessConfig.from_env()
    # An address cannot be both the owner and the partner: refuse to boot rather
    # than guess which was meant (core/access.py AccessConfig.ambiguous).
    # A partner address with shadow mode on is refused too: shadow mode admits a
    # request with no token, or one that fails to verify, as the owner (review F2).
    config.validate(shadow=_shadow_mode())
    if _shadow_mode():
        _shadow = ShadowGate(config=config)
        if config.access_configured:
            log.info("access gate in SHADOW mode — observing, refusing nothing. "
                     "GET /api/access-shadow for the comparison.")
        else:
            log.warning("access gate in SHADOW mode but CF_TEAM_DOMAIN/CF_ACCESS_AUD "
                        "are unset, so it cannot verify a token and the comparison "
                        "means nothing. Set both.")
    elif config.enforced:
        log.info("access gate ENFORCING — emails: %s; trusted networks: %s",
                 ", ".join(config.allowed_emails) or "none",
                 ", ".join(config.trusted_networks) or "none")
        wide = wide_networks(config.trusted_networks)
        if wide:
            log.warning("TRUSTED_NETWORKS covers more than single devices (%s): any device on it "
                        "is treated as the owner. List each of your devices as a /32 instead.",
                        ", ".join(wide))
        if not config.trusted_networks:
            log.warning("no TRUSTED_NETWORKS set: anything without a Cloudflare "
                        "Access token will be refused, including LAN and Tailscale.")
    else:
        log.warning("access gate is OFF and nothing is configured — whatever can "
                    "reach the port gets in.")

    async with AsyncExitStack() as stack:
        await stack.enter_async_context(dining.lifespan(merged))
        await stack.enter_async_context(kitchen.lifespan(merged))

        # career has no lifespan of its own: migrating and importing are one
        # synchronous call with nothing to unwind. Deliberately not done at
        # import — importing a module should not create a database, and the
        # test suite imports this package constantly.
        #
        # It is allowed to fail the boot. A broken career-import.json means
        # someone intended an import that did not happen, and a container that
        # starts anyway would hide it behind an empty editor.
        career.boot()
        # trip's database is a snapshot of Notion; migrating it is all boot does.
        trip.boot()
        # money: migrate, then its syncs and backup (apps/money/jobs.py).
        money.boot()
        # The mirror of Notion (phase 2.2): poll, webhook hints, nightly sweep.
        from core import mirror_jobs

        mirror_jobs.start_scheduler()
        # The morning brief's push (server/brief.py): its facts come from here.
        from server import brief as morning

        morning.GATHER = _brief_answer
        morning.start_scheduler()
        # Is every model id in use still in its provider's catalog? At
        # startup and nightly (core/model_check.py); a missing one fails the
        # job, which announces itself once.
        from core import model_check

        model_check.start_scheduler()
        # Gmail, read on one label every 15 minutes, only with MAIL_ENABLED=true
        # and the owner's consent (core/mail.py).
        from core import mail as mail_core

        mail_core.start_scheduler()
        # The platform's backup jobs (core/backup_jobs.py): the 04:50 check that
        # every section's newest backup opens, the 04:52 encrypted copy to R2
        # (says "not configured" until its keys are set), and Sunday's drill.
        from core import backup_jobs

        backup_jobs.start_scheduler()
        # Said once, at startup. Unconfigured is a normal state — the
        # alternative is finding out there was no channel at the moment you
        # needed one.
        from core import notify

        log.info(notify.describe())
        # Cook timers that were running when the server stopped (core/cook_timers.py).
        from core import cook_timers

        try:
            armed = cook_timers.rearm()
            if armed:
                log.info("cook timers: %d re-armed", armed)
        except Exception:                         # noqa: BLE001 — a timer table must not stop the boot
            log.exception("cook timers could not be re-armed")
        log.info("all sections started")
        yield
        cook_timers.disarm_all()
        morning.stop_scheduler()
        model_check.stop_scheduler()
        mail_core.stop_scheduler()
        backup_jobs.stop_scheduler()


app = FastAPI(
    title="Super App",
    description="Date Night, Recipe Box and NYC Today, in one process.",
    version="1.0.0",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    # The route map too: /openapi.json is outside the gated prefixes, so it
    # answered anyone on the LAN with every route the app has (sweep, Nov 5).
    openapi_url=None,
)

for _section, _routers in SECTIONS.items():
    for _router in _routers:
        app.include_router(_router, prefix="/api/" + _section)

# Responses are compressed when the browser asks for it. Measured before this
# line existed: the trip's 875 places went to the phone as 820KB of JSON and
# the plan as 290KB, on every open and after every edit — a second or more on
# hotel wifi, and the one wait a phone in the street notices. Nothing here
# streams, so whole-response compression loses nothing; the floor keeps tiny
# answers (health checks, a status) from paying the header's cost.
app.add_middleware(GZipMiddleware, minimum_size=1024)

# At the root, not under a section. The callback is registered with Google as an
# authorized redirect URI, so it has to stay at exactly /auth/google/callback.
app.include_router(dining_auth.oauth_router)
# The partner's own calendar (2026-11-14), at /auth/my-calendar/..., for the same reason.
app.include_router(dining_partner_calendar.oauth_router)

# Gmail on one label (core/mail.py): the owner's routes, and the consent's
# round-trip at /auth/gmail/..., beside Calendar's and for the same reason.
from server import mail_api  # noqa: E402

app.include_router(mail_api.router)
app.include_router(mail_api.oauth_router)


# ── The mirror (phase 2.2) ───────────────────────────────────────────────────

@app.post("/hooks/notion", include_in_schema=False)
async def notion_webhook(request: Request) -> JSONResponse:
    """Notion's change hints. Exempt from the gate by name; authenticated by
    signature in `core.notion_webhook`, which only records page ids."""
    from core import notion_webhook
    # Read at most one byte past the limit: the route is public, so a body
    # is never held whole before it is known to be small.
    raw = b""
    async for chunk in request.stream():
        raw += chunk
        if len(raw) > notion_webhook.MAX_BODY:
            break
    # File and SQLite writes: off the event loop (review Nov 15, server-deploy F9).
    from starlette.concurrency import run_in_threadpool

    out = await run_in_threadpool(notion_webhook.handle, raw, request.headers.get(notion_webhook.SIGNATURE_HEADER))
    return JSONResponse(out["body"], status_code=out["status"])


# /api/sync, /api/mutations, /api/undo, /api/events, /api/conflicts,
# /api/mirror: the app's side of the mirror (phase 2.3).
from server.sync_api import router as sync_router  # noqa: E402

app.include_router(sync_router)


# ── Needs-you (phase 2.7) ────────────────────────────────────────────────────

@app.get("/api/attention")
def attention() -> dict:
    """Everything that wants the owner, by level (server/attention.py)."""
    from server import attention as needs
    return needs.collect()


@app.post("/api/attention/act")
def attention_act(body: Dict[str, Any] = Body(...)) -> dict:
    """An item's action: keep a side of a conflict, retry or drop a failed
    edit, or settle a Money item ("Not a mistake")."""
    from core import outbox
    from server import attention as needs
    op, item_id = body.get("op"), body.get("id") or ""
    try:
        if op == "conflict":
            result = outbox.resolve(item_id, body.get("keep"))
        elif op == "retry":
            result = outbox.retry(item_id)
        elif op == "drop":
            result = outbox.drop(item_id)
        elif op == "money-undo":
            # The bell's Undo: what a Money action below answered as `undo`.
            from apps.money import signals as money_signals
            try:
                result = money_signals.undo(body.get("undo"))
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc))
            except LookupError as exc:
                raise HTTPException(status_code=404, detail=str(exc))
        elif str(op).startswith("money-"):
            # A Money item's own answer, here in the bell: Not a mistake, Yes,
            # Count it as a bill, I paid it … (apps/money/signals.py `act`).
            from apps.money import signals as money_signals
            try:
                result = money_signals.act(op, item_id)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc))
            except LookupError as exc:
                raise HTTPException(status_code=404, detail=str(exc))
        else:
            raise HTTPException(status_code=422, detail="no such action")
    except outbox.MutationError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc))
    needs.forget()
    return {"done": op, "result": result, "attention": needs.collect(fresh=True)}


# ── One gate for all three ───────────────────────────────────────────────────
#
# The point of the merge, stated in one place. dining and kitchen each carried
# their own copy of this middleware and city carried none at all — three
# different answers to the same question, which is the inconsistency `core/
# access.py` was written to end. Middleware belongs to an app rather than to a
# router, so none of theirs came along with the routers; this is the only gate
# in the merged process.


def _section_error(exc: BaseException) -> str:
    """What a section's failure says in an answer's `errors`. The owner gets the
    message (it names the database or file at fault); the partner gets the type
    alone, as /healthz gives a stranger: SQL text and paths are not hers to read
    (review Nov 15, server-deploy lower-priority note)."""
    if access_core.is_partner():
        return type(exc).__name__
    return "{}: {}".format(type(exc).__name__, exc)


def _shadow_mode() -> bool:
    return os.environ.get("ACCESS_SHADOW_MODE", "true").strip().lower() in (
        "1", "true", "yes", "on",
    )


_shadow: ShadowGate = None   # built at startup when shadow mode is on


@app.middleware("http")
async def access_gate(request: Request, call_next):
    """The one gate, and it starts in shadow.

    **`ACCESS_SHADOW_MODE` defaults to true, and that default is the point.**
    Auth is the single change here that can lock you out of your own server from
    outside your network, and a wrong `CF_ACCESS_AUD` looks exactly like a
    correct one until a real token arrives. This app also changes the shape of
    the deployment underneath it — one hostname, one Access application, one AUD
    where there were three — so the first boot is precisely when the
    configuration is most likely to be wrong.

    So it observes and admits everything until `GET /api/access-shadow` has
    reported `would_refuse: 0` over real traffic. Turning it off is a deliberate
    edit to one variable, not something a deploy does on your behalf.
    """
    # The path the ROUTER matches on (`scope["path"]`: decoded, with any `?` or `#` a
    # client encoded as %3F/%23 still in it), never the URL object's `.path`, which is
    # rebuilt by re-parsing a URL string and cuts the path at such a character: the
    # gate would judge "/transactions/<id>" while the router ran a denied handler for
    # "/transactions/<id>?/unlocked" (review F1).
    path = request.scope["path"]
    # First, before any path is exempt and before identity: the name the browser
    # used must be this server's (core.access.host_allowed), or a page on a name
    # that rebinds to the tailnet address is the owner (review Nov 15, F1). 421 is
    # "this server does not answer for that name", which is what it is.
    if not host_allowed(request.headers.get("host")):
        log.warning("421 %s %s — Host %r is not one of this server's names",
                    request.method, path, (request.headers.get("host") or "")[:100])
        return JSONResponse(
            {
                "error": "misdirected",
                "rule": "host",
                "hint": "This server answers to its IP address, localhost, *.ts.net, the host of "
                        "OAUTH_REDIRECT_URI and the names in ALLOWED_HOSTS.",
            },
            status_code=421,
        )
    if path in EXEMPT_PATHS or path == "/whoami":
        return await call_next(request)

    # Static assets are not gated. The gate protects data, and the shell is the
    # page that has to render in order to *show* a 403 — refusing it means a
    # blank tab rather than an explanation.
    if not path.startswith(GATED_PREFIXES):
        return await call_next(request)

    # Before identity, and in shadow mode too: it is about where a write came
    # from, not who is asking, and nothing the app sends lacks it.
    if not csrf_ok(request.method, path, request.headers):
        log.warning("403 %s %s — a write without %s", request.method, path, CSRF_HEADER)
        return JSONResponse(
            {
                "error": "forbidden",
                "rule": "csrf",
                "hint": "Writes come from the app, which sends {}: {}.".format(CSRF_HEADER, CSRF_VALUE),
            },
            status_code=403,
        )

    ip = request.client.host if request.client else None
    token = request.headers.get("Cf-Access-Jwt-Assertion")

    if _shadow is not None:
        # Shadow mode never holds a partner: with her address configured it enforces (the
        # server will not boot that way, `AccessConfig.validate`; this is the second lock,
        # for a gate built some other way), so a token that fails to verify is refused
        # and never becomes the owner (security review F2).
        if _shadow.config.partner_emails:
            return await _enforce(request, call_next, path, ip, token)
        decision = None
        if request.headers.get(DIAGNOSTIC_HEADER):
            # A local diagnostic saying "don't count me". Only reachable here,
            # in the shadow branch — the enforcing path below never reads it, so
            # this cannot become a way through the gate.
            _shadow.note_probe()
        elif path not in UNOBSERVED_PATHS:
            # `legacy_allowed=True` because that is the truth: nothing is being
            # refused while this is on, so every would-refuse is a real request
            # that works today and would stop working the moment it is enforced.
            decision = await _off_loop(token, _shadow.observe, ip=ip, token=token, path=path,
                                       legacy_allowed=True, method=request.method)
        # Who is asking. Shadow mode admits everyone, so everyone is the owner as
        # before, with one exception: a *verified* token naming a listed partner
        # email is the partner, and her limits hold in shadow mode too. Without
        # that, adding her address while the gate is still observing would hand
        # her everything.
        if decision is None and token:
            decision = await _off_loop(token, decide, ip=ip, token=token, config=_shadow.config,
                                       verifier=_shadow.verifier, path=path, method=request.method)
        person = PARTNER if decision is not None and decision.allowed and decision.person == PARTNER else OWNER
        return await _serve_as(request, call_next, person, decision.email if decision else None)

    return await _enforce(request, call_next, path, ip, token)


# What the browser is told of every answer: not to guess a file's type, not to show the
# app inside another site's page, and to give another site its name but never a path.
# Not a full content policy: maps, pictures and Plaid's window come from other hosts.
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "frame-ancestors 'none'; base-uri 'self'",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}


@app.middleware("http")
async def security_headers(request: Request, call_next):
    """Added after the gate, so it is outside it and its refusals carry these too."""
    response = await call_next(request)
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    return response


async def _off_loop(has_token, fn, **kwargs):
    """`fn(**kwargs)`, in a worker thread when a token is to be verified: that may
    fetch Cloudflare's keys over the network (PyJWKClient, urllib), and on the one
    event loop every request, /livez included, waited behind it (review Nov 15,
    core F12 / server-deploy F9). Without a token it is a few comparisons: inline."""
    if not has_token:
        return fn(**kwargs)
    from starlette.concurrency import run_in_threadpool

    return await run_in_threadpool(fn, **kwargs)


async def _enforce(request: Request, call_next, path: str, ip, token):
    """The gate when it is deciding: refuse what `decide` refuses, run the rest as its person."""
    result = await _off_loop(
        token,
        decide,
        ip=ip,
        token=token,
        config=AccessConfig.from_env(),
        path=path,
        method=request.method,
    )
    if not result.allowed:
        log.warning("403 %s %s — %s", request.method, path, result.why)
        return JSONResponse(
            {
                "error": "forbidden",
                "rule": result.rule,
                "hint": "GET /whoami explains what the server saw for this request.",
            },
            status_code=403,
        )
    return await _serve_as(request, call_next, result.person or OWNER, result.email)


async def _serve_as(request: Request, call_next, person: str, email):
    """Hold a request to what its person may call, and run it as that person.

    The partner is held to core.access.PARTNER_RULES: an allow-list, so a route
    nobody has decided about is refused to her (`person-not-allowed`). The person
    is published as `request.state.person` and for code with no request in hand
    (`core.access.viewer()`), for the length of this request only.
    """
    if person == PARTNER and not partner_allows(request.method, request.scope["path"]):
        log.warning("403 %s %s — not shared with the partner (%s)", request.method, request.scope["path"], email)
        return JSONResponse(
            {
                "error": "forbidden",
                "rule": PERSON_NOT_ALLOWED,
                "hint": "This is not shared with you.",
            },
            status_code=403,
        )
    request.state.person = person
    request.state.email = email
    marker = set_viewer(person)
    email_marker = access_core.set_viewer_email(email)
    try:
        return await call_next(request)
    finally:
        access_core.reset_viewer_email(email_marker)
        reset_viewer(marker)


@app.get("/api/me")
def me(request: Request) -> JSONResponse:
    """Who is asking, and which sections are theirs: the owner's, or the
    partner's (core.access.PARTNER_RULES). `sections` is derived from the same
    rules the gate applies, so this can never say a section is open that the gate
    would refuse. A request the gate never judged (nothing configured) is the owner's."""
    person = getattr(request.state, "person", OWNER)
    return JSONResponse({
        "person": person,
        "email": getattr(request.state, "email", None),
        "sections": sections_for(person),
        # What to call the owner on the partner's screen ("Owner’s accounts"): a
        # name, not a secret (ACCESS_OWNER_NAME; Owner until set). The partner's
        # name for her own screen is Money's `partner_name` setting.
        "owner_name": (os.environ.get("ACCESS_OWNER_NAME") or "").strip()[:40] or "Owner",
        # And the partner's on his (Date Night's votes, 2026-11-14): ACCESS_PARTNER_NAME.
        "partner_name": (os.environ.get("ACCESS_PARTNER_NAME") or "").strip()[:40] or "Partner",
    })


# ── Schedules, all four sections ─────────────────────────────────────────────
#
# Here rather than in a section for the same reason `/api/day` is: no section
# could serve it. There are four `Scheduler` instances in this process — a
# leftover from four containers — and the point of this screen is seeing all of
# them at once.


class ScheduleChange(BaseModel):
    """A schedule as a person edits it.

    `trigger` and `kwargs` are APScheduler's own vocabulary rather than a cron
    string this app would have to parse. "day_of_week=sun, hour=6" is what the
    scheduler already understands, and inventing a second grammar over it is a
    parser to get wrong plus a translation to keep in step.
    """

    trigger: Optional[str] = None
    kwargs: Optional[Dict[str, Any]] = None
    enabled: Optional[bool] = None


@app.get("/api/schedules")
def list_schedules() -> Dict[str, Any]:
    """Every scheduled job in the process, with when it next runs and how it
    last went."""
    return {
        "jobs": coreschedules.describe(),
        # Which jobs are running a *schedule* other than the one their code
        # asked for. Compared against the live job rather than read off the
        # store, because the store also records a pause — and a paused job on
        # its default schedule is not a changed schedule. Reading the store
        # made pausing anything mark it "changed" and offer to put back a
        # schedule nobody had moved.
        "overridden": sorted(coreschedules.changed_from_default()),
    }


@app.get("/api/schedules/{job_id}/runs")
def schedule_runs(job_id: str, limit: int = Query(default=20, ge=1, le=60)) -> Dict[str, Any]:
    """One job's recent runs, newest first, from the history that outlives a
    restart (core/schedules.py `job_runs`)."""
    _scheduler, job = coreschedules.find(job_id)
    if job is None:
        raise HTTPException(404, "no such job")
    return {"job": job_id, "runs": coreschedules.runs(job_id, limit)}


# The shortest gap between runs this screen will set. Not a technical limit —
# a judgment about what these jobs are, every one of which does disk or
# network work.
#
# Asked of the trigger rather than worked out from the arguments, because the
# arguments have two very different grammars and both have a door to "every
# second". `{"trigger": "interval", "kwargs": {}}` is not rejected by
# APScheduler but *clamped* to one second; `{"trigger": "cron", "kwargs":
# {"second": "*"}}` means it outright. A first version of this check did the
# arithmetic itself, covered the interval door, and left the cron one open —
# which is the failure it was written to prevent, committed while writing it.
#
# So the trigger is built and asked when it would actually fire. It answers for
# any spelling, including ones nobody has thought of yet.
MINIMUM_GAP_SECONDS = 60


def _fires_too_often(trigger: str, kwargs: Dict[str, Any]) -> str:
    """The complaint to make, or "" if the schedule is reasonable.

    Returns the message rather than raising so the caller picks the status
    code, and so the reason can name the gap that was too small. A trigger that
    cannot be built at all returns "" — that is a different complaint, and
    `reschedule` makes it with a better message than this could.
    """
    from datetime import datetime, timedelta

    try:
        if trigger == "interval":
            from apscheduler.triggers.interval import IntervalTrigger

            built = IntervalTrigger(**(kwargs or {}))
        elif trigger == "cron":
            from apscheduler.triggers.cron import CronTrigger

            built = CronTrigger(**(kwargs or {}))
        else:
            return ""
    except Exception:                               # noqa: BLE001
        return ""

    # Three consecutive fire times, so the gap measured is a real one rather
    # than the distance from now to the first.
    when = datetime.now(built.timezone)
    gaps = []
    previous = None
    for _ in range(3):
        nxt = built.get_next_fire_time(previous, when)
        if nxt is None:
            break
        if previous is not None:
            gaps.append((nxt - previous).total_seconds())
        previous, when = nxt, nxt + timedelta(microseconds=1)

    if not gaps:
        return ""
    smallest = min(gaps)
    if smallest < MINIMUM_GAP_SECONDS:
        return (
            "that would run every {:g} second(s) — {}s is the shortest this "
            "sets, and every one of these jobs does disk or network work"
        ).format(smallest, MINIMUM_GAP_SECONDS)
    return ""


@app.put("/api/schedules/{job_id}")
def change_schedule(job_id: str, change: ScheduleChange) -> Dict[str, Any]:
    """Reschedule a job, or pause it, and remember the choice.

    Applied to the running scheduler first and stored second. A trigger that
    APScheduler refuses should leave the old schedule running *and* leave
    nothing stored — a saved schedule that cannot be applied would be reapplied
    on every boot and fail every time.
    """
    scheduler, job = coreschedules.find(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="no such job: {}".format(job_id))

    trigger = change.trigger or job.trigger
    kwargs = job.kwargs if change.kwargs is None else change.kwargs
    enabled = job.enabled if change.enabled is None else change.enabled

    too_fast = _fires_too_often(trigger, kwargs)
    if too_fast:
        raise HTTPException(status_code=400, detail=too_fast)

    try:
        if change.trigger is not None or change.kwargs is not None:
            scheduler.reschedule(job_id, trigger, **kwargs)
        if change.enabled is not None:
            scheduler.set_enabled(job_id, enabled)
    except (ValueError, TypeError, LookupError) as exc:
        # LookupError, not KeyError: APScheduler raises a bare LookupError for
        # a trigger alias it does not recognize, and LookupError is KeyError's
        # *parent*. Catching the child let a typed "crn" through as a 500,
        # which reads as a broken server rather than a bad request.
        raise HTTPException(
            status_code=400,
            detail="the scheduler refused that: {}".format(exc))

    # Stored whatever changed, including a bare pause: turning a job off and
    # rebooting must not turn it back on. What the store records and what the
    # screen calls "changed" are deliberately different questions — a paused
    # job on its default schedule has a stored row and no badge. See
    # `changed_from_default`, which answers the second one.
    coreschedules.remember(job_id, trigger, kwargs, enabled)
    return {"job": _one_schedule(scheduler, job_id)}


@app.delete("/api/schedules/{job_id}")
def reset_schedule(job_id: str) -> Dict[str, Any]:
    """Drop the override and go back to what the code says, live.

    The default is not re-derived from the registering function — it is kept on
    the job as `default_trigger`/`default_kwargs` precisely so this can answer
    without a restart. An earlier version did need one; the screen's badge
    disappears the moment the stored row does, so a job left running the
    cleared schedule made the screen contradict itself.
    """
    scheduler, job = coreschedules.find(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="no such job: {}".format(job_id))
    coreschedules.forget(job_id)

    # The badge goes the moment the stored row goes, so the live schedule has
    # to go with it. Dropping only the row left the screen saying a job was
    # unchanged while it went on running the schedule that had been cleared.
    #
    # A paused job is resumed too: pausing is the other thing an override
    # carries, and leaving it paused would be the same contradiction.
    scheduler.restore_default(job_id)
    return {"cleared": True, "job": _one_schedule(scheduler, job_id)}


@app.post("/api/schedules/{job_id}/run")
def run_schedule_now(job_id: str) -> Dict[str, Any]:
    """Start a job now and answer immediately.

    It used to run in this request's thread, described as synchronous on
    purpose because the caller wants to know how it went. The caller does — but
    these jobs do web searches and model calls, and Cloudflare's proxy abandons
    a request after 100 seconds by default. Pressed through the tunnel, a
    `daily_discovery` run answered 524 while the job carried on and succeeded,
    which is the one outcome that makes someone press the button again and run
    it twice.

    It goes through the same wrapper a scheduled run does, so the result lands
    on `last_result` where the screen already reads it, and `running` says when
    to look again. 409 rather than a second concurrent run.
    """
    scheduler, job = coreschedules.find(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="no such job: {}".format(job_id))
    try:
        scheduler.start_now(job_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return {"started": True, "job": _one_schedule(scheduler, job_id)}


def _one_schedule(scheduler: Any, job_id: str) -> Dict[str, Any]:
    for row in scheduler.describe():
        if row["id"] == job_id:
            return row
    return {}


# ── One date, all three sections ─────────────────────────────────────────────


PARTNER_BUSY = "Busy"


def _saved_scope() -> tuple:
    """Whose saved events Today and the day read, as an SQL clause and its arguments.

    NYC Today keeps them per verified email (`user_key`). The owner's Today reads
    his, which is everyone's but the partner's, as it always was with one user;
    the partner's reads hers and nothing of his. With no partner email known she
    has none."""
    city_gate = city.access_gate

    if access_core.is_partner():
        key = city_gate.user_key_for_email(access_core.viewer_email())
        return (" AND user_key = ?", [key]) if key else (" AND 0", [])
    return city_gate.saved_scope("owner")


def _follow_news(city_app, day) -> List[Dict[str, Any]]:
    """The shows found for this person's follows on `day` or the day before,
    each with its sentence ("New: Caribou announced at Brooklyn Steel, Feb 12")."""
    import follows as followlib

    conn = city_app._follows_conn()
    if conn is None:
        return []
    try:
        scope, scope_args = _saved_scope()           # hers, or his: never the other's
        shows = followlib.news_for_day(conn, day, scope, scope_args)
    finally:
        conn.close()
    return [{"title": s["title"], "venue": s["venue"] or "", "date": s["event_date"],
             "time": s["time"] or "", "url": s["url"] or "", "name": s["name"],
             "kind": s["kind"], "said": followlib.phrase(s)} for s in shows]


def _seen_nights(rows) -> List[Any]:
    """The planned nights the person asking is told of: for the partner, not a
    surprise he called off, which Date Night's own routes leave out too
    (viewer.called_off): to her that evening is simply free (Neon review of
    2026-11-22, #9: /api/day drew it as a cancelled "Busy")."""
    from app import viewer

    return [r for r in rows if not viewer.called_off(r)]


def _night_view(session, night) -> Dict[str, Any]:
    """A planned night as /api/day and /api/home show it, its name resolved."""
    from app.models import Restaurant

    if access_core.is_partner() and bool(getattr(night, "surprise", False)):
        # Not hers to read (the owner, 2026-11-11): the date is taken, and that is all.
        # Not even whether he has confirmed it: "planned", as viewer.night draws it.
        return {
            "id": night.id,
            "date": str(night.date)[:10] if night.date else None,
            "name": PARTNER_BUSY,
            "status": "planned",
            "time": None,
            "notes": "",
            "surprise": False,
            "locked": True,
        }
    name = night.custom_name
    if not name and night.restaurant_id:
        restaurant = session.get(Restaurant, night.restaurant_id)
        name = restaurant.name if restaurant else None
    return {
        "id": night.id,
        "date": str(night.date)[:10] if night.date else None,
        "name": name or "Planned",
        "status": night.status,
        "time": night.reservation_time,
        "notes": night.notes or "",
        "surprise": bool(getattr(night, "surprise", False)),
    }


@app.get("/api/day/{date}")
def one_day(date: str, brief: bool = False,
            at: Optional[str] = Query(None, description="ISO time to answer as of; for the demo copy and tests")) -> JSONResponse:
    """What is happening on a date (`_one_day`), with the trip's plan built once for all of it."""
    from apps.trip import trips as trip_trips

    with trip_trips.remembered():
        return _one_day(date, brief, at)


def _one_day(date: str, brief: bool = False, at: Optional[str] = None) -> JSONResponse:
    """What is happening on a date, across dining, kitchen and city.

    This is the only endpoint in the app that no single section could have.
    All three already turn on a date — dining plans a night out, kitchen plans a
    night in, city knows what is on and what you saved — and none of them could
    see the others. Eating out on Thursday and having planned a braise for
    Thursday were two facts in two databases with nothing between them.

    Wired here rather than in any section, for the same reason the city -> dining
    seeding is: neither app may import the other, and this file is the only
    place that already holds all three. Standalone, none of them grows an
    endpoint that half-works.

    Every section is asked independently and a failure in one is reported as
    that section's failure rather than the day's. A broken recipe box must not
    be able to hide a reservation.

    With `?brief=true` the answer also carries the day in one sentence
    (server/brief.py), so Today draws the two together: fetched on its own,
    the sentence arrived after the day and pushed it down the screen. On
    today's date it carries Today's `mode` (server/today_mode.py) and `today`:
    the brief's cards, the mode's lead card, the end card and, in the evening,
    the shutdown (server/today_brief.py), so the phone draws all of it from
    its local copy offline.
    """
    from datetime import date as date_type

    try:
        day = date_type.fromisoformat(date)
    except ValueError:
        return JSONResponse(status_code=400, content={
            "error": "date must be a real date, as YYYY-MM-DD"})

    out = {"date": day.isoformat(), "dining": None, "kitchen": None, "city": None, "trip": None}
    errors = {}

    # ── trip: the day's stops, when the date is in a trip ─────────────────
    # The first tab was blind to the section that matters most on the days it
    # matters: during the trip it said "Nothing planned" while the itinerary
    # had seven stops. plan.build is a read of the snapshot, no network.
    try:
        from apps.trip import trips as trip_trips

        # The current trip's (none: the answer for an unsynced trip), so the day follows the trip
        # that is on, and says nothing once the last one has ended.
        built = trip_trips.current_plan(day)
        found = next((d for d in built.get("days") or [] if d.get("date") == day.isoformat()), None)
        out["trip"] = {
            "name": (built.get("trip") or {}).get("name"),
            "title": (found or {}).get("title") or "",
            "warnings": (found or {}).get("warnings") or [],
            "stops": [{
                "id": s["id"], "name": s["name"], "time": s["time"], "starts": s["starts"],
                "optional": s["optional"], "booking": s["booking"]["status"],
                "place": (s["places"][0]["name"] if s["places"] else None),
                "area": ((s["places"][0].get("neighborhood") or s["places"][0].get("zone")) if s["places"] else None),
            } for s in (found or {}).get("stops") or []],
        } if built.get("synced") else {"stops": []}
    except Exception as exc:                      # noqa: BLE001 — reported as the trip's failure, not the day's
        errors["trip"] = _section_error(exc)

    # ── dining: the night out ────────────────────────────────────────────────
    try:
        from sqlalchemy import select

        from app.database import SessionLocal as DiningSession
        from app.models import CalendarBlock, PlannedNight

        session = DiningSession()
        try:
            night = next(iter(_seen_nights(session.scalars(
                select(PlannedNight).where(PlannedNight.date == day)
            ).all())), None)
            block = session.scalars(
                select(CalendarBlock).where(CalendarBlock.date == day)
            ).first()
            out["dining"] = {
                "planned": None if night is None else _night_view(session, night),
                "block": None if block is None else {
                    "type": block.block_type,
                    # A block is a day on his calendar: she sees that it is taken, not why.
                    "label": "" if access_core.is_partner() else (block.label or "")},
            }
        finally:
            session.close()
    except Exception as exc:
        errors["dining"] = _section_error(exc)

    # ── kitchen: the night in ────────────────────────────────────────────────
    try:
        from kitchen import deps as kitchen_deps
        from kitchen import repo as kitchen_repo

        # `get_session` is a FastAPI dependency (a generator), so it is driven
        # by hand here rather than reached for as a context manager — the
        # binding it establishes is the part that matters, and `configure()`
        # must not be called again or a test's temporary database is swapped
        # back to the real one.
        sessions = kitchen_deps.get_session()
        session = next(sessions)
        try:
            out["kitchen"] = {
                "meals": kitchen_repo.list_planned(session, day.isoformat(), day.isoformat())
            }
        finally:
            sessions.close()
    except Exception as exc:
        errors["kitchen"] = _section_error(exc)

    # ── city: what you said you wanted to go to ──────────────────────────────
    #
    # Saved events only. A live search would fan out to twelve sources on a
    # request whose whole point is to be a quick glance, and for a date more
    # than a few days out most of those sources have nothing to say yet.
    try:
        import city as city_app

        conn = city_app._saved_conn()
        if conn is None:
            out["city"] = {"saved": []}
        else:
            try:
                scope, scope_args = _saved_scope()
                rows = conn.execute(
                    "SELECT event_key, event_date, title, venue, address, url, source, "
                    "category, price, time, payload, status FROM saved_events "
                    "WHERE event_date = ?" + scope,
                    [day.isoformat()] + scope_args,
                ).fetchall()
                saved_items = []
                for ek, ed, t, v, addr, u, src, cat, pr, tm, raw_payload, st in rows:
                    item: Dict[str, Any] = {
                        "event_key": ek or "",
                        "date": ed or day.isoformat(),
                        "title": t,
                        "venue": v or "",
                        "address": addr or "",
                        "url": u or "",
                        "source": src or "",
                        "category": cat or "",
                        "price": pr or "",
                        "time": tm or "",
                    }
                    if st:
                        item["event_status"] = st
                    if raw_payload:
                        try:
                            extra = json.loads(raw_payload)
                        except (TypeError, ValueError):
                            extra = None
                        if isinstance(extra, dict):
                            for pk in (
                                "description", "image_url", "lineup", "neighborhood",
                                "zip_code", "indoor_outdoor", "is_free",
                                "time_of_day", "tickets_sold_out",
                            ):
                                if pk in extra and extra[pk] not in (None, "", []):
                                    item[pk] = extra[pk]
                    saved_items.append(item)
                out["city"] = {"saved": _by_clock(saved_items)}
            finally:
                conn.close()
        # What the people you follow announced this morning or yesterday
        # (apps/city/follows.py), yours only: the brief names it.
        out["city"]["announced"] = _follow_news(city_app, day)
    except Exception as exc:
        errors["city"] = _section_error(exc)

    if errors:
        out["errors"] = errors
    if brief:
        try:
            out["brief"] = _brief_from(day, out)
        except Exception as exc:                      # noqa: BLE001 — the day is drawn without its sentence, and says so
            log.exception("day: the brief could not be worded")
            out.setdefault("errors", {})["today"] = _section_error(exc)
        try:
            now = _today_now(at, day)
            if now is not None and now.date() == day:
                found = _today_from(day, out, now)
                out["mode"], out["today"] = found["mode"], found["today"]
        except ValueError:
            return JSONResponse(status_code=400, content={"error": "at must be an ISO time"})
        except Exception as exc:                      # noqa: BLE001 — the day is drawn without its brief cards, and says so
            log.exception("day: Today's brief could not be built")
            out.setdefault("errors", {})["today"] = _section_error(exc)
    return JSONResponse(out)


@app.get("/api/week-strip")
def week_strip(around: Optional[str] = Query(None, description="YYYY-MM-DD inside the week to show; defaults to local today")) -> JSONResponse:
    """Seven-day (Monday–Sunday) summary across kitchen, dining, city and trip
    for Today's interactive week strip.

    Each section is read independently and a failure in one is reported in
    `errors` without hiding the others. Partner-safe: a surprise night is
    "Busy" with no time and `dining_locked: True`, a called-off surprise is
    free, calendar block labels are omitted, city saved events are scoped to
    the viewer, and table drops come from the viewer's own board targets.
    """
    from datetime import date as date_type, timedelta

    if around:
        try:
            anchor = date_type.fromisoformat(around)
        except ValueError:
            return JSONResponse(status_code=400, content={
                "error": "around must be a real date, as YYYY-MM-DD"})
    else:
        anchor = date_type.today()

    start = anchor - timedelta(days=anchor.weekday())
    end = start + timedelta(days=6)

    days_by_iso: Dict[str, Dict[str, Any]] = {}
    for i in range(7):
        iso = (start + timedelta(days=i)).isoformat()
        days_by_iso[iso] = {
            "date": iso,
            "has_meal": False,
            "meal_count": 0,
            "has_dining": False,
            "dining_label": "",
            "dining_time": None,
            "dining_locked": False,
            "has_block": False,
            "has_event": False,
            "event_count": 0,
            "has_trip": False,
            "trip_stops": 0,
            "has_drop": False,
        }
    errors: Dict[str, str] = {}

    # ── kitchen: planned meals ───────────────────────────────────────────────
    try:
        from kitchen import deps as kitchen_deps
        from kitchen import repo as kitchen_repo

        sessions = kitchen_deps.get_session()
        session = next(sessions)
        try:
            for meal in kitchen_repo.list_planned(session, start.isoformat(), end.isoformat()):
                entry = days_by_iso.get(meal.get("date"))
                if entry is not None:
                    entry["meal_count"] += 1
                    entry["has_meal"] = True
        finally:
            sessions.close()
    except Exception as exc:                          # noqa: BLE001
        errors["kitchen"] = _section_error(exc)

    # ── dining: planned nights, calendar blocks and table drops ──────────────
    try:
        from sqlalchemy import select

        from app.database import SessionLocal as DiningSession
        from app.models import CalendarBlock, PlannedNight

        session = DiningSession()
        try:
            nights = session.scalars(
                select(PlannedNight).where(PlannedNight.date >= start, PlannedNight.date <= end)
            ).all()
            for n in _seen_nights(nights):
                view = _night_view(session, n)
                if view.get("status") == "cancelled":
                    continue
                entry = days_by_iso.get(view.get("date"))
                if entry is not None:
                    entry["has_dining"] = True
                    entry["dining_label"] = view["name"]
                    entry["dining_time"] = view["time"]
                    entry["dining_locked"] = bool(view.get("locked"))

            blocks = session.scalars(
                select(CalendarBlock).where(CalendarBlock.date >= start, CalendarBlock.date <= end)
            ).all()
            for b in blocks:
                iso = str(b.date)[:10] if b.date else None
                entry = days_by_iso.get(iso)
                if entry is not None:
                    entry["has_block"] = True

            try:
                from app import viewer
                from app.services import board as board_service
                from app.services.booking_window import now_local

                targets = board_service.derive(session, now_local(), viewer.partner())
                for target in targets.values():
                    if target.booked:
                        continue
                    if target.row is not None and (target.row.skipped or target.row.outcome):
                        continue
                    drop_iso = target.drop_at.date().isoformat()
                    entry = days_by_iso.get(drop_iso)
                    if entry is not None:
                        entry["has_drop"] = True
            except Exception:                         # noqa: BLE001 — drops never hide nights or blocks
                log.debug("week-strip: board targets unavailable", exc_info=True)
        finally:
            session.close()
    except Exception as exc:                          # noqa: BLE001
        errors["dining"] = _section_error(exc)

    # ── city: saved events ───────────────────────────────────────────────────
    try:
        import city as city_app

        conn = city_app._saved_conn()
        if conn is not None:
            try:
                scope, scope_args = _saved_scope()
                rows = conn.execute(
                    "SELECT event_date, COUNT(*) FROM saved_events "
                    "WHERE event_date BETWEEN ? AND ?" + scope + " GROUP BY event_date",
                    [start.isoformat(), end.isoformat()] + scope_args,
                ).fetchall()
            finally:
                conn.close()
            for event_date, count in rows:
                entry = days_by_iso.get(event_date)
                if entry is not None and count:
                    entry["has_event"] = True
                    entry["event_count"] = int(count)
    except Exception as exc:                          # noqa: BLE001
        errors["city"] = _section_error(exc)

    # ── trip: stops per day ──────────────────────────────────────────────────
    try:
        from apps.trip import trips as trip_trips

        built = trip_trips.current_plan(start)
        if built.get("synced"):
            for d in built.get("days") or []:
                entry = days_by_iso.get(d.get("date"))
                if entry is not None:
                    stops = len(d.get("stops") or [])
                    if stops > 0:
                        entry["has_trip"] = True
                        entry["trip_stops"] = stops
    except Exception as exc:                          # noqa: BLE001
        errors["trip"] = _section_error(exc)

    return JSONResponse({
        "start": start.isoformat(),
        "end": end.isoformat(),
        "days": [days_by_iso[(start + timedelta(days=i)).isoformat()] for i in range(7)],
        **({"errors": errors} if errors else {}),
    })


# ── Home: the phone's launcher ───────────────────────────────────────────────


@app.get("/api/home")
def home(at: Optional[str] = Query(None, description="ISO time to answer as of; for the demo copy and tests"),
         x_local_day: Optional[str] = Header(None, description="The date on the phone asking, YYYY-MM-DD")) -> JSONResponse:
    """A header and not a parameter: the phone keeps its saved copy by address,
    and one address a day left it with none to show offline each morning."""
    answer = _home_answer(at, day=x_local_day)
    return answer if isinstance(answer, JSONResponse) else JSONResponse(answer)


@app.get("/api/widgets")
def widgets(at: Optional[str] = Query(None, description="ISO time to answer as of; for the demo copy and tests")) -> JSONResponse:
    """Home's answer cut down for a widget on the iPhone's Home Screen
    (server/widgets.py): no Money, no Career, a surprise night unnamed."""
    from server import widgets as widget_view

    answer = _home_answer(at, for_widget=True)
    return answer if isinstance(answer, JSONResponse) else JSONResponse(widget_view.from_home(answer))


def _home_answer(at: Optional[str], for_widget: bool = False, day: Optional[str] = None):
    """`_home_facts`, with the trip's plan built once for all of it."""
    from apps.trip import trips as trip_trips

    with trip_trips.remembered():
        return _home_facts(at, for_widget, day)


def _home_facts(at: Optional[str], for_widget: bool, day: Optional[str]):
    """One live line per section and the one thing up next (server/home.py).

    Gathered here for the reason /api/day is: this is the only file that may
    reach every section. Each section is read on its own, and one that fails
    is named in `errors` and its tile says so; the others still answer.
    Reads only the local copies (the trip snapshot, the section databases,
    the cached Needs-you list): no request leaves the server.

    `at` answers as of another moment, as the trip's `?today=` does, so the
    demo copy and the tests are not at the mercy of the clock. `day` is the
    date on the phone asking, which decides whose clock is meant when the trip
    and home are on two dates (`_today_now`); one that is no date is ignored.
    """
    from datetime import date as date_type, timedelta

    from server import home as homepage

    errors: Dict[str, str] = {}

    asked = None
    try:
        asked = date_type.fromisoformat(day) if day else None
    except ValueError:
        pass
    # During a trip the day and the clock are the trip's; otherwise the server's.
    try:
        clock = _today_now(at, asked)
    except ValueError:
        return JSONResponse(status_code=400, content={"error": "at must be an ISO time"})
    built: Dict[str, Any] = {}
    try:
        from apps.trip import trips as trip_trips

        built = trip_trips.current_plan(clock.date())
    except Exception as exc:                      # noqa: BLE001 — the trip's failure, not Home's
        errors["trip"] = _section_error(exc)
    today, minute = clock.date(), clock.hour * 60 + clock.minute
    end = (today + timedelta(days=homepage.WEEK - 1)).isoformat()

    attention = None
    try:
        from server import attention as needs

        attention = needs.collect()
    except Exception as exc:                      # noqa: BLE001
        errors["today"] = _section_error(exc)

    nights = []
    try:
        from sqlalchemy import select

        from app.database import SessionLocal as DiningSession
        from app.models import PlannedNight

        session = DiningSession()
        try:
            rows = session.scalars(
                # Not the canceled ones: six of them ahead of a dinner hid it.
                select(PlannedNight).where(PlannedNight.date >= today, PlannedNight.status != "cancelled")
                .order_by(PlannedNight.date).limit(6)
            ).all()
            nights = [_night_view(session, n) for n in _seen_nights(rows)]
        finally:
            session.close()
    except Exception as exc:                      # noqa: BLE001
        errors["dining"] = _section_error(exc)

    meals = []
    pantry_coverage = None
    try:
        import re as _re

        from kitchen import deps as kitchen_deps
        from kitchen import matcher as kitchen_matcher
        from kitchen import repo as kitchen_repo

        sessions = kitchen_deps.get_session()     # driven by hand, as in /api/day
        session = next(sessions)
        try:
            meals = kitchen_repo.list_planned(session, today.isoformat(), end)
            tonight_meal = next(
                (m for m in meals if m.get("date") == today.isoformat() and m.get("recipeId")),
                None,
            )
            if tonight_meal:
                row = kitchen_repo.get_recipe_row(session, tonight_meal["recipeId"])
                if row and row.ingredients:
                    pantry = kitchen_repo.read_pantry(session)
                    on_hand = list(pantry.get("veg") or []) + list(pantry.get("protein") or [])
                    staples = list(pantry.get("pantry") or [])
                    matched_count = 0
                    total_count = 0
                    for raw_line in row.ingredients.splitlines():
                        line = raw_line.strip()
                        if not line or _re.match(r"^[a-z ]+:\s*$", line, _re.I):
                            continue
                        cov = kitchen_matcher.cover_line(line, on_hand, staples)
                        if cov is None:
                            continue
                        total_count += 1
                        if cov.get("covered"):
                            matched_count += 1
                    if total_count > 0:
                        pantry_coverage = (matched_count, total_count)
        finally:
            sessions.close()
    except Exception as exc:                      # noqa: BLE001
        errors["kitchen"] = _section_error(exc)

    saved = []
    try:
        conn = city._saved_conn()
        if conn is not None:
            try:
                scope, scope_args = _saved_scope()
                rows = conn.execute(
                    "SELECT event_date, title, venue, time FROM saved_events "
                    "WHERE event_date BETWEEN ? AND ?" + scope,
                    [today.isoformat(), end] + scope_args,
                ).fetchall()
            finally:
                conn.close()
            saved = _by_clock([{"date": d, "title": t, "venue": v or "", "time": tm or ""} for d, t, v, tm in rows])
    except Exception as exc:                      # noqa: BLE001
        errors["city"] = _section_error(exc)

    # A widget shows neither, so neither is read for one. The partner has no
    # Career (2026-11-11): it is not read for her and its tile is not in her answer.
    stats = None
    safe_money = None
    partner = access_core.is_partner()
    if not for_widget:
        if not partner:
            try:
                from apps.career import repo as career_repo

                stats = career_repo.stats()
            except Exception as exc:                      # noqa: BLE001
                errors["career"] = _section_error(exc)

        try:
            from apps.money import db as money_db
            from apps.money import insights as money_insights
            from apps.money import safe as money_safe

            conn = money_db.connect()
            try:
                safe_money = money_safe.compute(conn, today)
                if safe_money and safe_money.get("connected"):
                    days_list = safe_money.get("days") or []
                    horizon = min(30, max(7, len(days_list) - 1 if len(days_list) > 1 else 14))
                    forecast = money_insights.forecast(conn, today, days=horizon)
                    series = forecast.get("series") or []
                    if len(series) >= 2:
                        safe_money = {**safe_money, "series": series}
            finally:
                conn.close()
        except Exception as exc:                      # noqa: BLE001
            errors["money"] = _section_error(exc)

    review_due = False
    try:
        from server import review

        # The weekly review is the owner's own record (closed to the partner).
        if not partner:
            review_due = review.is_due(today, review.record(review.week_of(today)["key"]))
    except Exception as exc:                      # noqa: BLE001 — the review's failure, not Home's
        log.warning("Home: the weekly review could not be read: %s", exc)
    if for_widget:
        # Seen on a Home Screen anyone nearby can glance at: a surprise is
        # just "a surprise", and Money and Career stay in the app.
        from server import widgets as widget_view

        nights = [widget_view.unnamed(n) for n in nights]
        attention = widget_view.quiet_releases(attention)
    trip_weather = None
    if not errors.get("trip") and homepage.trip_phase(built, today) == "active":
        try:
            from apps.trip import outside as trip_outside
            from apps.trip import trips as trip_trips

            trip_weather = trip_outside.weather_for(today.isoformat(), trip_trips.current_id())
        except Exception:                             # noqa: BLE001 — optional weather micro-chart
            trip_weather = None
    answer = homepage.build(
        today=today, minute=minute, built=built, attention=attention, nights=nights,
        meals=meals, saved=saved, career=stats, errors=errors, at=clock, review_due=review_due,
        money=safe_money, pantry_coverage=pantry_coverage, trip_weather=trip_weather)
    if partner:
        answer["tiles"].pop("career", None)
    return answer


# ── The day in one sentence (server/brief.py) ────────────────────────────────


def _brief_answer(day) -> Dict[str, Any]:
    """The facts for one date, read the way /api/day reads them, plus the
    trip's phase and what needs you; brief.py words them."""
    import json as _json

    return _brief_from(day, _json.loads(_one_day(day.isoformat()).body))


def _brief_from(day, raw: Dict[str, Any]) -> Dict[str, Any]:
    """The sentence for a day /api/day has already read (`raw`)."""
    from server import brief

    built: Dict[str, Any] = {}
    try:
        from apps.trip import trips as trip_trips

        built = trip_trips.current_plan(day)
    except Exception:                                 # noqa: BLE001 — the brief goes on without the trip
        log.exception("brief: the trip could not be read")
    attention = None
    try:
        from server import attention as needs

        attention = needs.collect()
    except Exception:                                 # noqa: BLE001
        log.exception("brief: Needs-you could not be read")
    planned = ((raw.get("dining") or {}).get("planned"))
    failed = raw.get("errors") or {}
    return brief.answer(
        unread=[name for key, name in (("trip", "Trip"), ("dining", "Date Night"), ("kitchen", "Recipe Box"),
                                       ("city", "NYC Today")) if key in failed],
        today=day, built=built, attention=attention,
        nights=[planned] if planned else [],
        meals=(raw.get("kitchen") or {}).get("meals") or [],
        saved=[{**s, "date": day.isoformat()} for s in (raw.get("city") or {}).get("saved") or []],
        announced=(raw.get("city") or {}).get("announced") or [],
    )


# ── Today: modes, the brief's cards, triage and the shutdown ─────────────────
# server/today_mode.py chooses the mode, server/today_brief.py words the cards,
# server/today_store.py keeps what each person did with them. Nothing here
# pushes: the partner gets no new pushes (the owner, 2026-11-14), and the
# shutdown is a card, not a push (today.md).


def _by_clock(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    from server import home as homepage

    return homepage.by_clock(rows)


def _today_now(at: Optional[str], asked=None):
    """The moment Today and Home answer as of: `at`, else the trip's clock
    during a trip and the server's otherwise. Raises ValueError on an `at`
    that is not an ISO time.

    `asked` is the date the phone is on. The evening before a flight east the
    trip's first day has begun over there and not here: the trip's clock then
    answered for tomorrow, and Today at 7pm had no brief, no mode and no dinner.
    So the clock whose date is the phone's is the one used."""
    from datetime import datetime as datetime_type

    if at:
        return datetime_type.fromisoformat(at)
    here = datetime_type.now().astimezone()
    try:
        from apps.trip import trips as trip_trips
        from apps.trip import when as trip_when
        from server import home as homepage

        current = trip_trips.current_id()
        now = trip_when.now(current) if current else trip_when.now()
        if homepage.trip_phase(trip_trips.current_plan(now.date()), now.date()) == "active" and not (
                asked is not None and now.date() != asked and here.date() == asked):
            return now
    except Exception:                                 # noqa: BLE001 — the server's clock, then
        log.exception("today: the trip's clock could not be read")
    return here


def _today_person() -> str:
    return "partner" if access_core.is_partner() else "owner"


def _upcoming(day, days: int) -> Dict[str, Any]:
    """Planned nights and saved events from the day after `day` for `days`
    days, each drawn for whoever is asking (a surprise is "Busy" to her)."""
    from datetime import timedelta

    first, last = day + timedelta(days=1), day + timedelta(days=days)
    nights: List[Dict[str, Any]] = []
    saved: List[Dict[str, Any]] = []
    try:
        from sqlalchemy import select

        from app.database import SessionLocal as DiningSession
        from app.models import PlannedNight

        session = DiningSession()
        try:
            rows = session.scalars(select(PlannedNight).where(PlannedNight.date >= first, PlannedNight.date <= last)
                                   .order_by(PlannedNight.date)).all()
            nights = [_night_view(session, n) for n in _seen_nights(rows)]
        finally:
            session.close()
    except Exception:                                 # noqa: BLE001
        log.exception("today: the coming nights could not be read")
    try:
        conn = city._saved_conn()
        if conn is not None:
            try:
                scope, scope_args = _saved_scope()
                rows = conn.execute(
                    "SELECT event_date, title, venue, time FROM saved_events WHERE event_date BETWEEN ? AND ?"
                    + scope, [first.isoformat(), last.isoformat()] + scope_args).fetchall()
            finally:
                conn.close()
            saved = _by_clock([{"date": d, "title": t, "venue": v or "", "time": tm or ""} for d, t, v, tm in rows])
    except Exception:                                 # noqa: BLE001
        log.exception("today: the coming saved events could not be read")
    return {"nights": nights, "saved": saved}


def _missing(on) -> Optional[Dict[str, Any]]:
    """The Recipe Box's shopping list for one day's planned meals: what the
    pantry does not cover (kitchen planner.shopping_list, called as is)."""
    try:
        from kitchen import deps as kitchen_deps
        from kitchen.routers import planner

        sessions = kitchen_deps.get_session()         # driven by hand, as in /api/day
        session = next(sessions)
        try:
            return planner.shopping_list(start=on.isoformat(), end=on.isoformat(), session=session)
        finally:
            sessions.close()
    except Exception:                                 # noqa: BLE001
        log.exception("today: the shopping list could not be read")
        return None


def _today_from(day, raw: Dict[str, Any], now) -> Dict[str, Any]:
    """Today's mode and brief for a day /api/day has already read (`raw`)."""
    import json as _json
    from datetime import timedelta

    from server import attention as needs
    from server import home as homepage
    from server import today_brief, today_mode, today_store

    person = _today_person()
    minute = now.hour * 60 + now.minute
    built: Dict[str, Any] = {}
    try:
        from apps.trip import trips as trip_trips

        built = trip_trips.current_plan(day)
    except Exception:                                 # noqa: BLE001
        log.exception("today: the trip could not be read")
    attention = None
    try:
        attention = needs.collect()
    except Exception:                                 # noqa: BLE001
        log.exception("today: Needs-you could not be read")
    tomorrow_on = day + timedelta(days=1)
    tomorrow = _json.loads(_one_day(tomorrow_on.isoformat()).body)
    coming = _upcoming(day, homepage.WEEK)
    missing_today = _missing(day) if (raw.get("kitchen") or {}).get("meals") else None
    missing_tomorrow = _missing(tomorrow_on) if (tomorrow.get("kitchen") or {}).get("meals") else None

    rows = today_store.recent(person, day)
    state = today_store.day_state(person, day.isoformat())
    yesterday = (day - timedelta(days=1)).isoformat()
    skipped = (not today_store.day_state(person, yesterday)["shutdown_at"]
               and today_store.ever_shut_down(person, yesterday))

    drops = homepage.releases(attention)
    cards = today_brief.candidates(
        today=day, minute=minute, day=raw, attention=attention, built=built, missing_today=missing_today,
        upcoming_nights=coming["nights"], upcoming_saved=coming["saved"], shutdown_skipped=skipped,
        zone=now.tzinfo)
    brief = today_brief.triaged(cards, rows, day)
    today_items = today_brief.items(raw, drops, now)
    tomorrow_items = today_brief.items(tomorrow, [], now)

    mode = today_mode.choose(now, {
        "releases": drops,
        "trip_active": homepage.trip_phase(built, day) == "active",
        "brief_total": brief["total"], "brief_handled": brief["handled_count"],
        "last_item_end": today_brief.last_item_end(today_items),
        "shutdown_done": bool(state["shutdown_at"]),
        "override": state["mode"],
    })
    soonest = today_mode.next_release(now, drops)
    out = {
        "brief": brief,
        "lead": today_brief.lead(mode["id"], now=now, today_items=today_items, drop=soonest[1] if soonest else None,
                                 day=raw, missing_today=missing_today, tomorrow_items=tomorrow_items),
        "end": today_brief.tomorrow_preview(tomorrow, tomorrow_on),
        "agenda": [{k: i[k] for k in ("kind", "title", "start", "place", "href")} for i in today_items],
        "minute": minute,
        "at": now.isoformat(),
    }
    if mode["id"] in ("evening", "closed"):
        out["shutdown"] = today_brief.shutdown(
            minute=minute, today_items=today_items, brief=brief, tomorrow=tomorrow, tomorrow_items=tomorrow_items,
            missing_tomorrow=missing_tomorrow, list_exists=True, done_at=state["shutdown_at"])
    return {"mode": mode, "today": out}


def _today_error(exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=400, content={"error": str(exc)})


@app.post("/api/today/triage")
def today_triage(body: Dict[str, Any] = Body(default={})) -> Any:
    """Done, Dismiss or "Less like this" (with a reason) on one of today's
    cards. Body: {"day", "card_id", "action", "reason"?, "kind"?, "headline"?}."""
    from server import today_store

    body = body if isinstance(body, dict) else {}
    try:
        return {"row": today_store.triage(_today_person(), body.get("day"), body.get("card_id"), body.get("action"),
                                          kind=body.get("kind"), reason=body.get("reason"),
                                          headline=body.get("headline"))}
    except today_store.TodayError as exc:
        return _today_error(exc)


@app.post("/api/today/triage/undo")
def today_triage_undo(body: Dict[str, Any] = Body(default={})) -> Any:
    """Undo a card's Done, Dismiss or "Less like this". Body: {"day", "card_id"}."""
    from server import today_store

    body = body if isinstance(body, dict) else {}
    try:
        return {"undone": today_store.undo(_today_person(), body.get("day"), body.get("card_id"))}
    except today_store.TodayError as exc:
        return _today_error(exc)


@app.get("/api/today/feedback")
def today_feedback() -> Dict[str, Any]:
    """The feedback log: what this person told Today, newest first."""
    from server import today_store

    return {"rows": today_store.log(_today_person()), "reasons": today_store.REASONS}


@app.delete("/api/today/feedback/{row_id}")
def today_feedback_forget(row_id: str) -> Any:
    from server import today_store

    try:
        if not today_store.forget(_today_person(), row_id):
            return JSONResponse(status_code=404, content={"error": "no such row in your log"})
    except today_store.TodayError as exc:
        return _today_error(exc)
    return {"deleted": True}


@app.put("/api/today/mode")
def today_mode_override(body: Dict[str, Any] = Body(default={})) -> Any:
    """The mode chip's tap, for the rest of the day. Body: {"day", "mode"}; a
    null mode goes back to automatic."""
    from server import today_mode, today_store

    body = body if isinstance(body, dict) else {}
    try:
        return today_store.set_mode(_today_person(), body.get("day"), body.get("mode") or None, today_mode.MODES)
    except today_store.TodayError as exc:
        return _today_error(exc)


@app.put("/api/today/shutdown")
def today_shutdown(body: Dict[str, Any] = Body(default={})) -> Any:
    """The evening shutdown done ("Done for the day"), or undone. Body: {"day", "done"}."""
    from server import today_store

    body = body if isinstance(body, dict) else {}
    try:
        return today_store.set_shutdown(_today_person(), body.get("day"), bool(body.get("done", True)))
    except today_store.TodayError as exc:
        return _today_error(exc)


@app.get("/api/brief")
def day_brief(today: Optional[str] = Query(None, description="YYYY-MM-DD; for the demo and tests")) -> Any:
    """Today in one sentence, fact first (today.md), as the morning push says it."""
    from datetime import date as date_type

    try:
        day = date_type.fromisoformat(today) if today else date_type.today()
    except ValueError:
        return JSONResponse(status_code=400, content={"error": "today must be a date, as YYYY-MM-DD"})
    return _brief_answer(day)


# ── Cook timers that ring with the phone locked (core/cook_timers.py) ───────


@app.get("/api/timers")
def timers_running() -> Dict[str, Any]:
    from core import cook_timers

    return {"timers": cook_timers.running()}


@app.put("/api/timers/{timer_id}")
def timer_schedule(timer_id: str, body: Dict[str, Any] = Body(default={})) -> Any:
    """Start, resume or "+1 min": the push for this timer's end. Body:
    {"name": "Simmer the pork", "ends_at": <seconds since 1970>, "url": "/kitchen"}."""
    from core import cook_timers

    body = body if isinstance(body, dict) else {}
    try:
        return cook_timers.schedule(timer_id, str(body.get("name") or ""), body.get("ends_at"),
                                    str(body.get("url") or "/kitchen"))
    except cook_timers.TimerError as exc:
        return JSONResponse(status_code=400, content={"error": str(exc)})


@app.delete("/api/timers/{timer_id}")
def timer_cancel(timer_id: str) -> Dict[str, Any]:
    """Paused, reset or dismissed: no push."""
    from core import cook_timers

    return {"cancelled": cook_timers.cancel(timer_id)}


# ── The weekly review and goals (server/review.py) ─────────────────────────


def _review_facts(today, start, end) -> Dict[str, Any]:
    """Every plan between two dates, from each section on its own; a section
    that fails is named and the rest still answer, as /api/day does."""
    facts: Dict[str, Any] = {"nights": [], "meals": [], "cooked": [], "events": [], "trips": [],
                             "trip_days": [], "recipes": [], "restaurants": [], "captures": [],
                             "needs": {}, "errors": {}}
    errors = facts["errors"]
    try:
        from sqlalchemy import select

        from app.database import SessionLocal as DiningSession
        from app.models import PlannedNight, Restaurant

        session = DiningSession()
        try:
            rows = session.scalars(select(PlannedNight).where(PlannedNight.date >= start, PlannedNight.date <= end)
                                   .order_by(PlannedNight.date)).all()
            facts["nights"] = [_night_view(session, n) for n in _seen_nights(rows)]
            facts["restaurants"] = [{"name": r.name, "starred": bool(r.starred), "closed": bool(r.closed)}
                                    for r in session.scalars(select(Restaurant).order_by(Restaurant.name))]
        finally:
            session.close()
    except Exception as exc:                          # noqa: BLE001
        errors["dining"] = _section_error(exc)
    try:
        from sqlalchemy import select

        from kitchen import cookday as kitchen_cookday
        from kitchen import deps as kitchen_deps
        from kitchen import repo as kitchen_repo
        from kitchen.db import CookLogEntry, Recipe

        sessions = kitchen_deps.get_session()
        session = next(sessions)
        try:
            facts["meals"] = kitchen_repo.list_planned(session, start.isoformat(), end.isoformat())
            # Local days, not the stamps' text: older stamps are UTC, and a
            # dinner at 8:30pm is that day's (kitchen/cookday.py). The text
            # filter is still safe as a lower bound, since a UTC stamp is never
            # earlier than its local day.
            facts["cooked"] = [kitchen_cookday.day(d) for (d,) in session.execute(
                select(CookLogEntry.cooked_on).where(CookLogEntry.cooked_on >= start.isoformat()))]
            facts["recipes"] = [{"title": t, "status": s} for t, s in session.execute(
                select(Recipe.title, Recipe.status).order_by(Recipe.created_at.desc()))]
        finally:
            sessions.close()
    except Exception as exc:                          # noqa: BLE001
        errors["kitchen"] = _section_error(exc)
    try:
        conn = city._saved_conn()
        if conn is not None:
            try:
                # The weekly review is the owner's: his saved events, never the partner's.
                scope, scope_args = city.access_gate.saved_scope("owner")
                facts["events"] = _by_clock([{"date": d, "title": t, "venue": v or "", "time": tm or ""}
                                             for d, t, v, tm in conn.execute(
                    "SELECT event_date, title, venue, time FROM saved_events WHERE event_date BETWEEN ? AND ?" + scope,
                    [start.isoformat(), end.isoformat(), *scope_args])])
            finally:
                conn.close()
    except Exception as exc:                          # noqa: BLE001
        errors["city"] = _section_error(exc)
    try:
        from apps.trip import plan as trip_plan
        from apps.trip import trips as trip_trips

        # Every trip that touches these weeks, not the current one alone: one that ended
        # on Thursday is current no longer, and the week it filled read as empty.
        for listed in trip_trips.listing(today)["trips"]:
            if not listed["has_plan"] or listed["gone"] or not listed["start"]:
                continue
            if listed["start"] > end.isoformat() or (listed["end"] or listed["start"]) < start.isoformat():
                continue
            built = trip_plan.build(today, trip_id=listed["id"])
            if built.get("synced"):
                facts["trips"].append(built.get("trip") or {})
                facts["trip_days"] += [d for d in built.get("days") or [] if d.get("date") != "undated"]
        facts["trips"].sort(key=lambda t: str(t.get("start") or "9999"))
    except Exception as exc:                          # noqa: BLE001
        errors["trip"] = _section_error(exc)
    try:
        from server import capture

        facts["captures"] = [{"id": c["id"], "kind": "note" if c["status"] == "kept" else "draft",
                              "title": (c["filed"] or {}).get("title") or c["text"][:80]}
                             for c in capture.tray()]
    except Exception as exc:                          # noqa: BLE001
        errors["capture"] = _section_error(exc)
    try:
        from server import attention

        facts["needs"] = (attention.collect() or {}).get("counts") or {}
    except Exception as exc:                          # noqa: BLE001
        errors["today"] = _section_error(exc)
    return facts


def _review_answer(today) -> Dict[str, Any]:
    from datetime import date as date_type, timedelta

    from server import review

    week = review.week_of(today)
    closed = date_type.fromisoformat(week["to"])
    start = min(today.replace(day=1), closed.replace(day=1), date_type.fromisoformat(week["from"]))
    facts = _review_facts(today, start, today + timedelta(days=review.AHEAD_DAYS))
    done = review.record(week["key"])
    live = [n for n in facts["nights"] if n.get("status") != "cancelled"]
    out = {
        "today": today.isoformat(),
        "week": week,
        "due": review.is_due(today, done),
        "done": done,
        "goals": review.goals(today, cooked_dates=facts["cooked"], night_dates=[n["date"] for n in live],
                              targets=review.targets()),
        # The same goals for the week under review, once it is over: Monday's review of
        # last week showed the week that had just begun, "0 of 3".
        "week_goals": None if today <= closed else review.goals_then(
            closed, today, cooked_dates=facts["cooked"], night_dates=[n["date"] for n in live], targets=review.targets()),
        "steps": {
            "inbox": {"captures": facts["captures"],
                      "needs": {"now": facts["needs"].get("now") or 0, "today": facts["needs"].get("today") or 0}},
            "back": review.look_back(week, nights=facts["nights"], meals=facts["meals"],
                                     events=facts["events"], trip_days=facts["trip_days"]),
            "ahead": review.look_ahead(today, trips=facts["trips"], nights=facts["nights"],
                                       events=facts["events"]),
            "someday": review.someday(recipes=facts["recipes"], restaurants=facts["restaurants"],
                                      planned_names=[n.get("name") for n in live if n["date"] >= today.isoformat()]),
        },
    }
    if facts["errors"]:
        out["errors"] = facts["errors"]
    return out


def _review_today(raw: Optional[str]):
    from datetime import date as date_type

    if raw and not isinstance(raw, str):
        # A number or a list in a JSON body: fromisoformat raises TypeError, which
        # the routes did not catch, so it was a 500 (review Nov 15).
        raise ValueError("today must be a string")
    return date_type.fromisoformat(raw) if raw else date_type.today()


@app.get("/api/review")
def weekly_review(today: Optional[str] = Query(None, description="Answer as of this date; for the demo and tests")) -> Any:
    """The Sunday review's four steps, and the goals (docs/specs/today.md)."""
    try:
        day = _review_today(today)
    except ValueError:
        return JSONResponse(status_code=400, content={"error": "today must be a date, as YYYY-MM-DD"})
    return _review_answer(day)


@app.post("/api/review/done")
def weekly_review_done(body: Dict[str, Any] = Body(default={})) -> Any:
    """Finish this week's review; `skipped` steps come back on Monday."""
    from server import review

    body = body if isinstance(body, dict) else {}
    try:
        day = _review_today(body.get("today"))
    except ValueError:
        return JSONResponse(status_code=400, content={"error": "today must be a date, as YYYY-MM-DD"})
    skipped = body.get("skipped") or []
    if not isinstance(skipped, list) or any(s not in review.STEPS for s in skipped):
        return JSONResponse(status_code=400, content={"error": "skipped lists steps: " + ", ".join(review.STEPS)})
    review.finish(review.week_of(day)["key"], skipped)
    return _review_answer(day)


@app.put("/api/review/goals")
def weekly_goals(body: Dict[str, Any] = Body(default={})) -> Any:
    """Change a goal's target: {"cooked": 4} or {"dates": 3}."""
    from server import review

    if not isinstance(body, dict) or not body:
        return JSONResponse(status_code=400, content={"error": "send the targets to change"})
    try:
        review.set_targets(body)
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"error": str(exc)})
    return _review_answer(_review_today(None))


# ── MCP: SuperApp for Claude, read-only (phase 4.8) ──────────────────────────


def _mcp_recipe(name: str) -> Optional[Dict[str, Any]]:
    """A Recipe Box recipe by title, in full."""
    from sqlalchemy import select

    from kitchen import deps as kitchen_deps
    from kitchen import repo as kitchen_repo
    from kitchen.db import Recipe
    from server import mcp

    sessions = kitchen_deps.get_session()
    session = next(sessions)
    try:
        rows = [{"id": i, "title": t} for i, t in session.execute(select(Recipe.id, Recipe.title)).all()]
        found = mcp.pick(rows, name, "title")
        full = kitchen_repo.load_full(session, found["id"]) if found else None
    finally:
        sessions.close()
    if not full:
        return None
    return {
        "title": full["title"], "status": full.get("status"), "cuisine": full.get("cuisine"),
        "servings": full.get("servings"), "prep_minutes": full.get("prepTime"),
        "cook_minutes": full.get("cookTime"), "passive_minutes": full.get("passiveTime"),
        "rating": full.get("rating"), "ingredients": full.get("ingredients") or "",
        "instructions": full.get("instructions") or "", "notes": full.get("notes") or "",
        "url": full.get("url") or "",
    }


# A trip place's columns worth reading out, in Notion's own names.
# The friends' columns are TRIP_FRIENDS, read per call so a changed .env needs no code.
def _trip_place_fields() -> tuple:
    return ("Type", "Neighborhood", "Zone", "Address", "Hours", "Price", "Michelin",
            "Notes", *trip_rating.friends(), "Link", "Good for")


def _mcp_place(name: str) -> Optional[Dict[str, Any]]:
    """A Date Night restaurant, else a trip place, by name."""
    import json as _json

    from core.clock import twelve, twelve_hour
    from server import mcp

    try:
        from sqlalchemy import select

        from app.database import SessionLocal as DiningSession
        from app.models import Restaurant

        session = DiningSession()
        try:
            rows = [{"id": i, "name": n} for i, n in session.execute(select(Restaurant.id, Restaurant.name)).all()]
            found = mcp.pick(rows, name, "name")
            row = session.get(Restaurant, found["id"]) if found else None
            if row is not None:
                return {"name": row.name, "section": "dining", "details": {
                    "neighborhood": row.neighborhood, "borough": row.borough, "cuisine": row.cuisine,
                    "price": row.price_tier, "michelin": row.michelin, "booking_platform": row.platform,
                    "tables_release_days_ahead": row.days_out,
                    "tables_release_at": twelve(row.drop_hour, row.drop_minute or 0) if row.drop_hour is not None else None,
                    "how_fast_it_books": row.speed_note, "tip": row.tip, "starred": bool(row.starred),
                    "closed": bool(row.closed), "booking_url": row.booking_url,
                }}
        finally:
            session.close()
    except Exception:                                 # noqa: BLE001 — try the trip's places
        log.exception("MCP: Date Night restaurants could not be read")

    from datetime import date as date_type

    from apps.trip import db as trip_db
    from apps.trip import trips as trip_trips

    conn = trip_db.connect()
    try:
        # The current trip's places and the ones to come answer first; a past trip's only when
        # none of those has the name (the place asked about is usually the one being planned).
        rank = {t["id"]: t["rank"] for t in trip_trips.order(conn, date_type.today())}
        rows = [(_json.loads(r["props"]), rank.get(r["trip_id"], 2))
                for r in conn.execute("SELECT props, trip_id FROM pages WHERE source = 'places'")]
    finally:
        conn.close()
    found = None
    for tier in ([p for p, r in rows if r < 2], [p for p, r in rows if r >= 2]):
        found = mcp.pick([{**p, "_name": p.get("Name") or ""} for p in tier], name, "_name")
        if found:
            break
    if not found:
        return None
    details = {k: found.get(k) for k in _trip_place_fields() if found.get(k) not in (None, "", [])}
    # Notion's multi-selects arrive as lists; the schema wants one value each.
    details = {k: (", ".join(map(str, v)) if isinstance(v, list) else v) for k, v in details.items()}
    # Hours and notes in 12-hour, as the place sheet shows them (twelveHour).
    details = {k: (twelve_hour(v) if isinstance(v, str) else v) for k, v in details.items()}
    return {"name": found["_name"], "section": "trip", "details": details}


def _mcp_reach():
    import json as _json
    from datetime import date as date_type

    from server import mcp

    return mcp.Reach(
        day=lambda iso: _json.loads(one_day(iso).body),
        # Words only: `meaning` would send Claude's query on to a free embedding
        # model, and a question asked of Claude is the owner's to keep there.
        search=lambda q: search_everything(q=q, limit=8, meaning=False),
        recipe=_mcp_recipe,
        place=_mcp_place,
        today=date_type.today,
    )


@app.post("/api/mcp", include_in_schema=False)
async def mcp_endpoint(request: Request):
    """SuperApp as a read-only MCP server (server/mcp.py). Gated like every
    /api/ path: the tailnet, or a Cloudflare Access login."""
    from starlette.responses import Response

    from server import mcp

    from starlette.concurrency import run_in_threadpool

    # A whats_on reads up to 14 days of four databases: off the event loop, in a
    # thread that carries this request's viewer (review Nov 15, server-deploy F9).
    status, body = await run_in_threadpool(mcp.handle, await request.body(), request.headers, _mcp_reach())
    if body is None:
        return Response(status_code=status)
    return JSONResponse(status_code=status, content=body)


@app.api_route("/api/mcp", methods=["GET", "DELETE"], include_in_schema=False)
def mcp_no_stream() -> JSONResponse:
    """No standalone stream and no sessions to end (transport spec: 405)."""
    return JSONResponse(status_code=405, content={"error": "POST only"}, headers={"Allow": "POST"})


@app.get("/api/access-shadow", include_in_schema=False)
def access_shadow() -> JSONResponse:
    """What the gate would decide, over real traffic.

    `would_refuse` is the number that matters: while shadow mode is on, each one
    is a lockout that has not happened yet. Turn `ACCESS_SHADOW_MODE=false` only
    once it has been zero for several days of ordinary use.
    """
    if _shadow is None:
        return JSONResponse({
            "shadow_mode": False,
            "note": "the gate is enforcing; GET /whoami explains a single request",
        })
    report = _shadow.report()
    report["shadow_mode"] = True
    return JSONResponse(report)


@app.get("/whoami", include_in_schema=False)
def whoami(request: Request) -> JSONResponse:
    """Exists specifically to make a 403 debuggable.

    Exempt from the gate, so it still answers when everything else is refusing —
    which is the only moment anybody wants it.
    """
    config = AccessConfig.from_env()
    result = decide(
        ip=request.client.host if request.client else None,
        token=request.headers.get("Cf-Access-Jwt-Assertion"),
        config=config,
    )
    body = result.as_dict()
    body["enforcement_on"] = config.enforced
    # The owner's allow-list is the owner's to read, not the partner's.
    if result.allowed and config.enforced and result.person == OWNER:
        body["allowed_emails"] = list(config.allowed_emails)
        body["trusted_networks"] = list(config.trusted_networks)
    return JSONResponse(body)


@app.get("/livez", include_in_schema=False)
async def livez() -> Dict[str, Any]:
    """Liveness: the process is up and its event loop is answering.

    What the container's HEALTHCHECK asks, and so what autoheal restarts on.
    `async` on purpose, so it runs on the event loop itself rather than in the
    thread pool: a loop that is wedged fails this, which is the one condition a
    restart actually fixes. It reads no database. `/healthz` used to be the
    container check, and a section that raised there made the whole container
    unhealthy, so one locked career.db restarted all six sections every few
    minutes (platform review, Nov 13). Section health is `/healthz` and
    `/api/status`, which report "degraded" without restarting anything.
    """
    return {"ok": True}


def _section_health() -> Tuple[Dict[str, Any], List[str]]:
    """Each section's count, or its error's type, and which ones failed."""
    sections = {}
    failed = []

    try:
        from kitchen import deps as kitchen_deps
        from sqlalchemy import text as _text

        with kitchen_deps.ensure_configured().connect() as conn:
            sections["kitchen"] = {
                "recipes": conn.execute(_text("SELECT COUNT(*) FROM recipes")).scalar_one()
            }
    except Exception as exc:                      # noqa: BLE001 - reported, not raised
        sections["kitchen"] = {"error": type(exc).__name__}
        failed.append("kitchen")

    try:
        from app.database import engine as dining_engine
        from sqlalchemy import text as _text

        with dining_engine.connect() as conn:
            sections["dining"] = {
                "restaurants": conn.execute(
                    _text("SELECT COUNT(*) FROM restaurants")
                ).scalar_one()
            }
    except Exception as exc:                      # noqa: BLE001
        sections["dining"] = {"error": type(exc).__name__}
        failed.append("dining")

    try:
        # city's durable data is the saved digests — it has no database of its
        # own beyond the source-health file, which rebuilds itself.
        digests = os.environ.get("DIGEST_DIR") or ""
        count = 0
        if digests and os.path.isdir(digests):
            for _root, _dirs, files in os.walk(digests):
                count += sum(1 for f in files if f.endswith(".md"))
        sections["city"] = {"digests": count, "boroughs": len(city.ENABLED_BOROUGHS)}
    except Exception as exc:                      # noqa: BLE001
        sections["city"] = {"error": type(exc).__name__}
        failed.append("city")

    try:
        # career's schema ships empty and is populated by a one-time import, so
        # zero roles is a legitimate state and must not read as a failure. What
        # is asserted is that the table can be queried at all — the same claim
        # the other three make, which is what this endpoint is for.
        from apps.career import repo as career_repo

        counts = career_repo.stats()
        sections["career"] = {"roles": counts["roles"], "achievements": counts["achievements"]}
    except Exception as exc:                      # noqa: BLE001
        sections["career"] = {"error": type(exc).__name__}
        failed.append("career")

    try:
        # Empty until the first sync from Notion, and that is not a failure —
        # what is asserted, as for career, is that the database answers.
        from apps.trip import db as trip_db

        conn = trip_db.connect()
        try:
            stops = conn.execute("SELECT COUNT(*) FROM pages WHERE source = 'itinerary'").fetchone()[0]
            places = conn.execute("SELECT COUNT(*) FROM pages WHERE source = 'places'").fetchone()[0]
        finally:
            conn.close()
        sections["trip"] = {"stops": stops, "places": places}
    except Exception as exc:                      # noqa: BLE001
        sections["trip"] = {"error": type(exc).__name__}
        failed.append("trip")

    try:
        # Empty until a bank is connected, and that is not a failure: what is
        # asserted is that the database answers.
        from apps.money import db as money_db

        conn = money_db.connect()
        try:
            logins = conn.execute("SELECT COUNT(*) FROM logins WHERE status != 'removed'").fetchone()[0]
            transactions = conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
        finally:
            conn.close()
        sections["money"] = {"logins": logins, "transactions": transactions}
    except Exception as exc:                      # noqa: BLE001
        sections["money"] = {"error": type(exc).__name__}
        failed.append("money")

    return sections, failed


@app.get("/healthz", include_in_schema=False)
def healthz(request: Request) -> JSONResponse:
    """One healthcheck for one container, and it reads from all three databases.

    The counts (how many roles, restaurants, transactions) answer only a caller
    inside the container or on a trusted network, which is who asks: the
    container's own check, the deploy check. The path is exempt from the gate so a
    probe can reach it, which makes it reachable by anyone who reaches the hostname,
    the partner included, and Career's size is not hers to read (security review F3).
    Anyone else gets `{"ok": true}` (or 503 with `{"ok": false}`).

    "The process is up" is not the same as "all three sections can reach their
    data", and the difference matters more here than it did with three
    containers: a broken section used to take its own container down, where you
    would notice. Now it would sit quietly inside a healthy one.

    So each section answers with a number it can only produce by querying — the
    same reasoning behind kitchen's standalone `/healthz` returning its recipe
    count rather than a bare ok. A section that raises makes this 503 with
    `"status": "degraded"`: readiness, for check-merged.sh and an outside
    monitor. It is no longer the container's HEALTHCHECK (that is `/livez`),
    so a broken section is reported here rather than restarting the app.
    """
    sections, failed = _section_health()
    status = "degraded" if failed else "ok"

    ip = request.client.host if request.client else None
    if not (access_core.is_loopback(ip)
            or access_core.is_trusted_network(
                ip, access_core.parse_networks(AccessConfig.from_env().trusted_networks))):
        return JSONResponse({"ok": not failed}, status_code=503 if failed else 200)
    body = {"ok": not failed, "status": status, "sections": sections}
    if failed:
        body["failed"] = failed
    return JSONResponse(body, status_code=503 if failed else 200)


@app.get("/api/status")
def section_status() -> Dict[str, Any]:
    """Which sections are answering, for the owner's screens. Behind the gate
    (the partner is refused, as for /schedules), and always a 200: one
    section being down is something to show, not an error of this request."""
    sections, failed = _section_health()
    from core import mirror_jobs
    # The Notion mirror's one line on /schedules (docs/runbooks/mirror.md): counts and times only.
    return {"status": "degraded" if failed else "ok", "sections": sections, "failed": failed,
            "mirror": mirror_jobs.state()}


# ── Vitals: how fast the app is on the devices it is used on ────────────────
# Section-less like push and schedules (core/vitals.py). The browser posts
# Core Web Vitals and the `today-ready` mark; a friction button posts "that
# felt slow"; the /vitals screen reads the summary.

@app.post("/api/vitals")
def vitals_record(body: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    from core import vitals

    items = body.get("items") if isinstance(body, dict) else None
    return vitals.record(items if isinstance(items, list) else [])


@app.get("/api/vitals")
def vitals_summary(days: int = 7) -> Dict[str, Any]:
    from core import vitals

    return vitals.summary(days)


@app.post("/api/usage")
def usage_flag(body: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    from core import vitals

    body = body if isinstance(body, dict) else {}
    try:
        return vitals.flag(str(body.get("kind") or ""), body.get("route"), body.get("device"),
                           body.get("detail"))
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})


# ── Preferences that follow a person across their devices ──────────────────────
#
# Each person's own profile: the gate resolves who is asking (core/access.py) and
# every read and write below is for that person (`me` or `partner`), so what she
# hides, arranges or colors is hers and never moves his, and she cannot read his.

def _profile(request: Request) -> str:
    """The profile this request reads and writes. Anything but a verified
    partner is the owner's, as it always was (a tailnet request is his)."""
    return "partner" if getattr(request.state, "person", OWNER) == PARTNER else "me"


@app.get("/api/prefs/accents")
def accents_get(request: Request) -> Dict[str, Any]:
    """Each section's chosen color (core/accents.py); a section on its own
    color is absent."""
    from core import accents

    return {"accents": accents.get(_profile(request))}


@app.put("/api/prefs/accents")
def accents_put(request: Request, body: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    from core import accents

    body = body if isinstance(body, dict) else {}
    try:
        return {"accents": accents.put(body.get("accents"), _profile(request))}
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.get("/api/prefs/searches")
def searches_get(request: Request) -> Dict[str, Any]:
    """Every section's saved searches (core/prefs.py), by section."""
    from core import prefs

    return {"searches": prefs.searches(_profile(request))}


@app.put("/api/prefs/searches/{section}")
def searches_put(section: str, request: Request, body: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    from core import prefs

    body = body if isinstance(body, dict) else {}
    try:
        return {"searches": prefs.put_searches(section, body.get("searches"), _profile(request))}
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.get("/api/prefs/layouts")
def layouts_get(request: Request) -> Dict[str, Any]:
    """The arrangements one of this person's devices sent for their others to
    take, by scope."""
    from core import prefs

    return {"layouts": prefs.layouts(_profile(request))}


@app.put("/api/prefs/layouts/{scope}")
def layouts_put(scope: str, request: Request, body: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    from core import prefs

    body = body if isinstance(body, dict) else {}
    try:
        device = prefs.device_name(request.headers.get("user-agent"))
        return {"layout": prefs.send_layout(scope, body.get("order"), body.get("hidden"), device,
                                            person=_profile(request))}
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})


# ── Date Night and Money together (server/nights.py) ─────────────────────────

@app.get("/api/nights/costs")
def night_costs(today: Optional[str] = None) -> Dict[str, Any]:
    """What each planned night's bill was and each place usually costs, and
    what is safe to spend until payday (None until a bank is connected).
    A private charge's amount is never included. `?today=` as Money's own
    routes take it, for the demo copy and tests."""
    from datetime import date as date_type

    from apps.money import db as money_db
    from server import nights

    try:
        day = date_type.fromisoformat(today) if today else None
    except ValueError:
        return JSONResponse(status_code=400, content={"detail": "today must be a date like 2026-11-02"})
    conn = money_db.connect()
    try:
        return nights.costs(conn, day)
    finally:
        conn.close()


# ── Push: the installed app on a phone, from any section ─────────────────────

@app.get("/api/push/status")
def push_status() -> Dict[str, Any]:
    from core import push

    return push.status(person=_push_person())


def _push_person() -> str:
    """Whose phones a push route is about: the partner's own, or the owner's (all of them)."""
    return "partner" if access_core.is_partner() else "owner"


@app.post("/api/push/subscribe")
def push_subscribe(request: Request, body: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """Keep this browser's PushSubscription, as `pushManager.subscribe` gave it,
    and the address it reached the app at (its Origin), for the pushes' links."""
    from core import push

    if not push.configured():
        return JSONResponse(status_code=503, content={
            "detail": "push is not configured: set PUSH_CONTACT (or CF_ACCESS_ALLOWED_EMAILS) in .env"})
    sub = body.get("subscription") if isinstance(body, dict) else None
    try:
        return push.subscribe(sub if isinstance(sub, dict) else {}, label=str(body.get("label") or ""),
                              origin=request.headers.get("origin"), person=_push_person())
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.post("/api/push/unsubscribe")
def push_unsubscribe(body: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    from core import push

    endpoint = body.get("endpoint") if isinstance(body, dict) else None
    if not isinstance(endpoint, str):
        return JSONResponse(status_code=400, content={"detail": "send the subscription's endpoint"})
    return push.unsubscribe(endpoint, person=_push_person())


@app.post("/api/push/test")
def push_test(body: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """A test notification, to one phone or to all — the way to know the whole
    chain works before the morning it has to."""
    from core import push

    endpoint = body.get("endpoint") if isinstance(body, dict) and isinstance(body.get("endpoint"), str) else None
    # A partner's test goes to her own phones and no one else's; the owner's to
    # his (a message with no kind is the owner's alone: core/push.send).
    return push.send("Super App", "Alerts are on. This is what one looks like.", url="/trip#more",
                     tag="test", endpoint=endpoint, person="partner" if access_core.is_partner() else None)


@app.post("/api/push/prefs")
def push_prefs(body: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """This phone's alert preferences; with `prefs`, change them first. The
    endpoint is in the body, not the URL: it is the phone's push address."""
    from core import push

    body = body if isinstance(body, dict) else {}
    endpoint = body.get("endpoint")
    if not isinstance(endpoint, str):
        return JSONResponse(status_code=400, content={"detail": "send the subscription's endpoint"})
    try:
        who = _push_person()
        prefs = (push.set_prefs(endpoint, body["prefs"], person=who) if isinstance(body.get("prefs"), dict)
                 else push.get_prefs(endpoint, person=who))
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"detail": str(exc)})
    if prefs is None:
        return JSONResponse(status_code=404, content={"detail": "this phone has not turned alerts on"})
    return {"prefs": prefs}


# ── Every model call, written down (core/ai_log.py) ──────────────────────────

@app.get("/api/ai-log")
def ai_log_view(limit: int = Query(default=100, ge=1, le=500)) -> Dict[str, Any]:
    """The last calls and a week's summary per feature, for /ai-log. What was
    asked and answered stays on the server: the screen shows only the
    feature, model, time, outcome and what each call cost. `days` is dollars
    per local day for a week, and `cap` the daily dollar ceiling
    (AI_DAILY_DOLLAR_CAP, core/budget.py; null when it is off)."""
    from core import ai_log
    from core import budget as corebudget

    return {"calls": ai_log.recent(limit), "summary": ai_log.summary(), "days": ai_log.daily(7),
            "cap": {"daily_usd": corebudget.daily_dollar_cap(), "spent_today_usd": ai_log.spent_today()}}


# ── Quick capture: one field for anything (server/capture.py) ─────────────────

def _capture_error(exc: Exception) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.get("/api/capture")
def capture_tray() -> Dict[str, Any]:
    """What is waiting: drafts not yet saved, and notes kept here."""
    from server import capture

    return {"items": capture.tray()}


@app.post("/api/capture")
def capture_new(body: Dict[str, Any] = Body(default={})) -> Any:
    """File a link, a sentence or a dictated note. Writes nothing but the
    draft: the preview comes back, and Save is a second request."""
    from core import budget
    from server import capture

    text = body.get("text") if isinstance(body, dict) else None
    if not isinstance(text, str):
        return JSONResponse(status_code=400, content={"detail": "send the capture as text"})
    try:
        return capture.create(text, within_budget=lambda key: budget.within_budget(key, feature="capture"))
    except capture.CaptureError as exc:
        return _capture_error(exc)


@app.post("/api/capture/image")
async def capture_image(photo: UploadFile = File(...), caption: str = Form("")) -> Any:
    """File a screenshot or a photo (a receipt, a poster) with Claude Haiku's
    vision. Keeps the draft, never the image. Refused to the partner like
    every /api/capture route (core/access.py PARTNER_RULES names none).

    `async` for `UploadFile.read`, one byte past the cap so the handler never
    holds more than that in memory; the model call runs in the thread pool.
    Starlette has already spooled the whole multipart body to the container's
    /tmp before this runs, so a huge upload still takes disk for the length of
    the request. Owner-only, so accepted (review Nov 20)."""
    from starlette.concurrency import run_in_threadpool

    from core import budget
    from server import capture

    try:
        data = await photo.read(capture.IMAGE_MAX_BYTES + 1)
    finally:
        await photo.close()
    try:
        return await run_in_threadpool(
            capture.create_from_image, data, caption,
            within_budget=lambda key: budget.within_budget(key, feature="capture"))
    except capture.CaptureError as exc:
        return _capture_error(exc)


@app.post("/api/capture/{capture_id}/save")
def capture_save(capture_id: str, request: Request, body: Dict[str, Any] = Body(default={})) -> Any:
    from server import capture

    body = body if isinstance(body, dict) else {}
    try:
        return capture.save(capture_id, str(body.get("kind") or ""),
                            body.get("fields") if isinstance(body.get("fields"), dict) else {}, request)
    except KeyError:
        return JSONResponse(status_code=404, content={"detail": "no such capture"})
    except capture.CaptureError as exc:
        return _capture_error(exc)


@app.post("/api/capture/{capture_id}/undo")
def capture_undo(capture_id: str) -> Any:
    from server import capture

    try:
        return capture.undo(capture_id)
    except KeyError:
        return JSONResponse(status_code=404, content={"detail": "no such capture"})
    except capture.CaptureError as exc:
        return _capture_error(exc)


@app.post("/api/capture/{capture_id}/discard")
def capture_discard(capture_id: str) -> Any:
    from server import capture

    try:
        capture.discard(capture_id)
    except KeyError:
        return JSONResponse(status_code=404, content={"detail": "no such capture"})
    return {"ok": True}


# ── One search, all four sections ────────────────────────────────────────────


SEARCH_SECTIONS = ("dining", "kitchen", "city", "career")


# Where a hit opens. A recipe opens itself (the Recipe Box takes ?open=);
# the rest open the tab that lists them, until each section can open one.
_HIT_HREF = {"dining": "/dining#admin", "kitchen": "/kitchen", "city": "/city", "career": "/career#history",
             "trip": "/trip#explore"}


def _meaning_is_local() -> bool:
    from server import meaning as by_meaning

    return by_meaning.is_local()


def _hit(section, title, subtitle="", kind="", href=""):
    return {"section": section, "title": title, "subtitle": subtitle, "kind": kind,
            "href": href or _HIT_HREF.get(section, "/" + section)}


@app.post("/api/search")
def search_route(body: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    """The words in the body, never the address: an address lands in the
    access log (`docker logs`) and in the phone's kept copies of GET answers,
    and a search for an employer or a salary would sit there (sweep, Nov 5).
    Money's search has worked this way from the start (apps/money/routes.py).

    Body: {"q": words, "limit": 1-50 per section (8), "meaning": bool (true)}."""
    body = body if isinstance(body, dict) else {}
    q = body.get("q", "")
    if not isinstance(q, str) or len(q) > 200:
        raise HTTPException(status_code=422, detail="q must be text, at most 200 characters")
    limit = body.get("limit", 8)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
        raise HTTPException(status_code=422, detail="limit must be a whole number from 1 to 50")
    return search_everything(q=q, limit=limit, meaning=body.get("meaning", True) is not False)


def _words_of(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9][a-z0-9'&.-]*", (text or "").casefold()) if len(w) >= 3}


def search_everything(q: str = "", limit: int = 8, meaning: bool = True) -> Dict[str, Any]:
    """Look for something across all four sections at once.

    The second endpoint no single section could have, and for the same reason
    as `/api/day`: none of them may import another, and this file is the only
    place that already holds all four. Four sections behind one hostname with
    no way to ask "where did I put that" is four apps sharing a nav bar.

    Deliberately dumb matching — a case-insensitive substring, per section, in
    the fields a person would actually have typed. Not full-text search: SQLite
    has FTS5 and it would mean a virtual table per section, kept in step by
    triggers, to improve a query over a few thousand rows that a human is
    waiting on for ten milliseconds.

    Every section is asked independently and a failure in one is reported as
    that section's failure rather than the search's — the same rule `/api/day`
    and `/healthz` follow. A broken recipe box must not be able to make a
    restaurant look absent, because "no results" is an answer people believe.
    """
    term = (q or "").strip()
    # The partner (2026-11-11) searches her sections: not Career, which is not
    # read for her and is not a key in her answer.
    partner = access_core.is_partner()
    results: Dict[str, Any] = {section: [] for section in SEARCH_SECTIONS if not (partner and section == "career")}
    errors: Dict[str, str] = {}
    if not term:
        return {"query": "", "results": results, "errors": {}, "total": 0}

    needle = term.lower()
    # `%` and `_` are LIKE wildcards, so a search for "100%" matched every row
    # and "_" matched every row with at least one character. Escaped rather
    # than stripped: someone searching for a literal percent sign should find
    # the one in the text, not silently search for nothing.
    like = "%{}%".format(
        term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_"))

    # ── dining: restaurants by name, neighborhood or cuisine ───────────────
    try:
        from sqlalchemy import or_, select

        from app.database import SessionLocal as DiningSession
        from app.models import Restaurant

        session = DiningSession()
        try:
            # A closed place is gone for planning (2026-11-03:
            # "Restaurants that are closed should not show in Date Night");
            # the Restaurants tab's "show closed" is where it can be found.
            rows = session.scalars(
                select(Restaurant).where(
                    Restaurant.closed.is_(False),
                    or_(Restaurant.name.ilike(like, escape="\\"),
                        Restaurant.neighborhood.ilike(like, escape="\\"),
                        Restaurant.cuisine.ilike(like, escape="\\"))
                ).order_by(Restaurant.name).limit(limit)
            ).all()
            results["dining"] = [
                _hit("dining", row.name,
                     " · ".join(x for x in (row.neighborhood, row.cuisine) if x),
                     "restaurant")
                for row in rows
            ]
        finally:
            session.close()
    except Exception as exc:                          # noqa: BLE001
        errors["dining"] = _section_error(exc)

    # ── kitchen: recipes by title, cuisine or protein ───────────────────────
    try:
        from sqlalchemy import or_, select

        from kitchen import deps as kitchen_deps
        from kitchen.db import Recipe

        with kitchen_deps.ensure_configured().connect() as conn:
            from sqlalchemy.orm import Session as _Session

            with _Session(bind=conn) as session:
                rows = session.scalars(
                    select(Recipe).where(
                        or_(Recipe.title.ilike(like, escape="\\"),
                            Recipe.cuisine.ilike(like, escape="\\"),
                            Recipe.protein.ilike(like, escape="\\"))
                    ).order_by(Recipe.title).limit(limit)
                ).all()
                results["kitchen"] = [
                    _hit("kitchen", row.title,
                         " · ".join(x for x in (row.category, row.cuisine, row.protein) if x),
                         "recipe", "/kitchen?open={}".format(row.id))
                    for row in rows
                ]
    except Exception as exc:                          # noqa: BLE001
        errors["kitchen"] = _section_error(exc)

    # ── city: events you saved ──────────────────────────────────────────────
    try:
        conn = city._saved_conn()
        if conn is not None:
            try:
                scope, scope_args = _saved_scope()           # hers, or his: never the other's
                rows = conn.execute(
                    "SELECT title, venue, event_date FROM saved_events "
                    "WHERE (title LIKE ? ESCAPE '\\' OR venue LIKE ? ESCAPE '\\')" + scope + " "
                    "ORDER BY event_date DESC LIMIT ?",
                    [like, like] + scope_args + [limit],
                ).fetchall()
                results["city"] = [
                    _hit("city", row[0],
                         " · ".join(x for x in (row[1], row[2]) if x),
                         "saved event")
                    for row in rows
                ]
            finally:
                conn.close()
    except Exception as exc:                          # noqa: BLE001
        errors["city"] = _section_error(exc)

    # ── career: what you actually did ───────────────────────────────────────
    career_words: set = set()
    if not partner:
        try:
            from apps.career import repo as career_repo

            found = []
            for role in (career_repo.profile().get("roles") or []):
                if role.get("archived"):
                    continue
                where = "{} — {}".format(role.get("company", ""),
                                         role.get("presented_as") or role.get("title", ""))
                # Employers and titles, word by word, so "Acme salary" is known as
                # Career's even when the phrase matches nothing (meaning, below).
                career_words |= _words_of(" ".join(str(role.get(k) or "") for k in
                                                   ("company", "title", "presented_as")))
                if needle in where.lower():
                    found.append(_hit("career", where,
                                      " ".join(x for x in (role.get("started_on"),
                                                           role.get("ended_on") or "now") if x),
                                      "role"))
                for achievement in (role.get("achievements") or []):
                    if achievement.get("archived"):
                        continue
                    body = achievement.get("body") or ""
                    if needle in body.lower():
                        found.append(_hit("career", body[:120], where, "achievement"))
            results["career"] = found[:limit]
        except Exception as exc:                          # noqa: BLE001
            errors["career"] = _section_error(exc)

    # ── trip: places by name, area or a friend's words; stops by name ───────
    # 875 places is exactly the list "where did I see that taquería" is asked
    # of. A friend's note counts: "the one Blake called a gem" is how it is
    # remembered. The snapshot is read directly — plan.build is more than a
    # search needs — and the page's own JSON is small enough to scan.
    try:
        import json as _json

        from datetime import date as date_type

        from apps.trip import db as trip_db
        from apps.trip import trips as trip_trips

        found = []
        conn = trip_db.connect()
        try:
            rows = conn.execute(
                "SELECT source, props, trip_id FROM pages WHERE source IN ('places', 'itinerary') ORDER BY source DESC"
            ).fetchall()
            ranked = trip_trips.order(conn, date_type.today())
            visible = {t["id"] for t in trip_trips.listing(date_type.today(), conn)["trips"]}
        finally:
            conn.close()
        # Every trip is searchable (where did I see that taquería is asked of a trip long over),
        # the current one first, then the ones to come, then past ones: the limit then cuts the past
        # first. With more than one trip in the results a hit says which it is from.
        rank = {t["id"]: i for i, t in enumerate(ranked)}
        rows = [r for r in rows if r["trip_id"] in visible]   # a trip the viewer may not see is not searched
        trip_name = {t["id"]: t["name"] for t in ranked}
        rows = sorted(rows, key=lambda r: (r["source"] != "places", rank.get(r["trip_id"], len(rank))))
        several = len({r["trip_id"] for r in rows}) > 1

        def opens(trip_id, fragment):
            # A hit opens its own trip once there is more than one (a past trip's place is not in the current trip's explorer).
            return "/trip{}#{}".format("?trip=" + trip_id if several and trip_id else "", fragment)

        for row in rows:
            props = _json.loads(row["props"])
            tag = trip_name.get(row["trip_id"]) if several else None
            if row["source"] == "places":
                name = props.get("Name") or ""
                own = " · ".join(x for x in (props.get("Type"), props.get("Neighborhood") or props.get("Zone")) if x)
                said = " ".join(props.get(k) or "" for k in (*trip_rating.friends(), "Notes"))
                # The trip's name labels a hit; it is not something the place says, or searching for a trip's name
                # (or its city) would return every one of that trip's places.
                if needle in name.lower() or needle in own.lower() or needle in said.lower():
                    found.append(_hit("trip", name, " · ".join(x for x in (tag, own) if x), "place", opens(row["trip_id"], "explore")))
            else:
                name = props.get("Stop") or ""
                when = " · ".join(x for x in (tag, props.get("Day"), props.get("Time")) if x)
                if needle in name.lower() or needle in (props.get("Notes") or "").lower():
                    found.append(_hit("trip", name, when, "stop", opens(row["trip_id"], "plan")))
            if len(found) >= limit:
                break
        results["trip"] = found[:limit]
    except Exception as exc:                          # noqa: BLE001
        errors["trip"] = _section_error(exc)

    # ── by meaning: the nearest things the words did not find (4.12) ────────
    # Through the on-server embedder when it is set (personal fields and
    # Career included), else free Gemini on public fields (server/meaning.py).
    # Added after the word matches, marked `how: "meaning"`; a failure is a
    # note, never an error, because the word matches above still stand.
    meaning_note = {"ok": True, "note": ""}
    # Never send Career's words to the free embedder (CLAUDE.md: personal data
    # never goes to a free-tier model); Gemini's index holds no Career, so such
    # a query has nothing to find there anyway. Unknown counts as Career: if
    # Career couldn't be read, the words aren't sent either. The on-server
    # embedder sends nothing anywhere, so it is asked every query.
    touches_career = bool(results.get("career")) or "career" in errors or bool(_words_of(term) & career_words)
    if meaning and partner:
        # The index holds his saved events, his notes and his Career: never
        # read for her, so what she finds is by words, in her own sections.
        meaning = False
        meaning_note = {"ok": True, "note": "Searched by words only."}
    elif meaning and touches_career and not _meaning_is_local():
        meaning = False
        meaning_note = {"ok": True, "note": "Not searched by meaning: these words touch Career, "
                                            "which never goes to a free model."}
    if meaning:
        from server import meaning as by_meaning

        found = by_meaning.nearest(term, limit=limit)
        meaning_note = {"ok": found["ok"], "note": found["note"]}
        for section, hits in found["hits"].items():
            for hit in hits:   # opens where a word match in its section does
                hit.setdefault("href", _HIT_HREF.get(section, "/" + section))
        results = by_meaning.merge(results, found["hits"], limit=3)

    return {
        "query": term,
        "results": results,
        "errors": errors,
        "meaning": meaning_note,
        "total": sum(len(v) for v in results.values()),
    }


# ── The frontend ─────────────────────────────────────────────────────────────
#
# Mounted last so every route above wins the match.

# How long a browser may keep each kind of file.
#
# Vite gives every asset a content hash, so `index-BrVHG5IC.js` is immutable by
# construction: the name changes when the bytes do. A year is the conventional
# maximum and `immutable` tells the browser not to even revalidate.
#
# The shell is the opposite and this is the part that bites. It carries no hash
# — it *is* the thing that names the hashed bundle — and it was served with an
# ETag and no `Cache-Control` at all. A browser with no explicit directive is
# free to invent a freshness lifetime, so after a pull and a rebuild it can keep
# serving yesterday's index.html, which points at yesterday's bundle, and the
# whole deploy looks like it did not arrive. That happened here during testing:
# the file on disk had the new code, the server was serving it, and the page did
# not have it.
#
# `no-cache` does not mean "do not store" — it means "revalidate before using",
# which with the ETag already present is one cheap conditional request.
IMMUTABLE = "public, max-age=31536000, immutable"
ALWAYS_REVALIDATE = "no-cache"


class _HashedAssets(StaticFiles):
    """StaticFiles that marks its content-hashed output as immutable."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = IMMUTABLE
        return response


def _static_file(root: str, path: str) -> Optional[str]:
    """The file `path` names inside `root`, or None. Containment is by path
    component (`commonpath`), not by string prefix: `startswith` also accepted
    `web/dist-demo/...` beside `web/dist` (review Nov 15, server-deploy F12)."""
    if not path:
        return None
    base = os.path.realpath(root)
    candidate = os.path.realpath(os.path.join(base, path))
    try:
        inside = os.path.commonpath([candidate, base]) == base
    except ValueError:
        return None
    return candidate if inside and candidate != base and os.path.isfile(candidate) else None


if os.path.isdir(STATIC_DIR):
    _assets = os.path.join(STATIC_DIR, "assets")
    if os.path.isdir(_assets):
        app.mount("/assets", _HashedAssets(directory=_assets), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        """Serve a real file if there is one; otherwise the shell.

        `/dining`, `/kitchen` and `/city` are client-side routes with no file
        behind them, so a reload on any of them has to return index.html rather
        than 404. `StaticFiles(html=True)` handles `/` and nothing deeper.
        """
        # An unmatched API path is a 404, not the shell. This catch-all sits
        # after every router, so without the check a typo'd or withdrawn
        # endpoint answers 200 with index.html — and the caller, expecting JSON,
        # fails on `<!doctype` with an error naming neither the path nor the
        # status. Worth being strict about: it turns a wrong URL into a clear
        # 404 instead of a parse error three layers away.
        if path.startswith(("api/", "auth/")):
            return JSONResponse(
                {"error": "not found", "path": "/" + path},
                status_code=404,
            )

        candidate = _static_file(STATIC_DIR, path)   # no ../ escaping the directory
        if candidate is not None:
            # A file that is not under /assets has no content hash — favicons,
            # manifests, anything dropped into web/public — so it revalidates
            # like the shell rather than being pinned for a year.
            return FileResponse(candidate, headers={"Cache-Control": ALWAYS_REVALIDATE})
        return FileResponse(
            os.path.join(STATIC_DIR, "index.html"),
            headers={"Cache-Control": ALWAYS_REVALIDATE},
        )

else:

    @app.get("/", include_in_schema=False)
    def no_frontend() -> JSONResponse:
        return JSONResponse(
            {
                "error": "no frontend build",
                "hint": "Run `npm run build` in web/, or set STATIC_DIR.",
                "looked_in": STATIC_DIR,
            },
            status_code=503,
        )
