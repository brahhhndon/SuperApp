# SuperApp: rules for Antigravity and other agents

Antigravity reads this file; Claude Code reads `CLAUDE.md`. The project's rules live in `CLAUDE.md` and are
inlined below, so there is one copy to keep current. Add a rule there, not here. This file only adds what an agent
other than Claude Code needs to know about working in this repo next to it.

@[Project rules](CLAUDE.md)

## Working next to Claude Code

The maintainer uses Claude Code and Antigravity on the same repo. Both of you push to GitHub and open PRs, and
both of you read each other's work there. Machine-specific details (where the main checkout is, which server
deploys it) live in `.agents/local.md` and `CLAUDE.local.md`, which are gitignored. Read them if they exist.
`<main-checkout>` below means that path.

- **Your own worktree and branch.** Never edit the main checkout or another agent's worktree. Start with
  `git -C <main-checkout> worktree add -b <branch> <path> origin/main`, then link the Python venv into it:
  `ln -s <main-checkout>/.venv <path>/.venv` (it is gitignored; the hooks need it).
- **Never `git stash`.** Every worktree shares one stash, so your stash can pop into someone else's work. To try a
  test without your change: `git diff > ../x.patch`, `git checkout -- <files>`, run it, `git apply ../x.patch`.
- **Never `git add -A` or `git add .`.** Stage files by name. Never `git reset --hard`. Never touch `.venv*`
  paths: `.venv*` symlinks are gitignored, and `scripts/check-all.sh` falls back to
  `<main-checkout>/.venv-image/bin/python` in worktrees.
- **Never `--no-verify`.** The git hooks (`scripts/git-hooks/`, on in every worktree) are the gate: pre-commit runs
  the fast suites and the privacy check, pre-push runs everything on the image's Python, the lock audit, the build
  and Playwright. If one blocks you, fix the cause. pre-push refuses a dirty tree (untracked files included) and
  any push other than the checked-out branch.
- **Claude Code's `.claude/` hooks don't run for you.** Before you say a change is done, run
  `bash scripts/check-all.sh` yourself and read its real exit code.
- **This repository is public.** Every commit, commit message, PR and issue can be read by anyone. Never put real
  personal data in any of them: no real names, amounts, accounts, addresses, booking codes, account or page IDs,
  hostnames or IPs. Tests and examples use made-up values (Robin and Jordan, Fabrikam, example.com). The
  pre-commit privacy check blocks known values from a local deny list; it can't catch everything.
- **No AI attribution.** No `Co-Authored-By` trailer and no "Generated with …" line in commit messages or PR
  descriptions.
- **Hand off through a PR.** Push one branch, open a PR with what changed, why, and what you ran. CI runs on it.
  Never merge, and never turn on auto-merge: the maintainer merges by hand when it is green.

## Testing

- The image runs Python 3.15.2 and SQLite 3.53.4. Test with `<main-checkout>/.venv-image/bin/python`, which
  matches the image. Read the `Dockerfile` for the real versions rather than assuming.
- New SQL must run on the image's SQLite, which can reject SQL another version accepts.
- Run single test files while you work; leave whole-suite runs to the hooks and `check-all.sh`.
- Never run Playwright's `--update-snapshots`. A visual change gets its own commit for the maintainer to approve.

## Things you must not do

- Don't open, print or ask for `.env` or any secret. Inspect settings by name and length:
  `bash scripts/show-env.sh`.
- Don't SSH to the deploy server or run anything there. Deploys are the maintainer's: give them the one
  pasteable command.
- Don't make requests to Resy, OpenTable, Tock, SevenRooms, Notion, Plaid, Gmail or any other service the app
  talks to. Tests use fakes, and a network guard fails any test that reaches out.
- Don't add a dependency without asking (see `docs/ARCHITECTURE.md` for the allowed list).

## Writing

- US spelling: color, center, favorite, in the app, docs, comments and replies.
- Commands for the maintainer are one pasteable line that includes the `cd`.
- Reviews: one finding per section with file:line, severity, confidence, a concrete failure scenario, the quoted
  code and a suggested fix. Real problems over volume.
