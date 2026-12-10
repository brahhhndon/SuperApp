# SuperApp roadmap

Five phases, foundation first: every later screen inherits the tokens, type, data layer and structure, so doing them early means doing them once. Each phase ends in something the owner can show. One phase per branch; each task inside a phase is its own session and commit.

| Phase | Goal | Exit (all must hold) | Show after |
| --- | --- | --- | --- |
| [1 Foundation](phases/phase-1-foundation.md) | Rules before screens: upgrades, tokens, type, thresholds, native-feel basics, quality gates | `npm run check` green; screenshot baselines approved (six WebKit widths and two Chromium widths, both themes); hooks in STRICT mode; app reinstalled on the iPhone with the new meta tags; vitals arriving | Light and dark side by side at six widths, tests green |
| [2 Data and structure](phases/phase-2-data-and-structure.md) | Instant and shared: Notion mirror, local copy, objects with URLs, one navigation model; Recipes, This Week, Pantry and Planned nights two-way with Notion (2.9) | Every read screen works in airplane mode; no Notion calls from the browser; every object opens at its URL on a cold start; dock identical on every route | Opens instantly, even offline on the Metro |
| [3 Signature screens](phases/phase-3-signature-screens.md) | Today, Date Night, Trip, Recipe Box, NYC Today, Career rebuilt to their specs | Every acceptance checklist in `docs/specs/` for these screens ticked | A release morning on the airport board |
| [4 Hub and AI](phases/phase-4-hub-and-ai.md) | Everything lands here: Search and Add, the AI filer, Gmail bookings, one-way calendar, link builder, push, the AI brief, MCP; Haiku as the paid rung, menu reader, the short version, search by meaning (4.9–4.12) | Capture, ingestion and brief acceptance criteria ticked; push budget respected for a week of real use | A booking appears from email by itself |
| [5 Built to show](phases/phase-5-built-to-show.md) | Demo copy, Send to big screen, vitals screen, case study, video | Demo copy deployed with no personal data; the 60-second script passes as a test and in rehearsal | The 60-second demo, rehearsed |

This is the original build plan, kept as history. Some working files it names (an audit, a build log, starter configs) were internal and aren't in this repository.

After phase 5: the deferred list in `docs/PRODUCT.md`.

<!-- CI docs-only probe; this pull request is closed unmerged. -->
