#!/bin/bash
# Did what I just changed actually arrive? Run after every pull and up -d.
#
#     bash scripts/verify-deploy.sh
#
# Every check here exists because something got through. Five failures in one
# session shared a shape: a change was reported live when it had never reached
# the process running it, and each looked like the change not *working* rather
# than not *arriving*, which sends you downstream to debug something that is
# fine. Local tests cannot catch any of them — they all live in the gap between
# the repo and the container.
#
# No value is ever printed. Comparison is by length and hash, so a wrong or
# stale secret is visible without being shown.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
CONTAINER="${CONTAINER:-super-app}"
FAIL=0

say()  { printf "  %-6s %-34s %s\n" "$1" "$2" "${3:-}"; }
bad()  { FAIL=1; say "FAIL" "$@"; }
warn() { say "warn" "$@"; }

# The last commit touching the given paths, as a UTC stamp (YYYY-MM-DDTHH:MM:SS).
# Git's %cI is the committer's local time; cutting it to 19 characters dropped the
# zone and compared 15:00 UTC with 12:00 EST (17:00 UTC) as strings, so an image up
# to five hours older than the code passed (review Nov 15, server-deploy F3).
commit_utc() { TZ=UTC0 git log -1 --date=format-local:%Y-%m-%dT%H:%M:%S --format=%cd -- "$@" 2>/dev/null; }
# Any ISO-8601 time (fraction and zone optional) as a UTC stamp, or nothing.
# Docker's `.Created` is *not* always UTC: Unraid 7.3's Docker reports local time
# with an offset (2026-11-19T15:52:29.73-05:00). Cut to 19 characters that read as
# 15:52Z against code committed at 18:49Z, and a fresh build was a FAIL saying
# "rebuild" (Nov 19). Git parses the time, so this is the same on the server's GNU
# date and the Mac's BSD date; it needs to run inside the repository, as this does.
utc_stamp() {
    local e
    # Git reads an empty date as "now", which would make a missing image look fresh.
    [ -n "$1" ] || return 0
    e=$(git rev-parse --since="$(printf '%s' "$1" | sed -E 's/\.[0-9]+//')" 2>/dev/null | sed 's/^--max-age=//')
    [ -n "$e" ] && [ "$e" != 0 ] || return 0
    date -u -d "@$e" +%Y-%m-%dT%H:%M:%S 2>/dev/null || date -u -r "$e" +%Y-%m-%dT%H:%M:%S
}
# True when an image built at $1 (UTC) predates code committed at $2 (UTC).
image_predates() { [ -n "$2" ] && [[ "$1" < "$2" ]]; }
# One /healthz body: ok, or a FAIL naming the sections that failed.
healthz_verdict() {
    case "$1" in
        *'"status": "degraded"'*|*'"ok": false'*)
            bad "healthz" "degraded: $(printf '%s' "$1" | sed -n 's/.*"failed": \(\[[^]]*\]\).*/\1/p')"
            say "" "" "$1" ;;
        *) say "ok" "healthz" "$1" ;;
    esac
}

echo
echo "── Code ─────────────────────────────────────────────────────────────"

if ! git rev-parse --git-dir >/dev/null 2>&1; then
    say "-" "git" "not a repository; skipping"
else
    # A failed fetch leaves @{upstream} where the last good fetch put it, so the
    # comparison below would blame the checkout ("ahead 7 — git pull") for what is
    # really a stale remote ref. Say so, with git's own words (Nov 19: git 2.56
    # dropped the token in the remote URL after a redirect and every fetch failed).
    if ! FETCH_ERR=$(git fetch --quiet origin 2>&1); then
        warn "git fetch origin" "failed, so origin below is the last fetch: $(printf '%s' "$FETCH_ERR" | grep -m1 fatal | cut -c1-80)"
    fi
    LOCAL=$(git rev-parse HEAD 2>/dev/null)
    REMOTE=$(git rev-parse '@{upstream}' 2>/dev/null || echo "")
    if [ -z "$REMOTE" ]; then
        say "-" "upstream" "no tracking branch"
    elif [ "$LOCAL" = "$REMOTE" ]; then
        say "ok" "HEAD matches origin" "${LOCAL:0:8}"
    else
        BEHIND=$(git rev-list --count HEAD.."@{upstream}" 2>/dev/null || echo "?")
        AHEAD=$(git rev-list --count "@{upstream}"..HEAD 2>/dev/null || echo "?")
        bad "HEAD differs from origin" "behind $BEHIND, ahead $AHEAD — git pull"
    fi
fi

# The image can be older than the checkout: a pull that touches Python needs a
# rebuild, and `up -d` alone will happily keep running the previous image.
if docker inspect "$CONTAINER" >/dev/null 2>&1; then
    IMAGE_AT=$(utc_stamp "$(docker inspect -f '{{.Created}}' "$(docker inspect -f '{{.Image}}' "$CONTAINER")" 2>/dev/null)")
    # **Only files that actually ship.** `'*.py'` on its own matched every Python
    # file in the repo, so a commit touching nothing but
    # server/tests/test_merged.py demanded a rebuild for a file the image has
    # never contained — and the advice came with a FAIL and "Something did not
    # arrive", which is a strong claim to make about a test.
    #
    # The image holds no tests (.dockerignore) and none of the repo-root scripts/. That is not an assumption:
    # test_merged.py's own guard walks every module the app imports and fails if
    # the Dockerfile does not copy it, and deliberately skips tests/ and
    # scripts/. Excluding them here agrees with the image instead of guessing.
    # Everything the image actually COPYs in, so "the code changed and the image
    # did not" is caught for the whole app rather than for Python.
    #
    # It was `*.py Dockerfile requirements.txt` — three holes, all of them in
    # the half of the app that changes most often. The frontend is compiled into
    # `web/dist` inside the image and was not listed at all, so a pull carrying
    # only frontend work, deployed with `up -d` and no `--build`, served the old
    # bundle while this script reported "ok". That is exactly the class of
    # failure this check exists to close, and it had a hole shaped like the
    # majority of commits.
    #
    # The other two: `apps/kitchen/lib/` ships as JavaScript and was uncovered,
    # and `*/scripts/*` was *excluded* while the Dockerfile ships
    # `apps/dining/scripts/`. Only the repo-root `scripts/` is dev tooling.
    #
    # `server/tests/test_merged.py` derives this list from the Dockerfile and
    # fails if a new COPY is not covered, because a hand-kept list of what ships
    # is how this one went stale.
    #
    # The requirements.txt files are not here: they hold ranges for
    # scripts/lock-requirements.sh, and the image installs only requirements.lock.
    # Listing them flagged "rebuild" after a Dependabot bump that left the image
    # byte-for-byte the same (Dec 7, 2026).
    SHIPPED=('*.py' '*.sql' Dockerfile docker-entrypoint.sh
             'requirements.lock'
             'web/' 'server/' 'apps/kitchen/lib/' 'apps/kitchen/seed/'
             ':(exclude)scripts/*'
             ':(exclude)tests/*' ':(exclude)*/tests/*' ':(exclude)*/pytests/*'
             ':(exclude,glob)web/**/*.test.js' ':(exclude,glob)web/**/*.test.jsx'
             ':(exclude)web/scripts/*')
    LAST_PY=$(commit_utc "${SHIPPED[@]}")
    say "ok" "image built" "${IMAGE_AT}Z"
    if image_predates "$IMAGE_AT" "$LAST_PY"; then
        # Name the commit. A false positive here is indistinguishable from a real
        # one otherwise, and this check has produced both.
        WHICH=$(git log -1 --format='%h %s' -- "${SHIPPED[@]}" 2>/dev/null | cut -c1-44)
        bad "image predates code" "$WHICH (${LAST_PY}Z) — rebuild"
    fi
    # The embedder is its own image, built from embedder/ alone, and nothing
    # above looks there: the `Dockerfile` pathspec matches the root file only,
    # so a changed embedder/Dockerfile deployed without --build passed, and the
    # probe further down checks that it answers, not which build it is
    # (review Nov 20, L4).
    #
    # It asks for the build, not the date. Dating the image against the last
    # commit to embedder/ FAILed for good after an edit to a comment there: every
    # layer is cached, so --build gives the same image with the same date
    # (second review Nov 20, #5). Now: the llama.cpp build the running server
    # reports (`/props` build_info, asked inside the container, so no network
    # beyond it), or failing that the image's version label, against the
    # Dockerfile's `server-bNNNNN` tag; and each LLAMA_ARG_* the Dockerfile sets
    # against the image's own environment. Neither moves on a comment.
    EMBEDDER=super-app-embedder
    if docker inspect "$EMBEDDER" >/dev/null 2>&1; then
        EMBED_IMAGE=$(docker inspect -f '{{.Image}}' "$EMBEDDER" 2>/dev/null)
        WANT_BUILD=$(sed -nE 's/^FROM [^ ]*:server-(b[0-9]+).*/\1/p' embedder/Dockerfile 2>/dev/null | head -1)
        HAVE_BUILD=$(docker exec "$EMBEDDER" curl -s --max-time 5 http://127.0.0.1:8080/props 2>/dev/null \
            | sed -nE 's/.*"build_info": *"(b[0-9]+)[^"]*".*/\1/p' | head -1)
        if [ -z "$HAVE_BUILD" ]; then
            HAVE_BUILD=$(docker inspect -f '{{index .Config.Labels "org.opencontainers.image.version"}}' \
                "$EMBED_IMAGE" 2>/dev/null | grep -oE 'b[0-9]+' | head -1)
        fi
        IMAGE_ENV=$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$EMBED_IMAGE" 2>/dev/null)
        UNSET=""
        for pair in $(grep -vE '^[[:space:]]*#' embedder/Dockerfile 2>/dev/null | grep -oE 'LLAMA_ARG_[A-Z_]+=[^ \\]+'); do
            printf '%s\n' "$IMAGE_ENV" | grep -qxF "$pair" || UNSET="$UNSET ${pair%%=*}"
        done
        if [ -z "$WANT_BUILD" ]; then
            warn "embedder build" "no server-bNNNNN tag on embedder/Dockerfile's FROM line"
        elif [ -z "$HAVE_BUILD" ]; then
            warn "embedder build" "not readable (/props or the image label); Dockerfile pins $WANT_BUILD"
        elif [ "$HAVE_BUILD" != "$WANT_BUILD" ]; then
            bad "embedder build" "running $HAVE_BUILD, embedder/Dockerfile pins $WANT_BUILD — rebuild it (--build embedder)"
        fi
        if [ -n "$UNSET" ]; then
            bad "embedder settings" "the image's differ from embedder/Dockerfile:$UNSET — rebuild it (--build embedder)"
        fi
        if [ -n "$WANT_BUILD" ] && [ "$HAVE_BUILD" = "$WANT_BUILD" ] && [ -z "$UNSET" ]; then
            say "ok" "embedder build" "$HAVE_BUILD, settings as embedder/Dockerfile"
        fi
    fi
else
    bad "container" "$CONTAINER is not running"
    echo; exit 1
fi

echo
echo "── Settings: .env on disk vs the running container ──────────────────"
echo "   (no values printed — compared by length and hash)"
echo

# This is the check that would have caught three separate bugs: a variable
# compose never forwards, a variable changed in .env after the container was
# created, and a variable documented but never wired.
# Every secret is in this file, so: readable by root alone (mktemp makes it
# 0600), and removed on any exit, Ctrl-C included, not only at the end (sweep,
# Nov 5: an interrupted run used to leave it in /tmp).
ENV_DUMP=$(mktemp /tmp/verify_container_env.XXXXXX)
trap 'rm -f "$ENV_DUMP"' EXIT INT TERM
docker exec "$CONTAINER" printenv > "$ENV_DUMP" 2>/dev/null

DRIFT=0
while IFS= read -r line; do
    case "$line" in ''|'#'*) continue ;; esac
    case "$line" in *=*) ;; *) continue ;; esac
    RAW_NAME="${line%%=*}"
    # A variable name cannot contain whitespace, so strip it rather than
    # carrying it into the lookups below.
    #
    # This was a real and dangerous failure. Uncommenting a line in nano leaves
    # `# FOO=bar` as ` FOO=bar` — the hash goes, the space stays. Compose
    # tolerates that and the app got the value, but this loop read the name as
    # " ENABLED_BOROUGHS", failed to find it in the container's environment,
    # failed to find it in the source, and concluded:
    #
    #     FAIL  ENABLED_BOROUGHS  nothing reads this any more, delete it
    #
    # for the single setting that decides which boroughs city searches. Taking
    # that advice would have silently switched Manhattan back off, while
    # /healthz two lines below reported "boroughs": 2. A checker that confidently
    # recommends deleting a live setting is worse than no checker.
    NAME="$(printf '%s' "$RAW_NAME" | tr -d '[:space:]')"
    DISK="${line#*=}"
    if [ "$NAME" != "$RAW_NAME" ]; then
        warn "$NAME" "the .env line has stray whitespace around the name — harmless here, tidy it"
    fi
    # Host-side only: consumed by compose itself, never handed to the process.
    case "$NAME" in BIND_ADDR|HOST_PORT|PUID|PGID) continue ;; esac
    [ -z "$DISK" ] && continue

    CONT=$(grep -m1 "^${NAME}=" "$ENV_DUMP" 2>/dev/null || true)
    CONT="${CONT#*=}"

    if [ -z "$CONT" ]; then
        # Two very different problems look identical here. A live setting that
        # compose forgot needs wiring; a variable nothing reads any more is
        # just residue in .env, and telling someone to wire it up sends them to
        # add a compose line for a provider that no longer exists. The repo is
        # right here, so ask it which this is.
        if grep -rqE "[\"']${NAME}[\"']" --include="*.py" core apps server 2>/dev/null; then
            bad "$NAME" "read by the app but ABSENT in container — compose does not forward it"
        else
            bad "$NAME" "nothing reads this any more — stale line, delete it from .env"
        fi
        DRIFT=1
    elif [ "$DISK" != "$CONT" ]; then
        DH=$(printf '%s' "$DISK" | shasum | cut -c1-8)
        CH=$(printf '%s' "$CONT" | shasum | cut -c1-8)
        bad "$NAME" "differs — disk $DH/${#DISK}ch, container $CH/${#CONT}ch: up -d"
        DRIFT=1
    fi
done < .env
rm -f "$ENV_DUMP"

[ "$DRIFT" = "0" ] && say "ok" "every .env setting" "present and current in the container"

# Is the gate enforcing, and who may sign in besides the owner? Counts and a word only: no address is printed.
# The app refuses to start with a partner address set while shadow mode is on, so a deploy that got
# this wrong shows as a crash loop below; this says why before you read the logs (second review, R2-8).
access_state() {
    local partners="$1" shadow wrong=0 mapped="${3:-mapped}"
    shadow=$(printf '%s' "$2" | tr '[:upper:]' '[:lower:]')
    case "$shadow" in
        1|true|yes|on)
            say "warn" "access gate" "SHADOW: observing only, nothing is refused"
            if [ "${partners:-0}" -gt 0 ] 2>/dev/null; then
                wrong=1
                bad "partner access" "$partners partner address(es) set while shadow mode is on: the app will not start; set ACCESS_SHADOW_MODE=false"
            fi
            ;;
        *)
            say "ok" "access gate" "ENFORCING"
            ;;
    esac
    if [ "${partners:-0}" -gt 0 ] 2>/dev/null && [ "$mapped" = "unmapped" ]; then
        wrong=1
        bad "partner Notion id" "a partner address is set but ATTRIBUTION_NOTION_USERS has no <her id>=partner (or <her id>:partner): the app will not start"
    fi
    if [ "${partners:-0}" -gt 0 ] 2>/dev/null; then
        [ "$wrong" = "0" ] && say "ok" "partner access" "$partners partner address(es) configured"
    else
        say "ok" "partner access" "none configured: only you can sign in"
    fi
}

echo
echo "── Access ───────────────────────────────────────────────────────────"
if docker inspect "$CONTAINER" >/dev/null 2>&1; then
    ACCESS_PROBE=$(docker exec "$CONTAINER" python -c \
        "import os,re; p=[e for e in re.split(r'[,\s]+', os.environ.get('CF_ACCESS_PARTNER_EMAILS','')) if e]; print(len(p), os.environ.get('ACCESS_SHADOW_MODE','true').strip() or 'true', 'mapped' if re.search(r'[=:]\\s*partner\\b', os.environ.get('ATTRIBUTION_NOTION_USERS',''), re.I) else 'unmapped')" 2>&1)
    case "$ACCESS_PROBE" in
        [0-9]*" "*" "*) rest="${ACCESS_PROBE#* }"; access_state "${ACCESS_PROBE%% *}" "${rest%% *}" "${rest#* }" ;;
        *) warn "access gate" "could not read the container's settings: ${ACCESS_PROBE:0:80}" ;;
    esac
else
    say "-" "access gate" "no container to ask"
fi

# The Notion mirror (docs/runbooks/mirror.md): off, or on and reading. Counts and minutes only.
# Arguments: on|off, sources, rows, sources failing, minutes since the newest read (- for never),
# and the webhook's state (set|waiting|off).
mirror_state() {
    local on="$1" sources="${2:-0}" rows="${3:-0}" failing="${4:-0}" minutes="${5:--}" hook="${6:-off}"
    if [ "$on" != "on" ]; then
        say "ok" "notion mirror" "off: MIRROR_SYNC_ENABLED is not true"
    elif [ "$sources" = "0" ] || [ "$minutes" = "-" ]; then
        warn "notion mirror" "on, nothing read yet: the first poll runs within 5 minutes; run this again then"
    elif [ "$minutes" -ge 20 ] 2>/dev/null; then
        bad "notion mirror" "on, but the newest read was $minutes min ago: docker logs $CONTAINER | grep mirror"
    elif [ "$failing" != "0" ]; then
        warn "notion mirror" "$failing of $sources sources cannot be read: GET /api/mirror says which"
    else
        say "ok" "notion mirror" "$sources sources, $rows rows, newest read $minutes min ago"
    fi
    case "$hook" in
        set) say "ok" "notion webhook" "set up" ;;
        waiting) warn "notion webhook" "setup window open, waiting for Notion's token" ;;
        *) say "-" "notion webhook" "not set up (optional; docs/runbooks/notion-webhook.md)" ;;
    esac
}

# SQLite before 3.51.3 can corrupt a WAL database (Dockerfile, "SQLite"). Argument: the version running.
sqlite_state() {
    if [[ ! "$1" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
        warn "sqlite" "could not read its version: ${1:0:80}"
    elif [ "$(printf '%s\n' 3.51.3 "$1" | sort -V | head -1)" = "3.51.3" ]; then
        say "ok" "sqlite" "$1"
    else
        bad "sqlite" "$1 has the WAL-reset bug (fixed in 3.51.3): rebuild the image"
    fi
}

echo
echo "── SQLite ───────────────────────────────────────────────────────────"
if docker inspect "$CONTAINER" >/dev/null 2>&1; then
    sqlite_state "$(docker exec "$CONTAINER" python -c 'import sqlite3; print(sqlite3.sqlite_version)' 2>&1)"
else
    say "-" "sqlite" "no container to ask"
fi

# The copy off this server (core/offsite.py status): names only. Without it a lost server is lost data.
# Arguments: on|off, what is missing (comma separated, or -), and whether the host .env can be read (yes|no).
offsite_state() {
    if [ "$1" != "on" ]; then
        warn "off-site backup" "off: OFFSITE_BACKUP_ENABLED is false, so nothing leaves this server"
    elif [ "$2" != "-" ]; then
        warn "off-site backup" "not configured, so nothing leaves this server. Missing: $2"
    elif [ "$3" != "yes" ]; then
        warn "off-site backup" "the container cannot read the host .env, so no set is complete: up -d --force-recreate"
    else
        say "ok" "off-site backup" "configured, and the .env goes with it"
    fi
}

echo
echo "── Backups ──────────────────────────────────────────────────────────"
OFFSITE_PROBE=$(docker exec -u 99:100 "$CONTAINER" python -c '
from core import offsite
s = offsite.status()
print("on" if s["enabled"] else "off", ",".join(p.split(" ")[0] for p in s["missing"]) or "-", "yes" if s["host_env_readable"] else "no")
' 2>&1)
case "$OFFSITE_PROBE" in
    on\ *|off\ *) read -r o_on o_missing o_env <<< "$OFFSITE_PROBE"; offsite_state "$o_on" "$o_missing" "$o_env" ;;
    *) warn "off-site backup" "could not read its state: ${OFFSITE_PROBE:0:80}" ;;
esac

echo
echo "── Notion mirror ────────────────────────────────────────────────────"
if docker inspect "$CONTAINER" >/dev/null 2>&1; then
    # Read-only (mode=ro) and as the app's user: a diagnostic never creates or migrates a file.
    MIRROR_PROBE=$(docker exec -u 99:100 "$CONTAINER" python -c '
import os, sqlite3, datetime
on = (os.environ.get("MIRROR_SYNC_ENABLED") or "").strip().lower() in ("1", "true", "yes", "on")
path = os.environ.get("MIRROR_DB_PATH") or "/data/mirror.db"
base = os.path.dirname(path)
hook = "set" if os.path.exists(os.path.join(base, "notion-webhook.json")) else (
    "waiting" if os.path.exists(os.path.join(base, "notion-webhook-expect.json")) else "off")
sources = rows = failing = 0
minutes = "-"
try:
    c = sqlite3.connect("file:{}?mode=ro".format(path), uri=True, timeout=5)
    sources, failing, newest = c.execute("SELECT COUNT(*), SUM(LENGTH(error) > 0), MAX(polled_at) FROM sync_cursors").fetchone()
    rows = c.execute("SELECT COUNT(*) FROM rows WHERE in_trash = 0").fetchone()[0]
    if newest:
        at = datetime.datetime.fromisoformat(newest.replace("Z", "+00:00"))
        minutes = int((datetime.datetime.now(datetime.timezone.utc) - at).total_seconds() // 60)
except sqlite3.Error:
    pass
print("on" if on else "off", sources or 0, rows or 0, failing or 0, minutes, hook)
' 2>&1)
    case "$MIRROR_PROBE" in
        on\ *|off\ *) read -r m_on m_sources m_rows m_failing m_minutes m_hook <<< "$MIRROR_PROBE"
                      mirror_state "$m_on" "$m_sources" "$m_rows" "$m_failing" "$m_minutes" "$m_hook" ;;
        *) warn "notion mirror" "could not read its state: ${MIRROR_PROBE:0:80}" ;;
    esac
else
    say "-" "notion mirror" "no container to ask"
fi

echo
echo "── App ──────────────────────────────────────────────────────────────"
# Wait for it, rather than asking once.
#
# `docker compose up -d` returns when the container is *created*, not when the
# app inside it is listening — three lifespans run in sequence and compose
# allows a 40s start period for exactly that. Asking once, immediately after
# `up -d`, reported a perfectly healthy deploy as down: 0 restarts, health
# passing thirty seconds later, and this line saying nothing arrived. A check
# that fails on a race is worse than no check, because it sends you to debug
# an app that is fine.
#
# Bounded at 60s — a little past compose's start period — so it ends either
# way, and "still starting" is a different sentence from "down".
#
# stderr is kept. It used to go to /dev/null, which collapsed "connection
# refused", "no such container", "python not found" and "the app is genuinely
# down" into one message that named none of them.
HEALTH=""
HEALTH_ERR=""
# A degraded app answers 503 with a JSON body naming the failed section; urlopen
# raises on a 503, so the body was a traceback and the loop waited the full
# minute, then said "not answering" (review Nov 15, F10). The body is printed
# whatever the status.
HEALTHZ_PY="import json,urllib.request,urllib.error
try:
    r = urllib.request.urlopen('http://127.0.0.1:8080/healthz')
except urllib.error.HTTPError as e:
    r = e
print(json.dumps(json.load(r)))"
DEADLINE=$((SECONDS + 60))
FIRST=1
while :; do
    HEALTH_ERR=$(docker exec "$CONTAINER" python -c \
        "$HEALTHZ_PY" \
        2>&1)
    if [ "${HEALTH_ERR:0:1}" = "{" ]; then
        HEALTH="$HEALTH_ERR"
        break
    fi
    # Nothing to wait for if the container is not coming up. A crash-loop
    # would otherwise burn the whole 60s before saying so.
    case "$(docker inspect -f '{{.State.Status}}' "$CONTAINER" 2>/dev/null)" in
        running) ;;
        *) break ;;
    esac
    [ "$SECONDS" -ge "$DEADLINE" ] && break
    if [ "$FIRST" = "1" ]; then
        say "..." "healthz" "not answering yet — waiting up to 60s for startup"
        FIRST=0
    fi
    sleep 3
done

if [ -n "$HEALTH" ]; then
    healthz_verdict "$HEALTH"
else
    STATE=$(docker inspect -f '{{.State.Status}}' "$CONTAINER" 2>/dev/null)
    RESTARTS=$(docker inspect -f '{{.RestartCount}}' "$CONTAINER" 2>/dev/null)
    case "$STATE" in
        running) bad "healthz" "still not answering after 60s of waiting" ;;
        restarting) bad "healthz" "container is crash-looping (${RESTARTS:-?} restarts)" ;;
        "") bad "healthz" "container $CONTAINER does not exist" ;;
        *) bad "healthz" "container is $STATE, not running" ;;
    esac
    say "" "" "docker logs --tail 60 $CONTAINER"
    say "" "" "the error was: ${HEALTH_ERR:-(none)}"
fi

echo
echo "── Embedder ─────────────────────────────────────────────────────────"
# Search by meaning's on-server embedder (embedder/Dockerfile). Asked from
# inside super-app, by name, because that is the only way anything reaches it:
# no port is published. A blank LOCAL_EMBED_URL means Gemini on purpose.
EMBED_URL=$(docker exec "$CONTAINER" printenv LOCAL_EMBED_URL 2>/dev/null)
if [ -z "$EMBED_URL" ]; then
    say "-" "embedder" "LOCAL_EMBED_URL is blank: search by meaning uses Gemini, public fields only"
else
    # The model loads in a few seconds after a recreate; up to 60s of retries.
    EMBED_DEADLINE=$((SECONDS + 60))
    while :; do
        EMBED_PROBE=$(docker exec "$CONTAINER" python -c "
import json,sys,urllib.request
req = urllib.request.Request(sys.argv[1] + '/v1/embeddings', data=json.dumps({'input': ['task: search result | query: tacos']}).encode(),
                             headers={'content-type': 'application/json'})
v = json.load(urllib.request.urlopen(req, timeout=30))['data'][0]['embedding']
print(len(v), round(sum(x * x for x in v), 3))" "$EMBED_URL" 2>&1 | tail -1)
        case "$EMBED_PROBE" in 768\ *) break ;; esac
        [ "$SECONDS" -ge "$EMBED_DEADLINE" ] && break
        sleep 3
    done
    case "$EMBED_PROBE" in
        "768 1.0"|"768 0.999"|"768 1.001") say "ok" "embedder" "answers: 768 dimensions, normalized" ;;
        *) bad "embedder" "$EMBED_URL did not answer as expected: $EMBED_PROBE"
           say "" "" "docker logs --tail 60 super-app-embedder" ;;
    esac
fi

echo
if [ "$FAIL" = "0" ]; then
    echo "  Everything the repo says should be running, is running."
else
    echo "  Something did not arrive. Fix the FAIL lines above before debugging the app."
fi
echo
exit "$FAIL"
