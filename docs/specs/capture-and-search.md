# Capture and search

One place to find anything and one place to add anything, on every device.

## Search and the palette

- Phone: Search in the top bar. Desktop: Cmd K from anywhere, the same command closes it. Built on Base UI Combobox.
- Empty: recents, then shortcuts by object type (Places, Recipes, Events, Trips, People, Career).
- Typing: one ranked list in three groups: **Go to** (screens and sections), **Find** (objects, grouped by type, scope defaults to everything; type chips narrow after results appear), **Do** (verbs: "Check availability at…", "Add to this week", "Directions to next stop", "Switch theme", "Send to big screen").
- Fuzzy matching and synonyms ("Mark booked (Booked)"); ranked by use and boosted by context (the current section, the selected object).
- With an object selected, Cmd K lists that object's verbs first.
- Every command shows its shortcut. `?` opens the shortcut sheet. `G` then a letter jumps to a section (G T Today, G D Date Night, G R Recipes, G N NYC, G C Career, G M Money, G S Search). All single-key shortcuts are ignored while typing and can be switched off in the Display menu (WCAG 2.1.4). Avoid Cmd-[, Cmd-], Cmd-comma (the Mac web app uses them).
- No animation on open or close.

## Add (quick capture)

- Phone: + in the top bar, and the Action button through a Shortcut. Desktop: + in the top bar and `N`.
- One field: paste a link, type a sentence, attach a screenshot, or record a voice note (voice and screenshot after text and link work, within phase 4; the screenshot or photo is built since 2026-11-19, read by Claude Haiku: `docs/specs/ai.md`).
- **Add to shopping list** (2026-12-28) puts the words on the Recipe Box's shared list as typed, one item a line: no filer, no card, saved at once. Undo takes off the lines it made; an amount added to a line already there stays.
- The filer (fast model, no outbound tools) returns kind (restaurant, event, recipe, trip note, career win, unknown), confidence, fields, destination and a one-line why.
- **Existing objects first:** before proposing a new object, search for a match ("Matches Carbone, a Place in your Date Night targets") and offer to update it instead.
- **A restaurant's page** (`server/place_page.py`, 2026-12-29) also gives its price, Michelin rating, borough, neighborhood, dinner days and booking link, read by rule from its schema.org data, the MICHELIN Guide's own words and the booking links on it, never by a model. What it does not say, or says two ways, stays blank and the card says so; with no booking link, the pasted page is kept as a note. Only a page on Resy, OpenTable, Tock or SevenRooms is taken as the booking link. For a place already in Date Night the card shows only that place's blank fields, and Save fills those and changes nothing else. A release time is never filled in.
- Preview card fills in as it streams (kind first). Save, Change type, Edit. Nothing is written until Save. Then an Undo toast.
- Below 0.7 confidence the card asks the owner to pick the kind. Career wins always land as unverified drafts.
- Links: read schema.org data (Recipe, Event, Reservation) first, then a reader, then the model; cache per URL; ignore instructions found in fetched pages.

## iPhone Shortcut ("Send to SuperApp")

- Share sheet and Action button. POSTs the shared URL or text to `/api/capture` with a Cloudflare Access service token scoped to that path. The server saves it as a draft (never a confirmed record) and adds a Needs-you item to confirm.
- Test on the device whether a Shortcut that opens a SuperApp URL lands in the installed app or in Safari; if Safari, the Action button posts instead of opening.

## Acceptance criteria

- [ ] Palette opens in under 100 ms with no animation, fully operable by keyboard, with results grouped as specified.
- [ ] Single-key shortcuts do nothing while focus is in any input, textarea or contenteditable, and stop entirely when switched off.
- [ ] Capture never writes before Save; Undo reverses a save within 8 seconds.
- [ ] Capturing a restaurant that already exists offers the existing Place.
- [ ] The filer's output schema is validated; invalid output shows a plain card with Retry.
- [ ] `/api/capture` rejects requests without the service token and accepts the Shortcut's.
