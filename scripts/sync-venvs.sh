#!/bin/bash
# Bring the five local virtualenvs up to what the container would install.
#
#     bash scripts/sync-venvs.sh
#
# Every requirement in this repo is a *range* — `SQLAlchemy>=2.0,<2.1`,
# `PyJWT[crypto]>=2.8,<3.0` — so the image resolves to the newest matching
# release every time it is rebuilt, and the container is always current. A
# local virtualenv is not: it holds whatever was newest on the day it was
# created, and nothing ever moves it.
#
# That gap is quiet and it points the wrong way. The suite passing locally
# means "it works against the versions on this laptop", which was PyJWT 2.13
# while the deployment ran 2.15 — so the guard was answering a slightly
# different question from the one being asked of it, and would keep saying yes
# right up until a release in that range broke something.
#
# Read-only apart from the upgrades themselves, and safe to run at any time:
# pip resolves against the same requirements files the Dockerfile uses.

set -uo pipefail
cd "$(dirname "$0")/.." || exit 1

# virtualenv -> the requirements it should satisfy. kitchen's is `.venv-py`
# rather than `.venv`, a difference that predates the merge.
sync() {
  local venv="$1"
  shift
  if [ ! -x "$venv/bin/pip" ]; then
    printf '  %-24s no virtualenv\n' "$venv"
    return 0
  fi
  printf '  %-24s ' "$venv"
  local args=()
  for file in "$@"; do
    [ -f "$file" ] && args+=(-r "$file")
  done
  if "$venv/bin/pip" install -q --upgrade "${args[@]}" >/dev/null 2>&1; then
    echo "up to date"
  else
    echo "FAILED — run without -q to see why"
    return 1
  fi
}

FAILED=0
sync .venv                   requirements.txt apps/career/requirements.txt || FAILED=1
sync apps/dining/.venv       requirements.txt apps/dining/requirements.txt || FAILED=1
sync apps/city/.venv         requirements.txt apps/city/requirements.txt   || FAILED=1
sync apps/kitchen/.venv-py   requirements.txt apps/kitchen/requirements.txt || FAILED=1

echo
echo "  What each one now has of the shared pins:"
for venv in .venv apps/dining/.venv apps/city/.venv apps/kitchen/.venv-py; do
  [ -x "$venv/bin/pip" ] || continue
  printf '    %-24s ' "$venv"
  "$venv/bin/pip" list 2>/dev/null \
    | grep -iE "^(PyJWT|SQLAlchemy|fastapi|httpx) " \
    | awk '{printf "%s %s  ", $1, $2}'
  echo
done

echo
[ "$FAILED" = "0" ] && echo "  Now run: bash scripts/check-all.sh"
exit "$FAILED"
