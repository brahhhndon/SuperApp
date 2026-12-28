# SuperApp: product

## North star

SuperApp is the one place the owner's plans live. It tells him what matters before he asks, takes anything he throws at it, and is fast and calm enough that he'd rather use it than anything else. It is a home-cooked app made with a professional's taste: built for its owner, and since 2026-11-11 his partner, and finished to the standard of Linear, Flighty and Things.

## Who and where

| Device | When | What it should feel like |
| --- | --- | --- |
| iPhone 15 Pro Max (iOS 27), installed to the Home Screen | On the move, in a restaurant doorway, at release time, in the kitchen, abroad on a poor connection | Opens instantly on Today with no spinner. One thumb reaches everything. Date Night is an airport board; Trip is a glance; cook mode stays awake |
| Mac Mini on a 1440p monitor (likely 1x), installed with Safari Add to Dock; usual window about 1860px, full screen 2560px | At the desk, planning | Its own Dock app with a badge. Today's modes, Cmd K for everything, details in a side panel, text crisp at 1x |
| 4K OLED laptop (OS to confirm) | Showing it to someone | The demo copy at Large text size, vivid P3 accents on deep near-black |

## Principles

1. **It speaks first.** A morning brief, an alarm before a release, an evening shutdown. Nothing else interrupts.
2. **One way to do each thing.** One sub-navigation, one detail rule, one palette, one capture box, one inbox. Learn it once.
3. **Fast before fancy.** Open from the local copy. Your own edits save at once with Undo; anything AI-made, and any booking, shows a preview first. Motion only where it explains something.
4. **Calm frame, vivid moments.** Solid, quiet chrome; color and springs for status, selection and the few moments worth celebrating.
5. **Everything lands here, everything flows out.** Links, emails, voice and screenshots come in; the calendar, maps and messages get the results.
6. **AI shows its work.** Answers arrive as real components with sources.
7. **Designed for one household.** The owner's neighborhood, restaurants and trips are built in; general-purpose settings stay out. His partner sees what he has opened to her and nothing else (`docs/runbooks/partner-access.md`).
8. **Always ready to show.** A demo copy with no private data and three rehearsed moments.

## Shape of the app

- **Objects** (see `docs/specs/navigation-and-objects.md`): Place, Plan, Booking (inside a Plan), Event, Recipe, Trip, Person, Collection, plus Career's own Role, Achievement, Talk and Résumé. One detail view and one URL per object.
- **Sections are lenses onto those objects:** Today, Date Night, Recipe Box, NYC Today, Career, Trip, Money. Trip is also a mode of Today while a trip is active.
- **Phone dock:** Today, Money, Date Night, Recipes, More (Trip, NYC Today, Career, the weekly review, Schedules). Fixed. Search and Add are in the top bar.
- **Desktop (1200px and up):** collapsible sidebar: Today and the sections in one list, the open section's tabs under it. The Library (Places, Events, People, Collections) is not built.

## The daily rhythm

| When | Ritual | Delivered by |
| --- | --- | --- |
| Each morning, fixed time | Brief and triage: up to 5 cards, zero allowed; keep, This Evening, or drop | One push into Today |
| T−15 and T−2 before a release | Be ready, then Drop mode | Urgent push, plus a calendar event with a 5-minute alert as backup |
| Evening | Shutdown: what happened, confirm tomorrow's dinner, missing ingredients to the list, tomorrow's first item | Evening mode in the app, no push |
| Sunday, optional | Weekly review, about 10 minutes | In the app; a skip carries to Monday |
| Before and during a trip | Countdown, offline pack at T−3, Today becomes the trip day | Pushes at T−3 and T−0 |

**Notification budget:** one routine push a day (the brief); urgent pushes only for releases (T−15, T−2), cook-timer ends and trip days (T−3, T−0); everything else batched into the brief or the inbox. The app badge counts urgent (Now) items only. Mac pushes for releases set `silent: false`.

**Habit design:** weekly goals with grace ("cooked at home three times", "two date nights this month"), never daily streaks, never "behind last week". Keep the part of the Hook model where each use improves the next; skip engineered variable rewards.

## In scope, by phase

See `docs/ROADMAP.md`. Phase 1 foundation, 2 data and structure, 3 signature screens, 4 hub and AI, 5 built to show.

## Out of scope

**Cut:** Present layout and a Presenter toggle (the demo copy is the show mode); a free-form board on Today; per-device dock customization; haptic tricks in the demo; a published ICS feed and two-way calendar sync; audio briefs; auto-generated meal plans (Today may offer one dinner, planned only by a tap); a full pantry with expiry dates; a route optimizer; social features; automated booking.

**Deferred until after phase 5:** Wallet passes (needs a paid Apple Developer account); the Mac Mini bridge for Reminders and Contacts; monthly and yearly recaps; TanStack DB until it reaches 1.0; Safari 27-only CSS such as customizable `<select>`.

## The builder's guardrail

Log app opens and actions to a Usage table and keep a one-tap "this was annoying" capture. Only build what logged friction justifies, reviewed in a monthly 15-minute retro. The friction log doubles as case-study evidence.
