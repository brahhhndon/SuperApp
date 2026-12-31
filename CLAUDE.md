# SuperApp

A personal app for its owner and, since 2026-11-11, his partner. React 19 PWA with a Python (FastAPI) server, served from a home server (Unraid, in the reference deployment) behind Cloudflare Access, with Notion as the system of record. Used daily on a large iPhone (430pt wide, installed to the Home Screen), a Mac on a 1440p monitor (installed with Safari's Add to Dock), and sometimes a 4K laptop. It is also his primary portfolio piece, so it must work every day and hold up to close inspection.

## Read before working

- Any interface work: `docs/DESIGN.md`, then the spec for the screen in `docs/specs/`.
- Any data, sync, server or integration work: `docs/ARCHITECTURE.md`.
- What the app is for and what is out of scope: `docs/PRODUCT.md`.
- How quality is measured and what "done" means: `docs/QUALITY.md`.
- The build plan the app grew from, kept as history: `docs/ROADMAP.md` and `docs/phases/`.
- Money: `docs/guide/money.md` says what it does and why. It has no spec.
- The research and sources behind every decision: `docs/research/uiux-plan.md`. Read the relevant section when a spec seems to leave something open.
- **How the existing code works and why**: `docs/ENGINEERING-NOTES.md` (the project's notes until 2026-10-22: every section, the deploy chain, the guards, and the bugs each guard came from). Search it before changing an area you haven't touched.

Antigravity and other agents read `AGENTS.md`, which inlines this file, and `.agents/rules/`, which include `.claude/rules/` and `apps/kitchen/CLAUDE.md` by path. Change rules here and in those sources, never in the copies (`tests/test_agent_rules.py` checks they stay linked).

If a spec and this file disagree, this file wins. If two specs disagree, stop and ask.

## Where things are

| Path | What |
| --- | --- |
| `web/` | The frontend: Vite, React 19, React Router. `web/src/shared/` is the shell, tokens and shared components; `web/src/sections/<id>/` one folder per section |
| `server/main.py` | The one FastAPI app; mounts every section under `/api/<section>` |
| `core/` | Shared Python: access gate, Notion client and hub, LLM layer and budget, scheduler, backups, push, availability (live checks) |
| `apps/<section>/` | Each section's backend: `dining` (Date Night), `kitchen` (Recipe Box), `city` (NYC Today), `career`, `trip`, `money` (never in Notion) |
| `scripts/` | `check-all.sh` (every suite), `verify-deploy.sh`, env and model probes |
| `docs/` | This kit's product, design and architecture docs, specs, phases; `ENGINEERING-NOTES.md` |

## Standing constraints (never change without asking)

- One owner, and since 2026-11-11, at his request, his partner: two people, no sign-up, no other roles, sharing or multi-tenant patterns. The owner is the default for every request nothing identifies (the tailnet, the jobs the scheduler runs). The partner is only ever a verified Access token naming an address in `CF_ACCESS_PARTNER_EMAILS`, held to an allow-list whose default is no (`core/access.py` `PARTNER_RULES`); a route nobody has decided about is refused to her. Each has a profile of their own (`core/prefs.py`). Read `docs/runbooks/partner-access.md` before touching access, prefs, or any browser-storage key.
- Frontend: React 19, React Router, Vite, plain CSS on design tokens. No Tailwind, no component kit. Small focused libraries are allowed when listed in `docs/ARCHITECTURE.md`; ask before adding any other dependency.
- Server: Python. The kit's server design (sync, queue, SSE) is built in Python, not ported to Node (decided 2026-10-22; see `docs/ARCHITECTURE.md` §1).
- Every color, size, space, radius, z-index, duration and easing comes from a token. Section stylesheets may set their accent and nothing else of the palette.
- The frame (top bar, dock, sidebar) looks identical in every section and never changes typeface or shape. Only content takes a section's color.
- Notion rules:
  - Career records hold only facts the owner has confirmed. Never fill them from the web, the model or a guess. AI output about career goes to drafts or tailored copies, never into the records.
  - Date Night restaurants: the app owns App id, Link status, Link checked, Prime speed tier, Last live check, Platform venue id and Days out measured. Closed is the owner's; Starred is shared (his partner may star a restaurant too, 2026-11-11), and so are the drop hour and Flag note: a drop check is for both people, and her Accept on one (`POST /api/dining/drop-checks/{id}/accept`) sets Drop hour, Drop minute and Flag note and writes them to Notion (decided 2026-11-20). Nothing else on a restaurant is hers to change. Do not change the meaning or ownership of any of these.
  - All Notion access goes through the server. The browser never calls Notion.
- Network exposure (the reference deployment; another install sets its own `TRUSTED_NETWORKS` and port):
  - The app's gate trusts only the owner's own tailnet devices, each listed in `TRUSTED_NETWORKS` as a /32 (for example `100.64.0.10/32,100.64.0.11/32`), never a whole range. Never add a 172.x address: tunnel traffic arrives as 172.x and would skip the Access check.
  - The partner signs in through the tunnel only. A tailnet request carries no identity and is the owner's, so her devices never join the tailnet, and `ACCESS_SHADOW_MODE` is off before she signs in (the app refuses to start with her address set and shadow mode on).
  - The container publishes host port 8090 on 0.0.0.0 and that must stay; the Cloudflare tunnel container runs in bridge mode.
  - A path that bypasses Access (for example a webhook; none does today) must also be exempted explicitly in the app gate, authenticate by signature, and do nothing else.
- Bookings are never automated. The app links out to book. **Live availability checks are allowed and wanted** (`core/availability.py`: Resy, OpenTable via Apify, SevenRooms, Tock via the server's Byparr): read-only, anonymous, one per button press, never on a schedule. One exception, the owner's (2026-11-05): **Measure all** reads, on one press, the Resy calendar of each place still marked Measure (or of every rolling Resy place, to check earlier measures), in turn and a few seconds apart, and saves nothing until he has reviewed the list. The owner wants the highest capability that stays inside that line.
- Personal data (career, voice notes, the /now note) never goes to a free-tier model.
- Secrets: never print, paste or ask for a value from `.env`; inspect by name and length (`scripts/show-env.sh`). A setting read in code must be forwarded in `docker-compose.yml` (a test enforces it).

## Rules for interface code

1. Use the shared components (`SectionTabs`, `Sheet`, `ListDetail`, `Pending`, `Toast`, and the object row, card and detail components). Never hand-roll a variant; extend the shared one. Until a shared component exists, build it shared first.
2. Token values only. If a token you need doesn't exist, stop and ask. Never invent one.
3. Breakpoints only from the four custom media queries (`--medium` 600, `--expanded` 840, `--large` 1200, `--xl` 1600) and the `BREAKPOINTS` constant.
4. Phone text never below 11px; body 17px on iOS; inputs at least 16px. Geist for text and numbers (with `tabular-nums` for anything that changes or is compared); Geist Mono only for clock times, countdowns, IDs and code. No uppercase eyebrows.
5. Motion: transform and opacity only, from the duration tokens (`--dur-fast` ≤ 200 ms, `--dur-sheet` ≤ 300 ms), never `transition: all`, nothing animates on keyboard or palette actions, every animation has a reduced-motion branch. Hover styles only inside `@media (hover: hover) and (pointer: fine)`.
6. Targets at least 24px, 44px for the dock and phone primary actions. Every drag has a tap alternative (select, then Move to).
7. Tabs, filters, selection and open objects live in the URL. Your own edits save optimistically with Undo. AI-made changes and bookings show a preview and need a tap to confirm. Deterministic imports (schema.org data in a confirmation email) may write directly; anything a model had to interpret lands as a draft. Waits use `<Pending>`.
8. Accessibility: semantic HTML first; labels on icon buttons; focus returns to the trigger when a sheet closes; focus moves to the page heading on route change; toasts and Undo use `role="status"`; countdowns use `role="timer"` and announce only at thresholds; status is never color alone; single-key shortcuts are ignored in fields and can be switched off.
9. Sticky chrome sets `scroll-padding-top` and `scroll-padding-bottom` from `--topbar-h` and `--dock-h` so focus is never hidden.
10. Every new shared component gets an entry on the `/__states` page: empty, sparse, dense, error, loading, offline.

## Done means

- `bash scripts/check-all.sh` passes (every Python suite and both JS suites, one exit code), and `bash scripts/check-all.sh --image-python` before touching requirements or anything FastAPI-shaped. `npm --prefix web run check` as well.
- Gate commits on the suite's real exit code, never on `… | tail`.
- `npm --prefix web run shots -- --grep <route>` passes for every route you touched. Open the diff images and describe what changed in your summary.
- You never run `--update-snapshots` on your own. If a visual change is intended, say so and propose a separate commit that only updates baselines; the owner approves it.
- For anything on the phone, say what to check on the device, since the simulator can't confirm Home Screen behavior.
- Read CI after every push (`gh run list --commit <full sha>`, the full SHA). Red on main is a finding.

Hooks in `.claude/settings.json` lint every file you edit (strict: `.claude/hooks/STRICT` exists) and run the fast checks before you stop; git hooks in `scripts/git-hooks/` run on commit and push (`bash scripts/install-hooks.sh` in a new clone). If a hook blocks you, fix the cause; don't work around the hook.

## Deploying (the owner runs it)

`cd <app-dir> && docker tag super-app:latest super-app:previous && git pull && GIT_COMMIT=$(git rev-parse --short HEAD) docker compose up -d --build && bash scripts/verify-deploy.sh` (`<app-dir>` is the server's checkout of this repository). Push before saying "pull". `.env` changes need `docker compose up -d`, never `restart`. Give commands as one pasteable line with the `cd`.

## Working style

- One phase per branch. Start each task by restating the acceptance criteria you're working to.
- Prefer the smallest change that meets the spec. Ask before refactoring outside the task.
- Log each session's goal, model and outcome in the maintainer's private build log, which lives outside this repo. Never put real personal data (names, amounts, accounts, addresses, IDs) in the repo or a commit message.
