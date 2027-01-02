# Date Night

A drop has two dates: the night you want, and the moment it opens. Every row shows both. Release rules are stored as typed rules, not prose. The phone is an airport board: "boringly obvious", one line per release, designed to shine when things go wrong.

## Built (2026-11-14)

The phone board is built: a **Board** tab (`/dining#board`, `web/src/sections/dining/components/AirportBoard.jsx`).
Targets are derived, not entered (`apps/dining/app/services/board.py`): the person's drops (their stars, and every
planned night not booked yet), the nights already booked, and what they changed or said (`board_targets`, one row
per person and drop). A release that unlocks several nights at once is one line ("Sat 11/22 +29"), and Drop mode
asks which night. Party and window default to Settings (party size, the 6:00–8:00pm prime window) and change per
target. Booked marks the planned night booked with its time (planning it when nothing was), as Confirm and a
confirmation email do; another plan on that evening is left as it is and said. "Missed" also covers a drop nobody
answered by T+10. "Check rule" is a rule with no release time or days out, a booking link that failed its check, or
a rule verified once and not for 60 days (a rule never verified is not flagged, and sources that disagree keep
the card's ⚠). The T−2 push opens Drop mode (`#board?drop=<restaurant>`), the T−15 one the board.

Date-filled links (`services/booking_links.py`): Resy venue pages `?date=YYYY-MM-DD&seats=N`, OpenTable
`?covers=N&dateTime=YYYY-MM-DDTHH:MM`; Tock and SevenRooms open as saved until a format is verified.

Not built yet: the typed rule model below (`opensAt` with blocks, phone-only and walk-in-only), both calendars'
free/busy per night, per-target alert choices and the calendar backup event, "Send test alert", the desktop
three panes and month grid, and a live "last table spotted" on the miss card.

## Model

- **Rule** (per restaurant, on the Place's Reservable group): type = rolling (N days ahead at HH:MM) | monthly (day D releases month +k) | blocks (days[] each releasing a span) | phone-only | walk-in-only; time zone (ET); platform; verified-on date; source URL. Function `opensAt(night) → Date` with unit tests for each type, DST boundaries and month ends.
- **Target** = restaurant × night × party × time window (e.g. 7:00–9:30). The unit each row shows.
- **Night** = date, whether each of them is free (from both Google Calendars' free/busy where available), winnable count. A night is winnable if any target's drop is still ahead or the latest live check found slots.
- Existing app-owned Notion properties keep their meaning (App id, Link status, Link checked, Prime speed tier, Last live check, Platform venue id, and from 2026-11-03 Days out measured); Starred stays the owner's.

## Statuses

Short capsule, word plus color (plus icon), never color alone.

| Status | When | Treatment |
| --- | --- | --- |
| Planned | Drop more than 7 days away | Gray |
| Upcoming | Drop within 7 days | Neutral outline |
| Be ready | T−15 to the drop | Accent, filled |
| Live | Drop to T+10, or a live check finds slots | Accent |
| Booked | Confirmed (by tap or by a confirmation email) | Green |
| Missed | Gone after the drop | Amber |
| Notify on | Watching for cancellations after a miss | Blue outline |
| Check rule | Rule unverified for 60 days, or a check failed | Gray, dashed |

## Countdown

More than a day: "Fri 10:00 ET · 1d 14h". Within a day: "10:00 · 2h 14m". Last hour: ticking "14:32" with clock time beneath. Tabular figures; absolute beside relative; computed from the server clock offset (`useNow()`); outside New York add local time ("10:00 ET · 09:00 CDMX"). `role="timer"`, announced at T−15, T−2, T−0. Countdowns are set in Geist Mono with tabular figures (they are clock readouts); durations inside sentences use Geist.

## Phone

- **Next-drop card** on top: restaurant, "for Sat Nov 22 · 2 · 7–9:30", countdown. Never a table count (unknowable before release).
- **Drops | Nights** (fixed switch, Drops default).
  - Drops: one row per target (`--row-h-lg`, 64px), grouped Today / Tomorrow / by day, sorted by drop time. Left status; middle name and "Sat 11/22 · 2 · 7–9:30"; right countdown over clock time. Chips: platform, sell-out speed, walk-in bar. Swipe actions: Skip night, Edit window (each also in a menu, for the tap alternative).
  - Nights: agenda grouped by week with winnable counts and a "Winnable only" toggle.
- **Drop mode** (opened by the T−2 push or automatically when the app is open at T−2): full screen, display-size countdown, the target summary, one primary button "Open in Resy" (deep link with date and party filled), backup targets for the same minute, then after T0 two large buttons: Booked (asks the time) and Missed. A Gmail confirmation marks it Booked automatically [phase 4].
- **Alerts per target** (each optional): T−15 "Be ready" push, T−2 push into Drop mode, plus a Google Calendar event with a 5-minute alert as the backup that doesn't depend on Web Push [phase 4]. Two drops in the same minute → ask which comes first. "Send test alert" in settings. Mac Dock pushes set `silent: false`.
- **Missed flow** (amber, calm): the fact ("Gone at 10:00:41"), then at most three next steps: turn on the platform's notify for your window (link out), the next drop for this night, a fallback (bar walk-in by 4:15, call for cancellations). Everything entered stays. A miss is recorded as an attempt in history, nowhere else.

## Desktop (three panes)

1. Month grid: each cell shows the winnable count as a number plus a five-level tint from the section ramp; past nights muted; a legend; tooltip "Sat Nov 22 · 3 winnable · both free".
2. Night detail as a drop calculator: restaurants for that night sorted by open time; slots as filled chips, gone slots grayed; "checked 10:00:41"; a check that can't run says so instead of showing stale slots. A night that can't be read (no signal, no saved copy) says why with Try again, in place of the night before, and opens by itself when the connection is back. The old tool panels live here or in the palette.
3. Next seven days of drops, plus the rule editor with a live preview: "For Sat Nov 22 → opens Fri Oct 23 10:00 ET".

The board (react-grid-layout) is allowed here, desktop only, with two presets (Month, This week) and a tap alternative for every move. (Release mornings are handled by Today's automatic Release mode, not a preset.)

## Metrics

Phone: "2 date nights this month", "Tables booked this season: 3". Desktop history: every attempt and outcome; per-restaurant patterns ("Carbone: gone in under a minute, 4 of 4"). No win rate, no losing streaks.

## Partner input

Default: free/busy from both Google Calendars answers "are we free". Each of you can also vote on a restaurant, Want to go or Not for me (built 2026-11-14, `components/Votes.jsx`).

## One plan per night (2026-12-28)

Planning another place on a night replaces what was there. When that was **booked** (it has a time, or was confirmed),
the app asks first ("Don Angie is booked for 7:30pm") and says the table itself still has to be canceled with the
restaurant. Every replaced or removed night offers Undo, as Got it? and Change time do; it puts back the place, time, notes and calendar hold
(`web/src/sections/dining/planning.jsx`, used by every screen that plans). Undo of a removed night never writes over
one planned since, and Undo of a place or a time is refused, saying so, when the night was changed since. It makes the night again, so Notion gets a new page for it and "added by" names whoever tapped
Undo; the partner's Undo can't put the owner's calendar hold back, and says so. A hold already on the calendar follows the night's place and time.

## The phone's calendar (2026-12-28)

Below 600px the calendar is a list of the next 14 nights from today, across the month's end, under a heading per month,
with Friday and Saturday heavier; **Show more nights** adds 14 at a time, as far as the four months the first screen
reads. The month grid and its arrows stay from 600px up.

## Opening a restaurant (2026-12-28)

A tap on the Restaurants list opens the place, not its form (`components/PlaceCard.jsx`): what it is like, any night
already planned there, **Plan it for** with the next four free Fridays, Saturdays and Sundays in the coming three weeks
(or any nights when it has none) and what each one's odds are, another date, Reserve, the star, and Edit (the owner's
only). His partner gets the same card without Edit; a tap opened nothing for her before. In the To measure view a tap
still opens the form, where Measure on Resy is. It is in the address
(`#admin?cuisine=Thai&open=12`) with its own history entry (`useOpenPlace.js`): Back closes it and leaves the list and
its filters where they were, Back from its form is back to the card, and a reload opens it again. The nights come from
`GET /restaurants/{id}/nights?soonest=true`.

**Check our nights** (2027-01-01, the owner: "Yes, plan it"), on that card at a Resy place only. One press reads Resy's
calendar once, for two people and the next 59 days, and the nights to plan become the free evenings with a table: six,
then Show all. Free is what the card already means by it: nobody busy, nothing planned, and the place open that night. A
sentence counts the other evenings as sold out, closed, not released yet or without an answer. The calendar never gives
a time, and the card says so. With no table on any, the offered nights stay and each says what Resy said. A failed
answer, or a word the app doesn't know, is said as that and never as "no table"; an earlier answer goes when a new check
starts. Nothing is saved: no scan, no venue id, no link status. At a place whose Resy id isn't on file, a press asks
Resy for that id too: it isn't saved on the restaurant, only remembered until the server restarts. OpenTable, SevenRooms
and Tock places don't have the button. It is the owner's only (2027-01-02, "only for me"): his partner has no button,
and the server refuses `POST /restaurants/{id}/check-nights` from her.

**A new restaurant's form starts blank** (2026-12-29): no price, platform, release type, days out or drop hour is
filled in ahead, since a guess saved there read as a fact. The release preview asks for the drop hour instead of
showing midnight. To have the details read from a page, paste its link in Add (`capture-and-search.md`).

## The open night's address (2026-12-28)

Below 1200px, where a night is a sheet over the calendar, it is in the address (`/dining#tracker?night=2026-12-29`) with
its own history entry (`useOpenNight.js`): Back closes it and leaves the calendar where it was. The order is what is on
top: the replace question, then the table form, then the night. The open restaurant works the same way, and both are
`useAddress.js`: the screen changes at once, and the address follows once any form over it has taken its own entry out. The Restaurants
tab tapped with a restaurant open closes it.

What was typed in a restaurant's form and not saved is kept in memory (`drafts.js`), not in the browser's storage, when
Back, a swipe or another tab closes the form. Opened again, the form has it filled in, says so, and offers to discard
it; Save and Cancel end it. Only what was typed goes over the restaurant as it is now, and the line says when the
restaurant has changed since. A reload forgets it. A link or a reload opens the night too, and Back from a
link goes where the person came from. Docked beside the calendar, a night tapped adds nothing to the history.

## A night with a plan (2026-12-28)

A planned night leads with its plan (`components/NightLead.jsx`): the time, the place, where it is, Booked or Not
booked yet, and Maps; one not booked yet has its Reserve link too. Got it? or Change time and Remove are
there as well. The other places stay below, and on a booked night **You can probably get** starts folded.

**We have a table** (`components/TableForm.jsx`, for them both, never on a surprise), on any night without a booking, records one already made:
a place from the list or any name, and the time. It goes through the same question and Undo as a plan, it never books,
Back closes the form and leaves the night open. What was typed is kept for its night (`drafts.js`), so another night
tapped or Back loses nothing, until it is saved or canceled. A place typed by name has no release to chase, so it gets no alarm.

## A night's list (2026-12-28)

A night opens on **You can probably get**, unfolded: the places whose window has opened and that are probably not gone,
best chance first (a table a live check just found, then "should just be there", good odds, thinning out), eight at a
time. **Set an alarm** follows, and **Mostly gone** is folded below it with the cancellation and
walk-in tips; a slim chance leads it. The order is the server's (`booking_window.by_odds`); it was fastest-selling first until now, so a
night this week opened on the places that were gone.

## Live checks (kept, 2026-10-22)

**Check now** asks the platform what is actually open for a night and party (`core/availability.py`): Resy, SevenRooms, OpenTable (Apify) and Tock (Byparr). Read-only and anonymous, one request per press, never on a schedule, never books. The owner chose the highest capability inside that line over "links only". The night detail shows the answer with "checked 10:00:41"; a check that can't run says why instead of showing stale slots. Nothing found before the release, or on a closed night, is not recorded as gone.

**Measure on Resy** (added 2026-11-03), in a restaurant's form beside Days out, reads how far ahead its Resy page is taking reservations: one calendar request per press, read-only, the same line as Check now. It says the last bookable date and the Days out it means, counting from the release the way the drop alarms do (a night opens Days out before it, at the drop time; before today's release the calendar ends a day short, so that day counts). "Use 29 days" puts the number in the form; Save saves it. Nothing is written by measuring. Golden Diner's press said 30 days; its calendar ended 29 days out. OpenTable answers one night per paid lookup and SevenRooms three days per request, so their window can't be read in one press; they say so. Release times still come from watching a drop (drop checks).

**Measure all** (added 2026-11-05, the owner: "can you automate this for the remaining measure items?"). In the To measure view, one press reads the Resy calendar of every place still marked Measure, on the server, one after another and three seconds apart (about three minutes for 62), and stops if Resy refuses three in a row. It saves nothing. The list comes back with each place's Days out now and what its calendar says ("30 → 28 days", or "28 days, as now"), counted exactly as the single button counts, and ticked where there's a number; a place that can't be read says why and has nothing to tick. Save writes the ticked ones, and each is marked measured as a save after the single button is, within the same 12 hours. The run outlives the screen, so a phone that slept comes back to the list. It is the one exception to one check per press, and it is never scheduled.

**Re-measure every Resy place** (added 2026-11-05, the owner: "what if one is off by a day because of when I measured?"). The same run over every rolling Resy place that isn't closed, measured or not, reached from the To measure view ("Measure on Resy" once nothing is left to measure). Each row sits beside the place's last measure ("28 days, as measured Nov 5, 9:30am"). A read that disagrees with it is left unticked and says why: one of the two was taken between the release time on file and the real one. The panel says when a run reads best: late in the evening, after the day's last release on file, when nearly every release, on file or real, has happened, so no count depends on a release time being right.

Measure on Resy is the final word on a Resy place's Days out (2026-11-03). When the number saved is the one the button just measured for that link (within 12 hours), the app keeps it as measured and writes the date to the app-owned Notion property **Days out measured**. The date stays only while Days out still equals the measured number; any other change to Days out, or a new booking link, clears it. Research jobs read that date and leave Days out alone ("Restaurant research rules" under Date Night in Notion, which also covers the Sources and Last researched properties and the Research questions database; the app reads none of those).

**To measure** (added 2026-11-04). The owner asked for the places waiting on the button to be marked. A rolling Resy place whose Days out isn't measured (`needs_measure`: Resy venue link, drop type Rolling, not Closed, no measured date matching the current Days out) carries a "Measure" tag on its Restaurants row, and "To measure (N)" beside the count shows only those (`#admin?measure=1`). Measuring and saving clears the tag; it is derived, so nothing is stored or written to Notion for it.

## Meals (added 2026-11-04)

Notion's **Meals** says which of Breakfast, Brunch, Lunch and Dinner a place serves, filled by research from its own hours. Empty means nobody has checked, and the app keeps assuming dinner, as it always has. A place whose meals are known and don't include dinner (Ramen by Ra: breakfast and lunch) is **daytime only**:

- Its card says "Breakfast and lunch only, no dinner", and the window bar ends at the meal rather than "Dinner". A place with dinner and more says "Serves brunch, lunch and dinner".
- Check now reads its tables from 9:00am to 4:00pm instead of 6:00–8:00pm, which would always look gone; the scan records that span. The 6:00–8:00pm scan queue leaves it out.
- The Restaurants list says "daytime only" on its row; a Meal filter under More filters (in the address as `meal=brunch`) shows the places for a meal, with unchecked places counted as dinner, and "brunch" typed in the search is understood as the filter.
- The form has four Meals toggles; none ticked is "not checked". Meals is a person's field like Open days (Notion wins on sync), with one exception: a save from the app never sends an empty Meals, so a value research wrote in Notion isn't wiped by a save made before the next hourly sync. Clearing Meals is done in Notion.

## Finding a place (added 2026-11-01)

The owner: "pick a casual Thai place for a Wednesday night." The Restaurants tab
leads with a search and filters, all in the address
(`#admin?occasion=casual&cuisine=Thai&neighborhood=Greenpoint&day=3`,
`web/src/sections/dining/find.js`):

- **Occasion**: Casual, Date night, Special occasion. Derived, not stored
  (`apps/dining/app/services/taste.py`): four dollar signs, a Michelin star or
  very hard to book is special; one or two dollar signs and not hard to book
  is casual; the rest is a date night. Each card shows it beside cuisine and
  price.
- **Cuisine**: families read from the free-text Cuisine field ("Live-Fire
  Italian" is Italian; "French-Italian" is both), each with its count. A
  cuisine nothing recognizes is "Other", never dropped.
- **Neighborhood** (added 2026-11-03, the owner: "casual in Greenpoint or
  Italian in Williamsburg"): one chip per neighborhood the places have, most
  places first, beside Occasion and Cuisine. A name that holds another as
  whole words counts under it (East and South Williamsburg are in
  Williamsburg, Midtown East in Midtown); Greenwich Village is not in West
  Village. Search in words reads a neighborhood that has a chip, and a few
  short names (LES, UES, UWS, FiDi). The boroughs lead the row (Manhattan,
  Brooklyn, Queens) when the places are in more than one, so "Brooklyn" is
  one tap.
- **Price** (several at once), **Michelin** (Stars, Bib Gourmand,
  Recommended; several at once), **Booking** (Easy, Medium, Hard, Very hard
  from Difficulty; several at once), **Open on** a weekday (from open days; a
  place with none recorded is not hidden), and **Sort** (starred first,
  easiest to book, price, name) fold under "More filters" so the list starts
  on the first phone screen. Michelin and Booking were added 2026-11-03.
  Search in words reads "Michelin star", "Bib Gourmand", "Michelin" (the
  whole guide) and "easy to book" ("easy" alone is still casual).
- Closed places stay out unless asked for. The count says what was asked
  ("1 of 24 · casual Thai places open on Wednesday"), and an empty search
  says so and offers Discoveries.

Nothing new is stored in Notion: both answers are read from fields it already
has. If the guessed occasion is wrong often enough to matter, the next step is
an "Occasion" property in Notion, the owner's to set (a decision for him).

## Three tabs (2027-01-01)

The owner chose to fold two tabs away: Date Night is Tracker · Board · Restaurants. Nothing was removed, and the
addresses are the same, so old links, saved addresses and the palette's "Launch" and "Discoveries" still work.

- **Discoveries** is inside Restaurants: a **Your list | Discoveries** switch over both (`PlacesSwitch`,
  `components/DiningNav.jsx`), at `#admin` and `#discoveries`.
- **Launch** opens from **Launch countdown** beside a release (`LaunchLink`), at `#launchpad?restaurant=<id>`, so it counts
  down to the release it was pressed on. On the Board it is under the next drop, for the soonest release with a booking
  page. On the Tracker it is in the Next up line in the twelve hours before a release, and that line stands at the top
  then, over the calendar. A release with no booking page offers none, since Launch leaves those out (`has_link` on each alarm).

## Arranging on a phone (added 2026-11-01)

Below the board's width, the five panels under the calendar (Live scan, Drop
checks, Drop alarms, What the scans taught, Planned nights) follow your order
and any can be hidden, from "Arrange these" under them, kept per device
(`web/src/shared/arrange.js`). The calendar and the night stay first. On a
wide screen the board arranges them as before.

## Out of scope

Automated booking, resale markets beyond a link.

## Acceptance criteria

- [ ] `opensAt()` unit tests cover rolling, monthly, blocks, phone-only, walk-in-only, DST and month-end cases.
- [x] Every status in the table is reachable with seeded data and appears on `/__states`.
- [x] Countdown tiers render correctly with a frozen clock, including a non-ET device time zone.
- [ ] T−15 and T−2 pushes are scheduled when a target is created and canceled when it's skipped or booked; the calendar backup event likewise [phase 4].
- [x] Drop mode opens from the push and from the open app at T−2; Booked and Missed record outcomes; [phase 4] a seeded Resy confirmation email marks the target Booked.
- [x] Missed flow shows at most three next steps and keeps all input.
- [ ] The month grid shows numbers, not color alone, and passes contrast in both themes.
- [ ] No code path books on the user's behalf.
