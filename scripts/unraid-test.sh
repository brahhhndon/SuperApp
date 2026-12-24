#!/bin/bash
# Every Python suite, inside the image this commit builds, on the Unraid server.
#
#   bash scripts/unraid-test.sh                 build HEAD's image, run all four suites
#   bash scripts/unraid-test.sh -k offsite      extra args go to every pytest run
#   NO_BUILD=1 bash scripts/unraid-test.sh      reuse the last candidate image
#
# Why (Fix-first #31): the Macs' venvs were Python 3.9 until Nov 20; the image is 3.15 with
# its SQLite and WeasyPrint's system libraries. `.venv-image` on the Mac gets
# the Python right but not SQLite or the libraries; this gets all three,
# because it is the image. Memory "Test on the image's SQLite": SQL a Mac
# accepts, the image's can reject.
#
# What it touches on the server, and what it does not:
#   * builds the committed HEAD (git archive, never the working tree) as
#     `super-app:candidate`. Never `super-app:latest`: the running app, its
#     image and its checkout are not touched, and nothing is deployed.
#   * runs the suites in a throwaway container (`--rm`, as 99:100, no /data,
#     no .env), with the source mounted at /src and pytest installed into
#     /tmp inside that container only.
#   * removes its unpacked source afterwards; the candidate image stays, so a
#     second run with NO_BUILD=1 is quick and a passing one can be inspected.
#
# Where: UNRAID_HOST and UNRAID_CI_DIR, as for scripts/unraid-playwright.sh
# (environment or scripts/.local.env; a worktree reads the main checkout's).
set -euo pipefail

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
REV=$(git rev-parse HEAD)
SRC=$DIR/runs/py-${REV:0:7}-$(date +%s)-$$
IMAGE=${CANDIDATE_IMAGE:-super-app:candidate}
NAME=super-app-test-$$
# The container goes too: a run cut off locally must not keep testing there.
trap 'ssh "$HOST" "docker rm -f $NAME >/dev/null 2>&1; rm -rf $(printf %q "$SRC")"' EXIT
trap 'exit 130' INT TERM

ARGS=""
if [ $# -gt 0 ]; then ARGS=$(printf ' %q' "$@"); fi

echo "unraid-test: ${REV:0:7} into $HOST:$SRC"
# Owned by the container's 99:100, which runs the suites: some write beside
# their own files.
git archive "$REV" | ssh "$HOST" "mkdir -p $SRC && tar -x -C $SRC && chown -R 99:100 $SRC"

if [ "${NO_BUILD:-0}" != "1" ]; then
  echo "unraid-test: building $IMAGE (not :latest)"
  ssh "$HOST" "docker build -q -t $IMAGE $SRC" >/dev/null
fi

# The suites as scripts/check-all.sh --image-python runs them. pytest is the
# only dev dependency (requirements-dev.txt in each app), so it alone goes into
# /tmp/dev; everything else is the image's own site-packages, as shipped.
# PYTHONPATH replaces the image's /app paths with the mounted source's.
INNER=$(cat <<EOF
set -u
pip install --quiet --disable-pip-version-check --no-cache-dir --target /tmp/dev 'pytest>=8.0,<9.0' >/dev/null || exit 3
# A clean environment, as on a Mac: the image's ENV points every database at
# /data (SCHEDULES_DB_PATH, DINING_DB_PATH, ...), which this container does not
# have, and the suites expect their own defaults and tmp paths. STATIC_DIR is
# kept: git archive has no built web/dist, and the image's own is the one that
# ships.
run_py() { env -i PATH="\$PATH" HOME=/tmp LANG=C.UTF-8 TZ=America/New_York STATIC_DIR=/app/web/dist \
  PYTHONPATH=/tmp/dev:/src:/src/apps/dining:/src/apps/kitchen:/src/apps/city python "\$@"; }
cd /src
run_py --version; run_py -c 'import sqlite3; print("SQLite", sqlite3.sqlite_version)'
failed=""
suite() { name=\$1; shift
  if out=\$(run_py -m pytest "\$@" -q -p no:cacheprovider $ARGS 2>&1); then
    printf '── %-8s %s\n' "\$name" "\$(printf '%s\n' "\$out" | grep -E '[0-9]+ (passed|failed)' | tail -1)"
  else
    printf '── %-8s FAILED\n' "\$name"
    printf '%s\n' "\$out" | grep -E '^(FAILED|ERROR)' | head -20 | sed 's/^/     /'
    printf '%s\n' "\$out" | tail -3 | sed 's/^/     /'
    failed="\$failed \$name"
  fi
}
suite core    tests core server apps/career apps/trip apps/money
suite dining  apps/dining
suite city    apps/city
suite kitchen apps/kitchen
if [ -n "\$failed" ]; then echo "  FAILING:\$failed"; exit 1; fi
echo "  all 4 suites pass in the image"
EOF
)

# --no-healthcheck: the image's HEALTHCHECK curls /livez, which nothing serves
# here, and the host's autoheal (AUTOHEAL_CONTAINER_LABEL=all) restarts any
# container that goes unhealthy — so without this the suites were killed and
# started over every couple of minutes and never finished (2026-11-14).
# --tmpfs /tmp: the suites make thousands of SQLite files under pytest's tmp
# dir, and every fsync on the container's own layer (docker.img) waited on the
# disk — 4 minutes of CPU in 12 of wall clock. In memory it is CPU-bound.
ssh "$HOST" "docker run --rm --name $NAME --init --no-healthcheck --tmpfs /tmp:size=4g -u 99:100 --network bridge -e TZ=America/New_York \
  -v $SRC:/src -w /src --entrypoint sh $IMAGE -c $(printf %q "$INNER")" \
  && status=0 || status=$?
exit "$status"
