# Phase 1: Foundation

Goal: the rules every screen inherits, enforced by tests and hooks, before any screen is rebuilt. No visible feature changes beyond type, color, spacing and native feel.

Branch: `phase-1-foundation`. One task per session; commit after each.

## 1.0 Audit (read-only)

Produce `docs/audit.md` and change no code:
- Repo layout: where styles, tokens, token tests, routes, server, sync code and service worker live.
- Versions: React, React Router, Vite, `@vitejs/plugin-react`, Node, TypeScript.
- Notion: API version header, every endpoint called (flag any `/v1/databases/:id/query`), the data sources in use, rate limiting today.
- CSS: every width media query (value and file), raw colors, raw px font sizes, `transition: all`, `backdrop-filter`, uppercase mono labels.
- Existing tests and how to run them; existing scripts.
- How the app gate implements `TRUSTED_NETWORKS` and where an exemption for a webhook path would go.
- Anything in the brief or specs that conflicts with the current code.
- Whether the `paths:` globs in `.claude/rules/*.md` (`src/**`, `server/**`, `api/**`) match the real layout; propose corrections.
- Where CI runs for this repo, if anywhere (GitHub Actions, a self-hosted runner, nothing).

Stop and summarize the audit for the owner before 1.1.

## 1.1 Upgrades and lint

- React 19.3, React Compiler 1.0 (on `@vitejs/plugin-react` 6+: `@rolldown/plugin-babel` with `reactCompilerPreset()`), React Router 8 (turn on v7 future flags first if on 7; replace `react-router-dom` imports; remove every `viewTransition` prop).
- ESLint: `react-hooks` `recommended-latest`, `jsx-a11y`, `no-restricted-imports` (cmdk, vaul, `@radix-ui/*`, `react-router-dom`, `@notionhq/client` under `src/`).
- stylelint with the rules in `docs/QUALITY.md` (start from `docs/tooling-starters/stylelint.config.mjs`; verify rule names against the installed version). Copy `docs/tooling-starters/stylelint.lenient.config.mjs` to the repo root; the edit hook uses it until STRICT exists.
- Scripts `check:fast` and `check` (see `docs/QUALITY.md`). Until 1.8 creates STRICT, `check:fast` lints only files changed against the main branch (`git diff --name-only`), so legacy CSS doesn't fail every stop.
- Accept: app builds and runs unchanged; `npm run check:fast` passes.

## 1.2 Color

- Palette generator script and generated `palette.css` per `docs/DESIGN.md` §1 (12 steps × section × theme, alpha variants, P3 overrides under `@media (color-gamut: p3)`).
- Map every existing surface, border and text use onto step roles; section stylesheets set only their hue.
- Status scales (good, warning, critical, info); missed = amber.
- Contrast matrix test (WCAG gate, APCA reported) over every text × surface × section × theme × density.
- Accept: contrast test green; no raw color outside token files; screenshots reviewed by the owner in both themes.

## 1.3 Type

- Self-host Geist variable WOFF2 (preload one file) and Geist Mono.
- Ladder in rem per `docs/DESIGN.md` §2; iOS text size scoped under `@supports (font: -apple-system-body) and (hover: none)`; "Follow iPhone" replaces Small/Normal/Large on the phone.
- Remove uppercase mono eyebrows; Mono only for clock times, IDs and code; `tabular-nums` on changing numbers.
- Tests: floor ≥ 11px at 17px and 16px roots; inputs ≥ 16px; no raw px font sizes.
- Accept: tests green; the Mac Dock app's body text is not shrunk (screenshot at 1x).

## 1.4 Size classes

- `src/styles/media.css` with the four custom media plus `--fine` and `--p3`; `BREAKPOINTS` constant; `useMediaQuery` helper.
- Migrate every existing width query (from the audit) to the nearest class. Step-up type at `--expanded` (was 820); boards from `--large` (was 1100).
- Test: exactly four thresholds; no raw width `@media` anywhere.
- Accept: screenshots at 393, 834, 1024, 1280, 1860, 2560 reviewed; no horizontal overflow.

## 1.5 Motion and frame

- Motion tokens and the spring per `docs/DESIGN.md` §4; reduced-motion branches everywhere; remove `transition: all`.
- Frame solid (no `backdrop-filter` on top bar or dock); body background equals the top bar color per theme; `--topbar-h`, `--dock-h` and scroll-padding.
- Accept: motion token test green; Playwright reduced-motion run shows no transform animations.

## 1.6 Native feel

Every P0 item, plus the P1 items in the Install, Keyboard and Touch groups, from `docs/DESIGN.md` §7 and the full checklist in `docs/research/uiux-plan.md` ("Native feel checklist"). Navigation P1 items (restore last route and scroll, tap the active dock tab to scroll to top, pull to refresh) land in 2.6. Ignore the checklist's "small-radius blur on the top bar and dock" item: the frame is solid.
- Meta tags (viewport-fit cover, `black-translucent`, `format-detection`), manifest (`display: standalone`, `id`, `start_url`, `scope`), opaque 180px icon, launch images (pwa-asset-generator).
- Safe-area insets on all four sides with the zero-top guard; fixed shell with one scroller; overscroll rules; `touch-action: manipulation`; no tap highlight; shared pressed-state handler; inputs ≥ 16px; `visualViewport` keyboard handling; hover only under `--fine`.
- Accept: the owner deletes and re-adds the app to his Home Screen; checks status bar, safe areas, no white launch flash, no rubber-banding of the whole app, no input zoom. Record results in `docs/build-log.md`.

## 1.7 Quality infrastructure

- **Demo seed v0:** a fictional fixture (one of each object and every status the current screens show) and a mock `/api` served when the app is built with `SUPERAPP_SEED=demo` (a Vite preview middleware or MSW), so screenshots and Lighthouse measure real states, not error states. Phase 3 extends the seed screen by screen; phase 5 deploys it as the demo copy.
- Playwright projects and the Docker baseline script (start from `docs/tooling-starters/playwright.config.ts`); shared axe fixture with `target-size` enabled; focus-obscured sweep; overflow and font-floor checks.
- `/__states` route with the existing shared components.
- size-limit (`npm i -D size-limit @size-limit/file`; name chunks with `build.rollupOptions.output.chunkFileNames` so each route has its own entry) and Lighthouse CI (`docs/tooling-starters/`), both run against the demo-seed build.
- Server: create the SQLite file now with just the `vitals` and `usage` tables (phase 2.2 adds the rest). web-vitals (attribution) → `/api/vitals`; a friction button → `/api/usage`; `today-ready` mark; a minimal `/vitals` screen.
- `docs/build-log.md` started.
- Accept: `npm run shots` green against approved baselines; vitals rows arriving from the phone and the Mac.

## 1.8 Strict mode

Once 1.2–1.5 have migrated the codebase, `touch .claude/hooks/STRICT` and commit. From then on the edit hook blocks raw colors, px font sizes, raw width queries and frame blur and runs the full stylelint config, and `check:fast` lints the whole repo.

## 1.9 Enforcement points

- Pre-commit (lefthook or husky): `check:fast` on staged files. Pre-push: `check` plus `shots` for changed routes.
- CI where the audit found it runs (or, if none, a single `npm run ci` that runs `check`, `shots`, `e2e` and `lhci`, wired to pre-push).
- Accept: a deliberate violation (a raw color in a component) is blocked by the hook, the pre-commit and CI.

## Phase exit

All of the above accepted; `npm run check` and `npm run shots` green; the owner approved the baselines.
