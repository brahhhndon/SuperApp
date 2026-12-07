#!/bin/bash
# Rebuild .env from .env.example, keeping every value you already had.
#
#     bash scripts/refresh-env.sh
#
# Writes .env.new and stops. It never touches .env — moving the new file into
# place is a second, deliberate step, and the diff is worth reading first.
#
# Why this exists: .env.example is the annotated, complete list of what the
# compose file reads, and it grows as features land. A .env written three
# deploys ago is missing whatever arrived since, silently — every one of those
# settings falls back to a default that may not be the one you want. Comparing
# thirty-odd variables by hand is exactly the job a script should do.
#
# Values are never printed. The report gives names only: which were carried,
# which are new and still blank, and which you have that the template dropped.
#
# Deliberately no associative arrays: macOS ships bash 3.2, and a maintenance
# script that cannot be tested where it is written is a script that gets
# committed broken.

set -uo pipefail
# Every file this writes holds secrets: created owner-only, whatever the shell's
# umask (review Nov 15, server-deploy F5: `> tmp && mv` left .env at 0644).
umask 077

REPO="$(cd "$(dirname "$0")/.." && pwd)"
ENV_FILE="${ENV_FILE:-$REPO/.env}"
TEMPLATE="${TEMPLATE:-$REPO/.env.example}"
OUT="${OUT:-$REPO/.env.new}"

if [ -t 1 ]; then
  G=$'\e[32m'; Y=$'\e[33m'; B=$'\e[1m'; D=$'\e[2m'; N=$'\e[0m'
else
  G=''; Y=''; B=''; D=''; N=''
fi

[ -f "$TEMPLATE" ] || { echo "no .env.example at $TEMPLATE"; exit 1; }
[ -f "$ENV_FILE" ] || { echo "no .env yet — copy .env.example to .env and fill it in"; exit 1; }

# Everything after the first "=" is the value, so a value containing "=" (a
# base64 key, say) survives intact.
value_of() { grep -m1 "^$1=" "$ENV_FILE" | cut -d= -f2-; }
has_name()  { grep -q  "^$1=" "$ENV_FILE"; }

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
: > "$work/carried"; : > "$work/added"; : > "$work/blank"

: > "$OUT"
while IFS= read -r line || [ -n "$line" ]; do
  case "$line" in
    ''|'#'*)  printf '%s\n' "$line" >> "$OUT"; continue ;;
  esac
  name="${line%%=*}"
  case "$name" in
    *[!A-Za-z0-9_]*|'') printf '%s\n' "$line" >> "$OUT"; continue ;;
  esac
  printf '%s\n' "$name" >> "$work/template-names"

  if has_name "$name"; then
    value="$(value_of "$name")"
    printf '%s=%s\n' "$name" "$value" >> "$OUT"
    if [ -n "$value" ]; then echo "$name" >> "$work/carried"
    else echo "$name" >> "$work/blank"; fi
  else
    # New since your .env was written. Keeps the template's own default, which
    # is blank for anything secret.
    printf '%s\n' "$line" >> "$OUT"
    echo "$name" >> "$work/added"
  fi
done < "$TEMPLATE"

count() { [ -s "$1" ] && wc -l < "$1" | tr -d ' ' || echo 0; }
printf '%s%s carried over%s  %s%s new%s  %s%s present but empty%s\n' \
  "$G" "$(count "$work/carried")" "$N" \
  "$Y" "$(count "$work/added")" "$N" \
  "$D" "$(count "$work/blank")" "$N"

if [ -s "$work/added" ]; then
  printf '\n%sNew since your .env was written%s\n' "$B" "$N"
  while IFS= read -r n; do
    default="$(grep -m1 "^${n}=" "$TEMPLATE" | cut -d= -f2-)"
    if [ -n "$default" ]; then
      printf '  %-36s %s\n' "$n" "$default"
    else
      printf '  %-36s %s(blank — fill in if you want it)%s\n' "$n" "$Y" "$N"
    fi
  done < "$work/added"
fi

# Names in your .env that the template no longer mentions: a retired setting,
# or one that never belonged. Reported rather than dropped silently, and kept at
# the end of the file — guessing wrong about somebody's config is how data goes
# missing.
grep -oE '^[A-Za-z_][A-Za-z0-9_]*(?==)' -P "$ENV_FILE" 2>/dev/null \
  || sed -n 's/^\([A-Za-z_][A-Za-z0-9_]*\)=.*/\1/p' "$ENV_FILE" > "$work/env-names"
sort -u "$work/env-names" -o "$work/env-names"
sort -u "$work/template-names" -o "$work/template-names"
comm -23 "$work/env-names" "$work/template-names" > "$work/orphans"

if [ -s "$work/orphans" ]; then
  printf '\n%sIn your .env but not in the template%s\n' "$B" "$N"
  {
    printf '\n# ── Kept from your previous .env ────────────────────────────────\n'
    printf '# The template no longer mentions these. Most likely a setting that\n'
    printf '# was retired — SECRET_KEY and DB_PATH both were — so safe to delete\n'
    printf '# once you have looked. Preserved rather than dropped.\n'
  } >> "$OUT"
  while IFS= read -r n; do
    printf '  %-36s %s(kept at the end of .env.new)%s\n' "$n" "$D" "$N"
    printf '%s=%s\n' "$n" "$(value_of "$n")" >> "$OUT"
  done < "$work/orphans"
fi

printf '\n%sWrote %s%s — nothing has changed yet.\n' "$B" "$OUT" "$N"
printf '%sTo adopt it:%s\n' "$D" "$N"
printf '  cp %s %s.backup-$(date +%%F)\n' "$ENV_FILE" "$ENV_FILE"
printf '  mv %s %s\n' "$OUT" "$ENV_FILE"
printf '  cd %s && docker compose up -d\n' "$REPO"
