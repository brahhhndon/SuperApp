#!/usr/bin/env bash
# Stop hook: before Claude finishes, run the fast checks if code changed.
# Exit 2 blocks the stop and feeds the failures back. Exits early on a repeat block
# (stop_hook_active) so it can't loop; Claude Code also caps consecutive blocks.
set -uo pipefail

INPUT="$(cat)"
ACTIVE="$(printf '%s' "$INPUT" | node -e '
  let s = ""; process.stdin.on("data", d => s += d).on("end", () => {
    try { process.stdout.write(String(JSON.parse(s).stop_hook_active === true)); }
    catch { process.stdout.write("false"); }
  });')"
[ "$ACTIVE" = "true" ] && exit 0

cd "${CLAUDE_PROJECT_DIR:-.}" || exit 0

# Only when source files changed in this working tree.
if command -v git >/dev/null 2>&1 && git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  CHANGED="$(git status --porcelain -- web/src web/package.json web/'*.config.*' apps core server tests scripts 2>/dev/null | head -1)"
  [ -z "$CHANGED" ] && exit 0
fi

# Only once the script exists (phase 1 adds it to web/package.json).
HAS="$(node -e 'try{const p=require("./web/package.json");process.stdout.write(p.scripts&&p.scripts["check:fast"]?"yes":"no")}catch{process.stdout.write("no")}')"
[ "$HAS" = "yes" ] || exit 0

# Ruff and ty when Python changed (a few seconds). The suites stay with pre-commit: they take minutes.
if [ -n "$(git status --porcelain -- '*.py' 2>/dev/null | head -1)" ]; then
  if ! OUT="$(bash scripts/lint-python.sh 2>&1)"; then
    printf 'scripts/lint-python.sh failed. Fix these before finishing:\n%s\n' "$(printf '%s' "$OUT" | tail -40)" >&2
    exit 2
  fi
fi

OUT="$(npm --prefix web run --silent check:fast 2>&1)"
if [ $? -ne 0 ]; then
  printf 'npm run check:fast failed. Fix these before finishing:\n%s\n' "$(printf '%s' "$OUT" | tail -60)" >&2
  exit 2
fi
exit 0
