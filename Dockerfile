# The super app: three sections, one container.
#
# The only Dockerfile. The three per-app ones were deleted once this had run in
# production, the same way kitchen's Express server was — so there is nothing to
# fall back to but git history.
#
# Build context is the repo root, because this image ships everything.

# ── the frontend ─────────────────────────────────────────────────────────────
# Both base images are pinned by digest (Nov 20 review): a floating tag let a rebuild
# keep whatever patch the server last pulled, or take a new one untested. Dependabot's
# docker entry moves the tag and the digest together.
FROM node:26.15.1-bookworm-slim@sha256:91800df00693b328158b9ed5ed77eb28d63afdba500fed37789eed57dc17e214 AS web-build
WORKDIR /build

# kitchen's section imports validate.js and matcher.js from apps/kitchen/lib via
# the @kitchen-lib alias, so that path has to exist at build time too. One copy,
# deliberately: the Python parity suite compares against that exact file.
COPY apps/kitchen/lib/ ./apps/kitchen/lib/
COPY web/package*.json ./web/
RUN cd web && npm ci
COPY web/ ./web/
RUN cd web && npm run build


# ── SQLite ───────────────────────────────────────────────────────────────────
# Debian's is 3.46.1, and every version up to 3.51.2 can, rarely, corrupt a WAL database when two
# connections write or checkpoint at the same instant (https://www.sqlite.org/wal.html#walresetbug).
# Six sections and their jobs share these files in one process. Built here with Debian's own options,
# less UPDATE/DELETE LIMIT, which this form of the source cannot have. To move it: the zip on
# https://www.sqlite.org/download.html, and check sqlite3.c against the SHA3-256 on changes.html.
FROM python:3.15.3-slim@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a AS sqlite-build
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates gcc libc6-dev \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /src
RUN curl -fsSL --retry 3 -o sqlite.zip https://www.sqlite.org/2026/sqlite-amalgamation-3530400.zip \
 && echo "1e71ddf93849c6a6ecf58b827c0692073d2dd7ee40196158068f7b29f422e87d  sqlite.zip" | sha256sum -c - \
 && python -m zipfile -e sqlite.zip . \
 && lib="/out/usr/local/lib/$(gcc -dumpmachine)" && mkdir -p "$lib" \
 && gcc -O2 -fPIC -shared -Wl,-soname,libsqlite3.so.0 -o "$lib/libsqlite3.so.0" sqlite-amalgamation-*/sqlite3.c \
      -DSQLITE_THREADSAFE=1 -DSQLITE_SECURE_DELETE -DSQLITE_USE_URI -DSQLITE_SOUNDEX -DHAVE_ISNAN \
      -DSQLITE_ENABLE_COLUMN_METADATA -DSQLITE_ENABLE_DBPAGE_VTAB -DSQLITE_ENABLE_DBSTAT_VTAB \
      -DSQLITE_ENABLE_FTS3 -DSQLITE_ENABLE_FTS3_PARENTHESIS -DSQLITE_ENABLE_FTS3_TOKENIZER \
      -DSQLITE_ENABLE_FTS4 -DSQLITE_ENABLE_FTS5 -DSQLITE_ENABLE_LOAD_EXTENSION -DSQLITE_ENABLE_MATH_FUNCTIONS \
      -DSQLITE_ENABLE_PREUPDATE_HOOK -DSQLITE_ENABLE_RTREE -DSQLITE_ENABLE_SESSION -DSQLITE_ENABLE_STMTVTAB \
      -DSQLITE_ENABLE_UNLOCK_NOTIFY -DSQLITE_ALLOW_ROWID_IN_VIEW -DSQLITE_LIKE_DOESNT_MATCH_BLOBS \
      -DSQLITE_MAX_SCHEMA_RETRY=25 -DSQLITE_MAX_VARIABLE_NUMBER=250000 -DSQLITE_MAX_DEFAULT_PAGE_SIZE=32768 \
      -lm -lpthread -ldl


# ── the server ───────────────────────────────────────────────────────────────
FROM python:3.15.3-slim@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a AS server
WORKDIR /app

# gosu drops from root to PUID:PGID after the entrypoint fixes volume ownership.
# curl is for the healthcheck; the slim image has neither.
#
# The libcairo/libpango/gdk-pixbuf set is WeasyPrint's, and it is the reason
# career renders a PDF in the image and skips that test on a laptop. They are
# runtime bindings, not build tools, so they cannot be dropped after pip.
RUN apt-get update \
 && apt-get install -y --no-install-recommends gosu curl tzdata \
      libcairo2 libpango-1.0-0 libpangoft2-1.0-0 libgdk-pixbuf-2.0-0 \
      libffi8 shared-mime-info fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/*

# The container runs as an arbitrary uid (Unraid's 99:100) which owns no home
# directory, so point HOME somewhere writable before anything looks for a cache.
ENV HOME=/home/app \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1
# /usr/local/lib/<machine> comes before Debian's own directory in the loader's order. Checked here, so a
# base image that changes that order stops the build instead of quietly running the old library.
COPY --from=sqlite-build /out/ /
RUN ldconfig && python -c "import sqlite3; assert sqlite3.sqlite_version == '3.53.4', sqlite3.sqlite_version"

# Made here, empty, for the entrypoint to chown to PUID:PGID at boot: it named
# /home/app in its chown, but nothing created it, so HOME did not exist.
RUN mkdir -p /home/app

# The lockfile, not the five range files: every package pinned, with hashes,
# resolved for this platform (Linux x86_64, Python 3.15) by
# scripts/lock-requirements.sh. Installing the ranges re-resolved on every
# rebuild, so the image ran versions no gate had tested (FastAPI 0.162 here
# while the Mac gate tested 0.128). `--require-hashes` refuses any package
# the lock does not pin with a hash. A dependency added to a requirements file
# is not installed until the lock is regenerated, and tests/test_lockfile.py
# fails until it is.
COPY requirements.lock ./requirements.lock
RUN pip install --no-cache-dir --require-hashes -r requirements.lock

# The shared layer and the three sections. WORKDIR is /app and PYTHONPATH names
# each app directory, so `from core import access`, `import app.main`,
# `import kitchen.main` and `import city` all resolve without an install step.
COPY core/ ./core/
COPY server/ ./server/
COPY apps/dining/app/ ./apps/dining/app/
# At ./scripts/, not ./apps/dining/scripts/, and the path is the point: the
# "no Google token yet" message tells you to run `scripts/authorize.py`, and
# WORKDIR is /app. Copying it anywhere else ships the file and leaves the
# instruction wrong. dining's own image puts it here too.
COPY apps/dining/scripts/ ./scripts/
COPY apps/kitchen/kitchen/ ./apps/kitchen/kitchen/
COPY apps/kitchen/lib/ ./apps/kitchen/lib/
COPY apps/city/city.py apps/city/access_gate.py apps/city/backups.py \
     apps/city/sources_registry.py apps/city/notion_snapshot.py apps/city/follows.py apps/city/venue_geo.py \
     apps/city/boroughs.py apps/city/event_facts.py apps/city/ranking.py ./apps/city/
# Named files rather than the directory, like city above, so that tests and any
# local career.db stay out of the image. Safe to list by hand only because
# test_every_module_the_app_imports_is_copied fails the moment a new module is
# imported and not named here — it is the guard that makes this style workable.
COPY apps/career/__init__.py apps/career/backups.py apps/career/db.py \
     apps/career/importer.py apps/career/repo.py apps/career/routes.py \
     apps/career/coach.py apps/career/render.py apps/career/tailor.py \
     apps/career/sources.py apps/career/verify.py apps/career/writer.py \
     apps/career/diff.py apps/career/files.py apps/career/notion_sync.py ./apps/career/
# trip has no requirements of its own: httpx and FastAPI are already core's.
COPY apps/trip/__init__.py apps/trip/db.py apps/trip/notion.py apps/trip/sync.py \
     apps/trip/plan.py apps/trip/hours.py apps/trip/booking.py apps/trip/routes.py \
     apps/trip/research.py apps/trip/backups.py apps/trip/digest.py \
     apps/trip/jobs.py apps/trip/reminders.py apps/trip/nearby.py apps/trip/when.py \
     apps/trip/calendar_sync.py apps/trip/edits.py apps/trip/rating.py \
     apps/trip/guide.py apps/trip/body.py apps/trip/alerts.py apps/trip/outside.py \
     apps/trip/checks.py apps/trip/stay.py apps/trip/menu.py apps/trip/gist.py \
     apps/trip/scope.py apps/trip/config.py apps/trip/trips.py apps/trip/discovery.py \
     apps/trip/template.py apps/trip/creation.py apps/trip/geocode.py apps/trip/country.py \
     apps/trip/bookings.py apps/trip/flights.py apps/trip/transit.py apps/trip/airports.py ./apps/trip/
# money has no requirements of its own either: httpx, and `cryptography` for
# the token vault, are already core's (PyJWT[crypto]); `webauthn`, for Face ID
# (passkeys.py), is in the repo-root requirements.txt with them.
COPY apps/money/__init__.py apps/money/db.py apps/money/vault.py apps/money/plaid.py \
     apps/money/categories.py apps/money/store.py apps/money/sorting.py apps/money/sync.py \
     apps/money/recurring.py apps/money/safe.py apps/money/privacy.py apps/money/signals.py \
     apps/money/views.py apps/money/routes.py apps/money/jobs.py apps/money/backups.py \
     apps/money/passkeys.py apps/money/probe.py apps/money/insights.py apps/money/coinbase.py apps/money/agent.py \
     apps/money/batch.py apps/money/market.py apps/money/portfolio.py apps/money/names.py \
     apps/money/splits.py apps/money/tags.py apps/money/merges.py apps/money/debts.py apps/money/staking.py \
     apps/money/left.py apps/money/goals.py apps/money/changes.py apps/money/shops.py apps/money/rent.py \
     apps/money/work.py apps/money/who.py apps/money/taxes.py apps/money/relink.py apps/money/freshness.py \
     apps/money/checkin.py \
     ./apps/money/

# Read at runtime, not just at build: kitchen applies these .sql steps and seeds
# a first boot from recipes.json, and career applies its own .sql steps the
# same way through core/migrate.py.
COPY apps/kitchen/migrations/ ./apps/kitchen/migrations/
COPY apps/kitchen/seed/ ./apps/kitchen/seed/
COPY apps/career/migrations/ ./apps/career/migrations/
COPY apps/trip/migrations/ ./apps/trip/migrations/
COPY apps/money/migrations/ ./apps/money/migrations/

COPY --from=web-build /build/web/dist ./web/dist/

ENV PYTHONPATH=/app:/app/apps/dining:/app/apps/kitchen:/app/apps/city \
    STATIC_DIR=/app/web/dist \
    PORT=8080

# Separate on purpose, and the app refuses to start if they collide. Both apps
# read DB_PATH, and both define a `schema_migrations` table with incompatible
# schemas — one variable for both means whichever migrates first wins and the
# other breaks on its first insert.
ENV DINING_DB_PATH=/data/dining/tracker.db \
    KITCHEN_DB_PATH=/data/kitchen/recipes.db \
    CAREER_DB_PATH=/data/career/career.db \
    TRIP_DB_PATH=/data/trip/trip.db \
    MONEY_DB_PATH=/data/money/money.db \
    CAREER_IMPORT_PATH=/data/career-import.json \
    TOKEN_PATH=/data/dining/token.json \
    DIGEST_DIR=/data/city/digests \
    BACKUP_DIR=/data/backups \
    CACHE_DIR=/data/cache \
    SCHEDULES_DB_PATH=/data/schedules.db \
    PUSH_DB_PATH=/data/push.db \
    MIRROR_DB_PATH=/data/mirror.db

# Defaults for a bare `docker run`; compose passes the real values.
ENV PUID=99
ENV PGID=100

VOLUME ["/data"]
EXPOSE 8080

# /livez, not /healthz: whether the process is up and serving, not whether
# every section's database answers. autoheal restarts on this, and one broken
# section must not restart the other five (see /livez in server/main.py).
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8080/livez || exit 1

COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod +x /usr/local/bin/docker-entrypoint.sh

# The commit this image was built from, for /livez. In the image rather than the
# container's settings, so going back to super-app:previous reports that one's own.
# Down here because it changes with every commit: nothing below it is worth caching.
ARG GIT_COMMIT=""
ENV GIT_COMMIT=${GIT_COMMIT}

# No USER here on purpose: the container starts as root so the entrypoint can
# chown the bind-mounted /data before dropping to PUID:PGID.
ENTRYPOINT ["docker-entrypoint.sh"]

# One worker. The LLM budget window, city's search cache and its 6MB Dice sitemap
# all live in process memory — a second worker would keep its own copy of each,
# which is the double-spend this merge exists to fix, reintroduced by the server.
# 5 s, under Docker's 10 s to a kill: an open phone holds /api/events for ever, so
# waiting 30 for it meant the app was killed before its own shutdown code ran.
CMD ["uvicorn", "server.main:app", \
     "--host", "0.0.0.0", \
     "--port", "8080", \
     "--workers", "1", \
     "--timeout-graceful-shutdown", "5", \
     "--no-server-header"]
