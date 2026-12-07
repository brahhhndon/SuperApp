#!/bin/bash
# Set values in .env without hand-editing six lines and hoping.
#
#     bash scripts/set-env.sh ACCESS_SHADOW_MODE=false OPENROUTER_MODEL=...
#
# Updates a name in place if it is already there, appends it under a dated
# heading if it is not, and backs the file up first. Prints names and what
# happened to them — never a value, so this is safe to run with the output in
# front of someone.
#
# **Do not pass a secret on the command line.** It lands in your shell history
# and in the process list. Pass the name with an empty value to have the line
# created for you, then fill it in with `nano`:
#
#     bash scripts/set-env.sh OLLAMA_API_KEY=
#     nano .env
#
# Applying a change is `docker compose up -d`. Not `restart`: compose resolves
# this file when it CREATES a container, and restart replays the values the
# existing one was born with — the edit looks saved and nothing says why the
# container disagrees.

set -uo pipefail
# Every file this writes holds secrets: created owner-only, whatever the shell's
# umask (review Nov 15, server-deploy F5: `> tmp && mv` left .env at 0644).
umask 077

REPO="$(cd "$(dirname "$0")/.." && pwd)"
ENV_FILE="${ENV_FILE:-$REPO/.env}"

[ -f "$ENV_FILE" ] || { echo "no file at $ENV_FILE"; exit 1; }
[ "$#" -gt 0 ] || { echo "nothing to set — pass NAME=VALUE arguments"; exit 1; }

# Every run, not every changed run. The cost is a few kilobytes; the thing it
# protects against is a bad pattern eating a file that holds credentials you
# cannot re-derive.
BACKUP="$ENV_FILE.$(date +%Y%m%d-%H%M%S).bak"
cp "$ENV_FILE" "$BACKUP"

changed=0
for pair in "$@"; do
  case "$pair" in
    *=*) ;;
    *) echo "  skipped: '$pair' is not NAME=VALUE"; continue ;;
  esac

  name="${pair%%=*}"
  value="${pair#*=}"

  case "$name" in
    [A-Za-z_]*) ;;
    *) echo "  skipped: '$name' is not a variable name"; continue ;;
  esac

  # Written with awk rather than sed -i: a value containing / or & is a
  # replacement-string metacharacter in sed, and OAuth redirect URIs and model
  # slugs contain slashes constantly. awk takes the value as data.
  if grep -q "^${name}=" "$ENV_FILE"; then
    existing="$(grep -m1 "^${name}=" "$ENV_FILE")"
    if [ "$existing" = "${name}=${value}" ]; then
      echo "  $name unchanged"
      continue
    fi
    # Through ENVIRON, not -v: awk -v reads backslash escapes, so a value with
    # \n or \\ in it was silently rewritten.
    n="$name" v="$value" awk '
      index($0, ENVIRON["n"] "=") == 1 && !done { print ENVIRON["n"] "=" ENVIRON["v"]; done = 1; next }
      { print }
    ' "$ENV_FILE" > "$ENV_FILE.tmp" && mv "$ENV_FILE.tmp" "$ENV_FILE"
    echo "  $name updated"
  else
    # Appended under a heading rather than silently at the end, so a file
    # edited this way still reads like something a person wrote.
    if ! grep -q "^# ── Added by set-env.sh" "$ENV_FILE"; then
      printf '\n# ── Added by set-env.sh ─────────────────────────────────────────────────────\n' >> "$ENV_FILE"
    fi
    printf '%s=%s\n' "$name" "$value" >> "$ENV_FILE"
    echo "  $name added"
  fi
  changed=$((changed + 1))
done

echo
if [ "$changed" -eq 0 ]; then
  rm -f "$BACKUP"
  echo "nothing changed; no backup kept"
else
  echo "backup: $BACKUP"
  echo
  echo "Apply with:  docker compose up -d"
fi
