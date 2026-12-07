# SuperApp UI/UX recommendations

Oct 21, 2026 · @owner

SuperApp can stand beside Linear, Flighty and Things if it does four things well: one consistent structure on every screen and device, a visual system tuned to your three screens, a daily rhythm that makes it the hub of your plans, and three rehearsed moments for showing it. Seventeen research passes in two rounds back this plan, including a four-expert critique and a fact-check of every load-bearing version and API claim. The ten moves below are ranked; the sections after them hold the detail, and the roadmap orders the build.

## What round two changed

Round two kept the direction and changed how it gets built: a local-first data layer, shared objects under the sections, and quality enforced by tests rather than instructions. A four-expert critique and a fact-check also found about fifteen contradictions or errors that Claude Code would have built literally; all are fixed below. One critique suggestion was not taken: a cut-down release before the trip, since timing isn't a constraint.

### The biggest changes

| Change | Was | Now | Section |
| --- | --- | --- | --- |
| Data | Network-first with a 3-second timeout | A SQLite mirror of Notion on the server, each device rendering from its own copy, Notion API 2026-03-11 | Data, sync and offline |
| Structure | Six sections with their own copies of the same things | Shared objects (Place, Plan, Event, Recipe, Trip) with one detail view and URL each; Trip becomes a mode of Today | Information architecture |
| Dock | Six destinations, customizable per device, shrinking on scroll | Fixed: Today, Date Night, Recipes, NYC, Search; never shrinks or changes | Item 1 |
| Quality | Extend the token tests | Lint and design-rule tests on every edit, Playwright screenshots and axe in CI, budgets, real-use vitals, hooks that block | Quality bar |
| Today | Free board, 3 to 6 brief cards, two pushes a day | A briefing of 0 to 5 cards that ends, modes by time of day, shutdown in the app, one push | Today, spec v2 |
| Date Night | Agenda of nights, then one row per restaurant | One row per release, eight statuses, Drop mode, calendar alert as backup | Date Night, spec v2 |
| AI | Typed cards, "why" chips | Plus grounded citations for career claims, no free tiers for personal data, logs and small evals, MCP server earlier | AI features in depth |
| Calendar | Two-way sync and a published feed | One dedicated Google calendar, written one way | Works with your apps |

### Corrections

- Apple's tab guidance is "fewer is easier, avoid overflow", not three to five; five is SuperApp's own rule.
- iOS 26.1 added a Clear or Tinted choice; the tint slider came at WWDC 2026.
- iOS text-size support is scoped to the iPhone; unscoped, it would shrink the Mac app to 13px.
- Contrast gates on WCAG 4.5:1; APCA is the design target, not the gate.
- Mono only for clock times, IDs and code; numbers use Geist with tabular figures.
- One palette engine and one overlay system, both Base UI.
- The Leaflet map must not sit inside `<Activity>`, which would tear it down.
- P3 color is gated on the screen with `color-gamut`, not `@supports`.
- Panels that adapt to their width use container size queries, not style queries.
- The badge counts urgent items only.
- React Router 8 is current; upgrade in phase 1.
- Google Places opening hours bill at the Enterprise tier; request only needed fields.
- Motion with drag is about 43 kB, not 5.
- Screenshot widths are 393, 834, 1024, 1280, 1860 and 2560, the last two at 1x.
- Single-key shortcuts can be switched off and are ignored in fields (WCAG 2.1.4).

### Cut or deferred

**Cut:** the Present layout and Presenter toggle (the demo copy is the show mode), the free board on Today, per-device dock settings, haptic tricks in the demo, the published calendar feed and two-way sync, audio briefs, auto-generated meal plans, a full pantry, a route optimizer, social features.

**Deferred until after phase 5:** Wallet passes (needs a paid developer account), the Mac Mini bridge for Reminders and Contacts, monthly and yearly recaps, the partner's votes, TanStack DB until it reaches 1.0, and Safari 27-only CSS. Voice and screenshot capture follow text and link capture within phase 4.

## North star

**SuperApp is the one place your plans live: it tells you what matters before you ask, takes anything you throw at it, and is fast and calm enough that you'd rather use it than anything else.** It should feel like a home-cooked app made with a professional's taste: built for exactly one person, and finished to the standard of Linear, Flighty and Things.

### On each device

| Device | When you use it | What it should feel like |
| --- | --- | --- |
| iPhone 15 Pro | On the move, in a doorway, at release time, in the kitchen | Opens instantly on Today with no spinner. One thumb reaches everything. The Action button captures or checks. Date Night is an airport board; Trip is a glance; cook mode stays awake |
| Mac Mini, 1440p | At the desk, planning | Installed in the Dock with its own badge. Today's modes, Cmd K for everything, details in a side panel. Text crisp at 1x |
| 4K OLED laptop | Showing it to someone | The demo copy at Large text size, vivid P3 accents on deep near-black, every moment rehearsed |

### Principles

1. **It speaks first.** A morning brief, an alarm before a release, a shutdown in the evening. Nothing else interrupts.
2. **One way to do each thing.** One sub-navigation, one detail rule, one palette, one capture box, one inbox. Learn it once, everywhere.
3. **Fast before fancy.** Open from the local copy, save optimistically with Undo, motion under 300 ms and only where it explains something. Your own edits save at once with Undo; anything AI-made, and any booking, shows a preview first.
4. **Calm frame, vivid moments.** Solid, quiet chrome; color and springs reserved for status, selection and the few moments worth celebrating.
5. **Everything lands here, everything flows out.** Links, emails, voice and screenshots come in; your calendar, maps and messages get the results.
6. **AI shows its work.** Answers arrive as real components with sources, and anything that writes or books shows its plan first.
7. **Designed for one person.** Your neighborhood, your restaurants, your trips are built in; general-purpose settings stay out.
8. **Always ready to show.** A demo copy with no private data, and three rehearsed moments.

## Top ten, ranked

Re-ranked after round two. Moves 1 to 4 are the foundation everything else is built on; build them first and in this order.

| # | Move | Why it matters | Detail | Size |
| --- | --- | --- | --- | --- |
| 1 | Local-first data: a SQLite mirror of Notion on the server, the device's own copy in IndexedDB, Notion API 2026-03-11, Access expiry handled | Opens instantly and stays correct; nothing else feels fast without it | Data, sync and offline | Large |
| 2 | Shared objects and one structure: Place, Plan, Event, Recipe, Trip with one URL each; section tabs; a fixed dock with Search; Trip as a mode of Today; one list-and-detail rule; four thresholds | Learn it once; the same restaurant is the same thing everywhere | Information architecture; items 1, 3, 4 | Large |
| 3 | Quality gates that the agent can't skip: lint and design-rule tests on every edit, Playwright screenshots and axe in CI, speed budgets, real-use vitals | Keeps six sections from drifting apart as Claude Code builds | Quality bar | Medium |
| 4 | A generated visual system: one OKLCH hue per section, WCAG-gated contrast, a solid frame, OLED and 1x tuning, P3 accents on P3 screens | Precise and calm; a light theme as good as the dark | Design language | Medium |
| 5 | Native on the iPhone: iOS text size on iOS only, 17px body, 11px floor, 16px inputs, and the P0 native-feel items | The most-felt fix on the device you use most | Item 2; Text size; Native feel checklist | Medium |
| 6 | Today as a briefing that ends, with modes for release, travel, morning, day and evening | The app speaks first, so you open it out of habit | Today, spec v2 | Medium |
| 7 | Date Night as an airport board: one row per release, Drop mode, alerts by push and calendar | The section with the highest stakes becomes the clearest | Date Night, spec v2 | Medium |
| 8 | Everything lands here: Search tab with palette and Add, an AI filer that previews before saving, Gmail confirmations as bookings, a one-way calendar, one link builder | Nothing lives elsewhere, and plans show up where you already look | Items 9, 10; Works with your apps | Medium |
| 9 | AI that shows its work: typed components, grounded career claims, logged and evaluated, plus a read-only MCP server | Trustworthy daily, and the strongest story for an AI-company audience | AI features in depth | Medium |
| 10 | Built to show: a demo copy with seeded data, three rehearsed moments, a vitals screen, build log and case study | Turns daily quality into a portfolio piece | Built to show | Medium |

## Interface fixes in detail

### 1. One sub-navigation component, and a five-item dock

**Problem.** Trip has five tabs, Date Night a new tab bar, Recipe Box and Career their own styles, NYC Today none. Career has six tabs. On the phone the dock carries six destinations; Apple advises fewer tabs and no overflow.

**Recommendation.** Build one `SectionTabs` component and use it in every section with more than one screen. It sits at the top of the content area, so the frame rule holds; only its selected underline takes the section accent. Rules:

- Each tab is a route (`/trip/plan`, `/date-night/discoveries`), so Back, deep links and the command palette all work the same way.
- At most five tabs. Career's six become three: Record (History, Identity, Talks as sub-headings), Tailor (Tailor and Compare) and Coach.
- Short sentence-case labels, never uppercase monospace; the selected tab gets two cues, underline plus weight.
- No overflow carousel on the phone; if five don't fit at 375px, shorten labels.
- Phone dock: five fixed slots, Today, Date Night, Recipe Box, NYC Today and a trailing Search tab that also holds the palette and Add. Trip becomes a mode of Today while you're away (see Information architecture); Career lives in Search and the desktop sidebar. No per-device customization, and nothing in the dock shrinks, hides or changes on its own.

**Evidence.** Apple: fewer tabs are easier to use, avoid an overflow More tab, and tabs that appear and disappear make an interface feel unstable ([HIG, Tab bars](https://developer.apple.com/design/human-interface-guidelines/tab-bars.md)). NN/g: as few tabs as possible, no overflow carousels, no all caps, two indicators on the selected tab ([Tabs, Used Right](https://www.nngroup.com/articles/tabs-used-right/)). Five is SuperApp's own limit, not Apple's number.

**Where.** Every section; phone and computer. **Size.** Medium. No conflict with the constraints.

### 2. A phone type floor, and monospace only for numbers

**Problem.** The phone ladder starts at 8px, and many uppercase monospace eyebrows and captions sit on its bottom steps.

**Recommendation.**

- Phone ladder: nothing below 11px; captions 12 to 13px; body 17px, iOS's default Body size; inputs at least 16px so iOS doesn't zoom. Retire the 8px and 9.5px steps. Extend the existing token test so a phone step under 11px fails.
- Eyebrows and labels move to Geist, sentence case, 12 to 13px, medium weight, in a secondary ink that still passes 4.5:1.
- Default to Geist with tabular figures for counts, prices, dates and table figures, as Vercel's own guidelines do, and keep Geist Mono for clock times, IDs and code. Use `font-variant-numeric: tabular-nums` (check Geist ships tabular figures; not verified).

**Evidence.** Apple: text at least 11 points, controls at least 44 by 44 points ([UI Design Dos and Don'ts](https://developer.apple.com/design/tips/)). NN/g on all caps hurting legibility ([Tabs, Used Right](https://www.nngroup.com/articles/tabs-used-right/)).

**Where.** All sections, phone first. **Size.** Small, since every size reads a token. Dense Date Night tool panels may wrap; check them after.

### 3. One list-and-detail rule

**Problem.** A Date Night night opens beside the calendar on a wide screen and as a sheet below 1100px; Trip and Recipe Box use sheets; Career opens a role in place. Each screen behaves differently.

**Recommendation.** One rule for every list and its detail:

- 1200px and wider: detail in a side panel next to the list.
- Narrower: a short, read-mostly detail (a place, a night's quick view) opens as a bottom sheet; a long or editable one (a recipe, a role, a résumé) opens as a pushed page with Back.
- Sheets always have a Close button, close on the Back gesture, and never stack: opening a place from inside a sheet replaces the sheet's content.
- On Trip's map the place sheet is nonmodal, so the map stays usable behind it.
- The selection lives in the URL (`?night=2026-11-14`), so it survives resizing and Back. When a window widens into side-by-side with nothing chosen, select the first or last-touched item so the panel is never blank.

**Evidence.** NN/g: sheets for short interactions, nonmodal for map details, visible Close, Back support, no stacking ([Bottom Sheets](https://www.nngroup.com/articles/bottom-sheet/)). Microsoft: when moving into side-by-side, pre-select an item so the detail pane isn't empty ([List-detail pattern](https://learn.microsoft.com/dual-screen/design/list-detail)).

**Where.** Date Night, Trip, Recipe Box, Career; all devices. **Size.** Medium. Needs a screenshot of Career's role view.

### 4. Four thresholds, five size classes

**Problem.** 600, 620, 640, 720, 820, 900, 1000 and 1100px all appear, so sections switch layout at different widths.

**Recommendation.** Use Material's window size classes as the app's only breakpoints:

| Class | Width | Your device | Layout |
| --- | --- | --- | --- |
| Compact | under 600px | iPhone 15 Pro (393px wide in portrait) | Phone layouts, dock |
| Medium | 600 to 839px | A narrow or split window | One column, top tabs |
| Expanded | 840 to 1199px | A laptop window at iPad size | Larger type steps, sheets for detail |
| Large | 1200 to 1599px | Half-screen on the Mac Mini (1280px); the 4K laptop at typical scaling (to confirm) | Side-panel detail, boards |
| Extra-large | 1600px and up | Your usual Mac Mini window (about 1860px) up to full screen (2560px) | Boards with more columns, capped line length |

At 2560px a single text column must stop growing: cap reading width around 70 characters and let boards, not prose, use the extra room. A 1440p monitor on a Mac usually renders at 1x, so check hairlines and the smallest type there, not only on Retina screens.

CSS custom properties can't be used inside media queries, so define the four as `@custom-media` in one file (the `postcss-custom-media` plugin, which Vite runs through PostCSS) and mirror them in one JS constant for `useMediaQuery`. Add a test that fails on any other width in a media query, like the font-size test. Move the type step-up from 820 to 840 and boards from 1100 to 1200.

**Evidence.** [Android window size classes](https://developer.android.google.cn/develop/ui/compose/layouts/adaptive/window-size-classes?authuser=4) define 600, 840, 1200 and 1600dp.

**Where.** All sections. **Size.** Medium; it touches most stylesheets. Screenshot each section at 393, 834, 1024, 1280, 1860 and 2560px before and after. Lint only @media widths, not @container.

### 5. Trip Plan as a glance

**Problem.** Trip's Plan tab is a long single column on the phone; Now / Next scrolls away with everything else.

**Recommendation.**

- Pin a Now / Next card under the day strip: the current stop, the next stop with a leave-by time, and one Directions button.
- Directions opens Apple Maps or Google Maps with the destination filled in, by universal link.
- Fold stops already passed into one "3 done" row that expands on tap.
- The day strip scrolls sideways on its own; the page doesn't swipe between days, which would fight iOS's edge-swipe Back.
- Put the stop's main actions (Directions, Booking, Open place) at the bottom of the place sheet, in thumb reach.

**Evidence.** The Now / Next pattern follows Google Trips and TripIt's day views from memory; not verified against current versions of Wanderlog or TripIt. Sheet rules as in item 3.

**Where.** Trip, phone. **Size.** Small.

### 6. Date Night on the phone as an agenda

**Problem.** On the phone the tracker is a month grid followed by a long scroll of tool panels. The question you bring to it, "which nights can I actually win, and when do I need to be ready?", takes several screens to answer.

**Recommendation.**

- Superseded by "Date Night, spec v2" under Screen by screen: the phone opens on an airport board with one row per release (restaurant × night), Drops and Nights as two fixed views, and the month grid stays the desktop default.

**Evidence.** Agenda-first phone calendars (Apple Calendar's list view, Google Calendar's Schedule view) and Resy's date-then-slots flow, from memory; not verified this session.

**Where.** Date Night, phone; grid tint on computer. **Size.** Medium. Needs screenshots of the tracker on the phone and of one night's detail.

### 7. Honest offline and stale states

**Problem.** The app is network-first. On the Metro or in a restaurant doorway a slow network is worse than none: screens wait, then fail, and nothing says how old the data is.

**Recommendation.**

- Render every read screen from the local copy first, then fetch only what changed; only page loads go network-first. See Data, sync and offline.
- A quiet "Updated 2 h ago" line on any screen served from cache, and a plain-language toast when the connection drops or returns. No modal, no repeated warnings.
- Writes made offline (a saved event, a checked shopping item) queue locally, show as pending, and sync when the app opens, returns to the foreground or comes back online.
- Live checks (Date Night availability) say plainly when they can't run, rather than showing stale availability as current.

**Evidence.** web.dev: tell users what still works, show when content was last updated, queue actions, use brief toasts rather than blocking dialogs ([Offline UX design guidelines](https://web.dev/articles/offline-ux-design-guidelines)).

**Where.** All sections, phone first. **Size.** Small for the stamp and timeout; medium for the write queue.

### 8. One "Needs you" inbox

**Problem.** Drop alarms, trip deadlines, failed jobs and live-check answers each live in their own corner, so nothing tells you at a glance what needs you.

**Recommendation.** One attention model with three levels, fed by every section:

| Level | Example | Where it shows |
| --- | --- | --- |
| Now | A table releases in 10 minutes; a check-in closes | Web Push, banner at top of any screen, app badge |
| Today | A dinner to confirm; a shopping list for tonight's recipe | Top of Today and the bell count |
| FYI | A sync failed; a restaurant link broke | Bell only, batched |

- A neutral bell in the frame opens the inbox on every screen, so the frame rule holds.
- Each item has one action (Book, Confirm, Retry) and clears itself when resolved.
- The home-screen icon badge counts Now items only; Apple reserves badges for critical information, and a shopping list shouldn't badge the icon all day.

**Evidence.** WebKit: installed home-screen web apps can set an icon badge with `navigator.setAppBadge()` once notification permission is granted, including from a push event ([Badging for Home Screen Web Apps](https://webkit.org/blog/14112/badging-for-home-screen-web-apps/)).

**Where.** Frame, Today, every section as a source. **Size.** Medium.

### 9. A command palette and shortcuts

**Problem.** On a computer there is no fast way to jump to a screen, find a record, or act on one.

**Recommendation.**

- Cmd K opens one palette. Empty, it shows recents. Typing searches three groups in one ranked list: Go to (screens), Find (restaurants, recipes, places, roles, events), Do ("Check availability at…", "Add to this week", "Directions to next stop", "Switch theme").
- Each command shows its shortcut, so the shortcuts teach themselves. `?` opens a shortcut sheet; `G` then a letter jumps to a section. Single-key shortcuts are ignored while typing in a field and can be switched off, as WCAG 2.1.4 requires.
- On the phone the Search button opens the same palette full-screen.
- Build it on Base UI's Combobox, from the same actively released library as the sheets, and style it with your tokens. cmdk also works but hasn't shipped a release since 1.1.1; pick one, not both.

**Evidence.** Linear, Raycast, Notion and Superhuman palettes share recents, fuzzy search, verbs alongside destinations, and inline shortcuts ([DEV, Cmd K is the new hamburger menu](https://dev.to/thekitbase/cmdk-is-the-new-hamburger-menu-why-command-palettes-are-taking-over-saas-81d)).

**Where.** Frame; computer first, phone via Search. **Size.** Medium.

### 10. One quick-add

**Problem.** Saving a restaurant, an event, a recipe or a trip note means going to that section first.

**Recommendation.**

- On the phone, Add at the top of the Search tab; on a computer, a + in the top bar (and `N`) opens a single field. Paste a link or type a sentence.
- The app classifies it (restaurant, event, recipe, trip note, career win), pre-fills the record, and shows where it will go. One tap confirms before anything is written to Notion.
- On the iPhone, an Apple Shortcut in the share sheet ("Send to SuperApp") posts the shared link to the same endpoint, since home-screen web apps likely can't register as share targets (to confirm).

**Evidence.** Things' Quick Entry captures from anywhere with one global shortcut and files into lists without leaving the current app ([Things support](https://culturedcode.com/things/support/articles/2249437/)).

**Where.** Frame; all sections as destinations. **Size.** Medium. The Shortcut needs a Cloudflare Access service token; keep it scoped to that one endpoint.

## Screen by screen

One spec per screen, revised in round two from a deep dive on each. Each is written to be built as stated.

### Today, spec v2

Today is a briefing with an agenda under it, and it changes with the time of day by rule, never by the model. The best AI briefings are short, grouped, act-on-one-thing-per-card, labeled as AI, and end on purpose: Pulse closes with a tomorrow preview and a "Curate for tomorrow" button ([OpenAI](https://openai.com/blog/introducing-chatgpt-pulse)); Gemini's Daily Brief splits "Top of mind" from "Looking ahead" with done, dismiss and helpful controls per item ([TechCabal](https://techcabal.com/?p=192545)); Apple now sets AI summaries in italics with a label after false summaries ([Engadget](https://www.engadget.com/mobile/smartphones/ios-183-is-here-with-clearly-labeled-apple-intelligence-notification-summaries-181935725.html)).

**Modes.** Chosen from the clock and your data; a chip shows the mode and a tap overrides it for the day.

| Mode | When | Leads with |
| --- | --- | --- |
| Release | A Date Night drop within 60 minutes (beats all others) | Countdown, watch window, Open in Resy |
| Travel | A trip stop or flight today | Next stop, leave-by time, codes |
| Morning | Until the brief is triaged or 11:00 | The brief, expanded |
| Day | After triage until 17:30 | The next fixed item with leave-by and countdown |
| Evening | From 17:30, or once the day's last item has passed | Tonight's dinner and the meal's missing ingredients |
| Closed | Shutdown done | "Done for the day" and tomorrow's first item |

**Phone, top to bottom.** A header with the date, the mode chip and one bold sentence, fact first ("Dinner 8 pm at Lilia · Thai Diner releases 9:00 · nothing else fixed"); a Now strip only when something is urgent; the mode's lead card; the brief (up to 3 Top of mind, up to 2 Looking ahead, then an end card with tomorrow's preview and an "also check tomorrow" field), collapsing to "Brief · 3 of 4 handled" once triaged; the agenda as a list with a now line, past items grayed and gaps of 90 minutes or more as one "Free 2–6 pm" row with at most one NYC suggestion; and a folded Done row. A list, not an hour grid: your day has a few fixed anchors.

**Desktop at 2560px.** A full-width band with the sentence and a seven-day strip like Fantastical's DayTicker ([MacStories](https://www.macstories.net/reviews/fantastical-for-iphone-review/)), then three fixed columns within about 1600px: a proportional day rail on the left with free time shaded, the brief in the center at reading width, and context tiles on the right (Tonight, Next release, Trip countdown, This week's goals), each hidden when it has nothing to say. Modes rearrange the columns; you don't. When the window isn't focused, quiet tiles dim and countdowns stay bright, as Sonoma's desktop widgets do ([MacStories](https://www.macstories.net/stories/macos-sonoma-the-macstories-review/2)). Keys: J and K move, E done, Backspace dismiss, T to This Evening, Z undo.

**Card anatomy.** Kind icon in the section hue; a headline of 60 characters or fewer, fact first; a fact row with time and countdown in tabular figures, then place; one "why" line, AI wording dimmer; one primary action; an overflow with This Evening, Tomorrow, Dismiss and "Less like this" with reasons (not relevant, already knew, wrong info, wrong time); source chips that open the record, and the time it was made. If a source changes after the brief, the card regenerates rather than going stale.

**What earns a card.** Collection is deterministic at 05:30 from Notion, the calendar, alerts and parsed email; the model only ranks, writes the why line and returns typed cards citing record IDs, and a card citing nothing is rejected. A card must need action today, change a decision, be new since the last brief, or be the one allowed anticipation card ("Trip in 12 days"). No repeats of the agenda, nothing dismissed in the last week, nothing unchanged two days running. Five cards at most, and zero is a valid brief: "Nothing needs you today." Pull to refresh reruns the facts, never the model.

**Shutdown and skips.** The evening shutdown is an in-app Evening-mode card, not a second push, so the one-push-a-day rule holds: what happened, confirm tomorrow's dinner and send missing ingredients, tomorrow's first item, "Done for the day". A skipped shutdown becomes the first card of the next brief, as Akiflow does ([Akiflow rituals](https://akiflow.featurebase.app/en/help/articles/0805246-rituals)); a skipped weekly review carries to Monday.

**Empty states.** Before the brief: "Brief at 6:30. Fixed today:" and the agenda. Nothing to say: "Nothing needs you today." AI down: the factual cards, labeled "Summary unavailable". All handled: "All clear · 4 done".

**Boards, revised.** Today drops the free twelve-column board for this fixed layout: fewer than 5% of people change defaults, while programmers often do ([UIE](https://archive.uie.com/brainsparks/2011/09/14/do-users-change-their-settings/)), which is exactly the tinkering trap. Keep the board where planning genuinely varies (Date Night and Career on the desktop), with named presets; Release morning becomes Today's automatic Release mode, and Present is dropped, since the demo copy is the show mode.

### Date Night, spec v2

A drop has two dates, the night you want and the moment it opens, so every row shows both, and release rules are stored as typed rules rather than prose. NYC rules come in several shapes: rolling (Carbone, 30 days ahead at 10am), monthly batches (Atomix, the whole month at 3pm on the 1st), half-month blocks, phone-only and walk-in-only ([The Infatuation](https://theinfatuation.com/new-york/guides/toughest-restaurant-reservations-nyc)). Tools like Ez Rez and nycrsvps turn each rule into a function that returns the open time for any night ([Ez Rez](https://apps.apple.com/app/id6762331450); [nycrsvps](https://webmcp.com/sites/nycrsvps.com)).

**Model.** A Rule per restaurant (type, days ahead or day of month, time in ET, platform, verified-on date, source) with `opensAt(night)`. A Target is restaurant × night × party × time window, and it is the unit each row shows. A Night records whether each of you is free and its winnable count.

**Statuses.** Short capsules, always a word plus color, never color alone. Missed is amber, not red, as Flighty treats delays ([Flighty design guide](https://blakecrosley.com/fr/guides/design/flighty)).

| Status | When | Treatment |
| --- | --- | --- |
| Planned | Drop more than 7 days away | Gray |
| Upcoming | Drop within 7 days | Neutral outline |
| Be ready | 15 minutes to the drop | Accent, filled |
| Live | Drop to 10 minutes after, or a live check finds slots | Accent |
| Booked | Confirmed | Green |
| Missed | Gone after the drop | Amber |
| Notify on | Watching for cancellations after a miss | Blue outline |
| Check rule | Rule not verified in 60 days, or a check failed | Gray, dashed |

**Countdowns.** More than a day: "Fri 10:00 ET · 1d 14h". Within a day: "10:00 · 2h 14m". Last hour: a ticking 14:32 with the clock time beneath. Tabular figures throughout (test that your font keeps them; some hosted fonts strip the feature, per [Piccalil](https://piccalil.li/blog/control-changing-numbers-with-font-variant-numeric)), absolute time beside relative ([UX Movement](https://uxmovement.com/content/absolute-vs-relative-timestamps-when-to-use-which/)), computed from a server clock offset, and with local time added outside New York ("10:00 ET · 10:00 CDMX").

**Phone.**

- A next-drop card on top: restaurant, "for Sat Nov 22 · 2 · 7–9:30", countdown. No table counts; nobody knows them before the release.
- A fixed switch between Drops (default) and Nights. Drops is the airport board: one row per target, grouped Today, Tomorrow, then by day; status on the left, name and night in the middle, countdown on the right, chips for platform, sell-out speed and walk-in bar. Nights is the agenda with winnable counts and a Winnable only toggle.
- **Drop mode**, opened by the T−2 push or on its own when the app is open: full screen, a large countdown, one primary button that opens the platform with date and party filled in ([Resy Drop](https://blog.resy.com/2023/04/the-resy-drop/)), backup targets for the same minute, then two big buttons after the drop, Booked and Missed. A confirmation email in Gmail marks it Booked automatically.
- **Alerts per target**: T−15 "Be ready", T−2 opening Drop mode, and a Google Calendar event with a 5-minute alert as a backup that doesn't depend on web push. If two drops share a minute, the app asks which comes first. A Send test alert button in settings. Ez Rez and Ticketmaster's queue both stage alerts this way ([Ticketmaster](https://blog.ticketmaster.com/how-ticketmaster-queue-works/)).
- **Missed flow**: the fact ("Gone at 10:00:41"), then at most three next steps: turn on the platform's notify for your window, the next drop for this night, or a fallback such as a bar walk-in by 4:15 or calling for cancellations. Everything you entered stays. A miss is recorded as an attempt in history and nowhere else, calm error design per [Smashing](https://www.smashingmagazine.com/2016/09/how-to-design-error-states-for-mobile-apps/).

**Desktop.** Three panes: a month grid with the winnable count as a number plus a five-level tint, past nights muted, a legend and a tooltip (GitHub's contribution graph pattern, [techinterview](https://www.techinterview.org/post/3233475390/build-github-style-activity-heatmap/)); the night's detail as a drop calculator, restaurants sorted by open time, slots as chips with "checked 10:00:41"; and the next seven days of drops with a rule editor that previews "for Sat Nov 22, opens Fri Oct 23 10:00 ET".

**Partner input, optional.** Free/busy from both Google Calendars covers "are we free" with no second user. A private yes/no per restaurant with mutual yeses marked, the pattern couples apps use ([Connected Couples](https://connectedcouples.app/date-night-app)), would need the partner to have access and a new Notion property; that changes the single-user rule, so it's your call.

**Metrics.** "2 date nights this month" and "Tables booked this season: 3" on the phone; per-restaurant history on the desktop ("Carbone: gone in under a minute, 4 of 4"). No win rate, no losing streaks ([Smashing on streaks](https://www.smashingmagazine.com/2026/02/designing-streak-system-ux-psychology/)).

### Trip, spec v2

Trip is a mode of Today while you're away (see Information architecture), built from three proven ideas: itinerary and map together with travel time between stops ([Wanderlog](https://apps.apple.com/IN/app/id1476732439)), bookings built from forwarded emails with an unfiled tray for anything it can't read ([TripIt, via Going](https://www.going.com/guides/tripit-review)), and day headers with weather and a next-activity button that opens your choice of maps or ride app ([Tripsy](https://www.macstories.net/reviews/tripsy-2-15-adds-weather-forecasts-time-zone-support-and-other-customization-options/)).

- **Phone.** A day strip, then a header with high and low, sunset and any tip; a pinned Now / Next card ("leave by 14:20 · 18 min Metro") with a Go button for your default app and a long-press to choose Apple Maps, Google Maps, Citymapper or Uber; stops grouped Morning, Afternoon and Night with leg times between them and passed stops folded; the map lives on the Places tab, numbered pins joined in order with a non-modal place sheet; the Plan tab has no map, so Now / Next and the stops get the whole screen.
- **Bookings.** Parsed and unfiled confirmations, each holding its confirmation number and any QR code, cached for offline.
- **Show driver.** A full-screen card with the address in Spanish, the neighborhood and a landmark in large type, plus a phrase card and a quick peso figure.
- **Offline pack at T−3.** A checklist: download the area in Apple Maps, which then gives offline transit directions ([Apple](https://support.apple.com/en-au/105084)); the app pre-caches the trip, bookings, places and a map extract (PMTiles works with Leaflet, [Protomaps](https://github.com/protomaps/PMTiles)). Citymapper covers the Metro, Metrobús and Ecobici in Mexico City ([Citymapper](https://citymapper.com/news/459/fuentes-para-citymapper-cdmx)).
- **Desktop.** Days on the left, the itinerary in the middle, a large map on the right; drag a stop between days and leg times update.
- **Not included.** A route optimizer; your stops are fixed around reservations.

### Recipe Box, spec v2

The benchmark is Crouton, which won Apple's 2024 Design Award for Interaction by putting each ingredient's amount right inside the step that uses it ([Apple Design Awards 2024](https://developer.apple.com/design/awards/2024/)). Add named, concurrent timers ([Cooklang](https://cooklang.org/blog/46-cooking-timers-in-recipes/)), Mela's keyboard-driven side-by-side desktop view ([MacStories](https://www.macstories.net/?p=67531)), and a grocery list that learns your aisles the way Reminders does ([Apple](https://support.apple.com/en-ge/105086)).

- **Cook mode, phone.** A Gather screen first (cookware and ingredients to check off), then one step per screen at 20 to 22px; ingredients in the step are tinted chips showing the scaled amount, struck through once used. Times in steps start named timers ("bread crust", not "Timer 2"), each with +1 min and pause, collected in the tray above the dock and scheduled on the server as pushes. Tap the left or right third to move; servings scale in the header; the screen stays awake. Hands-free voice listens only for "next", "back" and "timer", as Pestle does ([MacStories](https://www.macstories.net/reviews/pestle-1-2-the-macstories-review/)), behind a feature check, since Safari's speech recognition support is partial ([caniuse](https://caniuse.com/speech-recognition)).
- **Cook mode, desktop.** Three columns: ingredients, the current step large, timers. Space, Shift-Space and the arrows move between steps.
- **Week.** Seven days and a Queue of recipes you mean to cook; drag from the Queue onto a day, and cooked recipes fade ([Plan to Eat](https://apps.apple.com/US/app/id1215348056)).
- **List.** Ingredients combined across recipes with their sources shown small, grouped by aisles that learn from your corrections, a "Have it" swipe and Clear checked ([AnyList](https://help.anylist.com/articles/weekly-shopping/); [Paprika](https://apps.apple.com/us/app/paprika-recipe-manager-3/id1303222868)). If the Reminders bridge is built, test whether a Groceries list there sorts itself and makes this unnecessary.
- **Not included.** A full pantry with expiry dates, and auto-generated meal plans; a Staples list and the brief's dinner idea cover it.

### NYC Today, spec v2

With 35 sources, density wins: use The Skint's row (time, bold title, one-line blurb, venue and neighborhood, price) as the default ([The Skint](https://theskint.com/)), Dice's in-place tag filters, map view and follows ([Dice critique](https://ixd.prattsi.org/2025/02/design-critique-dice/); [App Store](https://apps.apple.com/us/app/dice-live-shows/id898358948?uo=4)), and one row per event however many sources list it.

- **Phone.** A date strip (Tonight, Tomorrow, This weekend, then dates); a tag row (When, Area, Category, Free, Filters with a count); rows in Skint layout with a small poster thumbnail, a "3 sources" chip and a save star; ongoing exhibitions folded into one row per day; a List / Map toggle.
- **Filters on the phone commit as a batch.** The sheet's button shows the result ("Show 42"); live-updating results on a phone misfire on stray taps, per DWP's research ([DWP design system](https://design-system.dwp.gov.uk/research/filters)). On the desktop, the left rail updates live, with the list in the middle and detail on the right.
- **De-duplication.** Match on source ID plus start time, else on normalized title, start time and venue; keep the longest description, fill gaps from the others, and keep every source link ([approach](https://apify.com/bene123/ics-calendar-feed-merger-deduplicator)).
- **Saving.** Saved events appear in Today and on the SuperApp calendar, with an Add to Google link per event ([Luma's iCal feed](https://help.luma.com/p/ical-syncing)). Following a venue or artist puts its new announcements in the brief.
- **Presets and URL.** Saved presets ("Tonight near home", "Free this weekend"), filter state in the URL, past events gone on their own.
- **Not included.** Social features such as friends going.

### Career, spec v2

Career's rule, only confirmed facts, should be visible in the interface. Teal shows matched and missing keywords against the job and never adds keywords for you ([Teal](https://tealhq.helpscoutdocs.com/article/21-using-matching-mode)); Kickresume explains each change and lists what it held back because it couldn't confirm it was true ([Kickresume](https://www.kickresume.com/en/resume-tailoring/)).

- **Record, desktop first.** An outline of Role, then Achievements (statement, metric, evidence link, verified date, tags). Enter adds a sibling, Tab nests; saves are optimistic with Undo. An unverified achievement shows a hollow dot and can never be used in Tailor.
- **Tailor, three panes.** The job on the left: summarized, keywords marked matched or missing (click to highlight in the résumé), requirements marked met, partial or missing with links to records. The résumé in the middle: include or exclude achievements by checkbox; AI rewording as tracked changes against the base, accept or reject each with a reason chip; verified words in full ink, AI wording dimmer. Provenance on the right: the record and evidence behind the selected line.
- **Two levels only.** Select (choose and order achievements) and Reword (rewrite from verified facts only). No full rewrite.
- **Held back.** What the job asks for that no record supports, each with "Add a record?" handing off to Coach.
- **Compare becomes the requirements list,** not a second résumé view; any score is labeled "keyword coverage", as Teal itself caveats.
- **Output** is a named copy; the base never changes. **Phone** is review only: swipe to accept or reject, read requirements, capture a win by voice as an unverified draft.

### Text size on the iPhone

Apply `font: -apple-system-body` to the root only under `@supports (font: -apple-system-body) and (hover: none)`, then restore Geist with `font-family`, and express the type ladder in `rem`. Unscoped, it makes 1rem 13px in Safari on the Mac, which would shrink the Dock app ([WebKit bug 260880](https://bugs.webkit.org/show_bug.cgi?id=260880); [WebKit](https://webkit.org/blog/3709/using-the-system-font-in-web-content/)). On the iPhone the default Body size is 17pt ([HIG, Typography](https://developer.apple.com/design/human-interface-guidelines/typography)), so the 11px floor and the token tests are computed against that base. "Follow iPhone" is the default on the phone and replaces the Small, Normal and Large setting there rather than multiplying with it; the Mac keeps the manual setting.

## Information architecture

Keep the sections, but put a layer of shared objects underneath them. Today each section owns its own copy of the same real things: the restaurant on a Date Night card, the same restaurant as a Trip stop, and the venue of an NYC event are three records with three detail views and no links between them. Make each real thing one object with one detail view and one URL, and let sections be lenses onto them, as Linear frames views as different ways of looking at the same work and as object-oriented UX recommends: name the objects before designing screens, and make each look and behave the same wherever it appears ([OOUX, LogRocket](https://blog.logrocket.com/ux-design/object-oriented-ux-ooux/); [Sophia Prater](https://sophiavux.medium.com/object-orient-your-design-system-3bbb07aa7876)).

### The objects

| Object | Key fields | Appears in |
| --- | --- | --- |
| Place | Name, kind (restaurant, bar, venue, sight), area, coordinates, Google place ID, hours, links, status (want, been, favorite), notes. A restaurant adds a Reservable group: platform, release rule, sell-out speed, watch window | Date Night, Trip, NYC venues, Today through a Plan |
| Plan | When, kind (dinner, meal, event, stop), what it's of (a Place, Event or Recipe), who's coming, trip, status (idea, planned, booked, done, missed) | Today, the day view, Trip, Recipe Box's Week, the calendar feed |
| Booking | Provider, confirmation, party, time, cancel-by, source email. Lives inside its Plan | Its Plan; the Needs-you inbox |
| Event | Title, times, venue (a Place), source, price, tickets | NYC Today, Trip, Today once planned |
| Recipe | Title, source, ingredients, steps, time, tags, cooked log | Recipe Box, Week, Today, cook mode |
| Trip | Name, dates, city, its Places, Plans and Bookings | Trips; Today while active |
| Person | Name, contact, likes and dietary notes; kept minimal | "With" on Plans |
| Collection | A hand-picked list or saved search of any objects | "CDMX tacos", Muertos, Date Night targets |

Two rules make it work. A restaurant is a Place with reservation fields, not its own type ([Adobe on nested vs linked objects](https://adobe.design/stories/leading-design/why-ux-designers-should-create-object-maps-and-how-to-start)). And Today shows only Plans, each pointing at what it's about. Every detail view ends with an "Appears in" list of up to about seven specific links, the length NN/g finds useful for related content ([NN/g](https://www.nngroup.com/articles/related-content-pageviews/)), the backlinks pattern Capacities and Notion use ([Capacities](https://capacities.io/product); [Notion relations](https://www.notion.com/help/relations-and-rollups)).

### Navigation, revised

- **Phone dock:** Today, Date Night, Recipes, NYC, Search. Search sits in the dock, as Apple's iOS 26 tab bar gives search its own trailing tab ([SwiftUI tabs](https://developer.apple.com/documentation/swiftui/enhancing-your-app-content-with-tab-navigation.md)); empty, it shows recents and shortcuts by object type.
- **Trip becomes a mode of Today, not a tab.** From the day before departure to the last day, Today becomes the trip day with Plan, Places and Bookings tabs and Now / Next in the accessory slot; it ends on its own when the trip does, Apple's model for temporary state ([HIG, Live Activities](https://developer.apple.com/design/human-interface-guidelines/live-activities.md)). Show the mode with at least two signals, the header and the accessory, to avoid mode slips ([NN/g on modes](https://www.nngroup.com/articles/modes/)). Outside a trip, Trips is reached from Search or a Today countdown card; no tab ever appears or disappears.
- **1200px and wider:** a collapsible sidebar, two levels at most, as Apple advises ([HIG, Sidebars](https://developer.apple.com/design/human-interface-guidelines/sidebars.md)): Plan (Today, Date Night, Recipes, NYC, Trips), Library (Places, Events, People, Collections), Desk (Career).
- **Career** stays in the same app, desk-first and out of the phone dock; one sign-in and one palette are worth more than a second app.
- **Fewer local tabs.** Trip goes from five to three (Plan, Places, Bookings), with Muertos as a Collection. Date Night's Restaurants admin becomes the Places library filtered to reservable places.

### One URL per object

`/places/carbone-1a2b3c`, `/plans/:id`, `/events/:id`, `/recipes/:id` and `/recipes/:id/cook`, `/trips/cdmx-2026/plan?day=3`, `/collections/:slug`, `/day/2026-11-14`, `/career/roles/:id`, using Notion page IDs. Opening an object over a section adds `?open=place/1a2b3c`; pushes, the palette and Send to big screen always use the object's own URL.

### What it changes

Search and the palette group results by object type with scope defaulting to everything, then narrow by type ([NN/g on scoped search](https://www.nngroup.com/articles/scoped-search/)). Quick-add checks for an existing object before creating one ("Matches Carbone, a Place in your Date Night targets"), or the object layer fills with duplicates. The list-and-detail rule (item 3) applies per object type: one Place detail whether it opens from Date Night, Trip or NYC.

**Cost.** Large, because the data changes: restaurants and trip places become one Places data source in Notion (or stay separate and link through relations), and Plan becomes the one thing Today reads. Do Place first, since it recurs most, then Plan, then the Appears-in list and grouped search. This belongs in phase 2 of the roadmap, before the signature screens are rebuilt on top of it. Which Notion layout to use is your call.

## What the best apps do

The apps with the strongest craft share four habits: chrome that steps back so content leads, a keyboard layer that holds every action, one obvious status per item in high-stakes moments, and AI output that is visibly separate from your own. Each section of SuperApp has a best-in-class model to copy.

| App | What it does better than anyone | Copy into |
| --- | --- | --- |
| [Flighty](https://developer.apple.com/news/?id=970ncww4) | "Boringly obvious" airport-board rows: one line per flight, status up front, a countdown, designed to shine when things go wrong | Date Night: one row per target restaurant, status pill, countdown to release |
| [Resy Notify](https://blog.resy.com/2021/09/notify/) and [OpenTable](https://ixd.prattsi.org/2025/02/design-critique-opentable-ios-app/) | A watch with party size and a time window; available times as filled chips, gone times grayed | Date Night watch list and night detail |
| [Linear](https://linear.app/now/behind-the-latest-design-refresh) | Dimmed navigation so content leads; fewer, softer dividers; themes generated from three inputs (base, accent, contrast) in LCH ([how they rebuilt it](https://linear.app/blog/how-we-redesigned-the-linear-ui)) | The whole visual system |
| [Superhuman](https://blog.superhuman.com/how-to-build-a-remarkable-command-palette/) and [Raycast](https://www.raycast.com/blog/a-fresh-look-and-feel) | A palette that holds every command, fuzzy and synonym search, ranking by use and context; a bottom action bar showing shortcuts | Command palette (item 9), desktop action bar |
| [Things 3](https://www.macstories.net/reviews/things-3-beauty-and-delight-in-a-task-manager/) and [Structured](https://daveswift.com/structured/) | Today with calendar events on top and past ones grayed, a This Evening band; a timeline that highlights free time | Today |
| [Notion Calendar](https://www.notion.com/en-gb/product/calendar) | Notion database dates beside calendar events, draggable | Today and Date Night, since Notion is your record |
| [Paprika](https://apps.apple.com/us/app/paprika-recipe-manager-3/id1303222868), [Mela](https://www.macstories.net/?p=67531) | Times in steps become tap-to-start timers; current step highlighted; ingredients crossed off; screen kept on; steps and ingredients side by side on big screens; arrow keys move steps; shopping list grouped by aisle | Recipe Box cook mode and Week |
| [Wanderlog](https://wanderlog.com) and [TripIt](https://screensdesign.com/showcase/tripit-travel-planner) | Itinerary and map in one view with travel time between stops; forwarded confirmation emails become the timeline | Trip |
| [Dice](https://ixd.prattsi.org/2025/02/design-critique-dice/) | Poster-like event cards; every filter a tag you adjust in place | NYC Today filters |
| [Granola](https://wondertools.substack.com/p/granolaguide) and [Perplexity](https://www.figma.com/blog/perplexity-ai-interview/) | Your words in black, AI's in gray, each AI line linked to its source; follow-up questions offered after an answer | Career tailoring, every AI result |
| [Arc](https://blakecrosley.com/blog/design-study-arc) | One color per space; temporary items expire on their own; "finding beats organizing" | Section accents; past events and nights clear themselves |
| [iOS 26](https://www.apple.com/newsroom/2025/06/apple-introduces-a-delightful-and-elegant-new-software-design/) | Controls float above content and the tab bar shrinks on scroll; an accessory slot above the tab bar holds live state ([Donny Wals](https://www.donnywals.com/exploring-tab-bars-on-ios-26-with-liquid-glass/)) | An accessory slot above the dock for a running cook timer or the next release; not the shrinking tab bar |
| [Vercel](https://vercel.com/design/guidelines) | Published rules for feel: optimistic updates with Undo, state in the URL, spinners delayed 150–300 ms, `tabular-nums`, 16px inputs so iOS doesn't zoom; the favicon shows build status ([dashboard](https://vercel.com/blog/dashboard-redesign)) | Engineering rules for every screen |

### The craft rules behind them

- Motion under 300 ms, ease-out, only `transform` and `opacity`, interruptible, and none on keyboard actions or anything done many times a day ([Emil Kowalski](https://emilkowal.ski/ui/great-animations)).
- Things animate in from where they came from; light gestures act mid-swipe, destructive ones wait for release ([Rauno Freiberg](https://rauno.me/craft/interaction-design)).
- A warning from Figma: its floating panels were reverted because they slowed people down ([Figma UI3](https://www.figma.com/blog/our-approach-to-designing-ui3/)). Novelty that costs speed doesn't survive daily use, which matters for an app you use every day and also demo.

## Libraries and platform

Most of the polish this plan asks for is now built into React and the browser, so SuperApp can stay on hand-written CSS and add only two or three small libraries. React 19.3 made `<ViewTransition>` stable in September 2026 ([React 19.3](https://react.dev/blog/2026/09/09/react-19-3)), Safari 26 and 27 support nearly every overlay and animation feature needed, and Base UI provides unstyled, accessible sheets, menus and comboboxes that read your tokens.

### Adopt

| Change | What it gives you | Cost and notes |
| --- | --- | --- |
| React 19.3 plus [React Compiler 1.0](https://react.dev/learn/react-compiler/installation) | Stable view transitions; automatic memoization, so a dense board stays fast | Small. On plugin-react 6 the Compiler runs through @rolldown/plugin-babel with reactCompilerPreset(). Enable the hooks lint rules `recommended-latest` |
| `<ViewTransition>` around the router outlet and tab panes | Screens and tabs slide in from where you came; a card grows into its detail. Animate pointer navigations only, tagged with addTransitionType; keyboard and palette jumps cut instantly. Works in Safari 18+ and Chrome ([React Router](https://reactrouter.com/how-to/view-transitions)) | Small. The older `viewTransition` prop is deprecated; Back may not animate |
| [`<Activity>`](https://react.dev/blog/2025/10/01/react-19-2) | Hidden tabs keep their state; likely next screens pre-render. Not the Leaflet map: a hidden Activity runs effect cleanup, which removes the map, so keep it mounted and hide it with CSS | Small |
| [Base UI](https://base-ui.com/react/components/drawer) 1.9: Drawer, Combobox, Menu, Toast | Bottom sheets with snap points and swipe-to-dismiss; the palette's engine; menus and toasts, all unstyled | Medium. A focused primitives library, not a component kit: it brings behavior and accessibility, your CSS does all styling. Replaces vaul, which is [unmaintained](https://github.com/emilkowalski/vaul) |
| [react-grid-layout 2.x](https://github.com/react-grid-layout/react-grid-layout/blob/master/CHANGELOG.md) | A rewritten, hook-based board for Today and Date Night on wide screens | Small to medium, if the current board is hand-built |
| [Screen Wake Lock](https://caniuse.com/wake-lock) | Cook mode keeps the screen on; works in iPhone home-screen apps since iOS 18.4 ([WebKit](https://webkit.org/blog/16574/webkit-features-in-safari-18-4/)) | Small |
| [Declarative Web Push](https://webkit.org/blog/16535/meet-declarative-web-push/) and Badging | Pushes that open the right screen and set the badge without depending on the service worker | Small to medium |
| `navigator.storage.persist()` | Asks the browser not to evict cached data; being a home-screen app counts in its favor ([WebKit storage policy](https://webkit.org/blog/14403/updates-to-storage-policy/)) | Small; pairs with item 7 |
| [Motion](https://motion.dev/docs/react-reduce-bundle-size) (`m` + LazyMotion, about 5 kB to start, about 43 kB with drag) | Momentum and springs for gestures only | Optional; CSS and view transitions cover the rest |

### Browser features to use instead of JavaScript

| Feature | Safari | Chrome | Use |
| --- | --- | --- | --- |
| [Popover](https://caniuse.com/mdn-api_htmlelement_popover), [`@starting-style`](https://caniuse.com/mdn-css_at-rules_starting-style), [`allow-discrete`](https://caniuse.com/mdn-css_properties_transition-behavior) | 18.3 / 17.5 / 17.4 | 114 / 117 / 117 | Tooltips and simple popovers only; Base UI handles menus, sheets and toasts, so there is one overlay system |
| [`commandfor` invokers](https://caniuse.com/mdn-html_elements_button_commandfor) | 26.2 | 135 | Optional; skip unless it simplifies a tooltip |
| [Anchor positioning](https://caniuse.com/css-anchor-positioning) | Partial in 26, full in 27 | 125 | Tooltips pinned to their trigger |
| [Scroll-driven animations](https://caniuse.com/mdn-css_properties_animation-timeline_scroll) | 26.0 | 115 | Collapsing headers only; the dock stays static |
| [Container style queries](https://caniuse.com/css-container-queries-style) | 18, custom properties | 111 | Variants switched by a custom property; for panels that adapt to their own width, use container size queries (Safari 16+) |
| [OKLCH](https://caniuse.com/mdn-css_types_color_oklch), [relative color](https://caniuse.com/css-relative-colors), [`light-dark()`](https://caniuse.com/mdn-css_types_color_light-dark) | 15.4 / 18 / 17.5 | 111 / 131 / 123 | The palette generator in pure CSS |
| [`color(display-p3)`](https://caniuse.com/css-color-function) | 15 | 111 | Vivid accents on both OLED screens |
| [`text-wrap: pretty`](https://caniuse.com/mdn-css_properties_text-wrap_pretty), [`field-sizing`](https://caniuse.com/mdn-css_properties_field-sizing) | 26.0 / 26.2 | 117 / 123 | Better line breaks; notes fields that grow |
| [`@scope`](https://caniuse.com/css-cascade-scope), nesting, [`@property`](https://caniuse.com/mdn-css_at-rules_property) | 17.4 / 17.2 / 16.4 | 118 / 120 / 85 | Scoped section CSS; animated timer rings |

### Your devices

- **iPhone 15 Pro.** Since iOS 26 any site added to the Home Screen opens as a web app ([WebKit 26](https://webkit.org/blog/17333/webkit-features-in-safari-26-0/)). Safari's "Prefer page rendering updates near 60fps" setting is on by default, so web animation runs at about 60 fps even on ProMotion ([Macworld](https://www.macworld.com/article/3040366/)). Design motion for 60 fps.
- **Mac Mini.** Safari's Add to Dock installs SuperApp as its own windowed app with Web Push and a Dock badge, and it works with Cmd-Tab and Stage Manager ([WebKit 17](https://webkit.org/blog/14445/webkit-features-in-safari-17-0/)). Only cookies are copied into the Dock app, so it starts with an empty local copy. Declarative Web Push reaches macOS in Safari 18.5 ([release notes](https://developer.apple.com/documentation/safari-release-notes/safari-18_5-release-notes.md)). Install it there; it makes the Mac half of the phone-to-big-screen moment.
- **4K OLED laptop.** If it runs Windows, Chrome or Edge can install SuperApp as a desktop app too. Safari 27 shipped in September 2026 ([WebKit 27](https://webkit.org/blog/18325/webkit-features-for-safari-27-0/)), so check which Safari each Apple device runs.

**React Router: decide the version first.** Version 8 has been current since June 2026 (8.5 now; 7.18 is the last of 7) and needs React 19.2.7 or later and Node 22.22 or later ([upgrade guide](https://reactrouter.com/upgrading/v7)). The `<ViewTransition>` guidance above is version 8's; version 7's docs still show the older `viewTransition` prop ([v7 docs](https://reactrouter.com/7.18.4/how-to/view-transitions)). Upgrade to 8 in phase 1, alongside React 19.3, and never combine the prop with `<ViewTransition>`, which can interrupt animations ([React transitions](https://reactrouter.com/explanation/react-transitions.md)).

**Defer:** customizable `<select>` (Safari 27 only), `interpolate-size`, scroll-state queries and interest invokers. Web Share Target doesn't work on the iPhone, so capture goes through a Shortcut ([web.dev](https://web.dev/learn/pwa/os-integration)).

## Data, sync and offline

To open instantly and stay correct, the app should never read from Notion directly. Keep a SQLite mirror on the server, sync it with Notion through webhooks plus a short reconciliation poll, and have each device render from its own saved copy first, then fetch only what changed. Notion stays the place you edit; it just isn't on the read path.

&#91;embedded content: data flow · Notion to the app and back\]

### Why a mirror

- **Rate limits.** About 3 requests a second per connection, with a workspace-wide limit too ([Notion limits](https://developers.notion.com/reference/request-limits)). Live reads from Notion can't feel instant.
- **Webhooks are hints, not a feed.** Delivery aims at most once, can arrive out of order, rapid edits collapse into one event, and payloads carry IDs only, so the handler must fetch the page and a poll must catch what's missed ([Notion webhooks](https://developers.notion.com/reference/webhooks-events-delivery)). Queries filter on `last_edited_time` for that poll ([query a data source](https://developers.notion.com/reference/query-a-data-source)).
- **The API changed.** Since 2025-09-03, rows live in data sources inside databases; queries and page creation use data-source IDs ([upgrade guide](https://developers.notion.com/docs/upgrade-guide-2025-09-03)). The current version is 2026-03-11 ([versioning](https://developers.notion.com/reference/versioning)). If the hourly sync still queries `/databases/:id/query`, migrate it first; it breaks when a database gains a second data source.

### How it works

1. **Inbound.** A webhook arrives at the one path that bypasses Cloudflare Access, its signature is checked ([Notion webhooks](https://developers.notion.com/reference/webhooks)), and the worker fetches the page and upserts it. Every 5 minutes it also asks each data source for anything edited since its cursor, and a nightly sweep catches deletions.
2. **Outbound.** A save updates the mirror at once and waits 8 seconds in an outbox, which is the Undo window. Before writing to Notion the worker re-reads the page: if the same property changed there since your edit, it's a conflict and goes to the Needs-you inbox (Notion wins for career facts; your edit wins for things like shopping ticks). Otherwise it writes only the changed properties.
3. **On the device.** TanStack Query restores its cache from IndexedDB before anything renders, then asks for changes since the last sequence number; saves are optimistic, marked pending, and queue while offline ([persistQueryClient](https://tanstack.com/query/latest/docs/framework/react/plugins/persistQueryClient); [mutations](https://tanstack.com/query/latest/docs/framework/react/guides/mutations)). It syncs on launch, on returning to the foreground and on reconnecting, because iPhone web apps have no background sync ([caniuse](https://caniuse.com/background-sync)).
4. **Live updates.** One server-sent-events stream carries change notices, live-check progress and Send to big screen. It reconnects on its own ([MDN](https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events)); send a heartbeat every 20 to 30 seconds, since Cloudflare closes idle connections after 125 ([Cloudflare limits](https://developers.cloudflare.com/fundamentals/reference/connection-limits/)).

### Two traps to avoid

- **Service worker versus Cloudflare Access.** A worker that serves a cached app after the Access session expires boots the app and then fails every call with no way back to sign-in. Cache the app shell only, send page loads to the network first, never cache `/api`, and send X-Requested-With on every API call so an expired session returns 401 rather than a login page, and show a "Sign in again" banner that reloads from the network ([Cloudflare Access CORS](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/cors/)).
- **Storage on the iPhone.** Home-screen web apps are exempt from Safari's 7-day storage wipe and keep their own storage, so you'll sign in to Access once inside the installed app too ([WebKit tracking prevention](https://webkit.org/tracking-prevention/)). Eviction can still happen under storage pressure; ask for persistence and handle a full quota ([WebKit storage policy](https://webkit.org/blog/14403/updates-to-storage-policy/)).

### Choices

| Need | Choice | Rejected and why |
| --- | --- | --- |
| Cache, optimistic saves, offline queue | TanStack Query v5 with the IndexedDB persister | TanStack DB is the better design but still pre-1.0; watch it |
| Notion | The official client on API 2026-03-11, with its webhook signature check | Calling Notion from the browser |
| Server store | SQLite (`node:sqlite` or better-sqlite3) | Postgres-based sync engines; Zero needs Postgres and doesn't queue offline writes ([Zero](https://zero.rocicorp.dev/docs/when-to-use)) |
| Real time | Server-sent events, no library | WebSockets add nothing here |
| Offline shell | vite-plugin-pwa, shell only | Workbox background sync as the write queue |

This replaces item 7's "network-first with a 3-second timeout" for data: read screens render from the local copy immediately, and only page loads go network-first.

## Quality bar

Quality has to be enforced by tests and hooks, not vigilance, because an AI agent writes most of the code. Claude Code's own docs say CLAUDE.md is context, not enforcement; anything that must hold belongs in hooks ([Claude Code memory](https://code.claude.com/docs/en/memory)). Set budgets, measure them in your own daily use, and fail the build when they slip.

### Budgets

| Measure | Budget | Measured by | Enforced in |
| --- | --- | --- | --- |
| Today ready on launch | Shell painted within 400 ms; Today from the local copy within 1 s warm, 2 s cold | A `today-ready` mark from navigation start, per device | Your own vitals screen |
| Largest contentful paint | Google's good line is 2.5 s ([web.dev](https://web.dev/articles/lcp)); target 1.2 s on repeat opens | web-vitals in real use; Lighthouse CI in the lab | Alert; CI fails above 2 s in the lab |
| Interaction to next paint | Good is 200 ms ([web.dev](https://web.dev/articles/inp)); target 100 ms, NN/g's "instant" ([NN/g](https://www.nngroup.com/articles/response-times-3-important-limits/)) | web-vitals; Safari reports it since 26.2 ([web.dev](https://web.dev/blog/lcp-and-inp-are-now-baseline-newly-available)) | Alert |
| Layout shift | 0.1 good ([web.dev](https://web.dev/articles/optimize-cls)); lab target 0.02 | Chromium only; Safari can't report it ([web-vitals](https://github.com/GoogleChrome/web-vitals)) | Playwright, Lighthouse CI |
| JavaScript | Today's entry 150 KB compressed, other routes 250 KB, lazy chunks 100 KB, CSS 35 KB | [size-limit](https://github.com/ai/size-limit) | Pre-push and CI |
| Motion | 200 ms or less for feedback; 300 ms for sheets and routes; none on Cmd K, menus or keyboard actions ([Rauno](https://interfaces.rauno.me/); [Emil Kowalski](https://emilkowal.ski/ui/great-animations)) | Token test, lint, Playwright | Pre-commit and CI |
| Contrast | WCAG 4.5:1 (3:1 large) is the hard gate ([W3C](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html)); APCA Lc 75 body and Lc 60 other text is the design target ([APCA](https://readtech.org/ARC/tests/bronze-simple-mode/)) | A test over every text and surface pair, section, theme and density | Pre-commit and CI |
| Targets | 24 px minimum ([WCAG 2.5.8](https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html)); 44 px for the dock and phone primary actions | axe with `target-size` turned on (it's off by default, [axe rules](https://github.com/dequelabs/axe-core/blob/develop/doc/rule-descriptions.md)) plus a size sweep | CI |
| Focus not hidden | Nothing focused may sit under the top bar, dock or a sheet ([WCAG 2.4.11](https://www.w3.org/WAI/WCAG22/Understanding/focus-not-obscured-minimum.html)) | Playwright tabs through every element | CI |
| Dragging | Every drag also works with taps: select, then Move to or arrow buttons; keyboard alone doesn't pass ([WCAG 2.5.7](https://www.w3.org/WAI/WCAG22/Understanding/dragging-movements.html)) | Playwright performs board moves without dragging | CI |
| Accessibility rules | Zero axe violations at WCAG 2.2 AA | [@axe-core/playwright](https://playwright.dev/docs/accessibility-testing) on every route and state | CI |
| Visual drift | Zero unapproved pixel changes | Playwright screenshots | CI; baselines updated only in their own approved commit |

Measure real use with web-vitals' attribution build sent to `/api/vitals` on your server, tagged by route, display mode, width class and build ([web-vitals](https://github.com/GoogleChrome/web-vitals)), and show p75 per route on an in-app vitals screen. It's the only way to measure the iPhone, and it supplies the case study's speed numbers.

### The automated suite

1. **Lint on every edit.** stylelint bans `transition: all`, raw colors and raw sizes outside the tokens file, and any width query that isn't one of the four breakpoints ([stylelint rules](https://stylelint.io/user-guide/rules/media-feature-name-value-allowed-list/); [strict values](https://github.com/AndyOGo/stylelint-declaration-strict-value)).
2. **Design-rule tests** extend the existing token tests: the 11px phone floor in rem, inputs at 16px or more, exactly four breakpoints, motion durations, the contrast matrix, closed z-index and radius scales.
3. **Playwright on seeded demo data with the clock frozen.** WebKit at 393 (3x), 834, 1024, 1280, 1860 and 2560, the last two at 1x for the Mac Mini; Chromium at 1440 and 2560 for the laptop; light and dark. Each route gets a screenshot with countdowns masked, an axe scan, a no-overflow check, the type floor, target sizes and the focus sweep, plus keyboard-only and reduced-motion runs. Generate baselines only in the pinned Playwright Docker image, never on the Mac ([Playwright Docker](https://playwright.dev/docs/docker)).
4. **A `/__states` page** renders every shared component empty, sparse, dense, error, loading and offline, and is snapshotted like a page. A Storybook without the dependency.
5. **Lighthouse CI** on Today, Date Night, Trip and Recipe. Lighthouse 12 removed the PWA category and budgets file ([release notes](https://github.com/GoogleChrome/lighthouse/releases/tag/v12.0.0)), so assert on resource sizes instead.
6. **By hand, before each demo and monthly.** VoiceOver on the installed iPhone app, VoiceOver on the Mac, the largest text size, Reduce Motion, Increase Contrast, and a 1x check on the Mac Mini.

### Rules for Claude Code

Write the repo's CLAUDE.md by hand and keep it short; a cited ETH Zurich result found machine-written context files lowered task success while human-written ones raised it ([designproject.io](https://designproject.io/blog/agentic-design-system-context/)). Draft rules:

1. Read `docs/PRODUCT.md` and `docs/DESIGN.md` before any interface work.
2. Use the shared components (`SectionTabs`, `Sheet`, `ListDetail`, `Pending`, `Toast`, the object rows and details); never hand-roll a variant.
3. Token values only. If a needed token doesn't exist, stop and ask; never invent one ([Superdesign](https://www.superdesign.dev/blog/ai-design-system-drift)).
4. Breakpoints only from the four custom media queries and the `BREAKPOINTS` constant.
5. Phone text 11px minimum, inputs 16px, Mono only for clock times, IDs and code, tabular figures elsewhere, tabular figures for changing numbers, no uppercase eyebrows.
6. Animate transform and opacity only, within the duration tokens, never `transition: all`, nothing on keyboard actions, a reduced-motion branch for each animation, hover only under `@media (hover: hover)`.
7. Tabs, filters and selection live in the URL; saves are optimistic with Undo; waits use `<Pending>`.
8. Semantic HTML, labels on icon buttons, focus returns to the trigger when a sheet closes, focus moves to the page heading on route changes, toasts and Undo are announced as status messages, countdowns are timers announced only at thresholds, never color alone.
9. Every new component gets a `/__states` entry.
10. Done means `npm run check` and the route's screenshot tests pass; describe what changed in the diffs. Never update screenshot baselines on your own; propose it for a separate commit.
11. Review interfaces against the [Vercel Web Interface Guidelines](https://github.com/vercel-labs/web-interface-guidelines).

**Hooks** do the enforcing ([Claude Code hooks](https://code.claude.com/docs/en/hooks-guide)): after each edit, run stylelint and eslint on the changed file and feed errors back; before stopping, run the fast checks and block until they pass. The full Playwright and Lighthouse runs stay in pre-push and CI.

### Native feel checklist

What separates a web app that feels native from one that feels like a website is mostly a short list of platform details. Items marked **P0** feel broken without them. Two need doing before you next add the app to your Home Screen, because iOS reads them only at install: the status-bar meta tag and the launch images ([WebKit bug 316008](https://bugs.webkit.org/show_bug.cgi?id=316008); [web.dev](https://web.dev/learn/pwa/enhancements)).

**Install and shell**

- [ ] **P0** Viewport `width=device-width, initial-scale=1, viewport-fit=cover`, `apple-mobile-web-app-status-bar-style` set to `black-translucent`, and a manifest with `display: standalone`, `id`, `start_url` and a `scope` covering every route; then reinstall.
- [ ] **P0** Pad all four safe-area insets, not just the sides ([WebKit bug 306465](https://bugs.webkit.org/show_bug.cgi?id=306465)); guard against the top inset reading 0, a regression seen in iOS 26.1 and since ([bug 301994](https://bugs.webkit.org/show_bug.cgi?id=301994)).
- [ ] **P0** A fixed app shell with one inner scroller, `overscroll-behavior: none` on the page and `contain` on scrollers and sheets, so the whole app never rubber-bands ([MDN](https://developer.mozilla.org/en-US/docs/Web/CSS/overscroll-behavior)).
- [ ] **P0** An opaque 180px `apple-touch-icon` plus manifest icons, and a launch image per device size (pwa-asset-generator makes them), or launch flashes white ([Apple](https://developer.apple.com/library/archive/documentation/AppleApplications/Reference/SafariWebContent/ConfiguringWebApplications/ConfiguringWebApplications.html)). Dark and tinted Home Screen icons aren't available to web apps, so design the icon as a simple glyph on a solid fill ([Apple forums](https://developer.apple.com/forums/thread/761615)).
- [ ] **P1** Under `black-translucent`, the status bar area shows your page, so set the body background to the top bar's color per theme; test the light theme, since status-bar icons may stay white ([web.dev](https://web.dev/learn/pwa/enhancements); [Ben Frain on iOS 26 tinting](https://benfrain.com/ios26-safari-theme-color-tab-tinting-with-fixed-position-elements/)).
- [ ] **P1** `format-detection` set to `telephone=no`, so times and prices don't turn into phone links.
- [ ] **P0** The installed app has its own cookies, separate from Safari, so you sign in to Cloudflare Access inside it; give the app's hostname a long session ([WWDC23](https://developer.apple.com/videos/play/wwdc2023/10120/)).

**Keyboard and inputs**

- [ ] **P0** Inputs at `max(16px, 1rem)` so iOS doesn't zoom on focus ([Vercel](https://vercel.com/design/guidelines)).
- [ ] **P0** Safari supports neither `interactive-widget` nor the VirtualKeyboard API ([caniuse](https://caniuse.com/mdn-api_virtualkeyboard)); lift composers and sheets with `visualViewport` events ([MDN](https://developer.mozilla.org/en-US/docs/Web/API/VisualViewport)), use Base UI's keyboard provider in sheets with fields, and re-measure on blur, since installed apps have kept a shrunken height after the keyboard closes ([Apple forums](https://developer.apple.com/forums/thread/800125)).
- [ ] **P1** The right `type`, `inputmode`, `enterkeyhint` and `autocomplete` on every field; no autofocus on the phone ([MDN](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Global_attributes/enterkeyhint)).

**Touch**

- [ ] **P0** `touch-action: manipulation` on the page for fast taps, keeping pinch zoom ([WebKit](https://webkit.org/blog/5610/more-responsive-tapping-on-ios/)).
- [ ] **P0** No gray tap highlight; draw your own pressed state on pointer down, canceled if the finger moves to scroll, released over 100–150 ms ([MDN](https://developer.mozilla.org/en-US/docs/Web/CSS/-webkit-tap-highlight-color)).
- [ ] **P1** `user-select: none` and `-webkit-touch-callout: none` on chrome only (tabs, dock, buttons, chips, draggable cards), never on content.
- [ ] **P1** Hover styles only inside `@media (hover: hover) and (pointer: fine)`, so nothing sticks on the iPhone.
- [ ] **P0** Keep the left 20px free of horizontal gestures so the edge-swipe Back always works; inset carousels.
- [ ] **P2** Real `<input type=checkbox switch>` controls in settings give a haptic tick from iOS 18 ([WebKit 18](https://webkit.org/blog/15865/webkit-features-in-safari-18-0/)); the hidden-switch trick for other moments stays behind a flag.

**Navigation**

- [ ] **P0** A Back button in the header of every pushed page; installed apps have no browser Back ([web.dev](https://web.dev/learn/pwa/app-design)).
- [ ] **P0** Every sheet and pushed detail adds a history entry, so swipe-back closes it. Back doesn't animate through `<ViewTransition>`, which is right, because iOS already animates the swipe ([React Router](https://reactrouter.com/how-to/view-transitions)).
- [ ] **P1** Pull to refresh on Today and Date Night, which installed apps don't get for free, plus a refresh on returning to the foreground.
- [ ] **P1** Save the last route and scroll position and restore them on a cold start; iOS may discard the app's state.
- [ ] **P1** Tapping the active dock tab scrolls to the top.

**Performance**

- [ ] **P0** Animate only transform and opacity; set `will-change` just before an animation and remove it after, never on large containers. On an ancestor, `will-change: opacity` silently disables `backdrop-filter` below it ([WebKit bug 289149](https://bugs.webkit.org/show_bug.cgi?id=289149)).
- [ ] **P1** One small-radius blur on the top bar and dock, never animated; large blurs slowed iPhone page loads until Safari 27 ([WebKit 27](https://webkit.org/blog/18325/webkit-features-for-safari-27-0/)).
- [ ] **P1** `content-visibility: auto` on long lists ([web.dev](https://web.dev/articles/content-visibility)); image sizes set, `decoding="async"`, and decode before swapping a thumbnail.
- [ ] **P1** Self-host Geist as a variable WOFF2 and preload one file; Geist does ship tabular figures ([Fontsource](https://fontsource.org/fonts/geist/about)).

**Mac Dock app**

- [ ] **P0** Release alarms must set `silent: false`; Mac web-app notifications are silent by default, and the Dock badge needs permission granted inside the web app, not in Safari ([WWDC23](https://developer.apple.com/videos/play/wwdc2023/10120/); [Apple](https://support.apple.com/en-au/104996)).
- [ ] **P1** Shortcuts that don't collide with the web app's own (Cmd-\[ and Cmd-\] are Back and Forward, Cmd-comma is settings); use Cmd-K, `/`, `?` and G-then-letter ([Apple](https://support.apple.com/guide/safari/ibrw3ceda9e7/mac)).
- [ ] **P1** Focus styles on `:focus-visible` only, and every action reachable from the palette, since Safari's Tab key skips links unless keyboard navigation is on.
- [ ] **P2** Set the body background to the frame color, since the title bar picks it up; add the Dock app as a login item so the brief is there when the Mac starts ([Mark Otto](https://markdotto.com/blog/macos-web-apps)).

## Design language

Keep the identity you have, dark-first, tonal, one accent per section, and make it more precise rather than more decorative: generate every palette from a few inputs in OKLCH, keep the chrome calm and mostly solid, and spend vividness and motion only on rare, meaningful moments. That is where the leading systems converged by 2026, including Apple pulling Liquid Glass back toward readability.

| Language | Core idea | Borrow | Avoid |
| --- | --- | --- | --- |
| [Apple Liquid Glass](https://developer.apple.com/documentation/technologyoverviews/adopting-liquid-glass.md) | Controls float as a translucent layer over content | Glass on navigation only, never stacked; sheets turn opaque at full height; title-case section headers, not all caps | Glass behind text; Apple added a Clear or Tinted choice in iOS 26.1, then a tint slider at WWDC 2026, for readability ([TechCrunch](https://techcrunch.com/2026/06/08/apple-is-tweaking-its-controversial-liquid-glass-design)) |
| [Material 3 Expressive](https://design.google/library/expressive-material-design-google-research) | Color, shape, size, motion and containment used for emphasis; key elements found up to 4x faster in Google's studies | Big, springy emphasis for one hero element per screen | Expressive treatment in dense data; Google itself says calmer suits some products |
| [Fluent 2](https://fluent2.microsoft.design/color) | Brand color on actions and selection, never on large surfaces; alias tokens give raw values meaning | Accent on selected and primary only; motion scaled to distance ([motion](https://fluent2.microsoft.design/motion)) |  |
| [Vercel Geist](https://vercel.com/geist/colors) | A 10-step scale with a fixed role per step; "default to stillness"; Mono only for code, timestamps and IDs ([design.md](https://vercel.com/design.md)) | Step roles, P3 where supported, Mono discipline (supports item 2) | Glows and decorative gradients |
| [Linear](https://linear.app/now/behind-the-latest-design-refresh) | Themes from base, accent and contrast in LCH; navigation dimmed so content leads; warmer neutrals | The three-input theme and "structure felt, not seen" |  |
| [Radix Colors](https://www.radix-ui.com/colors/docs/palette-composition/understanding-the-scale) | 12 steps with fixed roles; text steps guaranteed APCA Lc 60 and 90 on the background | The step-role map and contrast guarantees |  |
| [GitHub Primer](https://github.blog/engineering/user-experience/unlocking-inclusive-design-how-primers-color-system-is-making-github-com-more-inclusive/) | Every token pair checked for contrast in CI | The CI check |  |

### What to change in SuperApp's system

1. **One palette generator.** Each section becomes a single OKLCH hue. Neutrals, surfaces, borders, text and the accent ramp for dark, light and a high-contrast mode are computed from that hue plus a base and a contrast value, as Linear does. OKLCH keeps equal lightness looking equal across hues, so swapping accents can't break contrast ([Stefan Judis](https://www.stefanjudis.com/blog/oklch-perceived-lightness); [Harmony](https://github.com/evilmartians/harmony)).
2. **Fixed roles per step.** Background 1–2, component states 3–5, borders 6–8, solid fills 9–10, text 11–12. The tonal section tint stays, but every surface reads a role, not a hand-picked mix.
3. **A contrast test in CI.** Check every text and surface pair for every section, theme and density, with WCAG 4.5:1 as the hard gate and APCA as the design target: Lc 75 for body text, Lc 60 only for text of 24px and up. A Radix-style step 11 is guaranteed only Lc 60, so generate it to reach Lc 75 if it carries body text ([APCA](https://github.com/Myndex/apca-introduction)). This is the strongest fix for the light theme.
4. **A solid frame.** Make the top bar and dock solid, full stop. Safari doesn't support the Reduce Transparency query at all ([MDN](https://developer.mozilla.org/en-US/docs/Web/CSS/@media/prefers-reduced-transparency)), and every browser you use supports blur, so a feature check would turn glass on everywhere. If glass appears anywhere, keep it to floating board chrome, under 16px, never animate the blur radius, and fade with opacity instead ([buildmvpfast](https://www.buildmvpfast.com/blog/liquid-glass-css-backdrop-filter-recipes-2026)).
5. **Spring tokens in pure CSS.** `--ease-spring` built with `linear()` (Safari 17.2 and later) and a cubic-bezier fallback, used only for sheets, dock selection and section changes ([Chrome for Developers](https://developer.chrome.com/docs/css-ui/css-linear-easing-function); [Josh Comeau](https://joshwcomeau.com/animation/linear-timing-function)). Gestures that need momentum use a JS spring.
6. **OLED-tuned dark.** Background near `oklch(0.13 0 0)` rather than pure black, which smears when scrolling, and body text around 92–94% lightness rather than pure white, which halos ([LookUp](https://medium.com/lookup-design/designing-a-dark-theme-for-oled-iphones-e13cdfea7ffe)).
7. **Crisp at 1x on the Mac Mini.** A `--hairline` token of 1px by default and 0.5px only on 2x screens ([WebKit bug 154437](https://bugs.webkit.org/show_bug.cgi?id=154437)); drop `-webkit-font-smoothing: antialiased`, which only thins light-on-dark text on modern macOS ([MDN](https://developer.mozilla.org/en/docs/Web/CSS/-webkit-font-smoothing)); one weight step heavier for small text at 1x.
8. **P3 accents.** Keep sRGB values as the base tokens and override them with `color(display-p3 …)` inside `@media (color-gamut: p3)`, which checks the screen ([MDN](https://developer.mozilla.org/en-US/docs/Web/CSS/@media/color-gamut)). `@supports` only checks whether the browser understands the value, so Safari on the Mac Mini would apply it to an sRGB monitor. The iPhone and OLED laptop get more vivid section colors; the 1440p monitor stays accurate ([WebKit](https://webkit.org/blog/10042/wide-gamut-color-in-css-with-display-p3/)).

**Avoid:** SVG "refraction" glass, which doesn't work in Safari; more than three glass layers on a screen; a dock that shrinks or morphs, or controls that appear and disappear, both flagged in NN/g's iOS 26 review ([NN/g](https://www.nngroup.com/articles/liquid-glass/)); color as the only signal of state.

## Trends worth borrowing

The strongest 2025–2026 shift is AI that produces interface, not paragraphs: answers arrive as working components, plans are shown before they're executed, and the app speaks first each morning. SuperApp already calls LLMs, so it can adopt these with no new infrastructure. The second shift, "personal software", is a license to design for exactly one person.

| Trend | Who does it | What SuperApp takes from it | Section |
| --- | --- | --- | --- |
| Answers as components (generative UI) | [Google's Generative UI](https://research.google/blog/generative-ui-a-rich-custom-visual-interactive-user-experience-for-any-prompt/) in Gemini; the [AI SDK's typed tool parts](https://ai-sdk.dev/docs/ai-sdk-ui/generative-user-interfaces) | LLM calls return typed results that render as your own RestaurantCard, EventRow or ItineraryDay with real buttons, never free text. A fixed component set, validated, with a text fallback | Date Night, NYC Today, Trip |
| A briefing that ends | [ChatGPT Pulse](https://techcrunch.com/2025/09/25/openai-launches-chatgpt-pulse-to-proactively-write-you-morning-briefs) builds 5–10 cards overnight and stops with "that's it for today" | A nightly job writes up to 5 cards for Today: tonight's plan, the next release to be ready for, a dinner idea that uses what's in the plan, one event worth leaving the house for. Each card shows when and from what it was made | Today |
| Talk or paste, it files itself | [Todoist Ramble](https://techcrunch.com/2026/01/21/todoists-app-now-lets-you-add-tasks-to-your-to-do-list-by-speaking-to-its-ai/) turns rambling speech into dated, filed tasks and takes corrections mid-stream | Quick-add (item 10) accepts text, a voice note or a screenshot; a preview card shows the record and its destination before saving | All |
| Show the plan, then act | [Smashing's agentic patterns](https://smashingmagazine.com/2026/02/designing-agentic-ai-practical-ux-patterns/): intent preview, autonomy dial, rationale, audit and undo | Anything that writes to Notion or books a table first shows the plan with Proceed and Edit; an action log keeps undo for Notion writes. Bookings always confirm | Date Night, Career, Recipe Box |
| Reasons you can check | [The Shape of AI](https://www.shapeof.ai/): citations, footprints, draft mode | Every suggestion carries "why" chips that link to the Notion records it actually used | Recipe Box, Date Night, NYC Today |
| Personal software | [Robin Sloan's home-cooked app](https://www.robinsloan.com/notes/home-cooked-app/); [Lee Robinson](https://leerob.com/personal-software); [Ink & Switch on malleable software](https://www.inkandswitch.com/essay/malleable-software/) | Hard-code your context instead of building settings: your neighborhood, your restaurants, your trip. A /now note in Notion feeds every prompt and can be updated by voice | All |
| No spinners | [Ink & Switch's local-first ideals](https://www.inkandswitch.com/essay/local-first/) | Open instantly from the local copy, refresh in the background (item 7) | All |
| Interface in someone else's chat | [MCP Apps](https://blog.modelcontextprotocol.io/posts/2026-01-26-mcp-apps/), Jan 2026, renders tool UI inside Claude and ChatGPT | Later: expose SuperApp's cards through an MCP server, so "what's for dinner" in Claude shows your own Recipe card. A strong portfolio talking point; low daily value | Later |

Two cautions. NN/g warns that interfaces which reassemble themselves lose predictability ([Generative UI](https://www.nngroup.com/articles/generative-ui/)), so generated content goes inside a stable frame and stable slots, never the navigation. And the Web Speech API isn't dependable across browsers ([MDN](https://developer.mozilla.org/en-US/docs/Web/API/SpeechRecognition)); record audio and transcribe on the server instead.

## AI features in depth

Build every AI feature the same way: a fast model files and classifies, a stronger model writes, output streams into a fixed set of your own components validated by one shared schema, every claim links to a record that exists, and every call is logged so you can see what's working. Chat stays a secondary surface, as Eugene Yan argues ([LLM patterns](https://eugeneyan.com/writing/llm-patterns/)).

### How to build it

- **Typed parts, your components.** The AI SDK renders each tool call as a typed message part with states from input-streaming to output-available or output-error, and you draw each state ([AI SDK](https://ai-sdk.dev/docs/ai-sdk-ui/generative-user-interfaces)). Structured output streams as partial objects and validates at the end ([structured data](https://ai-sdk.dev/docs/ai-sdk-core/generating-structured-data)). One Zod schema shared by server and client; fields ordered for display so the title streams first; a plain-text card with Retry if validation fails. A2UI, CopilotKit and assistant-ui are more than one fixed catalog needs ([A2UI](https://github.com/google/A2UI)).
- **Approvals.** AI SDK 7 (June 2026) adds a `toolApproval` policy for actions that need a yes first; use it for anything that writes to Notion or sends something ([Vercel](https://vercel.com/blog/ai-sdk-7)).
- **Speed.** Under 0.1 s feels instant, under 1 s keeps your train of thought, 10 s is the limit of attention ([NN/g](https://www.nngroup.com/articles/response-times-3-important-limits/)). Show nothing for waits under a second; name multi-step work as it happens ("Reading menu… Matching Notion…"), as AWS's Cloudscape recommends ([Cloudscape](https://cloudscape.design/patterns/genai/genai-loading-states/)). Start classifying on paste, before Save. Put stable context first in every prompt so providers cache it; Gemini caches a repeated opening automatically ([Google](https://developers.googleblog.com/en/gemini-2-5-models-now-support-implicit-caching/)).
- **Grounded career claims.** Claude's Citations feature returns quoted spans tied to the records you pass in, with valid pointers, but can't be combined with structured output in the same call ([Claude docs](https://platform.claude.com/docs/en/build-with-claude/citations)); so Tailor runs in two passes, cited prose then structuring.
- **Untrusted input can't send data out.** Captured links and emails may contain instructions. Private data plus untrusted content plus a way to send it out is the "lethal trifecta" ([Simon Willison](https://simonwillison.net/2025/Jun/16/the-lethal-trifecta/)), so the filer has no outbound tools; it only proposes a Notion write.
- **Capture inputs.** Voice: Safari records MP4/AAC ([WebKit](https://webkit.org/blog/11353/mediarecorder-api/)); transcribe on the server with vocabulary hints from your Notion names ([OpenAI speech-to-text](https://developers.openai.com/api/docs/guides/speech-to-text)), or locally with faster-whisper on the Unraid box ([faster-whisper](https://github.com/SYSTRAN/faster-whisper)). Photos: vision models read HEIC directly ([Gemini](https://ai.google.dev/gemini-api/docs/image-understanding)). Links: read the page's schema.org Recipe or event data first ([Google](https://developers.google.com/search/docs/appearance/structured-data/recipe)), then a reader service, then the model.
- **Context, scoped.** A versioned /now page in Notion with a section per feature; each prompt takes only its sections, and every AI card shows a "Context used" chip. Memory changes are suggested, never written silently ([Willison on memory](https://simonwillison.net/2025/May/21/chatgpt-new-memory/)).
- **Privacy.** On Gemini's free tier Google may use prompts to improve products and human reviewers may read them ([Gemini API terms](https://ai.google.dev/gemini-api/terms)). Keep free tiers to public-data tasks such as event search; career data, voice notes and /now go to paid tiers only.
- **Evals sized for one person.** After each change, review 20 to 50 outputs; pass or fail, not scores; checks in code where possible; one judge per failure mode ([Hamel Husain](https://hamel.dev/blog/posts/evals-faq/)). Log every prompt, response, token count and latency to SQLite and browse it with Datasette ([llm logging](https://llm.datasette.io/en/stable/logging.html)). Your accepts, edits and dismissals are the best signal.

### Feature by feature

| Feature | Model | Output | What you see | Guardrail |
| --- | --- | --- | --- | --- |
| Quick-add filer | Fast | Kind (restaurant, event, recipe, trip note, career win, unknown), confidence, fields, destination, why | Raw chip at once, then a preview card filling in; Save, Change type, Edit; Undo after | Below 0.7 confidence you pick the kind; career wins land as drafts |
| Voice note | Transcription, then the filer | Transcript, then the filer's card | Text streams in and stays editable | Audio kept until you confirm |
| Screenshot or photo | Fast, vision | The filer's card plus where each field came from | Fields fill in; the source region highlights | Dates and prices must appear in the image, or they're flagged |
| Link | Structured data, then fast | The filer's card | Title and image appear at once | Cached per URL; page instructions ignored |
| Morning brief | Writing model, nightly | Up to 5 cards, each with sources and a generated-at time | Ready before you wake; "Made 5:02 from 14 records"; keep, move, drop; an ending | Every card must cite a record ID that exists, checked in code |
| Career tailoring | Writing model, two passes | Bullets with citations and a verbatim flag | Your words full ink, AI wording dimmed, source on hover, diff, accept per bullet | A bullet with no citation can't be exported; numbers must match the cited text |
| Restaurant and event research | Fast plans, writing summarizes | Typed restaurant and event cards | Steps named as they run, cards filling in | Anything not from an API carries an unverified badge |

**Move the MCP server earlier.** A read-only MCP server (today, search, get recipe) is cheap, lets Claude answer "what's on this week" from your own data now, and MCP Apps can render your own cards inside Claude ([MCP Apps](https://modelcontextprotocol.io/extensions/apps/overview)). For an AI-company audience it's one of the strongest talking points in the app.

## Works with your apps

SuperApp becomes indispensable when it is the hub: bookings arrive from your inbox on their own, anything you capture lands in the right section, and the results show up in the calendar, maps and messages you already use. Your server does the work; the phone and the Mac only display and capture.

&#91;embedded content: integration map · 4 sources in, 4 destinations out, one Mac bridge\]

The server sits between Notion and everything else; the Mac Mini is the only way to reach Reminders and Contacts reliably.

### Integration plan, in order

| # | Integration | What you get | Effort | Watch out for |
| --- | --- | --- | --- | --- |
| 1 | One link builder for every place | Directions, transit, a ride, or the venue in Resy or OpenTable, one tap from any place card, using [Google Maps URLs](https://developers.google.com/maps/documentation/urls/get-started), [Apple Maps URLs](https://developer.apple.com/documentation/mapkit/unified-map-urls.md), [Citymapper](https://citymapper.com/tools/1053/launch-citymapper-for-directions) and [Uber](https://developer.uber.com/docs/riders/ride-requests/tutorials/deep-links/introduction) | Small | Whether web links open the native app from a home-screen web app isn't documented; test, and use app schemes where needed |
| 2 | Google Calendar, one way | Dinners, release times and trip stops on a dedicated SuperApp calendar that also appears in Apple Calendar. One way only: Notion stays the record, so you edit in SuperApp, not the calendar ([sync guide](https://developers.google.com/workspace/calendar/api/guides/sync)) | Medium | No inbound sync, so no watch channels to renew and no conflicts; Calendar's push is unreliable anyway ([push](https://developers.google.com/workspace/calendar/api/guides/push)) |
| 3 | Gmail confirmations become bookings | Resy, OpenTable, Tock, Ticketmaster, airline and hotel emails turn into Notion bookings and calendar events with no typing. Read structured reservation markup first ([schema](https://developers.google.com/workspace/gmail/markup/reference/restaurant-reservation)), fall back to the LLM | Medium | Set the Google project to In production, not Testing, or tokens expire every 7 days ([Google OAuth](https://developers.google.com/identity/protocols/oauth2)). Read-only scope, one label |
| 4 | Share out | "Send the partner the plan" with the details and a calendar file, through the share sheet ([MDN](https://developer.mozilla.org/en-US/docs/Web/API/Navigator/share)) | Small | Needs a tap to start |
| 5 | Google Places enrichment | Hours, address, coordinates and place ID saved to Notion when you add a place | Small | Request only the fields you need: opening hours bill at the Enterprise tier, 1,000 free calls a month; address and location are far cheaper ([pricing](https://developers.google.com/maps/billing-and-pricing/pricing)) |
| 6 | Shortcuts capture and automations | "Add to SuperApp" from the share sheet and the Action button; time- or place-based automations post to the server ([Apple](https://support.apple.com/guide/shortcuts/create-a-new-personal-automation-apdfbdbd7123/ios)) | Medium | A Cloudflare Access service token scoped to one endpoint |
| 7 | Mac Mini bridge | The shopping list syncs with a Reminders list you can see on the phone and Watch; contacts become available for "who's coming" ([Shortcuts CLI](https://support.apple.com/guide/shortcuts-mac/run-shortcuts-from-the-command-line-apd455c82f02/mac)) | Medium | Reminders no longer syncs over CalDAV ([BusyMac](https://www.busymac.com/docs/faqs/112990-reminders-in-ios-13-and-macos-catalina-drops-support-for-caldav)), so the Mac is the dependable route |
| 8 | Ticketmaster Discovery | A clean event source for NYC Today ([Ticketmaster](https://developer.ticketmaster.com/products-and-docs/apis/getting-started/)) | Small | Your own orders come from Gmail, not this API |
| 9 | Wallet passes | A pass per reservation or trip booking | Large | Needs a paid Apple Developer account ([Apple](https://developer.apple.com/documentation/walletpasses/building-a-pass.md)) |

One thing to know about Date Night: none of the booking platforms offers a public consumer API, and OpenTable's terms prohibit automated access without authorization ([OpenTable terms](https://www.opentable.com/legal/terms-and-conditions)). Keep that in mind for the live checks, and especially for anything you show publicly; the demo copy should use seeded availability.

## Making it indispensable

The apps people can't drop share one mechanism: they know something you'd otherwise work out yourself, tell you at the moment you can act, and get better each time you use them. Flighty predicts a delay before the airline announces it ([flighty.com](https://flighty.com/)); Oura turns a night into a decision about the day ([Oura](https://ouraring.com/blog/readiness-score/)). SuperApp earns the same place by owning a daily rhythm, being complete enough that you stop checking elsewhere, and asking for almost nothing in return.

### A rhythm, not a feed

| When | Ritual | What it gives you | Delivered by |
| --- | --- | --- | --- |
| Each morning, fixed time | **Brief and triage.** Up to 5 cards, zero allowed; keep, move to This Evening, or drop, in about 30 seconds | A day you can actually finish; your choices tune tomorrow's brief | One push into Today ([Things' Today list](https://culturedcode.com/things/support/articles/4001304/)) |
| T−10 min and T−0 before a release | **Drop alarm.** Straight to the booking screen | The table | The only urgent push |
| Each evening, fixed time | **Shutdown.** Today's wins, confirm tomorrow's dinner, missing ingredients onto the list | Closure; tomorrow set up | Evening mode inside the app, no second push ([Sunsama's shutdown](https://www.sunsama.com/)) |
| Sunday | **Weekly review, about 10 minutes.** Empty capture, look back a week and ahead five, pick next date night, browse someday lists | Nothing slips | In-app guided screen ([GTD weekly review](https://www.facilethings.com/gtd-dictionary/en/weekly-review)) |
| Before and during a trip | **Countdown and day-of mode.** "12 days to go", packing at T−3, Today becomes the trip plan on the day | Anticipation, then nothing to look up | Badge plus pushes at T−3 and T−0 |
| Monthly and yearly | **On this day and a recap.** Restaurants tried, recipes cooked, places visited | Joy, and a record that grows | Push or email ([Spotify Wrapped's design, per Irrational Labs](https://kjzz.org/content/1865726/scientist-says-spotify-wrapped-master-class-behavioral-science)) |

Each ritual follows the Tiny Habits recipe: anchored to something you already do, under 30 seconds to start, ending in a small moment of celebration ([Stanford, Tiny Habits](https://med.stanford.edu/content/dam/sm/ascend/documents/Introduction_%20Tiny%20Habits%20for%20Self%20Compassion,%20Getting%20Started.pdf)). A behavior happens only when motivation, ability and a prompt coincide ([Fogg](https://behaviormodel.org/)), so the work is in making the prompt arrive when acting is easy.

### Rules that keep it calm

- **A notification budget.** About one routine push a day, urgent pushes only for releases and day-of trip alerts, everything else batched into the brief or shutdown, and settings inside the app ([NN/g](https://www.nngroup.com/articles/push-notification/)). Calm technology moves to the center of attention only when it must ([calmtech.com](https://calmtech.com/)).
- **Every push is one tap to the right screen.** Web push on iOS has no action buttons and no images ([caniuse](https://caniuse.com/mdn-api_serviceworkerregistration_shownotification_options_actions_parameter)), so the action happens on the screen it opens. Declarative Web Push carries the destination URL and can set the badge without relying on the service worker ([WebKit](https://webkit.org/blog/16535/meet-declarative-web-push/)).
- **Weekly goals with grace, never daily streaks.** "Cooked at home three times this week", "two date nights this month", on Strava's weekly model ([Strava](https://support.strava.com/hc/en-us/articles/36553427481997-Streaks-on-Strava)). Celebrate milestones; never show "behind last week", which reads as shame ([Smashing](https://smashingmagazine.com/2026/02/designing-streak-system-ux-psychology/)).
- **Keep investment, skip slot-machine rewards.** From the Hook model keep only the part where each use improves the next ([Nir Eyal](https://www.nirandfar.com/how-to-manufacture-desire/)); engineered variable rewards are the casino part ([Thoughtworks](https://www.thoughtworks.com/en-gb/insights/blog/addicted-industry-matures)).

### Be the place everything lands

An iPhone web app can't appear in the share sheet, has no widgets or background sync, and can't add long-press shortcuts ([caniuse, share target](https://caniuse.com/mdn-manifests_webapp_share_target)). So:

- **Capture through Shortcuts.** One "Send to SuperApp" Shortcut posts to your server ([Get Contents of URL](https://support.apple.com/guide/shortcuts/apd58d46713f/ios)) and is bound to the Action button. The server files it.
- **Time-driven behavior runs on the server.** Briefs, alarms, recaps and syncs are scheduled jobs; the phone only displays.
- **Feed the apps you already check.** A dedicated Google calendar, written one way, puts nights, release times and trip plans into the Calendar you already check ([Apple, subscription calendars](https://support.apple.com/102301)). The full integration plan is in "Works with your apps".

### The builder's trap

For a builder, the risk is tinkering instead of using. Log your own opens and actions to a Usage table, keep a one-tap "this was annoying" button, and only build what logged friction justifies in a monthly 15-minute retro ([Ness Labs](https://nesslabs.com/productivity-porn)). The friction log doubles as evidence for the case study.

## Built to show

To wow someone in a minute, SuperApp needs three rehearsed signature moments, a demo copy that holds no real data, and a case-study page with a build log. The builders people admire keep their index pages plain and put the impact one level down: short loops of the real interface, something to try, and the story of why it exists ([Rauno's craft page](https://rauno.me/craft), [Devouring Details](https://devouringdetails.com)). Emil Kowalski's point sets the bar: shipping something that works is no longer enough now that anyone can, so taste is what shows ([Developing taste](https://emilkowal.ski/ui/developing-taste)).

### Three signature moments

1. **Action button to a live answer.** On the iPhone 15 Pro the Action button can run a Shortcut ([Apple](https://support.apple.com/guide/shortcuts/apdfea15680b/ios)) that opens SuperApp at a live check: "Can we get a table Saturday?" opens Drop mode on the next drop's countdown; in the demo copy a seeded drop runs from 0:10 to Live and you tap Booked. Whether a Shortcut opens the installed web app rather than Safari needs testing.
2. **Phone to big screen.** "Send to big screen" on the phone makes the same night, place or recipe slide in on the Mac Mini within a second. Build it as your own relay through the server; Apple's Handoff likely doesn't work from a home-screen web app (not verified).
3. **AI doing real work, visibly.** Paste a job description; Career streams back a tailored résumé with every claim linked to a verified record, and changes shown as a diff. For an AI-company audience this shows judgment, not just generation.

### A demo copy with nothing private

- A separate deployment at its own hostname with no Notion or LLM secrets, seeded with a believable fictional person. Generate the data from scratch; partly masked real records still leak ([Supademo](https://supademo.com/blog/dummy-data)).
- Seed messy cases on purpose: a sold-out night, a table that just released, a recipe mid-cook, an overdue shopping list. Perfect data looks fake.
- A reset link puts it back to the seeded state before each showing.
- Show only the demo copy; if you ever share the real app, redact with solid blocks, not blur ([odo24 on safe screenshots](https://odo24.pl/wiedza/blog/bezpieczne-screenshoty-jak-uniknac-niechcianych-szczegolow)).
- Cloudflare Access can give a path its own policy, since the most specific path wins ([Cloudflare app paths](https://developers.cloudflare.com/cloudflare-one/access-controls/policies/app-paths/)), but a separate hostname with no secrets is safer.

### The 60-second demo

Lead with the outcome, then show how ([Great Demo!, via SKMurphy](https://www.skmurphy.com/blog/2014/02/20/improve-your-sales-pitch/)). Rehearse it out loud, start to finish, under real conditions ([Carmine Gallo on Jobs](https://www.carminegallo.com/steve-jobs-6-step-rehearsal-process-according-long-time-apple-designer/)).

| Time | You do | They see |
| --- | --- | --- |
| 0–8 s | Open Today on the phone | This morning's briefing and the table you won last week |
| 8–20 s | Press the Action button | A seeded drop counts down from 0:10 to Live; you tap Booked 7:30 |
| 20–35 s | Tap Send to big screen | The same night appears on the Mac Mini, in context of the month |
| 35–50 s | Paste a job description in Career | A tailored résumé streams in, each line linked to its source |
| 50–60 s | Return to Today | "One person, built with Claude Code; here's the build log" |

Keep a recorded version of the same run as a backup. Screen Studio records iPhone Mirroring with a device frame, auto-zoom and masks, and exports 16:9 and 9:16 ([Screen Studio](https://screen.studio/)).

### The case-study page

- Why I built it, in first person, in the spirit of Robin Sloan's home-cooked app ([robinsloan.com](https://robinsloan.com/notes/home-cooked-app/)).
- Six section tiles, each a 5 to 8 second silent loop of the real interface.
- One architecture diagram: phone and desktop, Cloudflare Access, the Unraid server, Notion, the LLMs, the 35 event sources.
- A metrics strip with honest numbers: tables won against release times, sources read per day, load time.
- How it was built with agents: a log of changes with the prompt, model and session for each, modeled on Simon Willison's colophon ([tools.simonwillison.net](https://tools.simonwillison.net/colophon)).
- What you'd do differently, then links to the demo and the video.

### Presenting in a meeting

Share one browser tab, not the screen; a whole-screen share exposes notifications, bookmarks and other tabs ([Chrome](https://developer.chrome.com/blog/avoiding-oversharing-when-screen-sharing)). Turn on Do Not Disturb, set the text size to Large, with nothing hover-only, and show the phone through iPhone Mirroring beside it.

## Roadmap

Build in five phases, foundation first: every later screen inherits the tokens, type and structure, so doing them early means doing them once. Each phase ends in something you can show.

&#91;embedded content: roadmap · 5 phases, in build order\]

Phases 1 and 2 change every screen, so take before-and-after screenshots at 393, 834, 1024, 1280, 1860 and 2560px as you go; they become the case study's best material.

### Working through it with Claude Code

- Save the north star, principles and each phase as design docs in the repo, so every session starts from the same intent.
- One phase per branch; start each with a written spec, then a plan, then the build, the workflow Simon Willison describes for persisting intent across model sessions ([Willison](https://simonwillison.net/2025/Feb/21/my-llm-codegen-workflow-atm/)).
- Extend the existing token tests as each rule lands: type floor, breakpoint set, contrast pairs. The tests are what keep six sections from drifting apart again.
- Log each session's prompt, model and outcome as you go; that log is the build log for the case study.

## Still to confirm

Nine things the research couldn't settle; most take a minute on your own devices or in the repo. Round two settled two earlier questions: Geist does ship tabular figures, and a single-user Google project set to In production keeps its tokens, with a click-through warning.

- [ ] Does an Action button Shortcut that opens a SuperApp URL land in the installed web app or in Safari?
- [ ] Do Resy, OpenTable and Google Maps links tapped inside the home-screen app open their native apps, or stay in the web view?
- [ ] Which OS does the 4K OLED laptop run, and at what scaling? It decides its width class and browser.
- [ ] Do Resy, OpenTable and Tock confirmation emails carry structured reservation markup?
- [ ] Does the switch-input haptic trick work on your iPhone? It's non-standard and could break with an update ([azukiazusa](https://azukiazusa.dev/en/blog/ios-safari-web-haptics)).
- [x] Is your iPhone on iOS 26 or 27? A few features (customizable selects, full anchor positioning) need 27. iOS 27, and the phone is a 15 Pro Max, 430pt wide, not the 15 Pro this plan assumed (2026-10-29).
- [ ] Which React Router version is the repo on, and does the Notion sync still query `/databases/:id/query`? Both change phase 1.
- [ ] Is the Notion workspace on a Business plan? It sets the API limit at 180 or 600 requests a minute.
- [ ] Do you want the partner to vote on restaurants? It would add a second user and a Notion property; free/busy works without it.

### Screenshots that would sharpen the next pass

| Screen | Device | Why |
| --- | --- | --- |
| Date Night tracker, and one night's detail | iPhone | To spec the airport board against what's there |
| Today | Mac Mini, full screen | Board density and presets at 2560px |
| Trip Plan | iPhone | Now / Next and the map layout |
| NYC Today with filters open | iPhone | To map current filters onto tags |
| A Career role, and Tailor | Mac Mini | The list-and-detail rule and the provenance styling |
| The Display menu | Either | Where "Follow iPhone" text size and presets go |
