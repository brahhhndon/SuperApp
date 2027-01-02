# Navigation and objects

Sections stay; shared objects go underneath them. Each real thing (a restaurant, an event, a recipe) is one object with one detail view and one URL, and sections are lenses onto those objects.

## Objects

| Object | Key fields | Appears in |
| --- | --- | --- |
| Place | name, kind (restaurant, bar, venue, sight), area/city, coordinates, Google place ID, hours, links, status (want, been, favorite), notes, tags. **Reservable** group for restaurants: platform, release rule, sell-out speed, watch window, plus the existing app-owned Date Night properties | Date Night, Trip, NYC (as venue), Today via Plans |
| Plan | when (start, end), kind (dinner, meal, event, stop, other), of (Place, Event or Recipe), with (People), trip, status (idea, planned, booked, done, missed) | Today, day view, Trip, Recipe Box Week, Google Calendar |
| Booking (inside a Plan) | provider, confirmation, party, time, cancel-by, source email | Its Plan; Needs-you |
| Event | title, start, end, venue (Place), sources, price, tickets URL, saved | NYC Today, Trip, Today once planned |
| Recipe | title, source, ingredients, steps, time, tags, cooked log | Recipe Box, Week, Today, cook mode |
| Trip | name, dates, city, Places, Plans, Bookings, documents | Trips library; Today while active |
| Person | name, contact, likes and dietary notes (minimal) | "With" on Plans |
| Collection | name, hand-picked list or saved query of any objects | e.g. "CDMX tacos", Muertos |
| Career objects | Role, Achievement, Talk, Résumé (unchanged) | Career only |

Rules:
- A restaurant is a Place with the Reservable group, not its own type.
- Today shows only Plans; each points at what it's about.
- One row, card and detail component per object type, used everywhere. Sections choose fields, never restyle.
- Every detail view ends with **Appears in**: up to about seven specific, labeled links (upcoming and past Plans, Trips, Collections, Events at this Place).
- Notion layout: the owner decides between one Places data source (restaurants plus trip places, with a Reservable group) or separate data sources linked by relations. Don't change Notion schemas until he confirms.
- **Decided 2026-10-22: separate, for now.** Date Night's Restaurants and each trip's Places stay their own data sources, unchanged; the app reads them as one Place type tagged by source. A merge into one Places data source is planned for after the Mexico City trip, before the next one (when duplicates would start to matter), so the app's Place layer keeps the source mapping in one place.

## URLs

**As built:** `/today`, `/dining`, `/kitchen`, `/city`, `/career`, `/trip`, `/money` (each section's tab is the address's `#hash`), `/search`, `/review`, `/schedules`, `/vitals`, `/ai-log`, `/widgets`, `/__states`. The table below is the plan, not built: none of its object routes exist yet.

Object IDs are Notion page IDs, slugged where readable. One table, no collisions:

| Route | What |
| --- | --- |
| `/day/today`, `/day/:date` | Today and any day |
| `/date-night` | Desktop three-pane view (`?night=2026-11-22`) |
| `/date-night/drops`, `/date-night/nights` | Phone tabs |
| `/date-night/nights/:date` | A night (a date-centered view, not an object; shareable and sendable) |
| `/recipes/box`, `/recipes/week`, `/recipes/list` | Recipe Box tabs |
| `/recipes/r/:id`, `/recipes/r/:id/cook` | A recipe and its cook mode |
| `/nyc` | NYC Today (filters in the query string) |
| `/trips` | Trips library |
| `/trips/:slug/plan`, `/trips/:slug/places`, `/trips/:slug/bookings` | Trip tabs (`?day=3` on plan) |
| `/career/record`, `/career/tailor`, `/career/coach` | Career tabs |
| `/career/roles/:id`, `/career/resumes/:id` | Career objects |
| `/places`, `/places/:slug` | Places library and a place |
| `/events`, `/events/:id` | Events library and an event |
| `/plans/:id`, `/plans/:id/booking` | A plan and its booking |
| `/people/:slug`, `/collections/:slug` | People and collections |
| `/search` | The phone's Search tab (palette, results, Add) |
| `/vitals`, `/__states` | Internal screens |

During Trip mode, the Today tile opens `/trips/:slug/plan` for the current day and `/day/today` redirects there; the header reads "Today · Day 3 of 10". An object opened over a section adds `?open=place/1a2b3c`. Pushes, the palette, Appears-in links and Send to big screen always use canonical URLs.

## Navigation

**Phone (< 600px).** Since 2026-11-22 (PR #237, which replaced Home of 2026-10-26): a bottom tab bar, Today, Money, Date Night, Recipes and More (a sheet with Trip, NYC Today, Career, Weekly check-in, Schedules and Appearance; Career, the check-in and Schedules for the owner only). The app opens on **Today** (`/today`) on every device; `/home` sends there. Today leads with one hero card for the thing up next (`GET /api/home`, `server/home.py`), then the day's timeline and a card per section. The top bar shows the screen title, the Needs-you bell, Add (owner), Search and Display, which also holds each screen's Arrange.

**Trip mode.** During a trip, Today's hero is the next stop (time and place), moving on as the day does, and its timeline is the trip's day. The Trip card is on Today whenever `/api/home` has a line for it.

**600–1199px.** No dock and no sidebar: the top bar switches sections (Today, Date Night, Recipes, NYC, Trips, Career, plus Search, Add and the bell), and each section's `SectionTabs` sit at the top of its content, pinned under the top bar as the page scrolls (tucked away going down, back going up; 2026-11-24, as on a phone).

**≥ 1200px.** Collapsible sidebar, two levels: Plan (Today, Date Night, Recipes, NYC, Trips) · Library (Places, Events, People, Collections) · Desk (Career). Top bar: Search (Cmd K), Add (+, N), Needs-you bell, Display menu, and the live-state pill (running cook timer, a release within the hour, Now / Next on a trip) that the phone shows in its accessory slot.

As built (2026-11-06): one list, no group headings, since the Library does not exist yet: Today, Date Night, Recipe Box, NYC Today, Career, Trip, Money; under the open section, its own tabs (the section's `SectionTabs`, handed over), and the row of tabs above the page is not drawn while the sidebar is open. Collapsed to a rail of icons it is remembered per device, and each section draws its tabs again. Add, the bell, Search, Display, appearance and Schedules are in the top bar; the live-state pill is not built. See `docs/DESIGN.md` §5.

**Career** is in the same shell, desk-first; on a phone it is in More, and its card on Today leads with the review queue.

## Local navigation: `SectionTabs`

**As built** (`web/src/shared/sections.js`): Date Night is Tracker · Board · Restaurants (Discoveries is inside Restaurants and Launch inside Board since 2027-01-01, still at `#discoveries` and `#launchpad`); Recipe Box is Box · Make something · This week · List; Money is Overview · Activity · Spending · Recurring · Settings. The table is the plan they came from.

| Section | Tabs |
| --- | --- |
| Date Night | Drops · Nights (phone); the desktop shows the three-pane layout. Restaurants admin becomes the Places library filtered to Reservable |
| Recipe Box | Box · Week · List (`/recipes/box`, `/recipes/week`, `/recipes/list`) |
| NYC Today | none (one screen) |
| Trip mode | Plan · Places · Bookings (Muertos becomes a Collection) |
| Career | Record · Tailor · Coach. As built: History · Tailor · Coach · Talks · More (Compare and Identity, still at `#compare` and `#identity`), 2026-11-06 |

Max five tabs, each a route, sentence case, selected = underline plus weight, no overflow carousel. Object details never get section tabs. As built, every section draws them with the one shared `SectionTabs` (Date Night's Tracker · Board · Restaurants and Trip's Plan · Explore · Book · Muertos · More too), and every set fits one row of a 393pt phone.

## List and detail

- ≥ `--large`: detail in a side panel beside the list.
- Smaller: short, read-mostly detail (a place, a night's quick view) in a `Sheet`; long or editable detail (a recipe, a role, a résumé) as a pushed page with Back.
- Sheets: visible Close, close on the iOS edge-swipe and Back (each adds a history entry), never stack (following a link replaces the content and shows an in-sheet back chevron). The map's place sheet is non-modal.
- Selection lives in the URL. When a window widens into side-by-side with nothing selected, select the first or last-touched item.

## Acceptance criteria

- [ ] Every object type has one row, card and detail component; no section renders an object with its own markup (enforced by a test that greps for object fields rendered outside the shared components, or by review on `/__states`).
- [ ] Every object detail is reachable at its canonical URL on a cold start and renders from the local copy.
- [ ] Appears in shows correct, labeled links for a Place used in Date Night, a Trip and an Event.
- [x] Every device opens on Today, and every phone screen shows the bottom tab bar unless the keyboard is up (`e2e/restore.spec.js`, the sweep's `noWayHome`).
- [ ] Trip mode starts and ends on the configured dates; the mode shows in Today's hero and timeline.
- [ ] Sheets close with the Close button, Escape, Back, and the edge-swipe; opening a place from inside a sheet replaces it; focus returns to the trigger.
- [ ] Resizing a window across 1200px keeps the selection and never shows an empty detail panel.
- [ ] Quick-add finds an existing object before creating one (see `capture-and-search.md`).
