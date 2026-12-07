# A tour of the sections

SuperApp is one app with several sections. Each one does a single job, but they share a frame, a search box, an inbox and a data layer, so learning one teaches you the rest. Money is big enough to have its own guide: [money.md](money.md).

On a phone the app opens on **Home** and you move between sections from there. On a desktop (1200px and wider) a sidebar lists the sections, and each section's tabs sit under it.

## Home and Today

**Home** is one screen with a live line per section ("Sun · 7:30pm · confirmed", "3 recipes this week", "$1,234 safe to spend") and one larger card for the thing up next. Tiles that have nothing to say stay in place but dim, so nothing jumps around. You can rearrange tiles by holding and dragging, or with Move up and Move down.

**Today** is one date seen across every section at once: the night out from Date Night (booked, to book, or sold out), the meal at home from Recipe Box, the events you saved in NYC Today, and the stops of a trip. Each section only knew its own piece; this is the one screen that puts them side by side, so eating out on Thursday and a braise planned for Thursday are no longer two facts that never meet. Step back and forward a day, or jump to any date. Today reads and never writes: each block links to the section that owns it.

The **morning brief** is one sentence, fact first ("Dinner 8pm at a place you booked · a restaurant you starred releases at 10:00 · nothing else fixed"), sent as at most one push a day. Days with nothing fixed send nothing, and trip days leave it to the trip's own alerts. It is built from the same facts every screen reads, with no model involved. (The design docs in `docs/specs/today.md` describe more, such as time-of-day modes; not all of that is built yet.)

The **weekly review** is an optional ten-minute screen on Sunday: empty the inbox, look back at the week, look ahead five weeks. Weekly goals ("cooked at home 2 of 3 this week") never nag and never count streaks.

## Search, Add and Needs you

- **Search.** Cmd K on a desktop, or the Search tab on a phone. One list in three groups: places to go, things to find (restaurants, recipes, events, trip places, career entries), and things to do. A second pass searches by meaning ("that taco place near the museum"); it indexes only public fields such as names, areas and cuisines.
- **Add.** One field for anything: a link, a sentence, a dictated note. A link that describes itself (a recipe page, an event page, a restaurant page with structured data) is saved as written. Anything else goes to a model with no tools and comes back as a preview card ("this looks like a recipe for Recipe Box") that you confirm, change or undo. The same endpoint is designed to take an iPhone Shortcut from the share sheet.
- **Needs you.** The bell in the top bar is the one inbox for every section. Items come in three levels: **Now** (a release in 15 minutes, a cook timer done), **Today** (a dinner to confirm, a sync conflict), and **FYI** (a failed sync, a broken link). Each item offers one action and clears itself once resolved. The app badge counts only Now items.

## Date Night

For a couple who like to eat out at places where tables are hard to get. The question it answers: *which evenings are we both free, and where can we still realistically book on each?*

- **Tracker.** A month calendar. Busy nights (read from Google Calendar) are dimmed; free nights show how many "fast-selling" places are still winnable. Below it: your planned nights, a live scan queue, and drop alarms.
- **Restaurants.** Your list, kept in Notion. Each place can carry a **release rule** stored as data, not prose: "30 days ahead at 10:00", "the 1st of each month for the next month", "phone only", "walk-in only". From that the app works out the exact moment a given night opens.
- **Drop alarms.** Before a release you care about, a push 15 minutes ahead ("Be ready") and another 2 minutes ahead, plus a Google Calendar event as a backup.
- **Check now.** Press it on a restaurant and night, and the server asks the booking site (Resy, OpenTable, SevenRooms or Tock) what is open. It is **read-only, anonymous and one check per press**: no account, nothing scheduled, and it never holds or books a table. Everything else the app says about availability ("open, good odds", "likely tight") is an estimate, and labeled as one.
- **Planned nights.** Pick a place for a night, mark it booked with a time, add a calendar hold, or download an `.ics` file. A night can be marked a **surprise**: the calendar and (if you use Money) the bank charge hide where you're going.
- **Discoveries.** A nightly search of food news for new openings. Candidates land in a review list; nothing joins your restaurant list until you approve it.
- **Launch pad.** A countdown board for the next releases, built to be glanced at like an airport departures board.

The restaurant data and release rules are New York-shaped, but the mechanics work for any city.

## Recipe Box

A recipe box for a household that cooks together.

- **Box.** Every recipe with prep, cook and hands-off time kept separate (marinating is not "cook time"), equipment, ratings and favorites. Filter by status, cuisine, main ingredient or equipment.
- **Make something.** Mark what's on hand and see what you can cook, with how much of each recipe you already have.
- **This week.** Plan the week's meals. A Sunday evening push can list what the planned meals need that the pantry doesn't have (off by default).
- **Cook mode.** A gather screen first, then one step per screen in large type. Times in a step ("bake 25 minutes") become named timers ("Bread crust", not "Timer 2"). The server schedules each timer's end as a push, so it goes off with the phone locked. The screen stays awake.
- **Quality rules.** Recipes are checked by a validator (safe internal temperatures, every ingredient used in a step, a named vessel for every cooking step, dry measures for baking). An optional AI audit looks for problems a rule can't.
- **Import.** Paste a recipe link into Add; pages with recipe data are read as written.

New installs start with a set of sample recipes.

## NYC Today

What is actually happening in a New York neighborhood today.

- **Sources.** About a dozen public event sources (listings sites, ticketing sites, city parks data, Reddit) plus a registry of neighborhood blogs, read directly. Most need no key. A blog post is read by a model, since it is prose rather than a listing.
- **One row per event.** The same event listed by three sites is merged into one row with a "3 sources" chip.
- **Place filters.** Pick neighborhoods (several at once) and zip codes. Events are placed by zip, address, neighborhood name or community board, and the app tells you how many were hidden for having no usable address.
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

- **Plan.** A day strip, each day's stops grouped by morning, afternoon and night, travel time between them, and a pinned Now / Next card with a leave-by time and a Go button that opens your maps app.
- **Explore.** What is near you, worth going to and open now, drawn from the trip's own researched places rather than a map search.
- **Book.** What still needs booking and by when, computed from each place's booking window.
- **Checks.** Whether each place is open when the itinerary says you'll be there, plus weather and an exchange rate from free keyless services.
- **On the ground.** Push alerts on trip days (a booked stop coming up, a reconfirmation due), a menu reader that translates a photographed menu, and offline use.

The app makes a few narrow edits (mark booked, change a stop's time, add a place to a day), always writing to Notion first. Parts of this section were built for one particular trip, including a guide tab for a local festival season, so expect to adapt it to yours.

## Around the edges

- **Schedules.** One screen that lists the background jobs and lets you change when they run.
- **Display.** Theme, text size, density, page width and keyboard shortcuts, stored per device.
- **Vitals.** Real-use performance numbers from your own devices, per screen.
- **AI log.** Every model call with its model, tokens, timing and outcome.
- **Home Screen widget.** iOS gives web apps no widgets, so a small [Scriptable](https://scriptable.app) script draws one from `GET /api/widgets`. That answer leaves out Money and Career, and a surprise night only says "A surprise".
- **Demo copy.** `npm run demo` in `web/` runs the real interface against recorded, fictional data. The screenshots and the browser tests use the same data.
