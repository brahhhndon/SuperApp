#!/usr/bin/env bash
# PostToolUse hook: check the file Claude just edited.
# Exit 2 with a message on stderr feeds the problem back to Claude; exit 0 lets it continue.
# Portable (POSIX character classes, no GNU-only \s or \b) so it behaves the same on macOS and Linux.
#
# Two modes:
#   lenient (default)  blocks only things that are wrong from day one: transition: all, a second
#                      overlay library, Notion calls from client code, legacy Notion database queries.
#                      stylelint runs with stylelint.lenient.config.mjs if that file exists.
#   strict             once phase 1 has migrated the codebase and created .claude/hooks/STRICT:
#                      also raw colors, px font sizes, raw width media queries, blur on the frame,
#                      and the full stylelint config.
set -uo pipefail

INPUT="$(cat)"
FILE="$(printf '%s' "$INPUT" | node -e '
  let s = ""; process.stdin.on("data", d => s += d).on("end", () => {
    try { const j = JSON.parse(s); process.stdout.write((j.tool_input && j.tool_input.file_path) || ""); }
    catch { process.stdout.write(""); }
  });')"

[ -z "$FILE" ] && exit 0
[ -f "$FILE" ] || exit 0
ROOT="${CLAUDE_PROJECT_DIR:-$(pwd)}"
cd "$ROOT" || exit 0
# The frontend (and its node_modules, eslint and stylelint) lives in web/.
WEB="$ROOT/web"

case "$FILE" in
  */node_modules/*|*/dist/*|*/.claude/*|*/docs/*) exit 0 ;;
esac

PROBLEMS=""
add() { PROBLEMS="${PROBLEMS}${1}"$'\n'; }
STRICT=0; [ -f "$ROOT/.claude/hooks/STRICT" ] && STRICT=1

# Patterns (ERE with POSIX classes only).
RE_COLOR=':[^;{]*(#[0-9a-fA-F]{3,8}([^0-9a-zA-Z_-]|$)|(^|[^a-zA-Z-])(rgba?|hsla?|oklch|oklab|lab|lch)\(|color\(display-p3)'
RE_PXFONT='font-size:[[:space:]]*[0-9.]+px'
RE_TRANS_ALL='transition(-property)?:[[:space:]]*all([^a-zA-Z0-9-]|$)'
RE_WIDTH_MQ='@media[^{]*\((min-|max-)?width'
RE_FRAME_BLUR='\.(dock|topbar|top-bar|frame)[^{]*\{[^}]*backdrop-filter'

case "$FILE" in
  *.css)
    base="$(basename "$FILE")"
    if grep -nE "$RE_TRANS_ALL" "$FILE" >/dev/null; then
      add "transition: all in $FILE. Name the properties (transform, opacity):"
      add "$(grep -nE "$RE_TRANS_ALL" "$FILE" | head -5)"
    fi
    if [ "$STRICT" = 1 ]; then
      if [[ "$base" != tokens*.css && "$base" != palette*.css && "$base" != media.css ]]; then
        if grep -nE "$RE_COLOR" "$FILE" >/dev/null; then
          add "Raw color value in $FILE. Use a token (var(--…)); only the token files may hold raw colors:"
          add "$(grep -nE "$RE_COLOR" "$FILE" | head -5)"
        fi
        if grep -nE "$RE_PXFONT" "$FILE" >/dev/null; then
          add "Raw px font-size in $FILE. Use a type token:"
          add "$(grep -nE "$RE_PXFONT" "$FILE" | head -5)"
        fi
        if grep -nE "$RE_WIDTH_MQ" "$FILE" >/dev/null; then
          add "Raw width media query in $FILE. Use @media (--medium|--expanded|--large|--xl):"
          add "$(grep -nE "$RE_WIDTH_MQ" "$FILE" | head -5)"
        fi
      fi
      # Flatten the file so multi-line rules are caught.
      if tr '\n' ' ' < "$FILE" | grep -qE "$RE_FRAME_BLUR"; then
        add "backdrop-filter on the frame (dock, top bar) in $FILE. The frame is solid."
      fi
      if [ -x "$WEB/node_modules/.bin/stylelint" ]; then
        OUT="$(cd "$WEB" && node_modules/.bin/stylelint "$FILE" 2>&1)" || add "stylelint:"$'\n'"$OUT"
      fi
    elif [ -x "$WEB/node_modules/.bin/stylelint" ] && [ -f "$WEB/stylelint.lenient.config.mjs" ]; then
      OUT="$(cd "$WEB" && node_modules/.bin/stylelint --config stylelint.lenient.config.mjs "$FILE" 2>&1)" || add "stylelint:"$'\n'"$OUT"
    fi
    ;;
  *.ts|*.tsx|*.js|*.jsx|*.mjs|*.cjs)
    if grep -nE "from ['\"](cmdk|vaul|@radix-ui/[^'\"]+)['\"]" "$FILE" >/dev/null; then
      add "Overlay library import in $FILE. Use Base UI (@base-ui/react); see .claude/rules/components.md."
    fi
    # Client code only: the web app's src/, not the Python server.
    if [[ "$FILE" == "$WEB/src/"* ]] && grep -nE "api\.notion\.com|@notionhq/client" "$FILE" >/dev/null; then
      add "Notion access from client code in $FILE. The browser never calls Notion; go through the app API."
    fi
    if grep -nE "/v1/databases/[^\"'\` ]*/query" "$FILE" >/dev/null; then
      add "Legacy Notion database query in $FILE. Use /v1/data_sources/:id/query on API 2026-03-11."
    fi
    if [[ "$FILE" == "$WEB/"* ]] && [ -x "$WEB/node_modules/.bin/eslint" ] && ls "$WEB"/eslint.config.* >/dev/null 2>&1; then
      OUT="$(cd "$WEB" && node_modules/.bin/eslint "$FILE" 2>&1)" || add "eslint:"$'\n'"$OUT"
    fi
    ;;
esac

if [ -n "$PROBLEMS" ]; then
  printf 'Fix before continuing (from .claude/hooks/lint-changed.sh):\n%s' "$PROBLEMS" >&2
  exit 2
fi
exit 0
