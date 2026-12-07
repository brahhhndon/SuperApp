#!/usr/bin/env bash
# Turn on the repo's git hooks (scripts/git-hooks/) for this clone.
#   bash scripts/install-hooks.sh
# A per-clone setting: the server's deployment clone never needs it.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
chmod +x scripts/git-hooks/*
git config core.hooksPath scripts/git-hooks
echo "git hooks on: $(git config core.hooksPath)"
