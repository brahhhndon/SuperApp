#!/bin/bash
# A migration that is on main has run on a live database and never runs there again, so an edit to it
# reaches new databases only and the two schemas part ways. Fails when this branch changes, renames or
# deletes one. Write a new migration instead.
#
#     bash scripts/check-migrations.sh [base]      # default: origin/main
set -uo pipefail
BASE="${1:-origin/main}"
if ! FORK=$(git merge-base "$BASE" HEAD 2>/dev/null); then
  echo "check-migrations: no common commit with $BASE, so nothing was checked" >&2
  [ -z "${CI:-}" ]
  exit
fi
# Against the working tree, so an edit is caught before it is committed.
if ! CHANGED=$(git diff --name-status --no-renames --diff-filter=MD "$FORK" -- '*migrations/*.sql'); then
  exit 1
fi
if [ -n "$CHANGED" ]; then
  echo "check-migrations: already on main, so already run: write a new migration instead of changing these" >&2
  printf '%s\n' "$CHANGED" | sed 's/^/    /' >&2
  exit 1
fi
echo "check-migrations: every migration on main is unchanged"
