# Recipe Box

The benchmark is Crouton (Apple Design Award 2024, Interaction): each ingredient's amount right inside the step that uses it. Add named concurrent timers, Mela's keyboard-driven side-by-side desktop view, and a grocery list that learns your aisles.

## Tabs: Box · Make something · This week · List

## Cook mode, phone

Opened by Cook at the top of a recipe, by the button beside its instructions, or by Today's Start cooking (`/kitchen?open=<id>&cook=1`; `cook` leaves the address once followed, so a reload opens the recipe and does not cook again, and `open` leaves when the recipe closes).

1. **Gather** screen first: cookware and ingredients to check off.
2. One step per screen at 20–22px. Ingredients mentioned in the step are tinted chips showing the scaled amount; tapping one shows its full line; used ones strike through.
3. Times written in steps ("bake 25 minutes") become tap-to-start **named** timers ("Bread crust", not "Timer 2"), each with +1 min and pause. Running timers live in the accessory slot above the dock on every screen. Each timer's end is scheduled on the server as a push, so it fires with the phone locked. One that ends while cook mode is open fills the top of the screen, on any step, until +1 min or OK (2026-12-28).
4. Tap the left or right third of the screen to move; servings scale (×½, ×1, ×2, custom) in the header and update every amount.
5. Screen Wake Lock on while in cook mode.
6. Serve, on the last step, asks how it was: stars and a note, saved to the cook log with an Undo. "Don't log it", Back, Escape and Done cooking write nothing; after the last three, stars or a note already given are kept on this phone for six hours and Cook opens on them (2026-12-28).
7. Hands-free (optional toggle): listens only for "next", "back" and "timer", behind a feature check (Safari's speech recognition is partial). Never required.

## Cook mode, desktop

Three columns: ingredients · current step large · timers. Space and Shift-Space or the arrow keys move between steps.

## Week

This week is today and the six days after it, so a Sunday plans the week ahead; the days since Monday fold away above it ("Earlier this week"), and Next week is the seven after (2026-12-28; it ran Monday to Sunday). Seven day rows and a Queue drawer of recipes you mean to cook; drag a recipe from the Queue onto a day (long-press on the phone; "Add to day…" as the tap alternative). Plan, beside Cook on a recipe, puts it on one of the next seven days with a tap, says everything that is on each already, does not plan it twice on one day, and has an Undo (2026-12-28). Cooked recipes fade. Each day's dinner is a Plan. Taking one off a day has an Undo, and a recipe opened here closes back to here.

## List

- Ingredients combined across the week's recipes, sources shown small.
- Grouped by aisle; a correction (moving an item to another aisle) is remembered per item.
- "Have it" swipe (and button); "Clear checked".
- A Staples list instead of a pantry.

## Out of scope

Pantry with expiry dates; auto-generated meal plans (Today offers one dinner instead, and saves nothing until it is tapped).

## Acceptance criteria

- [ ] Step parser detects durations ("25 minutes", "1 hr 10 min", "5–7 minutes" → 7) with unit tests; each becomes a named timer.
- [ ] Multiple timers run concurrently, survive navigation, and their server push fires when the app is backgrounded (manual device check documented). (2026-10-28: built — `web/src/shared/store/timers.js`, the tray on every screen, `core/cook_timers.py`; the device check with the phone locked is still to do.)
- [ ] Scaling updates every amount in every step and on the List. (2026-10-28: Gather, the step's own ingredients and the Ingredients panel scale ×½–×3. 2026-11-14: the List scales each planned meal by its own servings (set when planning, changed on the week, Notion's Servings column) over what the recipe makes; cook mode's ×½–×3 is per cook and does not reach the List.)
- [ ] Wake Lock is requested on entering cook mode and released on exit.
- [ ] Every drag in Week has a tap alternative; keyboard moves steps on desktop with no animation.
- [x] Aisle corrections persist and apply next time the item appears. (2026-11-14: a line's Aisle picker; remembered per item in `shopping_aisles`, applied on both phones, to planned and typed lines; `pytests/test_shopping.py` TestAisleCorrections.)
- [x] The List (2026-11-14): one list for both cooks (the partner too), built from the week's planned meals. Lines parsed into amount, unit and thing (`apps/kitchen/kitchen/grocery.py`, the number grammar of cook mode's `parseAmount`), scaled by servings, added up across meals only when the units can meet (same unit, or tsp/tbsp/cup, ml/l, oz/lb, g/kg), otherwise side by side ("flour (1 cup + 200 g)"); the pantry taken off. Typed lines too. Checked item by item on both phones (a poll every 8 seconds while open; with no signal, the list as this phone last read or changed it), fading and sinking; "for which meals" under each; grouped by a fixed aisle map; Clear checked and Have it, each with an Undo; Copy, or Share where the phone has a share sheet. Tests: `pytests/test_grocery.py` (table-driven parser and combiner), `pytests/test_shopping.py`, `ListTab.test.jsx`.
- [x] The List moves on with the week (2026-12-28): opened from This week, or by its This week chip, a list made some days ago drops the days that are over and gets the days it lacks. A thing bought stays checked unless an added day needs it too. The same for Next week. A list for other days is still only offered for replacing. Tests: `pytests/test_shopping.py`, `ListTab.test.jsx`.
- [ ] Still open on the List: the "Have it" swipe adds nothing to the pantry (it only takes the line off, and a later build keeps it off until a meal needs more); a Staples list; offline check-off; live push between phones instead of the poll.
