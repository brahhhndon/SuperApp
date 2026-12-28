# Phase 2: Data and structure

Goal: the app opens instantly from its own copy and every real thing is one object with one URL, inside one navigation model. Specs: `docs/ARCHITECTURE.md` §2–3, `docs/specs/navigation-and-objects.md`, `docs/specs/needs-you.md`.

Branch: `phase-2-data-and-structure`.

## 2.1 Notion client and queue

- `@notionhq/client` v5.26+ with `notionVersion: '2026-03-11'`; discover and store data source IDs; replace every legacy database query.
- One rate-limited queue (~2.5 req/s) honoring `Retry-After`; 503-on-write re-read.
- Accept: existing hourly syncs (Career, Date Night restaurants) run unchanged through the queue; app-owned property rules unchanged; no `/v1/databases/:id/query` in the codebase.

> **2026-12-27:** the shared mirror, outbox and webhook of 2.2 and 2.3, and 2.4's TanStack Query, were built, never switched on, and removed. Each section syncs with Notion itself (2.9). `docs/ARCHITECTURE.md` §2 has what is there now.

## 2.2 Mirror and sync worker

- Add the rest of the SQLite schema from `docs/ARCHITECTURE.md` to the file phase 1.7 created; initial full sync; 5-minute `last_edited_time` reconciliation; nightly sweep.
- Then webhooks: `/hooks/notion` with a path-scoped Access Bypass policy, an explicit app-gate exemption for that path only, signature verification, enqueue page IDs only. The owner creates the Access policy and the webhook subscription; Claude Code prepares the code and exact instructions.
- Accept: an edit in Notion appears in the mirror within a minute (webhook) or five (poll); webhooks with a bad signature are rejected; `TRUSTED_NETWORKS` unchanged.

## 2.3 App API, outbox, conflicts

- `/api/sync`, `/api/mutations` (idempotency keys, 8-second Undo window), `/api/undo/:id`, `/api/events` (SSE with heartbeats).
- Outbox pusher with re-read and field-level PATCH; conflict rules (Career → Notion wins; ephemeral → app wins; else Needs-you).
- Accept: tests for idempotency, undo before and after push, and each conflict rule.

## 2.4 Client data layer

- TanStack Query with the IndexedDB persister; restore before first render; optimistic mutation helpers with Undo and pending marks; resume on launch, foreground and online; `storage.persist()`.
- API calls send `X-Requested-With` and `credentials: 'same-origin'`; 401 → "Sign in again" banner.
- `useNow()`: one shared clock corrected by the server offset (from the `Date` header on `/api/sync`), ticking once a second only while a countdown is visible. Every countdown reads it.
- Service worker: shell only, network-first navigations with fallback only on network error, never `/api`.
- Accept: airplane mode on the phone: every read screen renders with "Updated …"; writes queue and sync later; an expired Access session shows the banner and recovers.

## 2.5 Objects and URLs

- The owner confirms the Notion layout for Places (one data source with a Reservable group, or relations). Then: Place and Plan first, then Event, Recipe, Trip, Person, Collection.
- Shared row, card and detail components per type; Appears in; canonical URLs and `?open=`.
- Accept: the `navigation-and-objects.md` checklist items for objects and URLs.

## 2.6 Navigation

- `SectionTabs` everywhere (tab sets per the spec); phone dock (Today, Date Night, Recipes, NYC, Search) static; accessory slot; sidebar from `--large`; Trip mode switch on Today.
- `ListDetail` and `Sheet` on Base UI Drawer (snap points, swipe, Close, history entries, no stacking, non-modal for maps); Back button on every pushed page.
- `<ViewTransition>` around the outlet, pointer navigations only; nothing animates on keyboard or palette jumps; Leaflet kept mounted, hidden with CSS.
- Native-feel navigation items: restore the last route and scroll position on a cold start; tapping the active dock tab scrolls to top; pull to refresh on Today and Date Night.
- The shared **shortcut registry** (single-key guard in fields, the off switch) and the **link builder** (`docs/ARCHITECTURE.md` §6, unit-tested per app), since phase 3 screens use both.
- The Display menu (`docs/specs/display-and-settings.md`).
- Accept: the `navigation-and-objects.md` checklist; screenshots of the dock identical across routes.

## 2.7 Needs-you

- One attention store with levels; bell; banner; toasts with `role="status"`; badge = Now count.
- Accept: `needs-you.md` checklist.

## 2.8 Push plumbing

- Declarative Web Push subscription on the iPhone app and the Mac Dock app (permission from a tap), server sending, badge setting, per-type settings in the Display menu, Mac pushes `silent: false` for urgent types. Scheduling primitives for timed pushes (release alarms, cook timers, trip days). Budget tuning comes in phase 4.
- Accept: a test push reaches both devices and opens the right screen; the badge shows the Now count.

## 2.9 Notion, two-way: Recipes, This Week, Pantry, Planned nights

2026-10-25: his own AI assistant works in Notion, and these four are what he and it should be able to change there. Date Night's Restaurants and Career already sync both ways (per-section code, since 2026-10-19); the Trip lives in Notion. Recipes is a one-way nightly snapshot today (`apps/kitchen/kitchen/notion_snapshot.py`, Notion edits overwritten); This Week, Pantry and Planned nights are not in Notion at all.

- **Built per section, decided against a base** (changed 2026-10-25 from "on the mirror"): the mirror is switched off for the trip (`MIRROR_SYNC_ENABLED=false`) and unproven live, and the owner wanted these now. `core/two_way.py` remembers each row's fields as both sides last agreed and decides every field on its own (one side changed → it goes to the other; both changed → Notion's kept, the app's written down in `core/sync_notes.py` for Needs-you). That is the fix for the hole in Date Night's two-sided rule, where an app edit that failed to reach Notion was overwritten on the next pass. Code: `apps/kitchen/kitchen/notion_sync.py` (Recipes, This Week, Pantry) and `apps/dining/app/services/planned_nights_sync.py`; a pass every five minutes and a few seconds after an app edit. When the mirror is turned on after the trip, these four move onto it as rows in `core/mirror_sources.py`, keeping the ownership table below.
- **Who owns what** (a person's field: Notion wins on a conflict, the same-property rule otherwise sends it to Needs-you; an app field: the app wins and writes it for the record):

  | Database | A person's fields | The app's fields | Key |
  | --- | --- | --- | --- |
  | Recipes (exists, becomes two-way) | Title, Category, Status, Cuisine, Protein, Prep, Cook, Passive (+ why), Servings, Difficulty, Rating, Favorite, URL, Notes, Swaps, Time saver, Ingredients, Instructions | Audited, Audit OK, Audit notes, Last cooked, Times cooked, validation result | App id |
  | This Week (new; `planned_meals`) | Date, Recipe (relation to Recipes), Title (when not a recipe), Note, Servings | — | App id |
  | Pantry (new; `pantry`) | Item, Kind (Veg / Protein / Pantry) | — | App id |
  | Planned nights (new; `planned_nights`) | Date, Restaurant (relation to Restaurants), Name (when not a listed restaurant), Status, Reservation time, Notes | Calendar event | App id |

- **Ingredients and Instructions become properties** (long text), not the page body: a body cannot be read back reliably as one ingredient per line, and `lib/validate.js` and `computeCoverage()` both read lines. The page body stays a generated view for reading.
- **A Notion edit to a recipe runs `validate_recipe()`** (poultry 165°F, a named vessel per step, dry grains, every ingredient used, one per line). A failure is kept, shown in the recipe's *Check* property, and an error raised in Needs-you — never refused, never "fixed" by the app.
- **Rows added in Notion** (no App id) are created in the app with the id written back, as Restaurants and Career do. A planned meal, pantry item or planned night deleted on one side is deleted on the other. **A recipe deleted in Notion is not deleted in the app** (the app has no trash, and a delete takes the cook log and audits with it): it stays, and Needs-you says so. A recipe deleted in the app goes to Notion's trash.
- **Planned nights never write the calendar** (decided 2026-10-25, against the first draft of this section): Date Night's SPEC §8 says no code path writes to the calendar on its own, and a sync is a code path. A night added in Notion appears with its Hold button; a night with a hold that Notion moves, or deletes, is raised in Needs-you so the hold can be fixed by a press. A date already planned is not taken, and said.
- **Notion's schema** was set up on 2026-10-25 through the Notion connector: the new Recipes properties (Passive why, Notes, Swaps, Time saver, Ingredients, Instructions, and the app's Check, Audited, Audit OK, Audit notes), and the This Week and Pantry databases under Recipe Box and Planned nights under Date Night. The sync reads only the properties a database has, so a missing one is not read as empty.
- **Kept out of Notion**: recipe audits' history (`recipe_audits`), equipment and tools, `recipe_steps` timelines, the cook log's per-cook rows (folded into Last cooked / Times cooked), Date Night's scans, drop observations and alarms. They are the app's working data, not things a person edits.
- **The assistant's access** (the owner's to set; written down so it is decided once): share these four databases and Restaurants with it read-write. **Career read-only**: the app treats any Notion edit as the owner's, and Career records hold only facts he has confirmed. On Restaurants, Starred and Closed are his and the app's fields (Link status, Prime speed tier…) are overwritten on the next sync anyway.
- Order: Recipes first (the largest, and it replaces working code), then This Week and Pantry together, then Planned nights. All four built 2026-10-25 on branch `notion-two-way`.
- Accept: an edit made in Notion on the phone shows in the app within five minutes; an app edit reaches Notion within seconds; a recipe added in Notion that fails validation appears in Needs-you; a planned night added in Notion appears in Date Night with its Hold button; a same-field edit on both sides lands in Needs-you, not silently.

## Phase exit

All accepted; airplane-mode run documented in `docs/build-log.md`; no Notion calls from the browser (lint rule plus a network-log check in Playwright).

- **No Notion calls from the browser: built 2026-10-26.** `eslint.config.js` refuses `@notionhq/client` and the API's address in any string or template; `e2e/no-notion.spec.js` opens every route and tab with the network watched and fails on any request to a Notion host (shown to fail when a page calls `api.notion.com`). Links that open a page in Notion are navigation, not calls.
- Still the owner's: the airplane-mode run on the phone (2.4's accept), written into the build log.
