# A tour of the sections

SuperApp is one app with several sections. Each one does a single job, but they share a frame, a search box, an inbox and a data layer, so learning one teaches you the rest. Money is big enough to have its own guide: [money.md](money.md).

On a phone the app opens on **Today**, with a tab bar at the bottom for Today, Money, Date Night and Recipes; **More** has the rest. On a desktop (1200px and wider) a sidebar lists the sections, and each section's tabs sit under it.

## Today

**Today** opens on one larger card for the thing up next (by the clock: a noon show, then dinner), and an **At a glance** tile per section ("Sun · 7:30pm · confirmed", "$1,234 safe to spend"). Tiles that have nothing to say stay in place but dim, so nothing jumps around.

Below is one date seen across every section at once: the night out from Date Night (booked, to book, or sold out), the meal at home from Recipe Box, the events you saved in NYC Today, and the stops of a trip. Each section only knew its own piece; this is the one screen that puts them side by side, so eating out on Thursday and a braise planned for Thursday are no longer two facts that never meet. Step back and forward a day, or jump to any date. **Arrange Today** hides the sections you don't want. Each block links to the section that owns it, and a few things, such as confirming dinner, can be done right here.

Today also changes with the time of day. The morning has a short **brief** of cards that need you; the evening has **Wrap up the day**: what happened, tomorrow's dinner and what comes first. With nothing planned, Today shows only what has something in it: Money first, then a dinner to consider. Tap the mode beside the title to choose another.

The **morning brief** is one sentence, fact first ("Dinner 8pm at a place you booked · a restaurant you starred releases at 10:00 · nothing else planned here"), sent as at most one push a day. Days with nothing fixed send nothing, and trip days leave it to the trip's own alerts. It is built from the same facts every screen reads, with no model involved.

The **weekly check-in** is an optional card on Sunday: what was spent this week, what is left to sort, which bills are due in the next seven days, and Done. Under it, folded: the next five weeks, and the someday lists. Weekly goals ("cooked at home 2 of 3 this week") never nag and never count streaks.

## Search, Add and Needs you

- **Search.** Cmd K on a desktop, or Search in the top bar. One list in three groups: places to go, things to find (restaurants, recipes, events, trip places, career entries), and things to do. A second pass searches by meaning ("that taco place near the museum"); it runs on a small model on your own server, so it can read notes and tips too. (Set up without that model, it uses Google's Gemini and only public fields such as names, areas and cuisines.)
- **Add.** One field for anything: a link, a sentence, a dictated note. A link that describes itself (a recipe page, an event page, a restaurant page with structured data) is saved as written. Anything else goes to a model with no tools and comes back as a preview card ("this looks like a recipe for Recipe Box") that you confirm, change or undo. The same endpoint is designed to take an iPhone Shortcut from the share sheet.
- **Needs you.** The bell in the top bar is the one inbox for every section. Items come in three levels: **Now** (a release in 15 minutes, a cook timer done), **Today** (a dinner to confirm, a sync conflict), and **FYI** (a failed sync, a broken link). Each item offers one action and clears itself once resolved. The app badge counts only Now items.

## Date Night

For a couple who like to eat out at places where tables are hard to get. The question it answers: *which evenings are we both free, and where can we still realistically book on each?*

- **Tracker.** A month calendar. Busy nights (read from Google Calendar) are dimmed; free nights show how many "fast-selling" places are still winnable. Below it: your planned nights, a live scan queue, and drop alarms.
- **Board.** The next releases and nights with countdowns. **Drop mode** counts one release down full screen (it opens by itself two minutes before if the Board is on screen) and asks afterward whether you got the table. **Launch countdown**, beside the next release here and at the top of the Tracker in the twelve hours before one, opens a page you can leave up: it lists the next releases and goes to the booking page when the first one starts.
- **Restaurants.** Your list, kept in Notion. Each place can carry a **release rule** stored as data, not prose: "30 days ahead at 10:00", "the 1st of each month for the next month", "phone only", "walk-in only". From that the app works out the exact moment a given night opens. A place with no known rule says so and gets no alarm. Deleting a place says first what goes with it, takes its alarms off, and moves its Notion page to the trash.
- **Drop alarms.** Before a release you care about, a push 15 minutes ahead ("Be ready") and another 2 minutes ahead, plus a Google Calendar event as a backup.
- **Check now.** Press it on a restaurant and night, and the server asks the booking site (Resy, OpenTable, SevenRooms or Tock) what is open. It is **read-only, anonymous and one check per press**: no account, nothing scheduled, and it never holds or books a table. On a Resy restaurant’s own card, **Check our nights** asks Resy’s calendar once which of your free evenings have a table; it can’t say at what time, and nothing is saved. Everything else the app says about availability ("open, good odds", "likely tight") is an estimate, and labeled as one.
- **Planned nights.** Pick a place for a night, mark it booked with a time (with Gmail connected, a Resy or OpenTable confirmation does this for you), add a calendar hold, or download an `.ics` file. A night can be marked a **surprise**: the calendar and (if you use Money) the bank charge hide where you're going.
- **Discoveries.** Inside Restaurants, behind its Your list | Discoveries switch. A search of food news each morning for new openings. Candidates land in a review list; nothing joins your restaurant list until you approve it.

The restaurant data and release rules are New York-shaped, but the mechanics work for any city.

## Recipe Box

A recipe box for a household that cooks together.

- **Box.** Every recipe with prep, cook and hands-off time kept separate (marinating is not "cook time"), equipment, ratings and favorites. Filter by status, cuisine, main ingredient or equipment.
- **Make something.** Mark what's on hand and see what you can cook, with how much of each recipe you already have.
- **This week.** Plan the week's meals. A Sunday evening push can list what the planned meals need that the pantry doesn't have (off by default).
- **List.** One shopping list you both share, built from the week's meals less what's in the pantry, grouped by aisle. Add your own items, and check things off on either phone.
- **Cook mode.** A gather screen first, then one step per screen in large type. Times in a step ("bake 25 minutes") become named timers ("Bread crust", not "Timer 2"). The server schedules each timer's end as a push, so it goes off with the phone locked. The screen stays awake.
- **Quality rules.** Recipes are checked by a validator (safe internal temperatures, every ingredient used in a step, a named vessel for every cooking step, dry measures for baking). An optional AI audit looks for problems a rule can't.
- **Import.** Paste a recipe link into Add; pages with recipe data are read as written, with the photo, servings and times. If a very long recipe had to be cut, the preview says so.

New installs start with a set of sample recipes.

## NYC Today

What is actually happening in a New York neighborhood today.

- **Sources.** About a dozen public event sources (listings sites, ticketing sites, city parks data) plus a registry of neighborhood blogs, read directly. Most need no key. A blog post is read by a model, since it is prose rather than a listing.
- **One row per event.** The same event listed by three sites is merged into one row with a "3 sources" chip.
- **Place filters.** Pick a borough to see only that one. Pick neighborhoods (several at once) and zip codes. Events are placed by zip, address, neighborhood name or community board, and the app tells you how many were hidden for having no usable address.
- **Save.** Saved events show on Today and are copied to Notion nightly. On the morning of a saved event, one reminder (if notifications are set up).
- **Health checks.** Each source's results are tracked over time, so a source that quietly goes silent gets noticed.

This section is the most location-specific part of the app. Boroughs are a setting (`ENABLED_BOROUGHS`), but the sources themselves are New York ones.

## Career

One record of what you actually did, and help using it, under one strict rule: **the record holds only facts you've confirmed.**

- **History.** Roles and their achievements as an outline. Each achievement has a statement, a metric, evidence and the date you verified it. An unverified one can't be used anywhere else.
- **Tailor.** Paste a job description. The model is given a numbered list of your verified achievements and answers with numbers only: it picks and orders, it never rewrites. A checker then confirms every line in the generated résumé matches a record. Output can be rendered as a PDF.
- **Coach.** Finds what's missing by reading the record, not by asking a model generic questions: "your current role has four bullets and none has an outcome".
- **Talks.** Talks and appearances, with links and transcripts.
- **More.** Compare an old résumé against the record line by line, and an identity page for contact details, education and things that must never be said.

AI output about your career goes into drafts or tailored copies, never into the record. Career data is never sent to a free model tier.

## Trip

A trip planned in Notion (an itinerary database and a places database), checked and used here.

- **Trips.** Trips come from Notion, or make one with **New trip**. Past trips fold away.
- **Plan.** A day strip, each day's stops grouped by morning, afternoon and night, travel time between them, and a pinned Now / Next card with a leave-by time and a Go button that opens your maps app.
- **Explore.** What is near you, worth going to and open now, drawn from the trip's own researched places rather than a map search.
- **Book.** What still needs booking and by when, computed from each place's booking window. With Gmail connected, flights and stays from the emails you label show here too.
- **Checks.** Whether each place is open when the itinerary says you'll be there, plus weather and an exchange rate from free keyless services.
- **On the ground.** Push alerts on trip days (a booked stop coming up, a reconfirmation due, and with a FlightAware key, gate changes and delays), a menu reader that translates a photographed menu, and offline use.

The app makes a few narrow edits (mark booked, change a stop's time, add a place to a day), always writing to Notion first. When a booking's email moves or cancels a stop already in the plan, the stop follows and your phone is told. If a model had to read the email, or you had set the time yourself, it asks first. Parts of this section were built for one particular trip, including a guide tab for a local festival season, so expect to adapt it to yours.

## Around the edges

- **Schedules.** One screen that lists the background jobs and lets you change when they run.
- **Display.** Theme, text size, density, page width and keyboard shortcuts, stored per device.
- **Vitals.** Real-use performance numbers from your own devices, per screen.
- **AI log.** Every model call with its model, tokens, timing and outcome.
- **Home Screen widget.** iOS gives web apps no widgets, so a small [Scriptable](https://scriptable.app) script draws one from `GET /api/widgets`. That answer leaves out Money and Career, and a surprise night only says "A surprise".
- **Demo copy.** `npm run demo` in `web/` runs the real interface against recorded, fictional data. The screenshots and the browser tests use the same data.
