#!/bin/bash
# Print the Notion webhook's verification token, once, to paste into Notion.
#
#     cd <app-dir> && bash scripts/notion-webhook-token.sh --expect   # first: open the setup window
#     cd <app-dir> && bash scripts/notion-webhook-token.sh            # then: show the token
#
# The app keeps a verification token only while a setup window is open
# (core/notion_webhook.py, 15 minutes, closed by the token's arrival): an
# unsolicited one is refused, so nobody can plant theirs before you set it up.
# `--expect` opens it, inside the container and as the app's user.
#
# Notion sends the token to /hooks/notion when the subscription is created;
# the app keeps it in data/notion-webhook.json (owner-readable only) and uses
# it to check every delivery's signature. This is the one place it is shown.
# Run it on the server, in your own terminal; don't paste the output anywhere
# but Notion's Verify box. docs/runbooks/notion-webhook.md has the steps.

set -uo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
FILE="$REPO/data/notion-webhook.json"
CONTAINER="${CONTAINER:-super-app}"

if [ "${1:-}" = "--expect" ]; then
  docker exec -u 99:100 "$CONTAINER" python -m core.notion_webhook expect "${2:-15}"
  exit $?
fi

if [ ! -f "$FILE" ]; then
  echo "No token has arrived yet. Open the window (bash scripts/notion-webhook-token.sh --expect),"
  echo "create the subscription in Notion (or press Resend token in its Verify box), then run this again."
  exit 1
fi

python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["verification_token"])' "$FILE"
