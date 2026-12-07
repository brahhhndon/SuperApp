#!/bin/bash
# Is every event source actually pulling anything in?
#
#     bash <app-dir>/scripts/check-sources.sh [YYYY-MM-DD]
#
# Runs one real search — bypassing the cache, so the sources are genuinely
# asked — and reports what each one returned. Then adds `source_health`'s
# verdict, which judges each source against its own history rather than against
# the others: 25 permit rows and 2 Meetup events are both perfectly healthy.
#
# Two numbers per source, and the gap between them is the interesting part:
#
#   fetched   what the source handed over, before any filtering
#   shown     what survived the date filter, the borough filter and dedupe
#
# A source with fetched > 0 and shown = 0 is working and returning things for
# other days or other boroughs. A source with fetched = 0 is the one to look at.
#
# Not every zero is a fault. Meetup genuinely has quiet days, and the skint
# publishes twice a week. That is exactly why the health verdict is printed
# beside the count — it is the only one of the two that knows what normal
# looks like for that source.
#
# Read-only. It starts nothing and writes nothing except one row of telemetry
# per source, which is the same row an ordinary search writes.

set -uo pipefail

CONTAINER="${CONTAINER:-super-app}"
DATE="${1:-$(date +%F)}"

# No host port is needed: the check runs inside the container and talks to
# 127.0.0.1:8080 there, which is fixed. Every other script here has to ask
# Docker what HOST_PORT resolved to; this one does not.

if [ -t 1 ]; then
  R=$'\e[31m'; G=$'\e[32m'; Y=$'\e[33m'; B=$'\e[1m'; D=$'\e[2m'; N=$'\e[0m'
else
  R=''; G=''; Y=''; B=''; D=''; N=''
fi

# Everything below runs *inside* the container, and calls city's own search
# function rather than its HTTP endpoint.
#
# Two earlier versions, each fixed by moving further in. The first made the
# requests out here with curl and passed the JSON through `BODY=... docker exec`,
# which does not work — docker exec does not forward the caller's environment, so
# the inner script started with KeyError: 'BODY'. The second ran inside the
# container and called `http://127.0.0.1:8080`, which works only while the access
# gate is in shadow mode: once `ACCESS_SHADOW_MODE=false`, the gate sees a client
# address of 127.0.0.1, which is in no `TRUSTED_NETWORKS` anybody would write, and
# the whole check died on `403: Forbidden`. The failure said nothing about
# sources — it is the gate refusing a diagnostic.
#
# So this calls `search_events_free` directly. It is not a workaround: this script
# is about whether the *sources* answer, and the HTTP layer is a failure mode it
# was never trying to test. Nothing is lost — the per-source telemetry row is
# written inside `search_events_free`, not by the route — and one thing is gained:
# it no longer depends on the gate's configuration to report on the weather.
#
# `check-merged.sh` cannot be fixed this way and should not be: it is *about* the
# HTTP surface. It needs the gate to trust loopback, which is a separate decision.
#
# Borough-wide rather than the endpoint's "williamsburg" default. A neighborhood
# narrows which subreddits are polled and which local outlets are read, and this
# is a check on every source, so it should ask for all of them.

printf '%sSource check%s  %s\n' "$B" "$N" "$DATE"
printf '%sasking every source again, bypassing the cache - this takes a few seconds%s\n\n' "$D" "$N"

docker exec -i "$CONTAINER" python - "$DATE" <<'PYEOF'
import asyncio, sys

date = sys.argv[1]

try:
    import city
except Exception as exc:
    print("  city is not importable inside the container: %s: %s"
          % (type(exc).__name__, exc))
    sys.exit(2)

try:
    payload = asyncio.run(
        city.search_events_free("", date, False, "", _bypass_cache=True))
except Exception as exc:
    print("  the search did not answer: %s: %s" % (type(exc).__name__, exc))
    sys.exit(2)

data = payload.get("data") or {}
events = data.get("events") or []
sources = data.get("sources") or {}
fetched = sources.get("counts") or {}
unconfigured = set(sources.get("unconfigured") or [])

if not sources:
    print("  this build does not report per-source counts - pull and rebuild")
    sys.exit(2)

shown = {}
for ev in events:
    name = ev.get("source") or "Unknown"
    shown[name] = shown.get(name, 0) + 1

verdict = {}
try:
    for row in (city.source_health().get("sources") or []):
        verdict[row["source"]] = row["status"]
except Exception:
    pass

silent = []
recovering = []
print("  %-18s %8s %7s   %s" % ("source", "fetched", "shown", "history"))
print("  " + "-" * 58)
for name in sorted(set(fetched) | set(shown) | unconfigured):
    if name in unconfigured:
        print("  %-18s %8s %7s   %s" % (name, "-", "-", "not configured"))
        continue
    got = fetched.get(name, 0)
    note = verdict.get(name, "no history yet")
    if got == 0:
        silent.append(name)
    elif note in ("silent", "degraded", "never returned anything"):
        # The history is a fortnight of observation and this run is one
        # moment. A source producing now with a bad verdict behind it has just
        # been fixed, and the verdict clears on its own as runs accumulate —
        # saying so beats leaving two lines of the same row contradicting
        # each other.
        recovering.append(name)
        note = note + " (recovering)"
    print("  %-18s %8d %7d   %s" % (name, got, shown.get(name, 0), note))

print()
print("  %d events after filtering and dedupe, from %d sources"
      % (len(events), len([s for s in shown if shown[s]])))
if unconfigured:
    print("  not asked (no key): %s" % ", ".join(sorted(unconfigured)))
if silent:
    print("  RETURNED NOTHING:   %s" % ", ".join(silent))
    print("  Check the history column before worrying - several of these have")
    print("  genuinely quiet days, and that column is the one that knows.")
if recovering:
    print("  PRODUCING AGAIN:    %s" % ", ".join(recovering))
    print("  The history is a fortnight of observation and still shows the")
    print("  outage. It clears itself over the next few runs.")
sys.exit(1 if silent else 0)
PYEOF
STATUS=$?

echo
case "$STATUS" in
  0) printf '  %severy configured source returned something%s\n' "$G" "$N" ;;
  1) printf '  %ssomething returned nothing - read the history column%s\n' "$Y" "$N" ;;
  *) printf '  %sthe check could not run%s\n' "$R" "$N" ;;
esac
exit "$STATUS"
