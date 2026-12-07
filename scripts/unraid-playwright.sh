#!/bin/bash
# Playwright on the Unraid server, in the pinned image CI uses, instead of on
# GitHub's minutes (2026-10-28: "offload whatever you can to my
# server"). 28 cores against GitHub's two.
#
#   bash scripts/unraid-playwright.sh baselines [out-dir]
#       renders every @visual screenshot, as the CI baselines job does, and
#       copies them to out-dir (default: a temporary directory, printed)
#   bash scripts/unraid-playwright.sh visual [playwright args...]
#       compares every @visual screenshot with its committed baseline and
#       never updates one; a failure's expected, actual and diff images come
#       back to $PW_RESULTS as below. Run it twice on an unchanged commit: a
#       shot that fails one run and not the other is not deterministic.
#       Narrow it like any Playwright run, quoted as you would locally:
#       visual --grep "states|nyc-today" --project=webkit-phone-393-dark
#   bash scripts/unraid-playwright.sh e2e [playwright args...]
#       the layout and accessibility suite, as the CI e2e job runs it; a
#       failure's trace and screenshots (web/test-results) come back to
#       $PW_RESULTS (default: a temporary directory, printed). Read a trace
#       with `npx --prefix web playwright show-trace <dir>/<test>/trace.zip`.
#
# PW_CPUS=2 PW_WORKERS=2 runs as GitHub's two-core runner does: a test that
# waits a fixed time for something to settle can pass here on 28 cores every
# time and fail there (the phone sheets, 2026-11-01).
#
# Runs the committed HEAD (git archive), never the working tree, so what it
# renders is a commit you can name. Everything happens in a throwaway
# container (`--rm`) under $UNRAID_CI_DIR on the server; the running app and
# its checkout are not touched. Each run unpacks into a directory of its own
# under runs/ and removes it when done: two sessions shared one src/ until
# 2026-10-29, and a second run's `rm -rf` took the first's node_modules and
# demo data out from under it mid-test ("Cannot find module playwright-core").
# Only the npm cache is shared.
#
# Where: UNRAID_HOST (an ssh destination, e.g. user@host) and UNRAID_CI_DIR (a
# scratch directory on the server for these runs), from the environment or
# from scripts/.local.env (gitignored; copy scripts/.local.env.example). A
# worktree reads the main checkout's copy, so one file serves every worktree.
set -euo pipefail

MODE=${1:-}
shift || true
ROOT=$(git rev-parse --show-toplevel)
MAIN=$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")
for local_env in "$ROOT/scripts/.local.env" "$MAIN/scripts/.local.env"; do
  if [ -f "$local_env" ]; then
    # shellcheck disable=SC1090
    . "$local_env"
    break
  fi
done
HOST=${UNRAID_HOST:?set UNRAID_HOST (ssh destination of the server) in the environment or scripts/.local.env}
DIR=${UNRAID_CI_DIR:?set UNRAID_CI_DIR (a scratch directory on the server) in the environment or scripts/.local.env}
# The directory goes unquoted into commands the server's root shell reads (rm -rf
# among them), so it may hold only plain path characters: "/mnt/user/ci scratch"
# made the exit trap remove /mnt/user/ci (review Nov 15, server-deploy F13).
safe_ci_dir() {
  case "$1" in
    /|//*|*..*) return 1 ;;
  esac
  [[ "$1" =~ ^/[A-Za-z0-9._/-]+$ ]]
}
safe_ci_dir "$DIR" || { echo "UNRAID_CI_DIR must be an absolute path of letters, digits, . _ - and / only"; exit 1; }
cd "$ROOT"
IMAGE=$(grep -m1 -o 'mcr.microsoft.com/playwright:v[0-9.]*-[a-z]*' .github/workflows/playwright.yml)
REV=$(git rev-parse HEAD)
SRC=$DIR/runs/${REV:0:7}-$(date +%s)-$$
trap 'ssh "$HOST" "rm -rf $(printf %q "$SRC")"' EXIT

# Two shells read the command: Unraid's, then the container's `bash -c`. The
# arguments are quoted once for each, so they arrive as typed. Passed through
# as a bare $*, `--grep "states|nyc-today"` reached the container unquoted
# and ran as a pipe into a program called nyc-today (2026-10-29); a space or
# a quote mark broke them the same way.
ARGS=""
if [ $# -gt 0 ]; then ARGS=$(printf ' %q' "$@"); fi
case "$MODE" in
  baselines) RUN="npx playwright test --grep @visual --update-snapshots=all" ;;
  # By file, not --grep @visual: Playwright keeps only the last --grep, so a
  # --grep of your own would have run every test it matched, not only the
  # screenshots (240 for "states|nyc-today", 208 of them layout tests).
  visual)    RUN="npx playwright test e2e/visual.spec.js --update-snapshots=none$ARGS" ;;
  e2e)       RUN="npx playwright test --grep-invert @visual$ARGS" ;;
  *) echo "usage: $0 baselines [out-dir] | visual [playwright args] | e2e [playwright args]" >&2; exit 2 ;;
esac

echo "unraid-playwright: $MODE at ${REV:0:7} in $IMAGE"
git archive "$REV" | ssh "$HOST" "mkdir -p $SRC $DIR/npm && tar -x -C $SRC"

# --ipc=host: Chromium's shared memory, as Playwright's Docker docs advise.
# Workers: the config's two in CI is GitHub's two cores; here there are 28.
INNER="npm ci --no-audit --no-fund --loglevel=error && $RUN --workers=${PW_WORKERS:-8}"
CPUS=${PW_CPUS:+--cpus=$PW_CPUS}
ssh "$HOST" "docker run --rm --ipc=host $CPUS -e CI=1 \
  -v $SRC:/work -v $DIR/npm:/root/.npm -w /work/web $IMAGE \
  bash -c $(printf %q "$INNER")" \
  && status=0 || status=$?

if [ "$MODE" = baselines ]; then
  OUT=${1:-$(mktemp -d)}
  mkdir -p "$OUT"
  ssh "$HOST" "tar -c -C $SRC/web/e2e/__screenshots__ ." | tar -x -C "$OUT"
  echo "unraid-playwright: screenshots in $OUT"
elif ssh "$HOST" "find $SRC/web/test-results -mindepth 1 -type d 2>/dev/null | grep -q ."; then
  # Each failure keeps a folder in test-results with its trace (trace:
  # 'retain-on-failure'); a clean run leaves only .last-run.json.
  OUT=${PW_RESULTS:-$(mktemp -d)}
  mkdir -p "$OUT"
  ssh "$HOST" "tar -c -C $SRC/web/test-results ." | tar -x -C "$OUT"
  echo "unraid-playwright: failure traces in $OUT"
fi
exit "$status"
