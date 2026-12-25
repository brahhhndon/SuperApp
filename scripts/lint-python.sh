#!/bin/bash
# Ruff, then ty, over the Python (ruff.toml, ty.toml). Reads only; changes nothing. About 5 seconds.
#
#     bash scripts/lint-python.sh
#
# The versions are requirements-lint.txt's. uv runs them from its own cache, so no virtualenv here
# gains a package; without uv (CI) they are the ones on PATH, from `pip install -r requirements-lint.txt`.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1

tool() {
  local name="$1"; shift
  local version
  version=$(sed -n "s/^$name==//p" requirements-lint.txt)
  [ -n "$version" ] || { echo "requirements-lint.txt pins no $name" >&2; return 2; }
  if command -v uvx >/dev/null 2>&1; then
    uvx "$name@$version" "$@"
  elif command -v "$name" >/dev/null 2>&1; then
    "$name" "$@"
  else
    echo "no uv and no $name: pip install -r requirements-lint.txt" >&2
    return 2
  fi
}

# ty reads the installed packages' types: .venv-image here, or the main checkout's when this is a
# worktree without one, or (CI) the python that has the lock installed.
PY=.venv-image/bin/python
if [ ! -x "$PY" ]; then
  main_root=$(dirname "$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null || echo .)")
  PY="$main_root/.venv-image/bin/python"
  [ -x "$PY" ] || PY=$(command -v python || command -v python3)
fi

fail=0
tool ruff check . || fail=1
tool ty check --python "$PY" --output-format concise || fail=1
exit "$fail"
