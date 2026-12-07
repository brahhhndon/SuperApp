# Phase 3: Signature screens

Goal: rebuild each screen to its spec on top of the phase 1 and 2 foundations. Each screen is its own sub-branch or series of commits; finish one before starting the next.

Order (most daily value first):

1. **Today** (`docs/specs/today.md`): modes, header sentence, agenda, desktop columns, card anatomy, shutdown, empty states. In this phase the brief uses deterministic cards only (no model); the AI brief arrives in phase 4 into the same card slots.
2. **Date Night** (`docs/specs/date-night.md`): rules and `opensAt()`, targets, statuses, countdowns, Drops and Nights, Drop mode, alerts (pushes via 2.8; the calendar backup arrives with phase 4's calendar writer), missed flow, desktop three panes with presets, metrics.
3. **Trip** (`docs/specs/trip.md`): Trip mode tabs, Now / Next, link-builder Go button, Places map with non-modal sheet, Bookings with Unfiled tray, Show driver, offline pack.
4. **Recipe Box** (`docs/specs/recipe-box.md`): Gather, step chips with scaled amounts, named concurrent timers with server pushes, Wake Lock, Week with Queue, List with learned aisles.
5. **NYC Today** (`docs/specs/nyc-today.md`): date strip, tag row, batch filter sheet, Skint rows, de-duplication, map, saving as Plans, presets.
6. **Career** (`docs/specs/career.md`): Record outline editing, Tailor three panes with tracked changes and provenance (generation lands in phase 4; build the UI against fixtures), Held back, Coach drafts.

For each screen:
- Start by restating its acceptance checklist.
- Add its states to `/__states` and its seed data to the demo seed.
- Finish with `npm run check`, `npm run shots -- --grep <route>`, and a device checklist for the owner.

Items tagged **[phase 4]** in the specs (Gmail-driven Booked status, calendar writes, the AI brief, Career generation) are built against fixtures or left out here and completed in phase 4.

Also in this phase, as part of Today: the optional Sunday weekly review and the weekly goals tile (`docs/specs/today.md`).

## Phase exit

Every acceptance checklist in the six specs ticked, except items tagged [phase 4]; screenshots approved; one week of daily use logged in `usage` with friction notes reviewed.
