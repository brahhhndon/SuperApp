#!/bin/bash
# Rebuild .env from .env.example, keeping every value you already have.
#
#     bash scripts/sync-env.sh            # show what would change
#     bash scripts/sync-env.sh --write    # do it
#
# Your .env was copied from the template once and has drifted since: variables
# added to the template are missing from it, and the comments explaining the
# ones you do have are whatever they said the day you copied. Those comments
# are most of what makes the file readable a year later, and they are the part
# that silently goes stale.
#
# This takes the template's structure and comments, and fills in your values.
# Nothing you have set is lost: a variable in your .env that the template does
# not mention is carried over under its own heading rather than dropped.
#
# **It never prints a value.** The summary names variables and says what
# happened to them, so this is safe to run with someone looking over your
# shoulder — which is the whole reason it exists rather than pasting the file
# into a conversation and pasting a new one back. Do not do that: a redacted
# file pasted back replaces your keys with the word "redacted".

set -uo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
ENV_FILE="${ENV_FILE:-$REPO/.env}"
TEMPLATE="${TEMPLATE:-$REPO/.env.example}"
WRITE=""
[ "${1:-}" = "--write" ] && WRITE=1

[ -f "$ENV_FILE" ] || { echo "no file at $ENV_FILE"; exit 1; }
[ -f "$TEMPLATE" ] || { echo "no template at $TEMPLATE"; exit 1; }

OUT="$(mktemp)"
trap 'rm -f "$OUT"' EXIT

awk -v envfile="$ENV_FILE" '
  BEGIN {
    # Read the existing values first. Split on the FIRST = only: a value may
    # contain one, and several here do.
    while ((getline line < envfile) > 0) {
      if (line ~ /^[A-Za-z_][A-Za-z0-9_]*=/) {
        eq = index(line, "=")
        name = substr(line, 1, eq - 1)
        have[name] = substr(line, eq + 1)
        seen[name] = 1
      }
    }
    close(envfile)
  }

  # A *commented* assignment — the template documents a setting without
  # turning it on, which is how every optional model override is written. If
  # you have set it, the value belongs here under its explanation rather than
  # in a nameless block at the bottom of the file.
  #
  # At most ONE space after the hash. That is the difference between a
  # commented setting and an example inside a paragraph:
  #
  #     # NOTIFY_URL=                                     <- the setting
  #     #   NOTIFY_URL=https://ntfy.sh/<something>        <- an example of it
  #
  # A looser pattern matched both, and would have written your value into the
  # middle of the sentence explaining it — twice, since the paragraph and the
  # setting are two lines. Caught by counting how many settings the template
  # appears to declare and finding two of them declared twice.
  /^#[[:space:]]?[A-Za-z_][A-Za-z0-9_]*=/ {
    line = $0
    sub(/^#[[:space:]]*/, "", line)
    eq = index(line, "=")
    name = substr(line, 1, eq - 1)
    if (name in emitted) { print $0; next }
    intemplate[name] = 1
    if (name in have) { print name "=" have[name]; kept[name] = 1; emitted[name] = 1 }
    else              { print $0 }          # left commented: still just docs
    next
  }

  # A template assignment: keep the name and comment, take your value.
  /^[A-Za-z_][A-Za-z0-9_]*=/ {
    eq = index($0, "=")
    name = substr($0, 1, eq - 1)
    if (name in emitted) { next }           # the template declared it twice
    intemplate[name] = 1
    if (name in have) { print name "=" have[name]; kept[name] = 1 }
    else              { print $0;                  added[name] = 1 }
    emitted[name] = 1
    next
  }
  { print }

  END {
    # Anything you set that the template has never heard of. Carried rather
    # than dropped — the template is a starting point, not an allow-list.
    first = 1
    for (name in seen) {
      if (name in intemplate) continue
      if (first) {
        printf "\n# ── Yours, not in the template ──────────────────────────────────────────────\n"
        first = 0
      }
      print name "=" have[name]
      extra[name] = 1
    }

    # The report goes to stderr so stdout stays a clean file.
    nk = na = ne = 0
    for (n in kept)  nk++
    for (n in added) na++
    for (n in extra) ne++
    printf "  %d kept from your .env\n", nk               > "/dev/stderr"
    for (n in added) printf "  + %-28s new, at the template default\n", n > "/dev/stderr"
    for (n in extra) printf "  ~ %-28s yours, kept\n", n                  > "/dev/stderr"
  }
' "$TEMPLATE" > "$OUT"

echo
if [ -z "$WRITE" ]; then
  echo "Nothing written. Re-run with --write to apply:"
  echo "  bash scripts/sync-env.sh --write"
  exit 0
fi

BACKUP="$ENV_FILE.$(date +%Y%m%d-%H%M%S).bak"
cp "$ENV_FILE" "$BACKUP"
cp "$OUT" "$ENV_FILE"
echo "written. backup: $BACKUP"
echo
echo "Apply with:  docker compose up -d"
