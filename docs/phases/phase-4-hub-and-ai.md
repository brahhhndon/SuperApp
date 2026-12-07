# Phase 4: Hub and AI

Goal: everything lands in SuperApp and results flow back out; AI features arrive as typed, grounded, logged components. Specs: `docs/specs/capture-and-search.md`, `docs/specs/ai.md`, `docs/ARCHITECTURE.md` §4–7.

## 4.1 AI plumbing

- AI SDK 7 with Zod; the component catalog; `AIBlock`; model router with tier rules and the privacy check; `ai_log`; golden-set script skeleton.
- Accept: `ai.md` checklist items for catalog, router and logging.
- **Built** (2026-10-26): **every call is logged** — `core.llm.call_personal` and the vision call write `ai_log` themselves (feature, model, time, outcome; prompt and reply kept on the server), so no feature can forget; callers name their feature (capture, gist, career, menu). **`/ai-log`**: a week per feature (calls, failed, typical time) and the last calls, nothing of what was asked; reached from the palette. **The personal-data rule as a test** (`tests/test_personal_data_routing.py`): Career, capture and the short version may not reference any free-tier call, checked on their source; shown to catch one.
- **Not yet**: AI SDK 7, the Zod component catalog and `AIBlock` (the app's AI output is typed per feature in Python and labeled on screen, but not through one catalog); golden sets for the short version and the menu reader (capture's exists: `evals/capture.py`).

## 4.2 Search and palette

- Base UI Combobox palette per spec; Search dock tab results; the shortcut sheet (the registry itself exists from 2.6).
- Accept: `capture-and-search.md` palette items.
- **Built** (2026-10-26, `web/src/shared/Palette.jsx`, `paletteItems.js`): ⌘K / Ctrl+K from anywhere (the same keys close it; they work inside a field, being a chord), Base UI Dialog and Combobox, loaded on the first press (33 kB). Empty: recent picks, then Go to and Do. Typing: Go to (every section and its tabs, with the G shortcuts shown) and Do narrowed by word starts, accents aside; Find from `/api/search` after a pause, word matches before meaning. Enter goes, Esc closes, focus returns; no animation. Search hits now carry an `href` (a recipe opens itself), so Search's results are links too. Date Night now follows in-app links to its tabs, which only the trip and the Recipe Box did.
- **Not yet**: context boosting (the current section, a selected object), "Do" verbs on an object ("Check availability at…", "Add to this week"), synonyms. They wait on 2.5's objects.

## 4.3 Capture

- Add field; filer (fast model, no outbound tools) with existing-object match; text and links first (schema.org, reader, model); preview card; Undo.
- `/api/capture` with a scoped service token; the owner builds the "Send to SuperApp" Shortcut from Claude Code's instructions and binds it to the Action button; device test of open-URL behavior.
- Then voice (server transcription) and screenshots (vision).
- Accept: `capture-and-search.md` capture items; filer golden set ≥ 90% pass.
- **Built** (2026-10-26, `server/capture.py`, `web/src/shared/Capture.jsx`): Add at the top of Search. Text, links and dictated voice (the keyboard's microphone; on-device) are filed by Claude Haiku (`call_personal`, no tools; kind and fields checked in code; under 0.7 the card asks; without Claude the card opens with the picker). A link is fetched by the server (public addresses only, 1.5 MB, three redirects) and read for schema.org Recipe / Event / Restaurant first, with no model; otherwise its title and description go to the filer as quoted data. A restaurant or recipe already in the app is matched and Save adds a dated note to it. Save writes to Date Night, the Recipe Box (as an Idea) or NYC's saved events; trip notes, career wins and anything else stay in the tray (Career records are never written from a capture). Undo for 8 seconds on screen, a minute on the server. Unsaved drafts older than ten minutes show in Needs-you. Every filer call is in `ai_log` (`core/ai_log.py`, the table's first writer).
- **Not yet**: the "Send to SuperApp" Shortcut. The app gate has no service-token path; adding one (scoped to `/api/capture`, signature-checked like `/hooks/notion`) needs the owner's Cloudflare service token and Access policy first. Screenshots (vision) also wait. The filer's 3-second budget in `ai.md` is not enforced: the kind picker is on the card from the start, so a slow filer never blocks filing by hand.

## 4.4 Integrations

- Google Calendar one-way writer to a dedicated calendar (also enables Date Night's backup alerts).
- Gmail ingestion (In production OAuth, one label, Pub/Sub pull, daily watch renewal): bookings parsed from schema.org markup are written directly (deterministic) and mark Date Night targets Booked; bookings the model had to parse go to the Unfiled tray as drafts for the owner to confirm.
- Places enrichment with field masks.
- Accept: a forwarded Resy, OpenTable and airline confirmation each becomes the right Plan and Booking; calendar events appear on the phone and Mac.

## 4.5 Push

- Budget enforcement on top of the 2.8 plumbing: one routine push a day (the brief); urgent pushes only for releases (T−15, T−2), cook-timer ends and trip days (T−3, T−0); everything else batched into the brief or the inbox.
- Accept: a week of real use stays within the budget (from `usage`); test alerts work on both devices.

## 4.6 The AI brief

- The 05:30 job: deterministic collection, inclusion rules, model ranking and why lines, citation check, push with the summary sentence. Feedback log.
- Accept: `today.md` brief items; a week of briefs reviewed for "grounded" and "acted on".

## 4.7 Career generation

- Two-pass tailoring with citations; export guard; numbers check.
- Accept: `career.md` items; 15 job-description eval passes "every claim supported".

## 4.8 MCP server

- Read-only `today`, `search`, `get_recipe`, `get_place` with output schemas, behind the same access rules. The owner connects it to Claude.
- Accept: Claude answers "what's on this week" from SuperApp's data.

## 4.9 Model routing for personal data (decided 2026-10-25)

- **Claude Haiku 5.5 is the paid rung for personal data.** `ai.md` sends Career, voice, /now and personal notes to paid tiers only; at $0.10 / $0.50 per million tokens a filer or summary call costs about $0.0003, so the paid rule costs pennies a month rather than holding features back. Haiku 5.5 thinks by default (effort `medium`): set `effort: low` for classification and short summaries.
- **The opt-in writing model is Claude Sonnet 5.5** (`claude-sonnet-5-5`, same price as Sonnet 5).
- **Voice notes use the iPhone's own dictation** (2026-10-25: Claude for personal data, nothing else). Claude does not take audio, and a free transcription tier would break the rule, so the capture field takes dictation on the device (Apple's, on-device, free) and the text goes to Haiku like any other capture. No server transcription, no Gemini for voice.
- **Built** (phase 4.9): `core.llm.call_personal` sends to `PERSONAL_MODEL` (default `claude-haiku-5-5`, effort low) with no fallback; Career's writer and tailor use it. Without `ANTHROPIC_API_KEY` a personal-data feature fails and says so.
- Free tiers stay for public data only: menus, place names, event listings.

## 4.10 Menu reader (Trip)

- Photo of a menu (camera or library, HEIC accepted) → dishes in English beside the Spanish, prices in dollars at the app's rate (`money.js`), and a flag on anything worth asking the waiter about. Free Gemini Flash vision: a menu is public.
- Output through the catalog as a typed `MenuCard`; dimmer ink, an "AI" label; prices must appear in the image or the line is flagged, as `ai.md` requires for screenshots.
- Accept: 10 real menus from the trip, pass/fail on dish names and prices.

## 4.11 The short version (long notes)

- One line above a long note ("Be at the Ángel by 6pm"), labeled AI, checked the way `apps/trip/research.py` checks its findings: the model must quote the words it relied on, and a line whose quote is not in the note is dropped. Paid tier (Haiku): notes carry confirmation numbers, names and addresses.
- Starts with the Trip's stop notes, places' Good to know, then Date Night's restaurant notes.
- Accept: 30 real notes, pass/fail on "says what the note says, nothing it doesn't".

## 4.12 Search by meaning

- "That taco place near the museum" finds it across Trip places, Restaurants, Recipes and saved events: embeddings beside 4.2's palette, ranked with the word matches. Free Gemini embeddings for public fields (names, cuisine, area); personal notes are left out of the index or embedded on a paid tier.
- **Built** (2026-10-25, `server/meaning.py`): `gemini-embedding-2` at 768 dimensions (checked against the models list with our key), the task written into the text as Google's docs require for that model. Indexed: restaurant name, area, cuisine; recipe title, category, cuisine, protein; saved event title and venue; trip place name, type and area; trip stop name and day. Never a tip, a note, a friend's words or Career; a test pins it. `/api/search` adds up to three nearest per section after the word matches, marked "AI · similar"; a failure leaves the word matches and says "Words only".
- **The free tier counts each text as a request: 100 a minute** (its 429, 2026-10-25; Google's rate-limit page defers to AI Studio for the numbers). So the index is built 90 a minute, kept batch by batch, and resumed after a quota stop; the first build after a deploy takes about twelve minutes, and searches have word matches only until it is done. If AI Studio shows a daily cap under ~1,100, the first build spans two days.
- Accept: 20 real "I remember it as…" queries, the right item in the top three.

## Phase exit

All accepted; one week of daily use with the brief and capture; friction notes reviewed.
