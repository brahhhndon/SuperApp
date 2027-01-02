# Today

Today is a briefing with an agenda under it, and it changes with the time of day by rule, never by the model. The brief is short, grouped, one action per card, labeled as AI, and ends on purpose.

## Modes

Chosen from the clock and the data. A chip shows the mode; a tap overrides it for the rest of the day.

| Mode | When | Leads with |
| --- | --- | --- |
| Release | A Date Night drop within 60 minutes (beats all others) | Countdown, watch window, Open in Resy (opens Drop mode) |
| Travel | A trip stop or flight today (Trip mode active) | Next stop, leave-by time, codes |
| Morning | Until the brief is triaged or 11:00 | The brief, expanded |
| Day | After triage until 17:30 | The next fixed item with leave-by and countdown |
| Evening | From 17:30, or once the day's last item has passed | Tonight's dinner (time, place, leave-by) and the meal's missing ingredients |
| Closed | Shutdown done | "Done for the day" and tomorrow's first item |

## Phone, top to bottom

1. **Header:** date, mode chip, one bold sentence, fact first. Example: "Dinner 8 pm at Lilia · Thai Diner releases 9:00 · nothing else planned here."
2. **Now strip:** only when a Now-level item exists.
3. **Mode lead card.**
4. **Brief:** Top of mind (≤ 3), Looking ahead (≤ 2), then the end card: "That's it for today", a preview of what tomorrow's brief will look at, and an "Also check tomorrow…" field (writes to the /now note). After triage it collapses to "Brief · 3 of 4 handled", and while anything is unhandled a second line names the first of it ("Lisbon tomorrow · 1 more").
5. **Agenda:** list (not an hour grid) with a now line; past items grayed; gaps ≥ 90 minutes as one "Free 2–6 pm" row with at most one NYC Today suggestion; a This Evening band at the bottom.
6. **Done and dismissed (n)**, folded.

## Desktop

- Full-width band: the summary sentence and a seven-day strip (DayTicker-style), dots per day in section hues.
- **XL (≥ 1600px, e.g. the usual 1860px window and 2560 full screen):** three fixed columns within ~1600px, 24px gutters: left 360px proportional day rail 07:00–24:00 with now line and shaded free time; center ~680px the lead card and brief; right 440px context tiles (Tonight, Next release, Trip countdown, This week's goals), each hidden when it has nothing to show. With the sidebar open, the rail narrows to 280px.
- **Large (1200–1599px):** two columns: the brief center (~680px) and the context tiles right; the day rail folds into the top band as a horizontal timeline.
- **Medium and Expanded (600–1199px):** the phone layout in a centered column, tiles below the brief.
- Modes rearrange the columns; there is no free-form board on Today. The section blocks do follow your order, and any can be hidden, from Arrange under them, kept per device (`web/src/shared/arrange.js`; 2026-11-01).
- When the window isn't focused, quiet tiles dim; countdowns stay bright.
- Keys: J/K move between cards, E done, Backspace dismiss, T to This Evening, Z undo (all single-key rules apply).

## Card anatomy

Kind icon in the section hue · headline ≤ 60 characters, fact first · fact row (time and countdown in tabular figures, then place) · one "why" line ≤ 120 characters (AI wording dimmer, inside `AIBlock`) · one primary action (Book, Confirm, Directions, Add to list) · overflow (This Evening, Tomorrow, Dismiss, Less like this with reasons: not relevant, already knew, wrong info, wrong time) · source chips opening the record · generated-at time.

States: new, done (collapses), dismissed (Undo toast), updated (source changed after generation → regenerate the card, never show stale).

## Brief generation

1. At 05:30 the server collects candidates deterministically from the sections' records, the calendar, alerts and parsed Gmail.
2. A card qualifies only if it (a) needs action today with a deadline, (b) changes a decision (conflict, closure, travel time), (c) is new since the last brief, or (d) is the one allowed anticipation card ("Trip in 12 days").
3. Rejected: repeats of the agenda with no "so what", anything dismissed in the last 7 days, anything shown two days running with no change.
4. The writing model ranks, writes the why line, and returns typed cards citing record IDs. A card citing no existing record is rejected in code.
5. At most 5 cards. Zero is valid: "Nothing needs you today."
6. One push at the owner's set time, carrying the summary sentence. Pull to refresh reruns the facts, never the model.

Built so far (2026-10-28, `server/brief.py`): the deterministic summary sentence ("Dinner 8:00pm at Lilia · Torrisi releases tables at 10:00am · nothing else planned here.") at the top of Today and in `/api/brief`, and its push at 07:30 (`today_brief` on /schedules; the "brief" alert kind). No push on a day with nothing fixed, none on a trip day (the trip's digest and alerts carry it). The ranked, AI-written cards (steps 2–5) are still phase 4.

Built 2026-11-14 (phase 3, no model):

- **Modes:** `server/today_mode.py`, a pure `choose(now, facts)` with a test per row of the table and the overrides (`server/tests/test_today_mode.py`). `/api/day/{today}?brief=true` returns `mode`, so the phone draws it from its local copy. Release beats a tap on the chip; everything else yields to the tap for the rest of the day. "Before 11:00" Morning holds while the brief has unhandled cards, and a brief with no cards is not triaged (its morning is "Nothing needs you today" until 11:00). No flight data exists yet, so Travel follows Trip mode only.
- **The briefing that ends:** `server/today_brief.py` builds deterministic cards in the same slots: Top of mind ≤ 3 (a table release with its countdown, Needs-you items at now/today, a show that clashes with dinner, tonight's table not confirmed with a one-tap Confirm, a trip warning, tonight's missing ingredients, yesterday's skipped wrap-up), Looking ahead ≤ 2 (the one anticipation card for a trip within 30 days, then the next plan this week), then "That's it for today" with tomorrow's preview. Ranked by a fixed score until phase 4's model.
- **Triage and the feedback log:** Done, Dismiss and "Less like this" with the four reasons, kept per person in `today.db` (`server/today_store.py`, `/api/today/*`). A card dismissed in the last 7 days or marked Less like this stays away; each Less like this on a kind ranks that kind lower for 30 days. "Done and dismissed (n)" is folded with Undo, and "Your feedback" lists and deletes rows.
- **Shutdown:** in Evening, a wrap-up card: what happened (only plans whose time has ended; anything still ahead, under way or with no time is under "Also planned today") → tomorrow's dinner (Confirm for a planned table; for a planned meal, what the pantry lacks) → tomorrow's first plan → "Done for the day", which turns the mode to Closed. The Recipe Box's shopping list is worked out from the week's plan and the pantry, so a planned meal's ingredients are on it already; there is no separate list to send them to, and the step shows them with a link instead. A skipped wrap-up becomes the next brief's first card, only for someone who has finished one before.
- **The card at the top goes by the clock** (the owner, 2027-01-01; `server/home.py` `_day_hero`): after the trip's next stop and something that needs you now, the day's table, meal and saved events lead in clock order, so a noon show comes before dinner. One under way is "Now" until it ends or the next one starts, with what follows on its "Then" line. A dinner with no time stands at 7:00pm and is never "Now"; an event with no time waits for the timed ones. `hero.changes_at` says when the next plan takes over, and an open Today asks again then. The sentence and the lead card leave out what the card names.
- **Changing the day** (the owner, 2027-01-01): the week strip, a swipe, and Go to a day, with **Today** to come back. The two arrows beside the heading are gone; the strip keeps its own for the week before and after, and its arrow keys run on past either end.
- **A busy evening** (the owner, 2027-01-01): one the calendar marks busy is "Busy this evening" in the sentence and in the 7:30am push, which is sent for that alone too; tomorrow's is "Busy in the evening" in the end card. Never the event's title. A "maybe" evening is not busy, and a planned table says the evening is taken by itself.
- **The partner:** she may call the `/api/today/*` routes (her own rows only), her cards come from what she already sees, and a surprise night makes no card ("Evening taken" in a preview or wrap-up). No new pushes for her (the owner, 2026-11-14), and nothing in this list pushes for anyone.
- **Not yet:** the agenda with free time and its NYC suggestion, the Now strip, leave-by times (no travel times are known), "Also check tomorrow…", This Evening and Tomorrow on a card, single-key shortcuts, "shown two days running with no change", the desktop columns and the `/__states` samples.

## Weekly check-in and goals

- **Weekly check-in (Sunday, optional; since 2027-01-01):** one Money card: what was spent this week, how many purchases are left to sort, the bills due in the next seven days, then **Done**. Private purchases are left out, and the card says so; a bank not read lately is named; if Money can't be read there are no figures and no Done. It follows Money's **Hide amounts**. Under it the goals, and two folded lists: **Look ahead five weeks** (trips, nights out, saved events) and **Someday** (recipes to try, starred restaurants with nothing planned). Not done on Sunday, it is offered on Monday too. The day is `CHECK_IN_DAY` in `server/review.py`. It replaced the four-step weekly review, whose first two steps are gone: captures are in Add, and a past week is on Today, a day at a time. The owner's only.
- **Weekly goals tile:** "Cooked at home 2 of 3 this week", "Date nights 1 of 2 this month", computed from Plans. Celebrate milestones; never show "behind last week"; a missed week resets nothing.

## Shutdown

An Evening-mode card, not a push: what happened today → confirm tomorrow's dinner and send missing ingredients to the list → tomorrow's first item → "Done for the day". A skipped shutdown becomes the first card of the next brief. A Sunday check-in that was not done is offered on Monday.

## Empty and failure states

- Before the brief exists: "Brief at {briefTime}. Fixed today:" then the agenda (`briefTime` from the Display menu).
- Nothing worth saying: "Nothing needs you today."
- A day with nothing planned (no meal, night out, saved event or trip, and every section read): only what has something in it is drawn. Money comes first, then "Dinner tonight?", then one "Nothing planned" line with links to the sections. A table release still leads. There is no lead card, no brief and no "Your feedback" when the brief has no cards, and a section's tile shows only when it has news or couldn't load. (2026-12-29.)
- The goals show once one of them has a count; the check-in always shows them. The evening wrap-up shows when something was planned today or is tomorrow, and the next brief asks after a skipped one only then. (2026-12-29.)
- No meal, night out, busy evening or trip: "Dinner tonight?" offers one of the viewer's own recipes from 5am until 9pm, with its time start to finish and how much to buy (`DinnerCard.jsx`). **Cook this tonight** plans it, with Undo; **Another** shows the next; **Not tonight** hides it for the day. Nothing is saved before a tap, and no model is asked. The rules are the Recipe Box's own (`kitchen/suggest.js`): 45 minutes or less on a weeknight, longer only when those run out, and what was planned in the last three weeks last.
- Free day: "Free day", one NYC suggestion, "Next: Lilia, Sat 8 pm".
- AI unavailable: the factual cards labeled "Summary unavailable".
- All handled: "All clear · 4 done".
- Offline: everything renders from the local copy with "Updated 2 h ago".
- No phone has alerts on: the owner's phone says so above the day, with **Turn on alerts** and **Not now** (two weeks). Nothing shows when the server can't be asked.

## Acceptance criteria

- [x] Mode selection is a pure function of (now, data) with unit tests for each row of the table and the overrides. (2026-11-14: `server/today_mode.py`, `server/tests/test_today_mode.py`.)
- [ ] [phase 4] The brief job rejects any card without a valid record citation; tested with fixtures. (In phase 3 the brief is deterministic cards in the same slots.)
- [ ] Zero-card, one-card and five-card briefs all render correctly (on `/__states`).
- [ ] Today renders from the local copy within the `today-ready` budget with the network disabled.
- [ ] Desktop columns never show an empty tile; modes reorder columns as specified (screenshot tests per mode with the frozen clock).
- [ ] Card actions work by keyboard (J/K/E/Backspace/T/Z) and by touch; single-key shortcuts are ignored in the end-card field.
- [x] Feedback ("Less like this" with reason) is stored and visible in a deletable feedback log. (2026-11-14: `server/today_store.py`, `/api/today/feedback`; "Your feedback" on Today; tests in `test_today_brief.py`, `test_merged.py` and `TodayBrief.test.jsx`.)
- [ ] Desktop layout matches the spec at Large and XL, with and without the sidebar (screenshot tests at 1280 and 1860).
- [x] Weekly goals compute from Plans with unit tests; the weekly check-in ends with Done and is offered on Monday if it was not done. (2026-10-27, as a check-in 2027-01-01: `server/review.py`, `apps/money/checkin.py`, `/review`; tests in `server/tests/test_review.py`, `apps/money/tests/test_checkin.py` and `Review.test.jsx`.)
