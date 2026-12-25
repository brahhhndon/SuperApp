#!/bin/bash
# Every suite in the repo, with an exit code that means something.
#
#     bash scripts/check-all.sh
#     bash scripts/check-all.sh --quick          # skip the web suite (~19s)
#     bash scripts/check-all.sh --image-python   # the four Python suites on 3.15 (pre-push's default)
#
# This exists because of a specific mistake, made twice in one session:
#
#     pytest apps/dining -q | tail -1 && git commit ...
#
# A pipeline reports the exit status of its *last* command, so `tail` succeeds
# whatever pytest thought, the `&&` is satisfied, and a failing suite is
# committed. The output even says "1 failed" — it scrolls past above the line
# you asked for. A check whose result you read rather than act on is not a
# check, and the fix is to make the machine act on it.
#
# Five virtualenvs, because that is what this repo has: the root one runs core,
# server and career; dining, city and kitchen each have their own, and
# kitchen's is `.venv-py` rather than `.venv`.
#
# All five are Python 3.15.2 since 2026-11-20 (the image is 3.15.3). They were 3.9 until then, which capped
# FastAPI at an old release while the image ran a newer one: CI on main was red for eight pushes in
# October 2026 while every Mac was green, for exactly that reason. `--image-python` runs the four Python
# suites on one virtualenv holding the image's own lock, the way the Dockerfile installs it:
#
#     uv venv -p 3.15.2 .venv-image
#     uv pip install -p .venv-image/bin/python --require-hashes -r requirements.lock
#     uv pip install -p .venv-image/bin/python -r requirements-dev.txt \
#         -r apps/dining/requirements-dev.txt -r apps/kitchen/requirements-dev.txt \
#         -r apps/city/requirements-dev.txt -r server/requirements-dev.txt
#
# (uv leaves a locked package that already satisfies a dev file's range alone.) The per-app venvs are
# made the same way, each from the whole lock.

set -uo pipefail
cd "$(dirname "$0")/.." || exit 1

QUICK=0
IMAGE_PYTHON=0
for arg in "$@"; do
  case "$arg" in
    --quick) QUICK=1 ;;
    --image-python) IMAGE_PYTHON=1 ;;
    *) echo "unknown flag: $arg" >&2; exit 2 ;;
  esac
done
# .venv-image here, or the main checkout's when this is a worktree without one.
IMG_PY=.venv-image/bin/python
if [ ! -x "$IMG_PY" ]; then
  main_root=$(dirname "$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null || echo .)")
  [ -x "$main_root/.venv-image/bin/python" ] && IMG_PY="$main_root/.venv-image/bin/python"
fi
if [ "$IMAGE_PYTHON" = "1" ] && [ ! -x "$IMG_PY" ]; then
  echo "no .venv-image — the header of this script says how to make one" >&2
  exit 2
fi

FAILED=()
PASSED=0

run() {
  local name="$1" command="$2"
  printf '── %-8s ' "$name"
  local output
  if output=$(eval "$command" 2>&1); then
    # The counts lines, not the last line — vitest ends with a timing summary
    # and pytest does not, so "tail -1" reports two different things. Every
    # counts line, joined: web's `npm test` is two vitest runs (the main suite,
    # then the late-effects run), and the last line alone named only the second.
    printf '%s\n' "$(printf '%s' "$output" \
      | grep -E '[0-9]+ passed|Tests +[0-9]+' | sed 's/^ *//' | awk 'NR > 1 { printf " · " } { printf "%s", $0 }')"
    PASSED=$((PASSED + 1))
  else
    printf 'FAILED\n'
    # The failures themselves, not the summary line — the whole point is that
    # the summary is what got read last time.
    printf '%s\n' "$output" | grep -E "^(FAILED|ERROR)|^ *×" | head -20 | sed 's/^/     /'
    # And the whole run, kept: the lines above name a test but not why it failed, and a
    # failure that does not repeat (a hook's first pass, Nov 19) can't be run again to see.
    local kept
    if kept=$(mktemp "${TMPDIR:-/tmp}/check-all-$name.XXXXXX"); then
      printf '%s\n' "$output" > "$kept"
      printf '     whole output: %s\n' "$kept"
    fi
    FAILED+=("$name")
  fi
}

run schema "bash scripts/check-migrations.sh"
if [ "$IMAGE_PYTHON" = "1" ]; then
  echo "  (Python suites on $("$IMG_PY" --version), as the image runs them)"
  run core    "\"$IMG_PY\" -m pytest tests core server apps/career apps/trip apps/money -q"
  run dining  "\"$IMG_PY\" -m pytest apps/dining -q"
  run city    "\"$IMG_PY\" -m pytest apps/city -q"
  run kitchen "\"$IMG_PY\" -m pytest apps/kitchen -q"
else
  run core    ".venv/bin/python -m pytest tests core server apps/career apps/trip apps/money -q"
  run dining  "apps/dining/.venv/bin/python -m pytest apps/dining -q"
  run city    "apps/city/.venv/bin/python -m pytest apps/city -q"
  run kitchen "apps/kitchen/.venv-py/bin/python -m pytest apps/kitchen -q"
fi
# Ruff and ty (Dec 25 2026): a few seconds, so --quick has them too, and through it the pre-commit hook.
run lint-py "bash scripts/lint-python.sh"
# kitchen's lib/ is JavaScript and is imported by the *frontend* —
# `validateRecipe` and `coverLine` are called from App.jsx and
# MakeSomethingTab.jsx, and the Dockerfile copies the directory into the image.
# Its 36 tests live in apps/kitchen/tests/ and had their own vitest, run by
# nothing: a sixth suite guarding shipped code that no command executed.
#
# This repo already learned that lesson once, in the comment at the top of
# web/src/sections/kitchen/providers.js: "a guard only guards what you actually
# execute."
# --no-install: without apps/kitchen/node_modules, a bare npx fetched whatever vitest npm resolved
# instead of failing (review Nov 20).
[ "$QUICK" = "0" ] && run kit-js "cd apps/kitchen && npx --no-install vitest run"
[ "$QUICK" = "0" ] && run web "cd web && npm run --silent lint && npm run --silent lint:css && npm test --silent"

echo
if [ ${#FAILED[@]} -eq 0 ]; then
  echo "  all $PASSED suites pass"
  exit 0
fi
echo "  FAILING: ${FAILED[*]}"
exit 1
