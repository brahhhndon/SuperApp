# Working on SuperApp

How to run it on your own machine, how the tests are organized, and what the git hooks and CI check. The house rules for code (tokens, components, accessibility) are in [`CLAUDE.md`](../../CLAUDE.md), [`docs/DESIGN.md`](../DESIGN.md) and [`docs/QUALITY.md`](../QUALITY.md); they are written for AI assistants but apply to people too.

## Tools

| Tool | Version | Used for |
| --- | --- | --- |
| Python | 3.15 (what the Docker image and CI use) | The server and its tests |
| Node | 22.22 or newer (CI uses 26) | The frontend build, lint and tests |
| Docker | Any recent version | Running the real image, and the pinned Playwright image for screenshot tests |
| [uv](https://docs.astral.sh/uv/) | Optional | The quickest way to make the Python environments |

## The frontend on its own: the demo copy

The fastest way to work on the interface needs no server at all:

```bash
cd web && npm ci && npm run demo
```

Open http://localhost:5174. Vite serves the real app, and a small plugin (`web/demo/plugin.js`) answers `/api` from `web/demo/api.json`: responses recorded from the real server, filled with fictional data. Screenshot tests and Lighthouse use the same data, with the clock frozen to the day it was recorded.

`scripts/demo-seed.py` re-records that file. It runs the real server against empty temporary databases with the network blocked, creates fictional records through the API, and saves what each screen reads. Pass the recorded day (`--today 2026-11-06`) and the server's clock is set to it, so a recording made on any day has the same dates. Without it the demo moves to today, and so does every screenshot baseline.

The README's pictures come from the same copy. With `npm run demo:preview` running, `node web/scripts/readme-shots.mjs` retakes them all.

## The whole app locally

1. **Make a Python environment** with the locked packages the image installs, and the test tools:

   ```bash
   uv venv -p 3.15 .venv && uv pip install -p .venv/bin/python --require-hashes -r requirements.lock && uv pip install -p .venv/bin/python -r requirements-dev.txt -r apps/dining/requirements-dev.txt -r apps/kitchen/requirements-dev.txt -r apps/city/requirements-dev.txt
   ```

2. **Start the server** from the repo root:

   ```bash
   .venv/bin/uvicorn server.main:app --port 8080
   ```

   It creates its SQLite files under `./data`, seeds sample recipes and restaurants, and reads settings from the environment. With no keys set, every integration stays quiet. To keep it from reaching out at all while you work, set `MIRROR_SYNC_ENABLED=false`, `SYNC_ON_STARTUP=false`, `DISCOVERY_ENABLED=false` and `MONEY_SYNC_ENABLED=false`. With no access settings nothing is checked, so there is no login; uvicorn answers only your own machine.

3. **Start the frontend** in another terminal:

   ```bash
   cd web && npm ci && npm run dev
   ```

   Open http://localhost:5173. Vite forwards `/api`, `/auth` and `/healthz` to the server on port 8080 (set `VITE_API_TARGET` to point elsewhere).

Or build and run the real image with `docker compose up -d --build`, as in [setup.md](setup.md).

## Tests

Every suite runs from one command with one exit code:

```bash
bash scripts/check-all.sh
```

| Suite | What it covers |
| --- | --- |
| core | `tests/`, `core/`, `server/`, `apps/career`, `apps/trip`, `apps/money`: the shared layer, cross-section features and three sections |
| dining, city, kitchen | Each of those sections' own Python tests |
| kit-js | The recipe validator shared by the frontend and the server |
| web | ESLint, Stylelint and Vitest for the frontend, including design-rule tests (type sizes, breakpoints, motion budgets, a contrast matrix) |

Flags:

- `--quick` skips the JavaScript suites.
- `--image-python` runs the Python suites in one Python 3.15 environment at `.venv-image`, exactly as the image installs them. The header of `scripts/check-all.sh` has the commands to create it.

Without `--image-python`, the script expects the older layout of one environment per Python app: `.venv` at the root, `apps/dining/.venv`, `apps/city/.venv` and `apps/kitchen/.venv-py`. If you made a single environment as above, `--image-python` with a `.venv-image` is the simpler route.

A few tests have a story worth knowing:

- **Money's privacy test** seeds a private purchase, calls every Money route, and fails if the shop's name appears anywhere.
- **The personal-data routing test** reads the modules that handle personal data (career, captures, private notes) and fails if any of them reaches for a free model tier.
- **The compose test** fails if a setting read in code isn't forwarded in `docker-compose.yml`, which would make it impossible to set.
- **Time-travel tests** (`scripts/time-travel-tests.sh`) run the web tests as if it were other dates, to catch code that reads the real clock where a test assumes a fixed day.

### Frontend checks

From `web/`:

| Command | What it does |
| --- | --- |
| `npm run check:fast` | ESLint, Stylelint and Vitest |
| `npm run check` | The above, a production build, and bundle-size budgets (`size-limit`) |
| `npm run shots` | Playwright: screenshots, accessibility (axe), layout and touch-target checks across sixteen device and theme combinations, against the demo copy |
| `npm run shots:quick` | The same on one phone (light and dark) and one laptop |
| `npm run lhci` | Lighthouse CI on the main screens |

Screenshot baselines are generated only in the pinned Playwright Docker image, never on a Mac, because font rendering differs. Updating them is a separate, deliberate commit. GitHub compares them every Monday (`playwright.yml`).

`@babel/core` stays on 7: React Compiler passes over any function with a default argument under Babel 8, without an error (`web/src/shared/compiler.test.js`).

## Git hooks

Turn them on once per clone:

```bash
bash scripts/install-hooks.sh
```

| Hook | Runs | Blocks on |
| --- | --- | --- |
| pre-commit | A check for personal data, Stylelint and ESLint on staged files, the Vitest tests related to them, and the Python suites if any Python is staged | Any failure |
| commit-msg | The same check for personal data, on the message | A match in your own deny list (with no list, it passes) |
| pre-push | `check-all.sh`, `npm run check` (lint, tests, build, size budgets), and Playwright layout and accessibility checks on the routes the push touches | Any failure, uncommitted files, or a branch you don't have checked out |

They're plain shell scripts in `scripts/git-hooks/`, nothing to install. Skipping them with `--no-verify` only moves the failure to CI, and the repository's rules forbid it.

## CI

GitHub Actions, in `.github/workflows/`:

- **`ci.yml`** runs on every pull request and every push to main: every Python suite on the image's Python, strict lint and the frontend checks, and a build of the Docker image when something that goes into it changed. A change that only touches Markdown or `docs/` skips the suites and still reports the check.
- **`playwright.yml`** runs on demand (`gh workflow run playwright.yml --ref <branch>`): the full browser matrix and Lighthouse. The pre-push hook runs layout and accessibility on the routes a push touches.
- **The `local: pre-push` status.** When the pre-push hook passes, it marks the commit with a green `local: pre-push` status, so a pull request shows the local run beside CI's.

## Notes for contributors

- **Read the area's notes first.** [`docs/ENGINEERING-NOTES.md`](../ENGINEERING-NOTES.md) explains how each part works and which bug each guard came from. Search it before changing something you haven't touched.
- **Design tokens only.** Every color, size, space, radius and duration comes from `web/src/shared/tokens.css`. Lint rules and tests enforce it.
- **Shared components first.** Sheets, tabs, rows, toasts and loading states have one shared version each; extend it rather than building a variant.
- **Secrets.** Never print a value from `.env`. The scripts in `scripts/` inspect settings by name and length.
- **AI assistants.** This repo is set up for Claude Code: `CLAUDE.md` and `.claude/rules/` hold the rules, `.claude/settings.json` runs lint on every edit. You don't need any of that to work on it by hand.
