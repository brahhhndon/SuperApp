# SuperApp: quality bar

Quality is enforced by tests and hooks, not by reminders. CLAUDE.md is context; the hooks in `.claude/settings.json` and the scripts below are what actually hold the line.

## Budgets

| Measure | Budget | Measured by | Enforced in |
| --- | --- | --- | --- |
| Today ready on launch | Shell painted ≤ 400 ms; Today from the local copy ≤ 1 s warm, ≤ 2 s cold | `performance.mark('today-ready')` from navigation start, per device | `/vitals` screen |
| LCP | Lab ≤ 2.0 s (mobile preset); field target 1.2 s on repeat opens (Google's "good" is 2.5 s) | web-vitals; Lighthouse CI | CI fails above 3.0 s in the lab for now |
| INP | Target ≤ 100 ms; never above 200 ms at p75 | web-vitals (Safari reports it since 26.2) | `/vitals` alert |
| CLS | ≤ 0.1 field, ≤ 0.02 lab | Chromium only (Safari can't report it) | Playwright, Lighthouse CI |
| JavaScript | Today entry ≤ 150 KB brotli; each route ≤ 250 KB; each lazy chunk ≤ 100 KB; CSS ≤ 35 KB | size-limit | Pre-push and CI |
| Spinners | Shown only after 150–300 ms, then visible ≥ 300–500 ms | Unit test on `<Pending>` | Vitest |
| Motion | ≤ 200 ms feedback, ≤ 300 ms sheets and routes, 0 on keyboard, palette and menus | Token test, lint, Playwright `getAnimations()` | Pre-commit and CI |
| Contrast | WCAG 4.5:1 (3:1 large) hard gate; APCA Lc 75 body / Lc 60 large reported | Matrix test over every text × surface × section × theme × density | Pre-commit and CI |
| Targets | ≥ 24 px everywhere, ≥ 44 px dock and phone primary actions | axe `target-size` (enable it; off by default) plus a bounding-box sweep | CI |
| Focus not obscured | No focused element hidden by top bar, dock, sheet or pinned card | Playwright tabs through every focusable element, checks `elementFromPoint` | CI |
| Dragging | Every drag has a tap alternative | Playwright performs every board move without dragging | CI |
| axe | 0 violations at `wcag2a`, `wcag2aa`, `wcag21aa`, `wcag22aa` | `@axe-core/playwright` on every route and state | CI |
| Visual drift | 0 unapproved pixel differences | Playwright `toHaveScreenshot` | CI; baselines updated only in their own approved commit |

## Scripts (`web/package.json`)

| Script | Runs |
| --- | --- |
| `check:fast` | eslint, stylelint, Vitest design-rule and unit tests. The Stop hook runs it, with Ruff and ty when Python changed. |
| `check` | `check:fast`, then `vite build`, then size-limit |
| `shots` | Every Playwright test: screenshots, axe, layout and flows (accepts `--grep`). Screenshots are compared only in the pinned Docker image: `scripts/unraid-playwright.sh` |
| `lhci` | Lighthouse CI on Today, Date Night, Trip, Recipe Box, NYC Today |
| `palette` | Regenerates `palette.css` from the generator |

## Layers

1. **On every edit (hook):** `.claude/hooks/lint-changed.sh` runs the built-in checks and stylelint or eslint on the changed file. Legacy-pattern checks (raw colors, px font sizes, raw width queries, frame blur) switch on when `.claude/hooks/STRICT` exists, which phase 1 creates after migrating.
2. **Lint rules:**
   - stylelint: `declaration-property-value-disallowed-list` (`transition: /\ball\b/`, `transition-property: all`); `color-no-hex`, `color-named: never` and `function-disallowed-list` (rgb, hsl, oklch, color) outside `tokens.css`/`palette.css` via overrides; `scale-unlimited/declaration-strict-value` (plugin `stylelint-declaration-strict-value`) for colors, background, font-size, z-index, border-radius, durations; `media-feature-name-disallowed-list` for `width`, `min-width`, `max-width` (with an override for `media.css`) so `@media` widths come only from custom media.
   - eslint: `react-hooks` `recommended` (not `recommended-latest`, whose only extra rule in 7.1.1 is the experimental `void-use-memo`; changed 2026-10-22), `jsx-a11y`, `no-restricted-imports` for `cmdk`, `vaul`, `@radix-ui/*`, `react-router-dom`, and `@notionhq/client` under `src/`.
   - Python (`scripts/lint-python.sh`, 2026-12-25): Ruff for likely mistakes, no style rules (`ruff.toml`), then ty for types (`ty.toml`). Both are pinned in `requirements-lint.txt`, run by `check-all.sh`, and never installed in the image. ty checks every shipped file in full except the ones `ty.toml` lists, which had findings when it was added: fix a file, then take it off the list.
3. **Design-rule tests (Vitest), extending today's token tests:**
   1. Type floor: every type token ≥ 11px at the iOS default (17px root) and at the desktop root (16px); inputs ≥ 16px.
   2. Breakpoints: the custom-media file and `BREAKPOINTS` contain exactly 600, 840, 1200, 1600.
   3. Motion tokens within budget; every easing token is ease-out or the spring.
   4. Contrast matrix as above.
   5. Source scan: no raw colors, `!important` or `transition: all` outside the token files.
   6. Closed z-index and radius scales.
4. **Playwright (`vite preview`, demo-copy seed data, clock frozen):**
   - WebKit projects: 393×852 @3x (touch), 834×1194 @2x, 1024×768 @2x, 1280×800 @2x, 1860×1080 @1x, 2560×1440 @1x. Chromium: 1440 and 2560. Each in light and dark.
   - The touch project draws text at the iPhone's 17px root (`e2e/fixtures.js`). Playwright's WebKit is the Mac's, which resolves `-apple-system-body` to 13px, so without it every phone test ran a quarter small (2026-10-29). The sweep also runs every route and tab at 23px, the largest standard Text Size; `IPHONE_TEXT_PX` tries any other.
   - On the touch project, every button, field, tab and frame tool is at least 44px tall on every route, tab and opened sheet; only filter chips (36px) and a card's footer links are exempt. Native selects are the exception the test cannot judge: Playwright's WebKit draws one at its own height whatever the CSS. iOS ignores `min-height` on a select or date field and sizes it from its line and padding, so `tokens.css` sets padding that makes up 44 (a floor, `!important`) and date and time fields get 6px; `tokens.test.js` guards the rules and the iPhone Simulator checks the result (44 at 17px, growing with Text Size).
   - The sweep also looks for anything past the screen's right edge, not only a page wider than the screen: a bar fixed to the screen never widens the page (Recipe Box's Export at 23px).
   - The iPhone Simulator (Xcode, an iPhone 15 Pro Max on iOS 27, the owner's phone) is real iOS Safari, which Playwright's WebKit is not. A pass there on 2026-10-29 found what Playwright could not: the selects and date field iOS draws itself, the Recipe Box foot bar covering the last recipe, a Career heading at the first accessibility Text Size. Run one with each phone round: `bash scripts/sim-probe.sh` (every route, tab and recipe sheet in the booted simulator's Safari at the default, 23px and 28px Text Sizes, light and dark; `--all` adds every accessibility size; it also runs a pass with iOS's Increase Contrast on, and every pass checks text contrast on the solid color behind it and controls with no name; exit 1 on a finding up to 28px; `bash scripts/sim-shot.sh out.png /path` takes a portfolio screenshot with a tidy status bar), then the app installed to the Home Screen by hand for the status bar, the home indicator and a phone on its side, which simctl cannot turn. `xcrun simctl location booted set 19.4326,-99.1332` puts the simulator in Mexico City for the trip's location features, but the demo copy cannot show them yet: Explore has no demo recording, and Now, Leave by and Around me appear only on a day of the trip, which the recorded demo (Oct 22) is not and simctl cannot change the simulator's clock to. A demo recording made on a trip day would close that gap.
   - Per route and state: screenshot (countdowns and relative times masked), axe, no horizontal overflow, smallest computed font ≥ 11px on compact, target sizes, focus sweep.
   - Flows: Cmd K → navigate → act → Undo; open and close a sheet with focus returned; board moves without dragging; reduced-motion run.
   - Baselines generated only in `mcr.microsoft.com/playwright:v<same version>-noble`, never on the Mac.
5. **`/__states` route:** every shared component in empty, sparse, dense, error, loading and offline states, snapshotted like a page.
6. **Lighthouse CI (against the demo-seed build):** accessibility = 1, performance ≥ 0.95, best practices ≥ 0.95, LCP ≤ 2000 ms, TBT ≤ 150 ms, CLS ≤ 0.02, script size budgets. CI gates TBT at 200 ms and performance at 0.90 (2026-10-25), LCP at 3.0 s. (Lighthouse 12 has no PWA category or budgets file.) Each page is run five times and judged on its best run (lhci's default aggregation). Three was too few for total blocking time on GitHub's shared runners: the same page's best of three moved by about 50 ms between runs with no code change (/city 108, 158, 109 ms; /dining 120, 114, 171 ms on 2026-10-22), so a 150 ms gate failed at random. The budget itself is unchanged. `@lhci/cli` 0.15.1 pins Lighthouse 12.6.1 while Lighthouse itself is at 13.5.0 (checked 2026-10-22); accept that for now, and add no PWA-category assertion.
7. **By hand, before each demo and monthly:** VoiceOver on the installed iPhone app and on the Mac; largest text size; Reduce Motion; Increase Contrast; Low Power Mode; 1x hairlines and small type on the Mac Mini; airplane mode on the phone.

## Enforcement points (phase 1.9)

| Where | What runs | Blocks |
| --- | --- | --- |
| Every edit (Claude Code hook) | `.claude/hooks/lint-changed.sh`, strict since `.claude/hooks/STRICT` exists | Raw colors, px font sizes, raw width queries, frame blur, the full stylelint config |
| `git commit` | `scripts/git-hooks/pre-commit`: stylelint and eslint on staged files, Vitest related to them, Ruff, ty and the Python suites if Python is staged | Any of those failing |
| `git push` | `scripts/git-hooks/pre-push`: `check-all.sh`, `npm run check` (lint, tests, build, size budgets), Playwright layout and axe on the routes the push touches | Any of those failing |
| CI | `.github/workflows/ci.yml` on every pull request and push to main (every suite on the image's Python, strict lint, size budgets, Ruff and ty, the image, and the embedder's image when `embedder/` changes); `advisories.yml` every Monday and when a lock changes (known advisories in the Python lock and in what the browser gets); and `playwright.yml` every Monday for the approved screenshots, the rest on demand, `gh workflow run playwright.yml --ref <branch>` (all 16 projects, Lighthouse CI) | Merging a red pull request |

Git hooks are per clone: run `bash scripts/install-hooks.sh` once in a new clone (it sets `core.hooksPath`). They are plain shell rather than lefthook or husky because the repo's Node project lives in `web/` while git's root is one level up, which both tools handle awkwardly; nothing to install. `--no-verify` skips them and moves the failure to CI.

A blocked commit or push shows the output of the run that failed, never a rerun's (a test that failed once and passed on a rerun used to block with every suite printed green). The pre-commit hook leaves a failing step's whole output in `$TMPDIR/pre-commit-failed.*` and names the file; `check-all.sh` leaves each failing suite's whole pytest or Vitest output in `$TMPDIR/check-all-<suite>.*`, since its summary names the test but not the assertion.

## Done means

`npm run check` and the touched routes' `npm run shots` pass; diffs are described; anything phone-specific comes with what to check on the device. Baselines are never updated without the owner's approval.
