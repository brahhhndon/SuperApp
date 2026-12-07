# Verification pass, 2026-10-22

A check of the stack and the Apple platform against official release notes, run by the owner on the night of Oct 22 and handed over as an input alongside the kit's own research (`docs/research/uiux-plan.md`). Where it agrees with what was already found, it is used. Where it conflicts, both versions are kept under "Conflicts" below, with sources, and not resolved here. Check versions with `npm view` before pinning anything.

## Stack: what changed since the docs were written

- **React** 19.3.1 is current and includes the server-components security fix. This app is client-only, but pin `^19.3.1` anyway.
- **React Router 8.5** deprecates the `viewTransition` prop, `useViewTransitionState` and `isTransitioning` (removed in v9). Use React's `<ViewTransition>` around `<Outlet>` with `addTransitionType`. Use none of those three.
- **Geist:** the npm `geist` package needs Next.js; don't use it in Vite. Use `@fontsource-variable/geist` plus the matching mono package (confirm it exists), or self-host the woff2 files from vercel/geist-font. Preload only the one text file.
- **Vite 8:**
  - Chunk names: `build.rolldownOptions.output.chunkFileNames`. `rollupOptions` is a deprecated alias.
  - The object form of `manualChunks` is removed; use `codeSplitting`.
  - Keep `postcss-custom-media`. Lightning CSS as the full CSS transformer is still experimental.
- **vite-plugin-pwa** is 2.0.0 (Workbox 7.4.1) and lists no breaking API changes.
- **@lhci/cli** 0.15.1 is pinned to Lighthouse 12.6.1. Accept that for now and note it. Don't add a PWA-category assertion: that category was removed in Lighthouse 12.
- **size-limit 14:** brotli is already the default, so `brotli: true` lines are redundant but harmless.
- **stylelint 17** is ESM-only and has config changes. Read its migration guide before wiring the configs in `docs/tooling-starters`.
- **eslint-plugin-react-hooks:** `recommended-latest` contains experimental compiler rules. Use `recommended`, and record that choice under Decisions.
- **Node:** 26 becomes LTS on Oct 28; 24 is in maintenance LTS. Don't change the server's Node version tonight.
- **node:sqlite** is still a release candidate, so default the mirror to `better-sqlite3`.
- **Notion:** `2026-03-11` is still the latest API version.
  - There is now a per-workspace rate limit on top of the per-connection one.
  - `Retry-After` is capped at 60 s and repeated in the body as `additional_data.retry_after`.
  - Use the client's `verifyWebhookSignature()`.
- **AI SDK 7:** use `toolApproval`; `needsApproval` is deprecated.
- **Leaflet:** stay on 1.9.4; 2.0 is still alpha.
- **lucide-react** is now 1.x and **motion** is 14.x. Check imports when touching either.

## Apple platform (iOS 27 and Safari 27 shipped Sep 14; the iPhone 15 Pro runs iOS 27)

- Since iOS 26, `theme-color` no longer tints the status bar. Safari takes the color from the body background and from fixed elements at the top and bottom. Paint `html`/`body` in the top bar's color.
- In Home Screen apps, `env(safe-area-inset-top)` can return 0 while the status bar stays an opaque block (WebKit 301994, regressed in 26.5 and 27).
  - The top bar must be correct in both cases. Don't hard-code an inset.
  - Add "status bar and top inset" to the device checks.
- iOS reports an installed app as `display-mode: fullscreen`, not `standalone` (WebKit 264218). Detect installed mode as `(display-mode: standalone)` or `(display-mode: fullscreen)` or `navigator.standalone`.
- Keyboard: after it closes, `visualViewport.offsetTop` can stay above 0, and fixed headers and footers misalign (unfixed in 27). Don't put a fixed bottom bar next to inputs. Re-align on `visualViewport` `resize` and `scroll`, and reset when the keyboard closes.
- Not in Safari, so only behind `@supports` or with a fallback: `interestfor`, CSS `if()`, scroll-state container queries, element-scoped view transitions, `dialog closedby`, `requestIdleCallback` (use a `setTimeout` fallback).
- Safari 27 turns scroll anchoring on by default. Use `overflow-anchor: none` anywhere our own scroll code positions content.
- The manifest `shortcuts` member works in Mac Dock apps (not on iOS). Add shortcuts for Today, Date Night, Recipes and Add; additive and low risk.
- Push: Declarative Web Push is supported on iOS 18.4+ and macOS Safari 18.5+. Every push must show a notification, or Safari revokes permission. Ask for permission only from a tap.
- Badges: clear with `clearAppBadge()`, never `setAppBadge(0)`.

## How it lines up with this repo

Agrees with work already done or planned:
- React `^19.3.1` is what phase 1.1 pinned (`web/package.json`).
- No `viewTransition` prop anywhere (removed in 1.1; `.claude/rules/components.md` already forbids combining it with `<ViewTransition>`).
- Body background equal to the top bar color is already DESIGN.md §5; phase 1.5 does it.
- Leaflet is on 1.9.4.
- Notion `2026-03-11` is the version in `core/notion.py`.
- The server stays Python, so `node:sqlite` vs `better-sqlite3` and the AI SDK's `toolApproval` don't apply to the code as built. The Python equivalents are noted under Follow-ups in `docs/overnight-notes.md`.

## Conflicts

Both versions kept, sources given, not resolved here.

| Topic | The kit's docs say | This pass says | Sources |
| --- | --- | --- | --- |
| React hooks lint preset | `recommended-latest` (`docs/ARCHITECTURE.md` stack table, `docs/QUALITY.md` §lint, `docs/phases/phase-1-foundation.md` 1.1); phase 1.1 shipped it | `recommended`, because `recommended-latest` contains experimental compiler rules | Kit: the three docs named. This pass: eslint-plugin-react-hooks release notes. Checked in the installed 7.1.1: the presets differ by one rule, the experimental `void-use-memo`. Acted on (switched to `recommended`, reversible) |
| Chunk-name option | `build.rollupOptions.output.chunkFileNames` (`docs/phases/phase-1-foundation.md` 1.7) | `build.rolldownOptions.output.chunkFileNames`; `rollupOptions` is a deprecated alias | Kit: phase doc. This pass: Vite 8 release notes |
| Mirror database driver | `node:sqlite` (`docs/ARCHITECTURE.md`, written for a Node server) | `better-sqlite3`, since `node:sqlite` is still a release candidate | Kit: ARCHITECTURE.md. This pass: Node release notes. The server is Python (decided 2026-10-22), so neither applies as written |
| How the status bar gets its color | `theme-color` meta tags per scheme, plus `apple-mobile-web-app-status-bar-style: black-translucent` (`docs/DESIGN.md` §7; the repo's `theme-color` tags and their test) | Since iOS 26, `theme-color` no longer tints the status bar; Safari samples the body background and top/bottom fixed elements | Kit: DESIGN.md §7. This pass: Safari 26/27 release notes |
| Installed-mode detection | `display: standalone` in the manifest; the docs imply `(display-mode: standalone)` | iOS reports `display-mode: fullscreen` (WebKit 264218); test all three signals | Kit: DESIGN.md §7. This pass: WebKit bug 264218 |
| Geist source | "Self-host Geist variable WOFF2" (phase 1.3) | Not the npm `geist` package in Vite; Fontsource or the vercel/geist-font woff2 files | Not a conflict in substance: phase 1.3 copied the two `*-Variable.woff2` files out of Vercel's published `geist@1.7.2` tarball (the same files the vercel/geist-font repo ships) into `web/public/fonts`, and does not depend on the package |

## Checked against this repo the same night

- Versions confirmed with `npm view` on 2026-10-22: react 19.3.1, react-router 8.5.0, vite 8.3.5, vite-plugin-pwa 2.0.0, @lhci/cli 0.15.1 (depends on lighthouse 12.6.1; lighthouse itself is 13.5.0), size-limit 14.2.0, stylelint 17.16.0, eslint-plugin-react-hooks 7.1.1, lucide-react 1.61.0, motion 14.5.0, leaflet 1.9.4, better-sqlite3 13.0.3, @fontsource-variable/geist and geist-mono 5.3.0 (both exist).
- Scroll anchoring: the app's own scroll code is two `scrollTo` calls to the top of a page (`sections/dining/App.jsx`, `sections/trip/App.jsx`), where anchoring does not act, so no `overflow-anchor` change was needed. Revisit when list virtualization or restore-scroll (phase 2.6) arrives.
- Badges: the app sets no badge yet, so `clearAppBadge()` applies from the first badge onward (phase 2).
