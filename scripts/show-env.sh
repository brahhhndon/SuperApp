#!/bin/bash
# Print .env with its comments, and every secret replaced by its length.
#
#     bash scripts/show-env.sh
#
# For pasting into a conversation, an issue, or a note to yourself. Comments
# are half of what makes the file readable, so they survive; anything whose
# name looks like a credential does not.
#
# The character count is deliberate rather than a bare "set". A truncated paste
# is one of the commoner ways a key fails, and `<set, 12 chars>` on something
# that should be 40-odd diagnoses it at a glance while revealing nothing.
#
# The summary at the end answers the other half of the question. Printing the
# file says what is in it and is silent about what is not — a provider never
# added produces no line at all, which reads identically to one you forgot.
# The expected names come from .env.example rather than a list in here, so a
# key documented there is one this notices the absence of, automatically.

set -uo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
ENV_FILE="${1:-$REPO/.env}"

[ -f "$ENV_FILE" ] || { echo "no file at $ENV_FILE"; exit 1; }

# Names matching this are shown as a length. Widened rather than narrowed when
# in doubt: an over-redacted line costs a follow-up question, an under-redacted
# one costs a key rotation.
#
# ACCOUNT_ID was added after a real paste printed CLOUDFLARE_ACCOUNT_ID in full.
# It is not a key, which is exactly why it slipped through — but it is half of a
# credential pair, it travels in the request URL rather than a header, and the
# person pasting had asked for the keys to be hidden. `CLIENT_ID` was already
# here for the same reason; `ACCOUNT_ID` is the same shape of thing.
#
# Hostnames are deliberately NOT redacted — CF_TEAM_DOMAIN, OAUTH_REDIRECT_URI
# and WEB_SEARCH_SEARXNG_URL print in full. They identify the deployment but
# cannot be used without a credential, and the redirect URI in particular has to
# be readable: matching it against what Google has registered is the whole
# diagnosis for `redirect_uri_mismatch`.
#
# A URL that IS a credential is the exception (review Nov 15, server-deploy F11):
# NOTIFY_URL's ntfy topic is the password to his notifications, and the
# Healthchecks ping URLs carry ping keys. R2_ENDPOINT has the account id in its
# host, PUSH_CONTACT is an address, and ATTRIBUTION_NOTION_USERS names people.
SECRETS='KEY|TOKEN|SECRET|PASSWORD|AUD|EMAIL|CLIENT_ID|ACCOUNT_ID|NOTIFY_URL|HEALTHCHECKS|_PING|ENDPOINT|CONTACT|_USERS'

# Names that match the pattern above and are plainly not credentials. Kept as
# an explicit list rather than by weakening the pattern: `SKINT_MAX_TOKENS`
# matched on TOKEN and printed as `<set, 4 chars>`, which is a redacted
# integer — noise that costs the follow-up question the redaction was supposed
# to save. Anything added here should be obviously a count or a limit.
NOT_SECRETS='_MAX_TOKENS$|_TOKENS_PER_|^MAX_TOKENS$'

# Two things here are load-bearing and were both wrong.
#
# **The assignment pattern allows leading whitespace.** It used to be anchored as
# `^[A-Za-z_]`, so ` NVIDIA_API_KEY=nvapi-...` did not match the rule at all and
# fell through to the catch-all, which printed the line — **the key in full, from
# the one script whose entire job is being safe to paste.** A leading space is not
# exotic: uncommenting a line in nano leaves `# FOO=bar` as ` FOO=bar`, the hash
# gone and the space kept, and compose tolerates it so nothing else complains.
#
# **The catch-all no longer prints.** A line this cannot parse might hold
# anything, and printing it was the mechanism above. Anything that is not a
# comment, a blank or a NAME=VALUE assignment is reported as unparseable and
# withheld — which also tells you the file has a line worth looking at.
#
# The name is matched with its whitespace stripped and *printed* with it intact,
# so the redaction is correct and the stray space is still visible to you.
awk -v secrets="$SECRETS" -v allowed="$NOT_SECRETS" '
  /^[[:space:]]*#/ || /^[[:space:]]*$/ { print; next }
  /^[[:space:]]*[A-Za-z_][A-Za-z0-9_]*=/ {
    eq   = index($0, "=")
    lhs  = substr($0, 1, eq - 1)
    val  = substr($0, eq + 1)
    name = lhs
    gsub(/[[:space:]]/, "", name)
    if (val == "")            { print lhs "="; next }
    if (name ~ secrets && name !~ allowed) {
      print lhs "=<set, " length(val) " chars>"; next
    }
    print; next
  }
  { print "<line " NR ": not a comment or an assignment, withheld>" }
' "$ENV_FILE"

# ── What is set, and what is not ─────────────────────────────────────────────

TEMPLATE="$REPO/.env.example"
[ -f "$TEMPLATE" ] || exit 0

echo
echo "── Providers ──────────────────────────────────────────────────────────"

# Two blocks rather than one alphabetical wall. The question this script gets
# asked is almost always "which providers am I missing", and burying those
# among thirty scheduler and access-gate settings answers it slowly.
MODEL_VARS='_API_KEY$|_AI_API_TOKEN$|^CLOUDFLARE_ACCOUNT_ID$|_MODEL$|^LLM_'

report() {
  name="$1"
  line="$(grep -m1 "^${name}=" "$ENV_FILE" 2>/dev/null || true)"
  if [ -z "$line" ]; then
    printf "  %-28s not in .env\n" "$name"
  elif [ "$line" = "${name}=" ]; then
    printf "  %-28s blank\n" "$name"
  else
    printf "  %-28s set\n" "$name"
  fi
}

NAMES="$(awk -F= '/^[A-Za-z_][A-Za-z0-9_]*=/ { print $1 }' "$TEMPLATE" | sort -u)"

echo "$NAMES" | grep -E "$MODEL_VARS" | while read -r name; do report "$name"; done

echo
echo "── Everything else ────────────────────────────────────────────────────"
echo "$NAMES" | grep -vE "$MODEL_VARS" | while read -r name; do report "$name"; done
