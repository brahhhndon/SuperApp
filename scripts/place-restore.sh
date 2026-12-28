#!/bin/bash
# Put a downloaded off-site set where a new server's app looks for it, before its first start.
#
#     bash scripts/place-restore.sh <folder>      # from the app's folder; docs/runbooks/restore.md
#
# <folder> is what `python -m core.offsite download` wrote: <target>-<date>-<time>.db, the digests
# tarball and .env. Refuses to touch a server that already has any of it.
set -euo pipefail
FROM="${1:?usage: bash scripts/place-restore.sh <folder>}"
[ -d "$FROM" ] || { echo "no folder $FROM" >&2; exit 1; }
[ -f docker-compose.yml ] || { echo "run this in the app's folder" >&2; exit 1; }

live() {   # where a target's file lives, under data/ (core/restore_drill.py LIVE)
  case "$1" in
    tracker) echo dining/tracker.db ;;
    recipes) echo kitchen/recipes.db ;;
    saved-events) echo city/saved_events.db ;;
    source-health) echo city/source_health.db ;;
    career|trip|money) echo "$1/$1.db" ;;
    push|capture|mirror|notion-base|prefs|review|schedules|sync-notes|today) echo "$1.db" ;;
    digests) echo city/digests ;;
  esac
}

# Everything is checked before anything is written.
files=() places=() problems=0
for path in "$FROM"/*.db "$FROM"/*.tar.gz; do
  [ -e "$path" ] || continue
  name=$(basename "$path")
  target=$(printf '%s' "$name" | sed -E 's/-[0-9]{8}-[0-9]{6}(-[0-9]+)?\.(db|tar\.gz)$//')
  place=$(live "$target")
  if [ -z "$place" ]; then echo "  ? $name: not a file this app knows" >&2; problems=1; continue; fi
  if [ -e "data/$place" ]; then echo "  ! data/$place is already there" >&2; problems=1; fi
  for seen in ${places[@]+"${places[@]}"}; do
    if [ "$seen" = "$place" ]; then echo "  ! more than one $target in $FROM: keep the one you want" >&2; problems=1; fi
  done
  files+=("$name"); places+=("$place")
done
if [ "${#files[@]}" = 0 ]; then echo "no backups in $FROM" >&2; exit 1; fi
if [ -f "$FROM/.env" ] && [ -e .env ]; then echo "  ! .env is already there" >&2; problems=1; fi
if [ "$problems" != 0 ]; then echo "Nothing was changed." >&2; exit 1; fi

mkdir -p data/backups
for i in "${!files[@]}"; do
  name="${files[$i]}" place="${places[$i]}"
  cp "$FROM/$name" "data/backups/$name"
  mkdir -p "data/$(dirname "$place")"
  case "$name" in
    *.tar.gz) tar -xzf "$FROM/$name" -C "data/$(dirname "$place")" ;;
    *) cp "$FROM/$name" "data/$place" ;;
  esac
  echo "  $name -> data/$place"
done
if [ -f "$FROM/.env" ]; then
  install -m 600 "$FROM/.env" .env
  echo "  .env -> .env"
else
  echo "  no .env in $FROM: write one before you start the app" >&2
fi
chown -R "${PUID:-99}:${PGID:-100}" data
echo "Done. Next: docker compose up -d --build"
