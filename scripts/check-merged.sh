#!/bin/bash
# Is the merged deployment healthy, and is the shadow gate telling the truth?
#
# Run it on the server, from anywhere:
#
#     bash <app-dir>/scripts/check-merged.sh
#
# Read-only throughout. It starts nothing, stops nothing and writes nothing.
#
# This is the Phase 4 companion to check-deploy.sh, which checks the *three
# container* deployment. Keep both: the old one stays correct until the cutover,
# and is what you run if you roll back.
#
# The check that matters most is the access one, and it reads values from inside
# the container rather than from .env — the only way to prove a setting actually
# reached the process. A shadow report means nothing until CF_TEAM_DOMAIN,
# CF_ACCESS_AUD and the allow-list are all set: before that every tunnel request
# records "access-not-configured" and `would_refuse` sits at zero for the wrong
# reason, which looks exactly like success.

set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONTAINER="${CONTAINER:-super-app}"

# The published host port, asked of Docker rather than assumed. The container
# always listens on 8080 internally, but HOST_PORT in .env decides where that
# lands — 8080 itself is a common collision (qbittorrent's web UI, among
# others), so hardcoding it here would make this script report a dead app on a
# perfectly healthy one. Override with PORT= if you need to.
if [ -z "${PORT:-}" ]; then
  PORT="$(docker port "$CONTAINER" 8080/tcp 2>/dev/null | head -1 | sed 's/.*://')"
fi
PORT="${PORT:-8080}"
BASE="http://127.0.0.1:$PORT"

if [ -t 1 ]; then
  R=$'\e[31m'; G=$'\e[32m'; Y=$'\e[33m'; B=$'\e[1m'; D=$'\e[2m'; N=$'\e[0m'
else
  R=''; G=''; Y=''; B=''; D=''; N=''
fi

PASS=0; WARN=0; FAIL=0
ok()   { printf '  %sok%s    %s\n' "$G" "$N" "$1"; PASS=$((PASS+1)); }
warn() { printf '  %swarn%s  %s\n' "$Y" "$N" "$1"; WARN=$((WARN+1)); }
bad()  { printf '  %sFAIL%s  %s\n' "$R" "$N" "$1"; FAIL=$((FAIL+1)); }
note() { printf '        %s%s%s\n' "$D" "$1" "$N"; }
head_() { printf '\n%s%s%s\n' "$B" "$1" "$N"; }

# Every request this script makes carries it. The server does not count a
# request with this header in the shadow statistics — see DIAGNOSTIC_HEADER in
# core/access.py. Without it the health check poisons the number it reports:
# these probes arrive from the host with no Access token, which is precisely
# what the gate would refuse, so each run left permanent refusals behind and
# would_refuse could never fall back to zero.
PROBE_HEADER="X-Diagnostic-Probe: check-merged.sh"

# **Requests run inside the container, against 127.0.0.1:8080.**
#
# They used to run from the host against the published port, which works only
# while the gate is in shadow mode. Enforced, the container sees the docker bridge
# gateway — measured as 172.23.0.1 on the real deployment — and refuses, so the
# SPA-fallback and unknown-API-path checks reported FAIL and the shadow report
# could not be read at all.
#
# Loopback is trusted by the gate (see the `loopback` rule in core/access.py). The
# gateway deliberately is **not**: cloudflared on the host reaches the app through
# that same published port and arrives as the gateway too, so trusting it would
# admit every tunnel request with no token. That is the one shortcut here that
# would actually open the gate, which is why the requests moved rather than the
# trust widening.
#
# curl is in the image — the Dockerfile installs it for the healthcheck.
IN="http://127.0.0.1:8080"

env_in() { docker exec "$CONTAINER" printenv "$1" 2>/dev/null; }
cin()    { docker exec "$CONTAINER" curl "$@" 2>/dev/null; }
get()    { cin -fsS -H "$PROBE_HEADER" --max-time 10 "$IN$1"; }
code_for() { cin -s -o /dev/null -w '%{http_code}' -H "$PROBE_HEADER" --max-time 15 "$IN$1"; }

printf '%sMerged deployment check%s  %s\n' "$B" "$N" "$REPO"
printf '%s%s on port %s%s\n' "$D" "$CONTAINER" "$PORT" "$N"

# Read the shadow report NOW, before this script probes a single API path.
#
# Otherwise it grades its own homework. The section probes below are requests
# from the host, arriving over the Docker bridge with no Access token — which is
# exactly what the gate would refuse. Reporting those back as "would_refuse: 3"
# turns the number the whole watch period depends on into a count of how many
# times you ran this script, and it can never reach zero.
#
# The container healthcheck was already exempt for the same reason; this is the
# same trap one level up, and it took a real deploy to see it.
SHADOW_BEFORE="$(get /api/access-shadow)"

# ── Container ────────────────────────────────────────────────────────────────
head_ "Container"
status="$(docker inspect -f '{{.State.Status}}' "$CONTAINER" 2>/dev/null)"
case "$status" in
  running)    ok "$CONTAINER is running" ;;
  restarting) bad "$CONTAINER is crash-looping"
              note "docker logs --tail 60 $CONTAINER" ;;
  "")         bad "$CONTAINER does not exist"
              note "it was never started, or compose up failed" ;;
  *)          bad "$CONTAINER is $status" ;;
esac

health="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{end}}' "$CONTAINER" 2>/dev/null)"
case "$health" in
  healthy)   ok "healthcheck passing" ;;
  starting)  warn "still starting — three lifespans run in sequence, give it a minute" ;;
  unhealthy) bad "healthcheck failing"
             note "docker logs --tail 60 $CONTAINER" ;;
esac

# The old containers must be gone, not merely stopped: a running one still holds
# its port and will answer the tunnel instead of this.
head_ "Old containers"
for old in date-night-tracker recipe-box nyc-today; do
  s="$(docker inspect -f '{{.State.Status}}' "$old" 2>/dev/null)"
  case "$s" in
    running) bad "$old is still running"
             note "it holds its old port; stop it before pointing the tunnel here" ;;
    "")      ok "$old is gone" ;;
    *)       ok "$old is $s (not running)" ;;
  esac
done

# ── Sections ─────────────────────────────────────────────────────────────────
head_ "Sections"

# Wait, bounded, rather than asking once. `docker compose up -d` returns when
# the container is created, not when the app is listening — three lifespans run
# in sequence — so a check run straight after a deploy reported a healthy app as
# dead. Instant when it is already up, which is the usual case for this script.
# Without -f: a degraded /healthz is a 503 *with a body naming the section*,
# and -f threw the body away and reported "did not answer". The container's
# own HEALTHCHECK is /livez now, so a failing section no longer shows up as an
# unhealthy container above; this is where it is said.
health_body() { cin -sS -H "$PROBE_HEADER" --max-time 10 "$IN/healthz"; }
hz="$(health_body)"
if [ -z "$hz" ]; then
  waited=0
  while [ -z "$hz" ] && [ "$waited" -lt 60 ]; do
    [ "$waited" = "0" ] && note "not answering yet — waiting up to 60s for startup"
    [ "$(docker inspect -f '{{.State.Status}}' "$CONTAINER" 2>/dev/null)" = "running" ] || break
    sleep 3
    waited=$((waited + 3))
    hz="$(health_body)"
  done
fi

if [ -z "$hz" ]; then
  bad "/healthz did not answer inside the container on $IN"
  note "docker logs --tail 60 $CONTAINER"
elif [ "${hz#*\"degraded\"}" != "$hz" ]; then
  bad "/healthz says degraded: $hz"
  note "the app is up; the sections under \"failed\" cannot read their data"
else
  ok "/healthz answered: $hz"
  for section in dining kitchen city; do
    case "$hz" in
      *"\"$section\""*) ok "$section is mounted" ;;
      *)                bad "$section is missing from /healthz" ;;
    esac
  done
fi

# The published port, checked once from the host. Everything else runs inside the
# container, so nothing else would notice a broken port mapping — and /healthz is
# exempt from the gate, so it can be reached from here without being trusted.
if [ -n "$(curl -fsS -H "$PROBE_HEADER" --max-time 10 "$BASE/healthz" 2>/dev/null)" ]; then
  ok "the published port answers ($BASE)"
else
  bad "nothing on $BASE — the port mapping is wrong or the app is down"
  note "docker port $CONTAINER 8080/tcp"
fi

# One real endpoint per section. "The process is up" is not the same as "all
# three sections can reach their data" — and with one container a single broken
# section no longer takes its own container down where you would notice.
probe() {
  local label="$1" path="$2"
  local code
  code="$(code_for "$path")"
  case "$code" in
    200) ok "$label answers ($path)" ;;
    403) warn "$label refused ($path) — the gate is enforcing"
         note "expected if ACCESS_SHADOW_MODE=false and you are not on a trusted network" ;;
    000) bad "$label did not respond ($path)" ;;
    *)   bad "$label returned $code ($path)" ;;
  esac
}
probe dining  /api/dining/restaurants
probe kitchen /api/kitchen/recipes
probe city    /api/city/boroughs

# ── Frontend ─────────────────────────────────────────────────────────────────
head_ "Frontend"
# **Not truncated.** This used to read `get / | head -c 400` and grep that for
# the mount point. `web/index.html` gained a manifest link, icons, a theme color
# and a service-worker registration, which put `<div id="root">` at byte 1424 —
# so a perfectly healthy app reported
#
#     FAIL  / answered but does not look like the app
#           STATIC_DIR may be wrong, or web/dist was not built into the image
#
# while the three SPA-fallback checks below it, which only look at the status
# code, all passed. The window was sized for a `<head>` that no longer exists.
#
# Two markers now instead of one, which makes this stronger than it was rather
# than merely working. `id="root"` says a shell is being served; `/assets/` says
# it is the *built* one — the source `index.html` loads `/src/main.jsx`, so a
# missing `web/dist` serves a page that mounts nothing and looked fine to the old
# check. That is the exact fault the message names, and it could not detect it.
shell="$(get /)"
if [ -z "$shell" ]; then
  bad "/ did not answer"
elif ! printf '%s' "$shell" | grep -q 'id="root"'; then
  bad "/ answered but does not look like the app"
  note "STATIC_DIR may be wrong, or web/dist was not built into the image"
elif ! printf '%s' "$shell" | grep -q '/assets/'; then
  bad "/ serves the source index.html, not the built shell"
  note "it loads /src/main.jsx rather than a hashed bundle, so the page mounts nothing"
else
  ok "the built shell is being served"
fi

# A client route has no file behind it; the SPA fallback has to return the shell
# rather than 404, or a reload on /kitchen lands on nothing.
for route in dining kitchen city; do
  code="$(code_for "/$route")"
  [ "$code" = "200" ] && ok "/$route falls back to the shell" \
                      || bad "/$route returned $code — the SPA fallback is not working"
done

# An unmatched API path must be a 404, not the shell. If this regresses, callers
# get `<!doctype` where they expected JSON.
code="$(code_for /api/dining/nonexistent)"
[ "$code" = "404" ] && ok "an unknown API path is a 404" \
                    || bad "an unknown API path returned $code, expected 404"

# ── Data ─────────────────────────────────────────────────────────────────────
head_ "Data that cannot be rebuilt"
dining_db="$(env_in DINING_DB_PATH)"
kitchen_db="$(env_in KITCHEN_DB_PATH)"
digests="$(env_in DIGEST_DIR)"

if [ -z "$dining_db" ] || [ -z "$kitchen_db" ]; then
  warn "DINING_DB_PATH / KITCHEN_DB_PATH not both set in the container"
elif [ "$dining_db" = "$kitchen_db" ]; then
  bad "both databases are $dining_db"
  note "the app refuses to start this way — and it is right to"
else
  ok "the two databases are separate files"
fi

for pair in "dining:$dining_db" "kitchen:$kitchen_db"; do
  label="${pair%%:*}"; path="${pair#*:}"
  [ -z "$path" ] && continue
  docker exec "$CONTAINER" test -f "$path" 2>/dev/null \
    && ok "$label database exists at $path" \
    || bad "$label database is missing at $path"
done

# Row counts, not file sizes. With WAL on, the main file can be a few kilobytes
# while the data sits in the -wal, so size proves nothing. These come from
# /healthz, which queries all three — the number is the thing that distinguishes
# "found the real database" from "created a fresh one and seeded it".
if [ -n "$hz" ]; then
  recipes="$(printf '%s' "$hz" | sed -n 's/.*"recipes":[ ]*\([0-9]*\).*/\1/p')"
  if [ -n "$recipes" ]; then
    if [ "$recipes" -eq 0 ]; then
      bad "kitchen has 0 recipes"
    else
      ok "kitchen has $recipes recipes"
      # 60 is also what a fresh seed produces, so the count alone cannot tell
      # "found my data" from "made a new database" — an earlier version of this
      # script claimed it could and cried wolf on a correct deploy. Compare the
      # files instead; that answer is not ambiguous.
      if [ "$recipes" -eq 60 ]; then
        note "60 is also the seed count, so this number alone proves nothing."
        note "To be sure the copy is the original, compare them directly:"
        note "  md5sum $REPO/apps/kitchen/data/recipes.db $REPO/data/kitchen/recipes.db"
      fi
    fi
  fi
  restaurants="$(printf '%s' "$hz" | sed -n 's/.*"restaurants":[ ]*\([0-9]*\).*/\1/p')"
  [ -n "$restaurants" ] && { [ "$restaurants" -gt 0 ] \
    && ok "dining has $restaurants restaurants" \
    || warn "dining has 0 restaurants — fresh database?"; }
fi

if [ -n "$digests" ]; then
  count="$(docker exec "$CONTAINER" sh -c "find '$digests' -name '*.md' 2>/dev/null | wc -l" 2>/dev/null | tr -d ' ')"
  [ -n "$count" ] && ok "$count saved digest(s)" || warn "could not read $digests"
fi

# Unraid shares are nobody:users. A mismatch means writes fail on the first
# request rather than at boot, which is a confusing way to find out.
host_data="$REPO/data"
if [ -d "$host_data" ]; then
  owner="$(stat -c '%u:%g' "$host_data" 2>/dev/null || stat -f '%u:%g' "$host_data" 2>/dev/null)"
  [ "$owner" = "99:100" ] && ok "./data is owned by 99:100" \
                          || { warn "./data is owned by $owner, expected 99:100"
                               note "chown -R 99:100 $host_data"; }
else
  warn "no ./data directory next to the compose file"
fi

# ── Access ───────────────────────────────────────────────────────────────────

# What one TRUSTED_NETWORKS entry is: "device" (a single tailnet address), "range"
# (more than one, all inside the tailnet) or "outside" (anything else, so not the
# owner's to trust). Tailscale hands out 100.64.0.0/10, which is 100.64 to 100.127,
# and fd7a:115c:a1e0::/48.
trusted_kind() {
  local addr="${1%%/*}" bits="" second
  case "$1" in */*) bits="${1#*/}" ;; esac
  case "$bits" in *[!0-9]*) echo outside; return ;; esac
  case "$addr" in
    fd7a:115c:a1e0:*)
      bits="${bits:-128}"
      if [ "$bits" -eq 128 ]; then echo device; elif [ "$bits" -ge 48 ]; then echo range; else echo outside; fi ;;
    100.*.*.*)
      bits="${bits:-32}"
      second="${addr#100.}"; second="${second%%.*}"
      case "$second" in ''|*[!0-9]*) echo outside; return ;; esac
      if [ "$second" -lt 64 ] || [ "$second" -gt 127 ] || [ "$bits" -lt 10 ] || [ "$bits" -gt 32 ]; then echo outside
      elif [ "$bits" -eq 32 ]; then echo device; else echo range; fi ;;
    *) echo outside ;;
  esac
}

head_ "Access gate"
team="$(env_in CF_TEAM_DOMAIN)"
aud="$(env_in CF_ACCESS_AUD)"
emails="$(env_in CF_ACCESS_ALLOWED_EMAILS)"
trusted="$(env_in TRUSTED_NETWORKS)"
shadow="$(env_in ACCESS_SHADOW_MODE)"

missing=()
[ -z "$team" ]   && missing+=("CF_TEAM_DOMAIN")
[ -z "$aud" ]    && missing+=("CF_ACCESS_AUD")
[ -z "$emails" ] && missing+=("CF_ACCESS_ALLOWED_EMAILS")
if [ ${#missing[@]} -gt 0 ]; then
  bad "not fully configured — missing: ${missing[*]}"
  note "until all three are set the shadow report says access-not-configured"
  note "and would_refuse stays at 0 for the wrong reason"
else
  ok "team, audience and allow-list are set"
  note "aud ends ...${aud: -8}"
fi

# One AUD now, because there is one hostname behind one Access application.
# Three tags were needed when there were three hostnames; a comma here after the
# cutover usually means the old values were pasted in rather than replaced.
case "$aud" in
  *,*) warn "CF_ACCESS_AUD contains more than one tag"
       note "the merged app sits behind ONE Access application — is this stale?" ;;
esac

if [ -z "$trusted" ]; then
  warn "TRUSTED_NETWORKS is empty"
  note "this is the way back in if the Access config is wrong — list your Tailscale devices, each as a /32"
else
  ok "TRUSTED_NETWORKS is set"
fi

case "$shadow" in
  true|True|1|"") ok "shadow mode is ON — the gate decides nothing yet" ;;
  *)              warn "shadow mode is OFF — the gate is live"
                  note "only correct if would_refuse has been 0 for days" ;;
esac

# The partner (docs/runbooks/partner-access.md). Counted, never printed.
partner="$(env_in CF_ACCESS_PARTNER_EMAILS)"
if [ -n "$partner" ]; then
  n_partner="$(printf '%s' "$partner" | tr ',' '\n' | grep -c .)"
  ok "a partner is set (${n_partner} address)"
  case "$shadow" in
    true|True|1|"") bad "a partner is set while shadow mode is ON"
                    note "a request with no Access token is admitted as the owner, and the LAN sends none"
                    note "set ACCESS_SHADOW_MODE=false before she signs in" ;;
  esac
  lan=""; wide=""
  for net in ${trusted//,/ }; do
    case "$(trusted_kind "$net")" in
      device) ;;
      range)  wide="$wide $net" ;;
      *)      lan="$lan $net" ;;
    esac
  done
  if [ -n "$lan" ]; then
    bad "TRUSTED_NETWORKS holds more than the tailnet:${lan}"
    note "a trusted address is the owner, everywhere: only the owner's own tailnet devices"
  elif [ -n "$wide" ]; then
    warn "TRUSTED_NETWORKS covers more than single devices:${wide}"
    note "any device on it is the owner: list each of the owner's devices as a /32"
  else
    ok "TRUSTED_NETWORKS is single tailnet devices only"
  fi
fi

# ── The report ───────────────────────────────────────────────────────────────
head_ "Shadow report"
note "as of this script's arrival — its own probes are excluded"
report="$SHADOW_BEFORE"
if [ -z "$report" ]; then
  warn "/api/access-shadow did not answer"
else
  if command -v jq >/dev/null 2>&1; then
    printf '%s\n' "$report" | jq . | sed 's/^/        /'
    refuse="$(printf '%s' "$report" | jq -r '.would_refuse // 0')"
    observed="$(printf '%s' "$report" | jq -r '.observed // 0')"
    # `| tostring`, not `// empty`. jq's alternative operator treats `false` as
    # absent, so `.shadow_mode // empty` returned the empty string for exactly
    # the case this branch exists to catch — the fix silently did nothing until a
    # test ran the block against a real enforcing report.
    mode="$(printf '%s' "$report" | jq -r '.shadow_mode | tostring')"
  else
    printf '        %s\n' "$report"
    refuse="$(printf '%s' "$report" | sed -n 's/.*"would_refuse":[ ]*\([0-9]*\).*/\1/p')"
    observed="$(printf '%s' "$report" | sed -n 's/.*"observed":[ ]*\([0-9]*\).*/\1/p')"
    mode="$(printf '%s' "$report" | sed -n 's/.*"shadow_mode":[ ]*\([a-z]*\).*/\1/p')"
  fi
  probes="$(printf '%s' "$report" | sed -n 's/.*"diagnostic_probes":[ ]*\([0-9]*\).*/\1/p')"
  if [ "${probes:-0}" != "0" ]; then
    note "$probes request(s) excluded as diagnostic probes — previous runs of this script"
  fi
  # **The mode decides whether any of the rest means anything.** All three
  # branches below were written for a gate in shadow mode, and with enforcement
  # on the endpoint returns only `{"shadow_mode": false, "note": ...}` — no
  # counters at all. `observed` then defaulted to 0 and this warned "no real
  # traffic observed yet, open the app and click around, then re-run", which is
  # advice that cannot work: there is no shadow comparison while the gate is
  # enforcing, so no amount of traffic will ever populate the report.
  #
  # Not a warning either. An enforcing gate with no shadow report is the
  # expected end state, and the caution about having turned it off is already
  # raised once, above, where it belongs.
  if [ "$mode" = "false" ]; then
    ok "not applicable — the gate is enforcing, not observing"
    note "there is no shadow comparison while ACCESS_SHADOW_MODE=false, so this"
    note "report stays empty however much traffic the app sees"
    note "GET /whoami explains any single request the gate refuses"
  elif [ "${observed:-0}" = "0" ]; then
    warn "no real traffic observed yet"
    note "open the app through the tunnel and click around all three sections,"
    note "then re-run this. Until then there is nothing for the gate to compare."
  elif [ "${refuse:-0}" = "0" ]; then
    ok "would_refuse is 0 across $observed request(s)"
    note "keep watching for a few days of real use before ACCESS_SHADOW_MODE=false"
  else
    bad "would_refuse is $refuse — each one is a lockout that has not happened yet"
    note "read by_rule above; do NOT turn off shadow mode until this is 0"
    note "\"no-token\" from a 172.x or 10.x address is usually a local probe"
    note "rather than tunnel traffic — check the ip field on each entry"
  fi
fi

# ── Summary ──────────────────────────────────────────────────────────────────
printf '\n%s%d ok, %d warn, %d fail%s\n' "$B" "$PASS" "$WARN" "$FAIL" "$N"
[ "$FAIL" -gt 0 ] && exit 1
exit 0
