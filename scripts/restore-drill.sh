#!/bin/bash
# The restore drill, by hand: the same check the Sunday `restore_drill` job
# runs (core/restore_drill.py), inside the running container on Unraid.
#
#   bash scripts/restore-drill.sh                 R2 when configured, else local
#   bash scripts/restore-drill.sh --source local  the newest local backups
#   bash scripts/restore-drill.sh --source r2     the newest set in the bucket
#   bash scripts/restore-drill.sh --json          the whole report
#
# Read-only against live: backups are copied (or downloaded and decrypted)
# into a 0700 scratch directory under /data/.restore-drill, which is removed
# afterwards; live databases are opened mode=ro. As 99:100, the app's own
# user, so nothing it opens can leave a root-owned -shm or -journal behind.
# Prints table names, row counts and key counts; never a value.
set -euo pipefail
ROOT=$(git rev-parse --show-toplevel 2>/dev/null || pwd)
MAIN=$(dirname "$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null || echo "$ROOT/.git")")
for local_env in "$ROOT/scripts/.local.env" "$MAIN/scripts/.local.env"; do
  # shellcheck disable=SC1090
  [ -f "$local_env" ] && { . "$local_env"; break; }
done
HOST=${UNRAID_HOST:?set UNRAID_HOST, e.g. root@your-server}
ARGS=""
if [ $# -gt 0 ]; then ARGS=$(printf ' %q' "$@"); fi
ssh "$HOST" "docker exec -u 99:100 super-app python -m core.restore_drill$ARGS"
