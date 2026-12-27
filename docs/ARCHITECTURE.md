# SuperApp: architecture

Notion stays the place records are edited, but it is never on the read path. The server keeps a SQLite mirror in sync with Notion; each device renders from its own saved copy and fetches only what changed. Sources are in `docs/research/uiux-plan.md` ("Data, sync and offline", "Libraries and platform", "Works with your apps", "AI features in depth").

## 1. Stack and versions

| Area | Choice | Notes |
| --- | --- | --- |
| UI | React 19.3 + React Compiler 1.0 | `<ViewTransition>` and `addTransitionType` are stable in 19.3. On `@vitejs/plugin-react` 6+, the Compiler runs through `@rolldown/plugin-babel` with `reactCompilerPreset()`. Lint with `eslint-plugin-react-hooks` `recommended-latest` |
| Routing | React Router 8 | Current since June 2026; needs React ≥ 19.2.7 and Node ≥ 22.22. Import from `react-router` / `react-router/dom` (no `react-router-dom`). Wrap the outlet in `<ViewTransition>`; never also use the `viewTransition` prop |
| Build | Vite, PostCSS with `postcss-custom-media` | Custom media for the four thresholds |
| Primitives | `@base-ui/react` 1.9+ | Drawer (sheets), Dialog, Popover, Menu, Combobox (palette). The only overlay system |
| Data (client) | `@tanstack/react-query` v5 + persist client + IndexedDB persister (`idb-keyval`) | Local-first reads, optimistic mutations, paused mutations resume |
| Board | `web/src/shared/Board.jsx` today (hand-built: drag, ⅓–full sizes, hide, reset, per device); `react-grid-layout` 2.x is the kit's choice for phase 3 if presets and resizing need more | Date Night on desktop only, two presets, a tap alternative for every move |
| Drag to reorder | `@dnd-kit/core` 6.3.1, `@dnd-kit/sortable` 10.0.0, `@dnd-kit/modifiers` 9.0.0, `@dnd-kit/utilities` 3.2.2 (approved 2026-11-07, roadmap X1) | `ArrangeList.jsx` only, so it loads with the Arrange sheet and never in the first download. Touch: hold the grip 450 ms (6 px of wobble); mouse: 4 px; keyboard: Space, arrows, Space or Escape. Move up and Move down stay as the tap alternative |
| Map | Leaflet (Trip; its tiles are not packed for offline); NYC Today's map is `maplibre-gl` 6.21.0 on OpenFreeMap vector tiles (added 2026-11-14 for the spec's List \| Map: clustered pins, no key, no view limits; `CityMap` lazy chunk, worker separate) | Never inside `<Activity>`. Only `sections/city/components/mapEngine.js` imports `maplibre-gl` |
| Icons | Our own set, `web/src/shared/Icon.jsx` | |
| Motion | CSS first. `motion` only if a gesture needs momentum (about 43 kB with drag) | Base UI's Drawer already handles sheet gestures |
| PWA | `web/public/sw.js`, written by hand, shell only | Never caches `/api` |
| Server | **Python 3.15** (image, CI and the Macs' environments), FastAPI on uvicorn with **one worker**, SQLite via `sqlite3` and SQLAlchemy 2 | One worker is a correctness constraint: the LLM budget and caches are in-process |
| Notion | `core/notion.py` (httpx) on `Notion-Version: 2026-03-11`, data sources | The rate-limited queue and webhook signature check (HMAC-SHA256 over the raw body, `hmac.compare_digest`) are built in Python here |
| AI | `core/llm.py` (providers, shared budget) with JSON Schemas for typed output | Actions need a confirming tap. The shared card catalog (`docs/specs/ai.md`) is not built |
| Passkeys | `webauthn` 2.7+ (Duo's py_webauthn), server only | Money's Face ID for private purchases (`apps/money/passkeys.py`; approved 2026-11-01). The browser calls `navigator.credentials` itself: no client library |

**Verified 2026-10-22** (`docs/research/2026-10-22-verification.md`, versions checked with `npm view` the same night). Additions to the table, not replacements:
- React `^19.3.1` (pinned; includes the server-components security fix, though this app is client-only). React Router 8.5 deprecates the `viewTransition` prop, `useViewTransitionState` and `isTransitioning` (removed in v9): use none of them.
- Vite 8: name chunks with `build.rolldownOptions.output.chunkFileNames` (`rollupOptions` is a deprecated alias); the object form of `manualChunks` is gone, use `codeSplitting`. Keep `postcss-custom-media` (installed 12.0.4, fed by `@csstools/postcss-global-data` 4.0.0); Lightning CSS as the CSS transformer is still experimental.
- `vite-plugin-pwa` is 2.0.0 (Workbox 7.4.1), no breaking API changes. Leaflet stays on 1.9.4 (2.0 is alpha). `lucide-react` is 1.x and `motion` 14.x: check imports when adding either (neither is a dependency today; icons are drawn in `Icon.jsx`).
- Lint preset: `eslint-plugin-react-hooks` `recommended`, not `recommended-latest` (switched 2026-10-22; in 7.1.1 they differ only by the experimental `void-use-memo`).
- Node: 26 becomes LTS on Oct 28, 24 is in maintenance. The image's build stage is not changed for this.
- Notion: `2026-03-11` is still the latest version. There is now a per-workspace rate limit on top of the per-connection one; `Retry-After` is capped at 60 s and repeated in the body as `additional_data.retry_after`. Webhook signatures: the JS client's `verifyWebhookSignature()`; here, the Python HMAC check described above.
- The verification's Node-server items (`node:sqlite` is still a release candidate, so default to `better-sqlite3`; AI SDK 7's `toolApproval` over the deprecated `needsApproval`) do not apply to the Python server: the mirror uses `sqlite3`, and model actions use the confirming tap described in the AI row.

**Why the server stays Python (decided 2026-10-22).** Nothing in this design needs Node: the mirror, outbox, queue, webhooks and SSE are ordinary FastAPI and SQLite; the Notion client already speaks 2026-03-11 data sources; Anthropic and OpenAI ship first-party Python SDKs; résumé PDFs depend on WeasyPrint, which has no Node equivalent. Node's real gain, one language across client and server, does not outweigh rewriting ~40k tested lines. Where this document names a Node library, read its Python equivalent.

Rejected, with reasons: cmdk and vaul (one overlay system; vaul is unmaintained), Zero / Replicache / Electric / PowerSync (need Postgres; Zero doesn't queue offline writes), TanStack DB (pre-1.0, revisit later), A2UI / CopilotKit / assistant-ui (more than a fixed component catalog needs), the Web Speech API for capture (unreliable; transcribe on the server).

## 2. Data flow

```
Notion (where the owner edits; API 2026-03-11, data sources)
   │  webhook hints + 5-min poll            ▲ outbox PATCHes (field-level)
   ▼                                         │
Sync worker on the server: rate-limited queue (~2.5 req/s), signature check,
reconciliation poll, nightly sweep, outbox with an 8-second Undo window
   │ upserts                                 ▲ queued changes
   ▼                                         │
SQLite mirror: rows, change log, outbox, conflicts, ai_log, usage, vitals
   │ reads                                   ▲ mutations
   ▼                                         │
App API (same origin, behind Access): /api/sync, /api/mutations, /api/undo, /api/events (SSE)
   │ deltas, live events                     ▲ saves with idempotency keys
   ▼                                         │
The app on each device: TanStack Query restored from IndexedDB at launch,
optimistic saves with Undo and pending marks. Service worker caches the shell only.
```

### Notion facts that shape this

- Since API 2025-09-03 rows live in data sources inside databases. Query `POST /v1/data_sources/:id/query`; create pages and write relations with `data_source_id`. Discover each data source ID once with `GET /v1/databases/:id`. Current version 2026-03-11 renamed `archived` → `in_trash`, `after` → `position`.
- Limits: 180 requests a minute per connection (600 on Business and Enterprise), plus a workspace-wide limit. Honor `Retry-After` on 429 and 529. After a 503 on a write, re-read before retrying. 100 elements per array, 2,000 characters per rich-text item, 1,000 blocks and 500 KB per request, 10,000 results per query.
- **As built (phase 2.1, `core/notion.py`):** one `Pacer` per process spaces every request 0.4 s apart (2.5 a second) across all sections and threads; a 429 or 529 holds every caller back by its `Retry-After` (header, or `additional_data.retry_after` in the body; capped at 60 s, and a call gives up once its total wait would pass 60 s). After a 5xx: reads (GET, query, search) are retried; a page PATCH re-reads the page first and is resent only if it is still there (the values are absolute, so sending them twice is safe); creates, block appends and deletes are never resent, because twice is two of something. Clients given their own transport (tests) are not paced. Data source IDs are discovered once and kept by `core/notion_hub.py`.
- Webhooks: public HTTPS; one-time `verification_token`; every delivery signed with `X-Notion-Signature` (HMAC-SHA256 over the raw body). Delivery is at most once, may be out of order and aggregated, and carries IDs only. Always fetch the page; always keep the poll.

### Mirror schema (starting point)

```sql
rows(data_source TEXT, page_id TEXT PRIMARY KEY, props_json TEXT, notion_last_edited TEXT,
     base_json TEXT, seq INTEGER, in_trash INTEGER DEFAULT 0);
changes(seq INTEGER PRIMARY KEY AUTOINCREMENT, page_id TEXT, op TEXT, at TEXT);
outbox(id TEXT PRIMARY KEY, idem_key TEXT UNIQUE, page_id TEXT, patch_json TEXT, base_seq INTEGER,
       not_before TEXT, attempts INTEGER DEFAULT 0, status TEXT);
conflicts(id TEXT PRIMARY KEY, page_id TEXT, property TEXT, ours TEXT, theirs TEXT, at TEXT, resolved INTEGER DEFAULT 0);
sync_cursors(data_source TEXT PRIMARY KEY, last_edited_cursor TEXT);
ai_log(id TEXT PRIMARY KEY, feature TEXT, model TEXT, prompt TEXT, response TEXT, tokens_in INTEGER,
       tokens_out INTEGER, cached_tokens INTEGER, latency_ms INTEGER, outcome TEXT, at TEXT,
       cache_write_tokens INTEGER, cost_usd REAL);   -- the last two since 2026-11-19 (core/pricing.py)
usage(id INTEGER PRIMARY KEY, at TEXT, route TEXT, action TEXT, device TEXT, friction_note TEXT);
vitals(id INTEGER PRIMARY KEY, at TEXT, name TEXT, value REAL, route TEXT, display_mode TEXT,
       width_class TEXT, device TEXT, build TEXT);
```

**As built (phase 2.2):** `core/mirror_migrations/002_mirror.sql` adds these tables (plus `hints`, the webhook's queue of page ids) to the file 1.7 created; `core/mirror.py` keeps them. `props_json` holds the flattened properties only. A read that changes nothing takes no change number, so a nightly sweep of 876 unchanged places wakes no device. Sources come from `core/mirror_sources.py`: the eight databases under the SuperApp page and the trip's six. `core/mirror_jobs.py` polls every 5 minutes (from a minute before the newest edit kept, because Notion rounds `last_edited_time` to the minute), drains webhook hints every 15 seconds, and sweeps nightly at 03:40; `MIRROR_SYNC_ENABLED` switches the schedule off. `GET /api/mirror` reports each source. `/hooks/notion` is the only path under `/hooks/`, which the gate now judges, that the gate exempts. Setup is in `docs/runbooks/notion-webhook.md`, for the owner after the trip. Nothing reads from the mirror yet; 2.3 adds `/api/sync` on `mirror.since`.

### API

| Endpoint | Purpose |
| --- | --- |
| `GET /api/sync?since=<seq>` | Changed rows and tombstones since a sequence number |
| `POST /api/mutations` | `{idem_key, page_id, patch, base_seq}`: applies to the mirror at once, enqueues the outbox entry with `not_before = now + 8s` |
| `POST /api/undo/:id` | Cancels before the push, or writes the inverse patch after (`in_trash` restore for deletes) |
| `GET /api/events` | Server-sent events: `{seq}` change notices, live-check progress, Send to big screen. Heartbeat comment every 20–30 s (Cloudflare closes idle connections at 125 s); no compression or buffering on this route |
| `POST /api/capture` | Quick-add from the app and the iPhone Shortcut |
| `POST /api/vitals`, `POST /api/usage` | Real-use metrics, how often each section is opened (a number a day, the owner's only) and the friction log, batched with `sendBeacon` |
| `POST /hooks/notion` | Notion webhook. Bypasses Access; see Security |
| `GET /api/prefs/searches`, `PUT /api/prefs/searches/{section}` | Saved searches, one section's list at a time (`core/prefs.py`) |
| `GET /api/prefs/layouts`, `PUT /api/prefs/layouts/{scope}` | An arrangement one device sent for the others to take on request |
| `GET /api/nights/costs` | Each planned night's bill and each place's usual one, from Money's `plan_links`, and safe to spend until payday; never a private charge's amount (`server/nights.py`) |
| `GET /api/money/trips` (and `cashflow`, `forecast`, `yearly`, `month-review`) | Money's insights (`apps/money/insights.py`). Trips take the Trip section's name and dates through `server/money_trips.py`, which registers with Money at startup as `server/nights.py` does; Money keeps each trip it sees (asking at most every 15 minutes, and updating the one it overlaps when its dates move), so a past one keeps its cost. Only the name and dates cross |
| `GET /api/widgets` | Home's answer cut down for a Home Screen widget: no Money or Career, a surprise night unnamed (`server/widgets.py`) |
| `GET /api/dining/first-screen` | Date Night's first screen in one answer: months, plans, sync status, alarms, drop checks, each what its own endpoint says. Started from `index.html` on a `/dining` load (`web/build/section-preload.js`) and handed to the first `apiFetch` of it |

**As built (phase 2.3):** `server/sync_api.py` (FastAPI routes live in `server/`; `core/` stays framework-free) serves the table above (less capture, vitals and the webhook, which live elsewhere) plus `GET /api/conflicts`, `POST /api/conflicts/{id}` (`keep: ours | theirs`) and `GET /api/mirror`. `/api/sync` also returns `now`, the server's clock to the millisecond. `/api/events` sends `hello` and `change` events with the newest seq, and a heartbeat comment every 20 s; it carries `Cache-Control: no-transform` so Cloudflare does not compress it into a buffer. `core/outbox.py` owns mutate, undo, push and resolve; `mirror_outbox` runs every 3 s, logging at debug (the scheduler's new `quiet` flag). A patch key `in_trash` deletes or restores a page. Edits are validated against the property types each sweep records (`source_schemas`); rollups, formulas, files and other read-only types are refused with a 422. A failed push is retried with growing waits, five times in all, then left `failed`, and the app shows Notion's value again. No section writes through this yet; that comes with 2.4's client and the screens that move onto it.

**As running (2026-11-14):** the mirror is off in production (`MIRROR_SYNC_ENABLED` defaults to `false`; each section's own two-way sync, `core/two_way.py`, is what keeps Notion and the app in step). Turning it on is `docs/runbooks/mirror.md`. The partner's `/api/sync` and `/api/events` read `core/mirror_partner.py`, deny by default for sources, properties and rows: no Career, none of his saved events, no private trip, a surprise night as "Busy", and her rows numbered by `rows.partner_seq` (when what she may see changed) with a `scope` her device starts again on. `/hooks/notion` keeps a verification token only inside a setup window the owner opens on the server (`scripts/notion-webhook-token.sh --expect`).

### Conflicts

Before each PATCH the worker re-reads the page. (As built, "the base" is per edit: the Notion values of the edited properties at the moment the edit was made, kept on the outbox entry. The row's base is refreshed by every poll, so comparing against it would let a poll between the edit and the push hide a change made in Notion.) If `last_edited_time` is newer than the base and the same property changed in Notion: Career → Notion wins; ephemeral fields (shopping ticks) → the app wins; anything else → a Needs-you item with both values. Otherwise PATCH only the changed properties and refresh `base_json`.

### Client sync

- Restore the persisted cache before the first render (`PersistQueryClientProvider`, raise `maxAge`, `gcTime ≥ maxAge`, `buster` = the data version, below).
- On launch, `visibilitychange` to visible, and `online`: call `/api/sync?since`, then `resumePausedMutations()`. iOS has no Background Sync.
- `navigator.storage.persist()` once; handle `QuotaExceededError`.
- The Mac Dock app starts with an empty copy (only cookies are copied at install); first launch fills it.

**As built (phase 2.4):** `web/src/shared/store/` holds the device side.
- `client.js`: one TanStack Query client, persisted to IndexedDB through idb-keyval. It is restored before the first render (capped at 400 ms), written at most once a second, and thrown away when `DATA_VERSION` (`version.js`) changes. It was the build id until 2026-12-24: every deploy emptied the copy, so the first time underground after one, there was nothing to show. **Raise `DATA_VERSION` when a saved answer's shape changes so that the new code could not draw the old one.** `gcTime` is `Infinity`: TanStack's `setTimeout` cannot wait past 2³¹ ms, and a month overflowed and emptied the cache as it filled. The persister's `maxAge` (30 days) bounds the copy instead.
- `apiFetch` in `shared/api.js` sits under all four API clients, including city, dining and kitchen's own. It sends `X-Requested-With` and `credentials: 'same-origin'`, raises the "Sign in again" banner on a 401, and keeps every GET's JSON answer. When there is no network at all, it answers a GET from that copy and says how old it is (`ConnectionBanner`). Cloudflare's own error page (502, 503, 504, 520–530, never JSON) and a read with no answer in 15 seconds count as no network when there is a copy. An error the app's server returned is never replaced by the copy.
- `status.js`: which addresses on screen were answered from the copy. The line stays until those are answered live or the page is left; when the server answers again, a screen that calls `useBackOnline(reload)` reads itself again (at most once a minute).
- `updateReload.js`: a missing section file after a deploy reloads the page, except over an open sheet or a field being typed in, where the banner offers Update. Coming back to the app asks `/index.html` which build is current, at most every ten minutes.
- `sync.js`: `/api/sync` on launch, on returning to the foreground and on coming back online, plus `/api/events` while visible. Each catch-up notes the server clock and resumes paused edits.
- `mutations.js`: `useMirrorEdit` (optimistic, marked pending, paused offline with a fixed idempotency key) and `undoEdit`.
- `clock.js`: `useNow()`, one shared one-second tick that runs only while something reads it and the page is visible. Date Night's launch pad, the trip's clock and Recipe Box's cook timer read it; the cook timer now keeps its end time, so a locked phone no longer loses minutes.
- The service worker (`public/sw.js`) does not touch `/api`. It keeps one build whole: a new shell is saved only after the new version of every kept section file has been fetched, and until then the last build stays. A page load with no answer in 4 seconds, or answered by Cloudflare's error page, shows the kept shell.
- The folder is `store/`, not `data/`: `.gitignore` ignores every `data/`, which is right for the servers' database folders.

**As built (phase 2.7, Needs-you):** `server/attention.py` collects one list from every source, each asked separately so one failure never empties it, and keeps it for 30 s.
- Sources: sync conflicts (Today, Keep mine / Keep Notion's), edits that failed to send (FYI, Retry / Drop it), databases that cannot be read, failing scheduled jobs, booking emails to check or without a trip (Today; the owner's only), trip deadlines (Now within the hour, Today today), and Date Night releases (Now within 15 minutes, Today later today or in the hour after midnight).
- `GET /api/attention` and `POST /api/attention/act` serve it.
- On the device, `store/attention.js` merges in items only it knows (a cook timer that ended).
- The bell in the top bar counts Now + Today. The Now banner shows the first Now item. The app badge is the Now count.
- Still to move onto it: the sections' own alert panels (the trip's "Don't forget", Date Night's alarms), and toasts on Base UI (the offline notes are banner lines for now).

## 3. Security and access

- Cloudflare Access protects the app. The installed iPhone app and the Mac Dock app each keep their own cookies, so the owner signs in once inside each. Give the app hostname a long session.
- Every API call sends `X-Requested-With: XMLHttpRequest` and `credentials: 'same-origin'`, so an expired session returns 401 instead of a login page. On 401 show "Sign in again", which does a top-level navigation to the network.
- The service worker never serves a cached HTML shell in place of a navigation that the network answered (only on network error), and never caches `/api`.
- The app gate trusts only the tailnet (`TRUSTED_NETWORKS` = 100.64.0.0/10). Never add 172.x. `BIND_ADDR=0.0.0.0` on 8090 stays.
- `/hooks/notion`: a path-scoped Access Bypass policy, an explicit exemption in the app gate for that path only, signature verification, and nothing but enqueueing page IDs. Same pattern for any future webhook.
- The iPhone Shortcut calls `/api/capture` with a Cloudflare Access service token scoped to that one path. (Planned: the gate lets service tokens read only `SERVICE_TOKEN_PATHS`, which does not include it yet.)
- Every answer carries `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `frame-ancestors 'none'; base-uri 'self'` and `Referrer-Policy: strict-origin-when-cross-origin` (`server/main.py` `SECURITY_HEADERS`). A fuller content policy would have to name every host maps, pictures and Plaid load from.
- A page at an address somebody else chose is fetched only by `core/page.py`: public addresses only, checked at every redirect, with a size limit and a deadline.
- Home Screen widgets, away from the tailnet, send a Cloudflare Access service token (`CF-Access-Client-Id` and `-Secret`, kept in Scriptable's Keychain). Cloudflare's JWT for a service token names its Client ID in `common_name` and carries no email; the gate lets a token listed in `CF_ACCESS_SERVICE_TOKENS` make `GET /api/widgets` and nothing else (`core/access.py` `SERVICE_TOKEN_PATHS`), and refuses an unlisted one. The Access application needs a Service Auth policy that includes the token (Nov 2).
- Money's private purchases sit behind Face ID as well as Access: a passkey with user verification required, checked by `webauthn` (`apps/money/passkeys.py`). A check buys five minutes, held in the page's memory only and sent as `X-Money-Unlock`; the server keeps its hash. A locked answer is 423, never 401 (401 is "Sign in again"). Once a passkey exists, turning Face ID off, adding a passkey, removing one, and lifting a purchase's privacy each need a check. Passkeys need the https address (a passkey belongs to one host); `python -m apps.money.probe --forget-passkeys` clears them if every device is lost. The Windows laptop can't read iCloud Keychain: it reaches the iPhone's passkey by QR code ("hybrid", always listed so Windows offers it), then adds its own Windows Hello passkey. A password manager that answers without user verification (Bitwarden's extension, per its contributor docs) is refused with a message saying so, not accepted: user verification is the point.

## 4. Push and badges

- Web Push on the iPhone works only in the installed app; permission must come from a tap. Use Declarative Web Push (`web_push: 8030`, `notification.title`, `navigate`, optional top-level `app_badge`, beside `web_push` since Safari 26, WebKit bug 293457); it does not depend on the service worker running, which gets a declarative message only with `mutable: true`. No action buttons or images on iOS: every push is one tap to the right screen.
- macOS Dock app: Declarative Web Push from Safari 18.5; pushes are silent by default, so release alarms set `silent: false`; badge permission must be granted inside the Dock app.
- An alert about one moment (`MOMENT_TTL` in `core/push.py`) goes out as `Urgency: high` and expires at the push service in minutes: 15 for the early release push and a cook timer, 5 for the last call. Everything else is kept 6 hours. An iPhone shortcut may sound an alarm on "Timer done" and "Be on the page now", so don't change those words.
- Badge counts Now items only.
- Budget: one routine push a day (the brief); urgent pushes only for releases (T−15, T−2), cook-timer ends and trip days (T−3, T−0); everything else batched into the brief or the inbox.

## 5. Scheduled jobs (server)

| Job | When |
| --- | --- |
| Notion reconciliation poll | Every 5 minutes |
| Nightly sweep (trash, schema drift) | 03:40, with the mirror on |
| Morning brief | Push at 07:30, changeable on `/schedules`; a run that failed is tried again every 10 minutes until noon |
| Money (`apps/money/jobs.py`) | Sync at 5, 12, 17 and 22; the daily run at 05:05; accepting old guesses 03:30; backup 04:15; subscription check at 9:00 on the 1st |
| Release alarms and calendar backup events | Computed from release rules; T−15 and T−2 |
| Cook timer ends | Scheduled when a timer starts |
| Gmail confirmation ingestion | Every 15 minutes, only with `MAIL_ENABLED=true` and the owner connected (`core/mail.py`, job `mail_sync`). Polling the one label replaced the planned Pub/Sub pull: nothing to host, and a quarter hour is soon enough for a booking |
| Google Calendar writes | On change, one way |
| Places enrichment | On save of a new place |

## 6. Integrations

| Integration | Route | Notes |
| --- | --- | --- |
| Google Calendar | API, one way, to a dedicated SuperApp calendar | Tag events with a `privateExtendedProperty` holding the Notion ID. Appears in Apple Calendar through the Google account. No inbound sync, no watch channels |
| Gmail | API `gmail.readonly`; the app lists only `labelIds=[MAIL_LABEL]` (no query, ever) and keeps a few fields per message, the body for `MAIL_RAW_DAYS`. Token sealed under `MAIL_TOKEN_KEY`. Consumers register by kind (`core/mail.py`); Date Night's marks a planned night booked (`server/mail_nights.py`). Setup: `docs/runbooks/gmail.md` | Project set to In production (Testing expires tokens every 7 days); personal use under 100 users is exempt from verification with a click-through warning. Parse schema.org reservation JSON-LD first: those bookings are written directly and mark Date Night targets Booked. Model-parsed bookings go to the Unfiled tray as drafts to confirm |
| Link builder | One helper that builds every outbound link from a Place | Google Maps URLs (`api=1`), Apple Maps unified URLs (`/directions?destination=…&mode=transit`), Citymapper, Uber (`m.uber.com/ul/…`), Resy (`resy.com/cities/…/venues/…`), OpenTable. Prefer app schemes (`comgooglemaps://`, `citymapper://`) where a web link might stay inside the installed app |
| Google Places (New) | Server-side Text Search and Details, cached on the Place | Always a field mask. Opening hours bill at the Enterprise tier (1,000 free calls a month); address and location are cheaper |
| iPhone Shortcut | "Send to SuperApp" in the share sheet and on the Action button | POSTs to `/api/capture` with a scoped service token. Test whether opening a URL lands in the installed app |
| Web Share | `navigator.share()` for "send the plan" to Messages | Needs a tap |
| Ticketmaster Discovery | Optional NYC Today source | Orders come from Gmail, not this API |
| Booking platforms | Links to book; **live availability checks** (`core/availability.py`) | Read-only, anonymous, one per press, never scheduled, never books (the owner's rule, 2026-10-21; he wants the highest capability inside it). Exception, 2026-11-05: Measure all reads every Resy calendar still to measure (or every rolling Resy place's) on one press, paced, and saves nothing until reviewed. Resy and SevenRooms answer their public web endpoints; OpenTable goes through Apify; Tock through the server's Byparr session then its own calendar. Each can change without notice and fails loudly, never as a quiet "nothing". The demo copy uses seeded availability |
| Finnhub (market quotes) | `GET /api/v1/quote`, free plan, key in `FINNHUB_API_KEY` sent as the `X-Finnhub-Token` header (`apps/money/market.py`) | Roadmap X12, approved 2026-11-07. Asked only by Money's 5:05am daily job, once per symbol per day, a second apart: SPY and each stock, ETF or fund ticker held in a brokerage. Only symbols are sent, never a quantity, value or account; coins are never asked (their day change comes from Coinbase's readings). Free plan per Finnhub's API reference (2026-11-07): quotes yes; stock, crypto candles and dividends are premium, so the S&P 500 line is kept day by day in `market_quotes` (migration 017) from the first run. Without the key the day change from quotes and the S&P 500 line are left out; nothing else changes |

## 7. AI

- Two model tiers: a fast model files, classifies and plans; a stronger model writes (brief, tailoring, summaries). Route by task, not by habit.
- Output streams into typed components from a fixed catalog (`docs/specs/ai.md`; planned: today each feature checks its own JSON Schema on the server); on failure, a plain-text card with Retry.
- Career tailoring is two passes: cited prose grounded only in the Notion records passed in, then structuring. A bullet with no citation can't be exported; numbers must match the cited text.
- The capture filer has no outbound tools (untrusted links and emails plus private data plus a way out is the "lethal trifecta"); it only proposes a write, which the owner confirms.
- Context: a versioned /now page in Notion with a section per feature; each prompt includes only its sections, stable content first so providers cache it. Every AI card shows a "Context used" chip.
- Personal data only to paid tiers; free tiers only for public-data tasks such as event search.
- Every call logged to `ai_log`. Evals: a small golden set per feature, pass or fail, reviewed after each change.
- A read-only MCP server (today, search, get recipe) with `outputSchema`, so Claude can answer from SuperApp's data; later, one `ui://` card through MCP Apps.

## 8. Observability

- web-vitals (attribution build) → `/api/vitals`, tagged route, display mode, width class, device, build. A `/vitals` screen shows p75 per route; it also feeds the case study.
- Usage events and the friction button → `usage`.
- `today-ready` mark from navigation start.
