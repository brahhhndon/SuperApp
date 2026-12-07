#!/bin/bash
# Run a section's suite as if it were N days from now.
#
#     bash scripts/test-in-the-future.sh 30          # every section
#     bash scripts/test-in-the-future.sh 30 dining   # just one
#
# Answers "what will break next month" before next month. Three tests in this
# repo have expired rather than failed, each discovered by someone running the
# suite on the wrong day — a fixture whose premise has a date in it is a test
# that fails on the calendar rather than on a change.
#
# A failure here is a lead, not a verdict: read it before believing it.
#
# Its first run, on 2026-09-23 at +45 days, reported twenty-two failures. All
# twenty-two were the harness — three separate bugs in future_clock.py, each
# written up at its cause in that file. The two real problems in the repo were
# invisible underneath them:
#
#   apps/career/coach.py   `review(today=...)` was honored when describing the
#                          arc and ignored when measuring how long a role had
#                          run, so a review generated for one month could
#                          report durations as of another
#   apps/dining tests      three asserted seeded sample sizes that the 365-day
#                          recency window would have aged out around Jul 2027,
#                          and the first to fail left state behind that failed
#                          the next test for an unrelated reason
#
# As of 2026-09-24 all five suites passed at +45, +200, +400 and +1200 days.
# That claim was weaker than it read (Nov 20): the clock left `date.today()`
# in the present, Money and Trip (the most date logic) were not run at all,
# and the script exited 0 whatever pytest said. All three are fixed below and
# in future_clock.py. If this starts printing a list of known artefacts again,
# fix the harness before triaging the failures.
#
# Exits 1 if any suite failed or had no virtualenv to run on.
# FUTURE_PYTHON=/path/to/python runs every suite on that one interpreter (the
# image's, .venv-image/bin/python) instead of each section's own.

set -uo pipefail
DAYS="${1:-30}"
ONLY="${2:-}"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO"
status=0

# The plugin is named by *file* rather than by module path. A section whose
# pytest sets its own rootdir does not have the repo on sys.path, and
# `-p tests.support.future_clock` then fails to import before a single test
# runs — which reads like the harness is broken rather than absent.
run() {
  local name="$1" python="${FUTURE_PYTHON:-$2}"
  shift 2
  [ -n "$ONLY" ] && [ "$ONLY" != "$name" ] && return 0
  # A suite that could not run is not a suite that passed.
  [ -x "$python" ] || { printf '  %-8s no virtualenv at %s\n' "$name" "$python"; status=1; return 0; }
  printf '── %s, %s days ahead ──\n' "$name" "$DAYS"
  # Paths unquoted on purpose: core runs three of them. pipefail is set, so
  # pytest's status survives the tail. Run as check-all.sh runs them, from the
  # repo root with pytest's own rootdir and import mode: `--rootdir` and
  # `--import-mode=importlib` here broke every test that imports a sibling
  # test module (`from test_api import ...`, `import fake_s3`), at +0 days
  # as much as at +45 (Nov 20).
  OFFSET_DAYS="$DAYS" "$python" -m pytest "$@" -q \
    -p "no:cacheprovider" -p "future_clock" \
    2>&1 | tail -4 || { status=1; printf '  %s FAILED at +%s days\n' "$name" "$DAYS"; }
  echo
}

# The plugin's own directory, so `-p future_clock` resolves by bare module
# name whatever rootdir a section's pytest picks. Exported rather than set per
# command: an inline assignment in the run function shadows this one, which is
# how the first version imported nothing.
export PYTHONPATH="$REPO/tests/support:$REPO"

run core    "$REPO/.venv/bin/python"             tests core server
run career  "$REPO/.venv/bin/python"             apps/career
# Trip and Money run in core's virtualenv, as check-all.sh runs them.
run trip    "$REPO/.venv/bin/python"             apps/trip
run money   "$REPO/.venv/bin/python"             apps/money
run dining  "$REPO/apps/dining/.venv/bin/python" apps/dining
run city    "$REPO/apps/city/.venv/bin/python"   apps/city
# kitchen's virtualenv is .venv-py, not .venv — a difference that predates the
# merge and is load-bearing for nothing except this line.
run kitchen "$REPO/apps/kitchen/.venv-py/bin/python" apps/kitchen

exit $status
