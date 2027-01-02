# Smart states

**A plan, mostly not built.** Of the shared pieces it names, only `StatusPill` exists; there is no `core/phases.py`, `web/src/shared/phases/` or `Countdown.jsx`. "Where things stand" describes the code as of Nov 6.

Every time-bound thing in the app (a planned night, a release, a saved event, a trip stop, a cook session) is in exactly one phase at a time, and its card shows only what matters in that phase. Flighty does this with about 15 states per flight, each card carrying only the facts that phase needs. The result is described as "almost boringly obvious" ([Flighty design guide](https://blakecrosley.com/guides/design/flighty)). This was idea 14 in the Nov 6 UI/UX gameplan, ranked the biggest of the cross-app ideas.

The rule is one shared mechanism. Each object type has one pure function that takes its data and the server-corrected clock and returns its phase. The client and the server each have that function, and both are held to one examples file. Cards, Home's hero, the brief, Needs-you and pushes all read the phase. None of them work out the timing for themselves.

## Where things stand (Nov 6)

Each section works out its own timing today, with its own words and its own countdown:

| Object | What decides "what now" today | What is missing |
| --- | --- | --- |
| Planned night | `PlannedNight.status` is one of `planned`, `confirmed` or `cancelled` (`apps/dining/app/models.py:56`). `reservation_time` is set "once you've actually booked" (`models.py:350`). The row (`web/src/sections/dining/components/PlannedNights.jsx`) shows the date, the name, the time and an "On calendar" tag, and never the status | No party, confirmation, cancel-by or rating field. No day-of view. No leave-by. Nothing after the night |
| Release (drop) | `window_for()` gives `upcoming`, `open`, `closed` or `guestlist` with `opens` (`apps/dining/app/services/booking_window.py:92,128`). `plan_alarms` groups one alarm per restaurant and drop moment (`drop_alarms.py:136`). The Launch pad counts down with its own `formatCountdown` (`web/src/sections/dining/components/Launchpad.jsx:37`), without `role="timer"`. NextUp is urgent at 60 minutes (`NextUp.jsx:33-90`) | The statuses in `date-night.md` (Be ready, Live, Missed, Notify on) are not in code. The early push fires at **T−10**, not T−15 (`PUSH_LEAD_MINUTES = 10`, `drop_alarms.py:279`, though its kind is `release-t15`). `release-t2` is never sent (`core/push.py:56-58`). Pushes come from a 5-minute poll (`apps/dining/app/jobs/scheduler.py:104-114`), so a T−2 alarm can't be hit on time. The Google alarm event has popups at 10 and 0 minutes (`apps/dining/app/config.py:94`, `_event_body`). There is no .ics for drops (`ics_export.py` covers nights only, with no VALARM) |
| Saved event | `saved_events` has `event_date` and `time` as free text, with no start, end or status (`apps/city/city.py:5837-5852`). `past` is the only derived flag (`city.py:5926`) | Cancelled and postponed are folded into `tickets_sold_out` (`city.py:759,783,4104`). Saved events are never checked again. The saved strip shows no status (`city/App.jsx:448-491`) |
| Trip stop | `nowAndNext` (`trip/lib.js:241`) and `now_and_next` (`server/home.py:114`) are the same rule written twice: a stop is now until `ends ?? starts + 60`. `leaveBy` (`lib.js:393`) works from the phone's position as a straight-line walk ×1.3 at 80 m/min, plus 5 minutes. Stop alerts come at 60 and 15 minutes (`apps/trip/alerts.py:25`) | No warning when the walk between two stops is longer than the gap (`apps/trip/checks.py` flags overlaps only). No T−3 or T−0 trip push. The two now/next functions are kept in step by hand |
| Cook session | Cook mode's stages are `gather` and `cook` (`CookMode.jsx:128`). Your place is kept for 6 hours in `superapp.cook.{id}`. Timers live in `superapp.timers.v1` (`shared/store/timers.js:20`) and are pushed by the server (`core/cook_timers.py`). Wake Lock is held in cook mode (`CookMode.jsx:46-72`) | `timerFor` reads only the first duration in a step (`CookMode.jsx:35`). "Serve" writes nothing; the cook log is a separate manual button (`CookLog.jsx`). There is no "start by" time |
| Home hero | `hero()` (`server/home.py`) checks, in order: the trip's next stop, the first Now item, the day's night, meal and events by the clock (2027-01-01), then a trip up to 14 days out | It knows nothing about phases. A drop at T−15 loses to an ordinary trip stop |

Three ways of writing a duration exist side by side: "in 2 hr 5 min" (`home.py:154`, `Home.jsx:122`), "in 2 h 5 min" (`trip/lib.js:256`) and "2h 14m" (`Launchpad.jsx:37`). There is no shared `StatusPill` or `Countdown` component, although DESIGN §6 lists both.

This table is `main` as of Nov 6. Two open PRs change parts of it: #129 (push-event-fixes) moves the early push to T−15, sends `release-t2`, runs the push poll every minute instead of every five, and splits a saved event's status into `sold_out`, `cancelled` and `moved` (a `status` column on `saved_events`); #124 (section-polish) adds `StatusPill` with `{tone, icon, children}` and the tones `good`, `info`, `warning`, `critical` and `neutral`, and writes Booked in `info`. Both are merged (Nov 6), and §2.3 and §4 below now follow what they built.

## 1. The model

### The phase function

One function per object type, with the same signature on both sides:

```
phaseOf(kind, object, now, ctx) → {
  phase,          // id from the tables below, e.g. "leave-soon"
  since,          // instant the phase began, or null when it depends on a tap
  next_change,    // instant the clock alone will move it to another phase, or null
  facts,          // the computed values the card needs: leave_at, travel_min, slack_min, opens, …
  rank,           // its place in Home's hero order (§3), or null if it never leads
}
```

- **Pure.** It reads only its arguments. `now` is milliseconds on the client and an aware `datetime` on the server. It does no fetching, storage or formatting beyond `facts`.
- **The clock.** On the client `now` is `now()` from `web/src/shared/store/clock.js`, which is the device clock plus the server offset learned from `/api/events`. On the server it is `datetime.now(ZoneInfo(...))`. A card subscribes through `usePhase(kind, object)`. That reads `useNow({ every })` at 60 000 ms normally and at 1 000 ms while the phase's countdown is in its last hour. It also re-renders at `next_change`, so a phase never changes up to a minute late.
- **Wall times become instants in one place.** `instantAt(dateIso, "HH:MM", zone)` turns a stored wall time into an instant. Its zone is America/New_York for nights, drops and NYC events, and `trip.timezone` for trip stops (`apps/trip/plan.py:400`, `trip/lib.js:208`). Each side has one copy: `web/src/shared/phases/time.js` and `core/phases.py`. DST is handled here and nowhere else.
- **Taps are data, not clock.** Booked, Missed, "Notify is on", Rated, Served and "Watch for tickets" are stored on the object (or on the device, for a cook session), and the function reads them. A phase that waits on a tap has `next_change: null`.

### Where each copy lives

| Side | File | Callers |
| --- | --- | --- |
| Client | `web/src/shared/phases/<kind>.js` (`night`, `drop`, `event`, `trip`, `stop`, `cook`), `index.js` (`phaseOf`, `usePhase`), `present.js` (phase → card slots, §4), `leaveBy.js` (§5) | `PhaseCard`, `PhaseRow`, `Countdown`, Home's device-side hero override, Today's mode function |
| Server | `core/phases.py` (pure, framework-free, like `core/clock.py`) and `core/leave_by.py` | `server/home.py` `hero()`, `server/brief.py` `parts()`, `server/attention.py` (drops, trip deadlines), `core/phase_alarms.py` (pushes, below), `apps/trip/alerts.py` |

The cook session lives on the device only, apart from the timer pushes it already has. The server never computes `cook` phases. Home merges them in on the phone, the way `store/attention.js` merges in a finished cook timer.

### Keeping the two in step

`tests/phase_examples.json` holds every example, grouped by kind. `tests/test_phases.py` and `web/src/shared/phases/phases.test.js` both read it, which is how `tests/clock_examples.json` holds `core/clock.py` and `web/src/shared/time.js` to one answer (`tests/test_clock.py`, `time.test.js`). Each example gives a `now`, an object and the expected `phase`, `next_change`, pill word and tone, plus any `facts` asserted. The trip's `now_and_next` / `nowAndNext` pair moves onto this file. A change to either side that doesn't change both fails a suite.

```json
{
  "_why": "One phase per object, the same on the server (core/phases.py, tests/test_phases.py) and the phone (web/src/shared/phases, phases.test.js).",
  "night": [
    { "name": "booked, two days out",
      "now": "2026-11-19T12:00:00-05:00",
      "object": { "date": "2026-11-21", "status": "confirmed", "time": "20:00", "party": 2,
                  "cancel_by": "2026-11-20T20:00:00-05:00" },
      "expect": { "phase": "booked", "pill": "Booked", "tone": "info",
                  "next_change": "2026-11-20T14:00:00-05:00" } }
  ],
  "durations": [[134, "2h 14m", "in 2 hr 14 min"]]
}
```

`durations` settles the duration formats: "2h 14m" in a clock readout and "in 2 hr 14 min" in a sentence. That is Home's wording; the trip's "2 h 5 min" moves to it.

### Pushes at the minute, not the poll

`core/phase_alarms.py` arms one-shot timers at the push moments in §2. It works as `core/cook_timers.py` does: a `threading.Timer` per alarm, rows in a small SQLite file, `rearm()` at startup, and alarms more than `LATE_GRACE` (15 minutes) overdue dropped rather than sent. It re-arms an object's alarms whenever its data changes: a mirror change, a Date Night save, an alarm sync. The tag `"{kind}:{id}:{phase}"` makes each push send once. The existing 5-minute `push_due_alarms` poll stays as a safety net, and it sends only what the arm missed. This is what makes T−2 possible.

## 2. The object types

Each table lists the phases in order. **Enters** and **Leaves** are exact. **Card** is what the card shows in that phase, **Action** the one primary action, and **Countdown** the `Countdown` tier (§4). Times follow DESIGN §2 ("8:00pm"). The examples use Lilia on Sat Nov 21, 2026, a table at 8:00pm.

Shorthand: **T** is the start (the reservation, the event's start or doors, the stop's start, the drop's `opens`). **L** is the leave-by time from §5. **E** is the end.

### 2.1 Planned night (a reservation)

**Reads:** `date`, `status`, `time` (`reservation_time`), `surprise`, the restaurant, and the drop for this night if one is ahead. **New, on Planned nights:** `party`, `confirmation`, `cancel_by` (an instant), `rating` and `rated_at` (see Open questions). Zone America/New_York. E = T + 120 minutes, the same two hours the calendar hold uses (`routers/planned_nights.py:188-192`).

| Phase | Enters | Leaves | Pill | Card | Action | Countdown |
| --- | --- | --- | --- | --- | --- | --- |
| `waiting` | `planned`, no time, and its drop opens later | the drop opens → `to-book` | Planned · neutral | "Sat Nov 21 · Lilia", "Tables open Thu Nov 12, 10:00am" | Open the drop | to the drop's `opens` |
| `to-book` | `planned`, no time, and the drop has opened or the place has no release rule | a time is saved → `booked`; 9:00am the day before → `not-booked` | To book · info | "Open on Resy since Nov 12", and the last live check if there is one | Book on Resy (the link builder, with date and party filled). "Got it?" stays as a secondary action (`ConfirmForm`) | none |
| `not-booked` | as `to-book`, from 9:00am the day before | a time is saved → `booked`; the date ends → `lapsed` | Not booked · warning | "Tomorrow · nothing booked yet" | Check now (one live check, as today) | none |
| `booked` | `confirmed` with a time, up to midnight before the day | 6 hours before `cancel_by` → `cancel-by`; the day starts → `tonight` | Booked · info | "Sat Nov 21 · 8:00pm · 2", "Confirmation 48213", "Free to cancel until Fri 8:00pm" | Manage on Resy | day tier, to T |
| `cancel-by` | `cancel_by` − 6 h ≤ now < `cancel_by`, unless kept | "Still on" is tapped → `booked`; `cancel_by` passes → `booked` | Cancel by 8:00pm · warning | "Last moment to cancel or change without a fee" (the trip's wording, `apps/trip/reminders.py`) | Still on (recorded as `kept_at`). Manage on Resy is secondary | hour tier, to `cancel_by` |
| `tonight` | the day of the reservation, until L − 30 min (without an L, until T − 30 min, then straight to `leave-now`) | → `leave-soon` | Tonight · good | "8:00pm · Lilia · 2", "Leave by 7:25pm · 25 min walk" | Directions | hour tier, to T |
| `leave-soon` | L − 30 min ≤ now < L | → `leave-now` | Leave by 7:25pm · act | "Lilia · table at 8:00pm", "25 min walk" | Directions (the default app; the link builder's chooser on long-press) | ticking, to L |
| `leave-now` | L ≤ now < T | → `at-table` | Leave now · act. From L + 5 min it reads "Running late" · warning | "Table at 8:00pm · 25 min walk" | Directions | ticking, to T |
| `at-table` | T ≤ now < E | → `rate` | Now · neutral | "Lilia since 8:00pm" | Add a note (writes Notes) | none |
| `rate` | E until the end of the next day, unless rated | rated → `done`; the window ends → `done` | Rate it · info | "How was Lilia?" | Rate it | none |
| `done` | rated, or the rate window has passed | n/a | none (history) | Folds into history: "Sat Nov 21 · Lilia · 4 of 5" | none | none |
| `lapsed` | the date has passed with no time saved | n/a | Not booked · neutral | Folds into history | Remove | none |
| `cancelled` | status `cancelled` | n/a | Cancelled · neutral | Hidden from upcoming, as today (`planned_nights.py:58-59`) | none | none |

Without an L (no coordinates, see §5) there is no `leave-soon`. A surprise night keeps the "A surprise" name everywhere a widget shows it (`server/widgets.py:21-29`); its phase is unaffected.

**Home hero:** `cancel-by` ranks 5 (it is a Needs-you Now item in its last hour). `tonight` and `at-table` rank 7 with the label "Tonight". `leave-soon` and `leave-now` rank 3 with the pill word as the label.

**Pushes:** a `leave` push at L − 10 min is proposed: "Leave by 7:25pm for Lilia", with the body "25 min walk · table at 8:00pm". It ships switched off until the owner decides (Open questions 2). There is no push for `cancel-by` or `rate`. Both are cards in that morning's brief: "Cancel by 8:00pm: Lilia" and "How was Lilia last night?".

### 2.2 Release (a drop alarm)

**Reads:** the alarm from `plan_alarms` (the restaurant, `opens`, target nights, platform, `booking_url`), the latest live check, and the rule's verification date. **New:** `drop_outcomes(restaurant_id, opens, outcome, at)` in dining's SQLite, with outcome `booked`, `missed` or `notify`. The statuses are the ones in `date-night.md`, now with exact entry and exit rules.

| Phase | Enters | Leaves | Pill | Card | Action | Countdown |
| --- | --- | --- | --- | --- | --- | --- |
| `planned` | `opens` − now > 7 days | → `upcoming` | Planned · neutral | "Lilia · for Sat Nov 21 · 2 · 7:00–9:30pm", "Opens Thu Nov 12, 10:00am" | Add to Calendar (the .ics below; on this device it becomes Open in Resy once tapped) | day tier |
| `upcoming` | 15 min < `opens` − now ≤ 7 days | → `be-ready` | Upcoming · outline | as `planned`, plus any backup targets in the same minute | as `planned` | day, then hour, then ticking in the last hour |
| `be-ready` | `opens` − 15 min ≤ now < `opens` − 2 min | → `drop-mode` | Be ready · act | "Opens at 10:00am", the target summary, and backups | Open in Resy (a deep link with date and party filled) | ticking |
| `drop-mode` | `opens` − 2 min ≤ now < `opens` | → `live` | Be ready · act | With the app open this is Drop mode, full screen (`date-night.md`, "Drop mode") | Open in Resy | display-size ticking |
| `live` | `opens` ≤ now < `opens` + 10 min, or a live check after `opens` found slots, with no outcome yet | outcome → `booked` or `missed`; `opens` + 10 min with no outcome → `ask` | Live · act | "Opened at 10:00am", the slots from the last check | Open in Resy. Booked and Missed are secondary, as two large buttons in Drop mode | counting up: "+0:41" |
| `ask` | `opens` + 10 min ≤ now, no outcome, and the first target night is still ahead | outcome; or the night passes → closed | Got it? · neutral | "Did you get Lilia for Sat Nov 21?" | Booked (asks the time). Missed is secondary | none |
| `booked` | outcome `booked`, or the target night gets a reservation time (a Gmail confirmation in phase 4) | n/a | Booked · info | The drop card folds, and the night's card takes over (`booked`) | none | none |
| `missed` | outcome `missed` | "I turned on Notify" → `notify-on` | Missed · warning (amber, never red) | "Gone at 10:00:41am", then at most three next steps (`date-night.md`, "Missed flow") | Turn on Resy Notify (a link out) | none |
| `notify-on` | The owner says Notify is on | the target night passes | Notify on · info outline | "Watching for cancellations · Sat Nov 21, 7:00–9:30pm" | Check now | none |

**Rule check.** When the rule hasn't been verified for 60 days, or the last drop check failed, `planned` and `upcoming` show the pill "Check rule" (neutral, dashed). From `be-ready` on, the pill keeps its phase word and the card adds the note line "Rule last checked Aug 2".

**Home hero:** `be-ready`, `drop-mode` and `live` rank 1 and beat everything else, as Today's Release mode already does (`today.md`). `ask` ranks 5.

**Pushes and the calendar backup.** A web push from a Home Screen app can't be marked Time Sensitive, so it doesn't break through a Focus (from the owner's Nov 6 research; to confirm on the device). The calendar is the channel that can: Calendar can be allowed through Focus. So the release gets a stack of alarms across two channels:

| Channel | When | Copy | State today |
| --- | --- | --- | --- |
| Push `release-t15` | `opens` − 15 min, armed by `phase_alarms` | "Be ready: Lilia opens at 10:00am", with the body "For Sat Nov 21 · 2 · 7:00–9:30pm" | Fires at T−10 from a 5-minute poll, as "Books open in 10 min: Lilia". Fix both |
| Push `release-t2` | `opens` − 2 min | "Lilia opens in 2 min", with the body "Tap for Drop mode". `navigate` goes to Drop mode for this alarm | Never sent |
| Google Calendar event (`sync_alarms`) | popups at 30, 15, 5 and 1 min (Google allows up to five overrides) | "Books open: Lilia — for Sat Nov 21" (kept) | Popups at 10 and 0 |
| .ics per drop | VALARMs at −PT30M, −PT15M, −PT5M and −PT1M | Same summary. The description adds the Resy link | Missing. Added beside "Sync alarms" as "Add to Calendar", one file per drop or "Download .ics — N drops" |

The pushes stay at T−15 and T−2, within the notification budget (`PRODUCT.md`). The 30/15/5/1 stack lives in the calendar, where Focus can let it through. The `releases` pref still turns pushes off or down to T−2 only (`core/push.py:52`). Mac pushes keep `silent: false`.

### 2.3 Saved event (NYC Today)

**Reads:** `event_date`, `time`, `title`, `venue`, `address`, `url`, and `payload.tickets_sold_out`. **New, on `saved_events`:**
- `starts`: parsed from `time` by `twelve_hour` and then read as a clock time. "Doors 7:00pm" counts as the start.
- `ends`: null means `starts` + 180 min. An event with no clock time takes the whole date.
- `status`: as #129 stores it, `sold_out`, `cancelled` or `moved` (postponed and rescheduled both map to `moved`), or null for on sale. The phase tables below write these as on sale, sold out, cancelled and moved.
- `moved_from`: the earlier date, time and venue.
- `watch`, `have_tickets` and `checked_at`.

The margin for L is 15 min (doors and security).

| Phase | Enters | Leaves | Pill | Card | Action | Countdown |
| --- | --- | --- | --- | --- | --- | --- |
| `later` | the date is after tomorrow, `on-sale` | → `tomorrow` | Saved · neutral | "Sat Nov 21 · 8:00pm · Bowery Ballroom · $35" | Get tickets (when there's a url and no `have_tickets`), otherwise Add to calendar | day tier |
| `sold-out` | `sold-out`, no `have_tickets`, not watching | "Watch for tickets" → `watching` | Sold out · warning | "Sold out · seen Nov 6" | Watch for tickets | none |
| `watching` | `watch` and `sold-out` | the status goes back to `on-sale` → `back` | Watching · info | "Checked daily · last 9:00am" | Open listing | none |
| `back` | was watched, now `on-sale` | tickets bought or the event passes | Tickets back · good | "Tickets on sale again" | Get tickets | none |
| `cancelled` | `cancelled` | removed, or the date passes | Cancelled · critical | "Cancelled by the venue · seen Nov 6" | Remove | none |
| `moved` | `postponed` or `moved` | "Keep it" accepts the new date (the event takes it) | Moved · warning | "Now Sat Nov 28, 9:00pm (was Fri Nov 20, 8:00pm)" | Keep it | none |
| `tomorrow` | the date is tomorrow | midnight → `today` | Tomorrow · neutral | as `later` | as `later` | hour tier |
| `today` | the date is today and now < L − 30 min (T − 60 min without an L) | → `leave-soon` | Today · good | "8:00pm · Bowery Ballroom", "Leave by 7:20pm · about 25 min by transit" | Directions | hour tier |
| `leave-soon` | L − 30 min ≤ now < L | → `leave-now` | Leave by 7:20pm · act | as `today` | Directions | ticking, to L |
| `leave-now` | L ≤ now < T | → `on` | Leave now · act | "Starts 8:00pm" | Directions | ticking, to T |
| `on` | T ≤ now < E | → `past` | On now · neutral | "Until about 11:00pm" | Open listing | none |
| `past` | now ≥ E (an untimed event: once its date ends) | n/a | none | Leaves the saved strip the next day. The "was …" line stays for the rest of the day (`city/App.jsx`) | none | none |

`cancelled`, `moved`, `sold-out` and `back` override the date phases until handled. A cancelled event tonight is still `cancelled`.

**Re-check (new).** Once a day at 9:00am, the server asks each saved event's own source again (one request per event, never a broad search). It updates `status` and `checked_at`, and only for events in the next 30 days. This sits close to the owner's Nov 6 "NYC Today waits to be asked", so it is Open question 6.

**Home hero:** `leave-soon` and `leave-now` rank 3. `today` and `on` rank 7 with the label "Today", as now (`home.py`). `cancelled` and `moved` today are Needs-you Now items (rank 5), and on later days they are Today items. **Pushes:** none of their own. A change goes to Needs-you and the next brief ("Cancelled: Japanese Breakfast at Brooklyn Steel"). A leave push would be the same proposed `leave` kind as nights.

### 2.4 Trip, day and stop

**The trip** builds on `trip_phase()` (`server/home.py:78`: none, upcoming, active or past) and `countdown()` (`trip/lib.js:38`):

| Phase | Enters | Leaves | Pill | Card | Action | Push |
| --- | --- | --- | --- | --- | --- | --- |
| `upcoming` | more than 3 days before the first day | → `pack` | 12 days to go · neutral | "Mexico City · Oct 28 – Nov 6" | Open the trip | none |
| `pack` | from 3 days before to 2 days before | → `eve` | Get ready · info | "Ready offline: 2 of 4 done" (the offline pack checklist) | Get ready offline | **T−3** at 9:00am in the trip's zone: "Mexico City in 3 days", with the body "Ready offline: 2 of 4 done" (new; listed in `PRODUCT.md`, not built) |
| `eve` | the day before the first day (Trip mode starts, `trip.md`) | → `day` | Tomorrow · neutral | Tomorrow's first stop, with L if known | Open the trip | none |
| `day` | first day ≤ today ≤ last day | → `ended` | Day 3 of 10 · neutral | Today is the trip day (`navigation-and-objects.md`) | (stops lead) | **T−0** is the day's digest, already sent at 8:30am (`apps/trip/digest.py`, "Day N: …") |
| `ended` | after the last day | n/a | Ended Nov 6 · neutral | Folds | See the trip | none |

**A stop** reads `starts` and `ends` (minutes; `ends` may pass 1440), `date`, `places[0]` (lat and lon), `booking.status`, `optional` and `reservation` (`apps/trip/plan.py:291-344`), in `trip.timezone`. The margin is 5 min, as `leaveBy` uses today.

| Phase | Enters | Leaves | Pill | Card | Action | Countdown |
| --- | --- | --- | --- | --- | --- | --- |
| `later` | any stop that isn't `next`, `now` or `done` | → `next` | the booking word, as today (Booked, Book by Thu, Opens Fri, Waitlist) | A row: time, name, place, and the leg line | (the row opens the stop) | none |
| `next` | the stop `now_and_next` picks as next, now < L − 15 min (T − 30 min without an L) | → `leave-soon` | Next · neutral | The Now / Next card: "Contramar · 2:45pm", "Leave by 2:22pm · 18 min walk" | Go (the default app; the chooser on long-press) | hour tier |
| `leave-soon` | L − 15 min ≤ now < L | → `leave-now` | Leave by 2:22pm · act | as `next` | Go | ticking, to L |
| `leave-now` | L ≤ now < T | → `now` | Leave now · act. "Running late" · warning once slack < −5 min | "Table at 2:45pm · 18 min walk" | Go | ticking, to T |
| `now` | T ≤ now < `ends ?? starts + 60` | → `done` | Now · good | `_door()`'s facts: confirmation number, party, the name it's under (`apps/trip/alerts.py:34`), and "Then Museo Tamayo at 5:00pm" | Show booking when there's a confirmation, otherwise Directions to the next stop | none |
| `done` | after it ends | n/a | none | Folded into "3 done", as today | none | none |
| `off` | booking status in `OFF` (`cancelled`, `sold-out`, `apps/trip/booking.py:154`) | n/a | Cancelled / Sold out · neutral, struck through | Left out of now and next, as today | none | none |

**Tight connections** (new). For each pair of consecutive timed stops on a day that aren't `off`, A then B:
- gap = B.`starts` − A's end (`ends ?? starts + 60`).
- travel = the walk estimate between `A.places[0]` and `B.places[0]` (§5).

| Judgement | When | Shown |
| --- | --- | --- |
| clash | gap < 0 | The overlap line `apps/trip/checks.py` already writes. Critical |
| tight | 0 ≤ gap < travel + 5 | Leg line "Tight: 12 min between, 18 min walk". B's pill reads "Tight connection" (warning) while it is `later` or `next`. While A is `now`, A's card adds "Leave by 2:22pm to make Contramar" |
| far | travel > 35 min walk | Leg line "Too far to walk: see Transit or Uber" (the existing copy). Tight is then judged on the transit estimate |
| unknown | either stop lacks coordinates | Nothing. The app never guesses a connection |

**Home hero:** while the trip is active, the stop in `leave-soon` or `leave-now` ranks 3. Otherwise `next` or `now` ranks 4 with "Now" or "Next" and "Then …", as `hero()` does today. The trip in `upcoming`, `pack` or `eve` ranks 8, up to 14 days out, as today.

**Pushes:** "In an hour: Contramar" stays at T − 60 (`alerts.py`). The 15-minute alert becomes "Leave by 2:22pm: Contramar" at L − 5 min, with the body "18 min walk from Museo Soumaya · table at 2:45pm", when the server knows L from the previous stop's place. Otherwise it stays "In 15 minutes: Contramar" at T − 15. The server never knows where the phone is.

### 2.5 Cook session (Recipe Box)

**Reads:** tonight's planned meal (This Week: date, recipe, servings; `apps/kitchen/kitchen/notion_sync.py`), the recipe's `prep_time` and `cook_time` (`apps/kitchen/kitchen/db.py:58-59`), the device's cook place `superapp.cook.{id}` (`{step, factor, at}`, plus a new `stage`: gather, cook or served), and the timers in `superapp.timers.v1`. **New:** a "dinner at" preference, default 7:30pm (Open question 8). Start by = dinner at − (prep + cook) − 10 min.

| Phase | Enters | Leaves | Pill | Card | Action | Countdown |
| --- | --- | --- | --- | --- | --- | --- |
| `planned` | a meal is on today's This Week, now < start by − 30 min, and no session | → `start-soon` | Tonight · neutral | "Lemon chicken · serves 4 · 1 hr 10 min", "Start by 6:10pm to eat at 7:30pm" | Cook this | none |
| `start-soon` | start by − 30 min ≤ now, no session | a session starts → `gathering` | Start by 6:10pm · act. From the start-by time it reads "Start now" | as `planned` | Cook this | ticking, to start by |
| `gathering` | stage `gather` | "Start cooking" → `cooking` | Gathering · neutral | "5 of 12 ready", the checklist | Start cooking | none |
| `cooking` | stage `cook`, no timer running or finished | a timer starts → `timing`; Serve → `served` | Step 3 of 8 · neutral | The step at `--text-step`, with its tinted ingredient chips | Next (Serve on the last step) | none |
| `timing` | at least one timer is running | the first one ends → `time-up` | Timer · info | The step, plus the soonest timer: "Bread crust · 4:12" | Next | ticking, on the timer chip in the tray |
| `time-up` | a timer reached 0 and hasn't been dismissed | Done → `cooking` or `timing` | Time · critical | "Bread crust is done" | Done (+1 min is secondary) | none |
| `served` | Serve was tapped, until 11:59pm | logged → closed | Log it · info | "How did it go?" | Log this cook (the existing `CookLog`, which already has a rating) | none |

**Wake lock:** requested on entering `gathering` and held through `time-up`. It is released on `served` or on leaving cook mode, and taken again on `visibilitychange`, as `useWakeLock` already does (`CookMode.jsx:46-72`). The header keeps "Screen on".

**Timers from step text:** every duration in a step becomes a chip, not only the first (`timerFor`, `CookMode.jsx:35`, takes one today). A range takes the longer end ("5–7 minutes" → 7, per `recipe-box.md`). Each is named by `timerName` (`kitchen/utils.js:116`).

**Home hero (device only):** `time-up` ranks 2, `timing` ranks 6, and `planned` and `start-soon` rank 7 ("Tonight", as `hero()` words a meal today). **Pushes:** only the timer push that exists today ("Timer done", `core/cook_timers.py:62`). There is no start-by push (Open question 8).

## 3. Home's hero, by phase

`hero()` keeps its shape (`kind`, `label`, `title`, `time`, `detail`, `href`, `then`, `starts_at`) and gains `phase`, `rank` and `phase_until` (that phase's `next_change`). It picks the lowest rank, and the earliest `next_change` within a rank. This replaces the fixed order in `server/home.py:333-405`. The one deliberate change: a release about to open now beats a trip stop.

| Rank | Phases | Label | Countdown on the hero |
| --- | --- | --- | --- |
| 1 | drop `be-ready`, `drop-mode`, `live` | Be ready / Live | ticking, to `opens` |
| 2 | cook `time-up` (device) | Time | none |
| 3 | `leave-soon` and `leave-now` of a night, event or stop | Leave by 7:25pm / Leave now | ticking, to L or T |
| 4 | stop `now` and `next` during an active trip | Now / Next, then "Then …" | "in 40 min" (`untilStart`, as today) |
| 5 | other Needs-you Now items (night `cancel-by` in its last hour, a drop's `ask`, event `cancelled` or `moved` today) | Needs you | none |
| 6 | cook `timing` (device) | Timer | the soonest timer |
| 7 | night `tonight` and `at-table`; meal `planned` and `start-soon`; event `today` and `on` | Tonight / Today | hour tier |
| 8 | trip `upcoming`, `pack` and `eve`, up to 14 days out | Coming up | none |
| none | anything else | the quiet "Nothing planned" card | none |

The phone asks `/api/home` again at `phase_until` as well as every minute (`REFRESH_MS`, `Home.jsx:100`). It lays device-only phases (cook) over the server's hero when their rank is lower. `rate` and `served` never take the hero: they aren't up next. The desktop live-state pill (DESIGN §5) shows the rank 1–4 and 6 hero. Today's Release mode is "a drop phase of `upcoming` with `opens` within 60 minutes, or rank 1".

## 4. Shared interface

### `PhaseCard` and `PhaseRow`

Both are the object card and row made phase-aware. Under CLAUDE.md rule 1 they are built shared first, in `web/src/shared/PhaseCard.jsx`, and every section uses them. `present(kind, phaseResult, object)` in `phases/present.js` returns the slots, and is pure and tested by the same examples:

```
{ pill: {word, tone, dashed?}, title, facts: [≤ 3 strings], note?: string,
  countdown?: {to, tier, label, announce: [seconds]},
  action: {label, href | intent}, more: [{label, href | intent}] }
```

Rules:
- **Exactly one primary action**, `.btn-primary`, 44px on the phone. Everything else goes in `more` (a Base UI Menu), which is also the tap alternative for the swipe actions.
- **At most three facts and one note.** Facts are fact first ("8:00pm · Lilia · 2"). A section chooses which object fields feed `present`. It never restyles the card.
- **The facts change with the phase.** Facts from an earlier phase aren't kept "just in case". A booked night shows no drop countdown. A night at the table shows no confirmation number.
- `PhaseRow` has the same slots in one line: the drops' `--row-h-lg` (64px) row, with the pill on the left, title and first fact in the middle, and the countdown over the clock time on the right.
- Each kind and phase gets an entry on `/__states` (rule 10), built from `phase_examples.json`, so the gallery is the examples.

### `StatusPill`

`web/src/shared/StatusPill.jsx` exists since #124, with props `{tone, icon?, children}` (the word is the children) and the tones `good`, `info`, `warning`, `critical` and `neutral`. The word is always there, so status is never color alone. Phases need three additions to it, each a new prop rather than a new component: `dashed` (a rule not yet checked), an `outline` tone, and `act`. Tones stay a closed set taken from the fixed status scales (`web/src/shared/tokens.css`), never from a section's palette:

| Tone | Color | Used by |
| --- | --- | --- |
| `neutral` | `--ink-dim` on step 3 | Planned, Saved, Tomorrow, Now (at the table), Got it?, Gathering, Step 3 of 8, Cancelled (struck) |
| `outline` | neutral, with a step 7 border | Upcoming |
| `info` | `--info` | Booked and Planned (as #124 writes them), To book, Rate it, Log it, Watching, Get ready, Timer |
| `info` outline | `--info` border | Notify on |
| `good` | `--positive` | Free (availability), Tonight, Today, Now (trip stop), Tickets back |
| `warning` | `--warning` | Not booked, Cancel by 8:00pm, Missed, Running late, Sold out, Moved, Tight connection |
| `critical` | `--critical` | Cancelled (event), Time |
| `act` | the section accent, step 9, solid, with on-fill ink | only the phases that want a move this minute: Be ready, Live, Leave by 7:25pm, Leave now, Start by 6:10pm |

Words are at most 18 characters and in sentence case. A word that carries a time uses DESIGN §2's format. `act` is the one place a section accent stands for a status, as `date-night.md` asks for Be ready and Live. No other status uses an accent. (Money's accent is teal since #123, so it is no longer the same green as "good".)

### `Countdown`

`web/src/shared/Countdown.jsx`, as DESIGN §6 describes it. It replaces `formatCountdown` (`Launchpad.jsx:37`) and `untilStart` (`Home.jsx:122`) once their screens move onto it.

| Tier | When | Reads |
| --- | --- | --- |
| day | more than 24 h | "Thu 10:00am · 1d 14h" |
| hour | 1–24 h | "10:00am · 2h 14m" |
| ticking | the last hour | "14:32", with "10:00am" beneath |
| up | after T (Live only) | "+0:41" |

The time is in DESIGN §2's format, which supersedes the "Fri 10:00 ET" in DESIGN §6 and `date-night.md`. It is set in Geist Mono with `tabular-nums`. Outside New York it adds the zone: "10:00am ET · 9:00am CDMX". Counts are measured in instants, so the day before a DST change is 23 or 25 hours (examples cover it).

### Motion when a phase changes

- Only while visible, and only when the clock or someone else's change (a sync, a Gmail confirmation) moved the phase. A phase that changed while the page was hidden renders in its new state with no animation, and so does one changed by a keyboard action (CLAUDE.md rule 5).
- The card's slots are keyed by phase. The outgoing content goes from opacity 1 to 0 over `--dur-fast`. The incoming content goes from opacity 0 and `translateY(4px)` to 1 and 0 over `--dur-base` with `--ease-out`. The pill's word does the same. Height changes in one step: no layout animation, transform and opacity only.
- One rare moment: Booked by your own tap scales the pill from 0.92 to 1 over `--dur-sheet` with `--ease-spring`.
- Reduced motion: a short opacity fade only (`--dur-fast`). No translate and no scale.

### Accessibility

- `Countdown` is `role="timer"` with `aria-live="off"`, so it never speaks on its own.
- One shared polite live region (`role="status"`, in the shell) speaks only at thresholds, once each per object:

| Kind | Spoken at | Example |
| --- | --- | --- |
| drop | T − 15 min, T − 2 min, T | "Lilia opens in 2 minutes" |
| night, event, stop | L − 5 min, L | "Leave now for Lilia" |
| cook timer | 1 min left, 0 | "Bread crust is done" |
| any | a phase change on the object in view, not caused by you | "Lilia: booked" |

- The pill word is visible text, not an `aria-label`. A phase change never moves focus. If the focused primary action is replaced, focus goes to the card's heading.

## 5. Leave by, one computation

`leaveBy({arrive_at, dest, origin, margin_min, now})` lives in `web/src/shared/phases/leaveBy.js` and `core/leave_by.py`, and is held to the `leave_by` group in `phase_examples.json`. It returns `{leave_at, travel_min, mode, source, slack_min}`, or null. It replaces the trip's `leaveBy` (`trip/lib.js:393`), whose results become examples so the trip's behavior doesn't change.

| Input | Night | Event | Trip stop |
| --- | --- | --- | --- |
| `arrive_at` | date + reservation time | `starts` (doors if given) | `starts` in the trip's zone |
| `dest` | the restaurant's lat and lon: **don't exist** (Restaurants have neighborhood and borough only, `apps/dining/app/models.py:103-140`) | from the event's `address`: **no coordinates** today | `places[0]`: **exists** (`plan.py:40-51`) |
| `margin_min` | 10 (a table is held for about 15) | 15 (doors and security) | 5 (as today) |

**Origin**, in order:
1. The phone's position, read from a tap ("When should I leave?", as the trip does today) and no more than 5 minutes old. Never watched in the background.
2. On a trip, the previous stop's place. This is also how the server knows L for pushes.
3. In New York, home: a fixed point (new, Open question 5).
4. Otherwise there is no L, and the card shows Directions alone.

**Travel time:**

| Source | Exists | Used when | Words |
| --- | --- | --- | --- |
| Walk estimate: haversine × 1.3 at 80 m/min (`distanceM` and `walkMinutes`, `trip/lib.js:905-915`; `apps/trip/nearby.py:32-33,57`, the same constants) | yes | walk ≤ 35 min | "25 min walk" |
| Transit estimate: 10 + 3 × km minutes | no, add it | walk > 35 min, no routing | "about 31 min by transit" ("about" because it's an estimate) |
| Routing (Google Routes `computeRoutes`, transit, on the server, cached per origin within 100 m, destination and 15-minute departure slot, at most one call per object per day) | no; a paid integration | only if the owner approves it (Open question 4) | "31 min by subway" |
| Notion's "Walk (min)" on a trip place (`plan.py:134-135`) | yes | a trip stop with no fix and no previous stop | "≈18 min walk" |

`leave_at` = `arrive_at` − `travel_min` − `margin_min`, and `slack_min` = `leave_at` − now. Without a `dest` or an `origin` it returns null. It never guesses: the phases fall back to fixed offsets from T (above) and the card shows no "Leave by" line.

**What has to be added for Date Night and NYC:** coordinates for restaurants and saved events. The cheapest route is to geocode an address once when a place is saved, keep the result app-side, and never write it to Notion unless the owner chooses to. `core/geo_nyc.py` resolves neighborhoods, not points, so it can't do this.

## 6. Rollout

1. **Foundations with the drop** (first). Build `phase_examples.json` with both test suites, `core/phases.py`, `web/src/shared/phases/`, `StatusPill`, `Countdown`, `PhaseCard` and `PhaseRow`, and `core/phase_alarms.py`. The drop goes first because the cost of being late is highest (a missed table can't be rebooked), its phases are already specified in `date-night.md`, it uses every piece (pill, ticking countdown, thresholds, exact-time pushes), and it fixes two real bugs: T−10 sent as T−15, and T−2 never sent. It also adds the 30/15/5/1 calendar stack and the .ics.
2. **Trip stop.** It already has a mirrored now/next and a leave-by, so moving them onto the shared examples proves the mechanism on code that works. It adds tight connections and the T−3 push. Land it before the next trip is booked.
3. **Planned night.** It needs the owner's answer on the new Notion fields (Open question 3), and the restaurant coordinates for L.
4. **Cook session.** Device-only and quick. Start by, all timers per step, served → Log it.
5. **Saved event.** It needs the status split in `city.py` and a decision on the daily re-check.
6. **Home hero re-rank** lands with step 1 for drops, and gains each kind as it ships.

Each step is its own branch and PR, with screenshots of every phase from `/__states`.

## Out of scope

Booking anything (each "Book" links out, as ever). Watching location in the background. A published ICS feed (`PRODUCT.md`; the drop .ics is a download). Predicting phases with a model: phases come from rules, never from the model, as Today's modes do. Flights (none are stored; a flight would be a stop of kind flight).

## Open questions for the owner

1. **Alarm stack:** the calendar gets 30/15/5/1 and pushes stay at T−15 and T−2, inside the budget. Or do you want pushes at all four?
2. **A leave-by push** for nights and events at L − 10 is a new kind of urgent push, outside today's budget. On, off, or nights only?
3. **New Planned nights fields** in Notion: Party, Confirmation, Cancel by, Rating. Are they yours or app-owned? And is the rating 1–5, or "Go back / Once was enough / Skip it"?
4. **Transit times:** keep the rough estimate ("about 31 min by transit"), or pay for Google Routes, cached and at most once per object a day?
5. **Home for leave-by in New York:** may the app keep a fixed home point (a setting, never sent anywhere), and use the phone's position only when you tap?
6. **Re-checking saved events** once a day at 9:00am (one request per saved event, not a search). Is that within "NYC Today waits to be asked"?
7. **Hero order:** a release in its last 15 minutes beats the trip's next stop. Agree?
8. **Cook "start by":** is 7:30pm the right default dinner time, and should start by ever push (it doesn't in this spec)?
9. **Margins:** 10 min for a table, 15 for an event, 5 for a trip stop?
10. **Restaurant coordinates:** geocode once on save and keep them app-side only, or add Address and coordinates to Restaurants in Notion?

## Acceptance criteria

- [ ] `tests/phase_examples.json` exists. `tests/test_phases.py` and `web/src/shared/phases/phases.test.js` both read it and pass, and a deliberately broken phase on one side fails its suite.
- [ ] Every phase in §2 has at least one example, with its pill word, tone and `next_change`. The trip's `now_and_next` and `nowAndNext` run from the file.
- [ ] Phase functions are pure: no fetch, storage or `Date.now()` inside them (a lint rule or test greps for it). The client reads time only through `useNow`/`now()`.
- [ ] `release-t15` fires at T−15 and `release-t2` at T−2, each within 5 seconds, from `phase_alarms`. They are re-armed after a restart, skipped beyond `LATE_GRACE`, and sent once per tag.
- [ ] The Google alarm event carries popups at 30, 15, 5 and 1 minutes. The drop .ics carries four VALARMs and imports into Apple Calendar (device check: the alarms ring under a Focus that allows Calendar).
- [ ] `hero()` ranks by §3, with a test per rank and per tie. The phone re-asks at `phase_until`.
- [ ] `StatusPill` has no color-only state (axe, plus a test that every tone renders its word). Each tone passes contrast in both themes.
- [ ] `Countdown` renders each tier with a frozen clock, including a non-New York device zone and the day before a DST change.
- [ ] Live-region announcements fire only at the thresholds in §4, once each (a test with a fake clock that steps through an hour).
- [ ] Phase-change motion uses only opacity and transform. Under reduced motion it is opacity only. Nothing animates after a return from the background or after a keyboard action.
- [ ] Every PhaseCard has exactly one primary action, at least 44px on the phone (`routes.spec.js`).
- [ ] `/__states` shows each kind in each phase, built from the examples.
- [ ] Tight connections: a pair 12 min apart with an 18 min walk shows "Tight"; a pair with an unknown place shows nothing.

## Test plan

Examples that go in `phase_examples.json` (all America/New_York unless noted). Each row is one entry.

**Drop** (Lilia, `opens` Thu Nov 12, 2026, 10:00am, for Sat Nov 21):

| now | Taps | Phase | Pill | `next_change` |
| --- | --- | --- | --- | --- |
| Nov 4, 9:00am | none | `planned` | Planned | Nov 5, 10:00am |
| Nov 12, 9:44:59am | none | `upcoming` | Upcoming | 9:45:00am |
| Nov 12, 9:45:00am | none | `be-ready` | Be ready | 9:58:00am |
| Nov 12, 9:59:30am | none | `drop-mode` | Be ready | 10:00:00am |
| Nov 12, 10:04am | none | `live` | Live | 10:10am |
| Nov 12, 10:12am | none | `ask` | Got it? | null |
| Nov 12, 10:12am | missed | `missed` | Missed | null |
| Nov 12, 10:12am | missed, notify | `notify-on` | Notify on | Nov 22, 12:00am |
| Mar 13, 2027, 10:00am, `opens` Mar 14, 10:00am (DST starts) | none | `upcoming` | Upcoming | Mar 14, 9:45am; the hour tier reads "10:00am · 23h 0m" |
| Nov 4, rule verified Aug 2 | none | `planned` | Check rule (dashed) | Nov 5, 10:00am |

**Planned night** (Sat Nov 21, 8:00pm, party 2, `cancel_by` Fri Nov 20, 8:00pm, L 7:25pm from a 25 min walk and the 10 min margin):

| now | Data | Phase | Pill | `next_change` |
| --- | --- | --- | --- | --- |
| Nov 10, noon | `planned`, no time, drop Nov 12 | `waiting` | Planned | Nov 12, 10:00am |
| Nov 13, noon | `planned`, no time | `to-book` | To book | Nov 20, 9:00am |
| Nov 20, 9:00am | `planned`, no time | `not-booked` | Not booked | Nov 22, 12:00am |
| Nov 19, noon | `confirmed`, 20:00 | `booked` | Booked | Nov 20, 2:00pm |
| Nov 20, 3:00pm | as above | `cancel-by` | Cancel by 8:00pm | Nov 20, 8:00pm |
| Nov 21, 3:00pm | as above | `tonight` | Tonight | 6:55pm |
| Nov 21, 7:00pm | as above | `leave-soon` | Leave by 7:25pm | 7:25pm |
| Nov 21, 7:31pm | as above | `leave-now` | Running late | 8:00pm |
| Nov 21, 10:01pm | as above | `rate` | Rate it | Nov 23, 12:00am |
| Nov 21, 3:00pm | no coordinates | `tonight` | Tonight | 7:30pm (T − 30, no L) |

**Saved event** (Fri Nov 20, "Doors 7:00pm", Brooklyn Steel):

| now | Data | Phase | Pill |
| --- | --- | --- | --- |
| Nov 10 | `on-sale` | `later` | Saved |
| Nov 10 | `sold-out` | `sold-out` | Sold out |
| Nov 10 | `sold-out`, watch | `watching` | Watching |
| Nov 12 | was watched, now `on-sale` | `back` | Tickets back |
| Nov 20, 5:00pm | `cancelled` | `cancelled` | Cancelled |
| Nov 20, 6:20pm | `on-sale`, L 6:20pm | `leave-now` | Leave now |
| Nov 20, 9:00pm | `on-sale` | `on` | On now |
| Nov 20, `time` "" | untimed | `today` all day, then `past` at Nov 21, 12:00am | Today |

**Trip stop** (America/Mexico_City, Contramar at 2:45pm, previous stop Museo Soumaya ending 2:15pm, an 18 min walk):

| now | Phase | Pill | Also |
| --- | --- | --- | --- |
| 1:30pm | `next` | Next | L 2:22pm (from the previous place); `next_change` 2:07pm |
| 2:10pm | `leave-soon` | Leave by 2:22pm | previous ends 2:15pm: a 30 min gap covers 18 + 5, so not tight |
| 1:30pm, previous ends 2:35pm | `next` | Tight connection | a 10 min gap is less than 18 + 5 |
| 2:50pm | `now` | Now | "Then Museo Tamayo at 5:00pm" |
| any, booking `cancelled` | `off` | Cancelled | left out of now and next |
| Oct 25 (trip Oct 28 – Nov 6) | trip `pack` | Get ready | T−3 push due 9:00am |

**Cook** (Lemon chicken, prep 20 + cook 50, dinner at 7:30pm, so start by 6:10pm):

| now | Device state | Phase | Pill |
| --- | --- | --- | --- |
| 4:00pm | none | `planned` | Tonight |
| 5:45pm | none | `start-soon` | Start by 6:10pm |
| 6:15pm | none | `start-soon` | Start now |
| 6:30pm | stage `cook`, step 3 | `cooking` | Step 3 of 8 |
| 6:40pm | a timer ends 6:52pm | `timing` | Timer |
| 6:52pm | that timer at 0 | `time-up` | Time |
| 7:40pm | served | `served` | Log it |

**Leave by:**

| Origin → dest | Distance | Margin | arrive_at | Expected |
| --- | --- | --- | --- | --- |
| phone fix 4 min old → Lilia | 1.4 km | 10 | 8:00pm | 23 min walk, leave 7:27pm |
| phone fix 6 min old | n/a | n/a | n/a | the fix is too old: home origin, or null |
| home → Brooklyn Steel | 7 km | 15 | 7:00pm | walk 114 min > 35, transit about 31 min, leave 6:14pm |
| previous stop → Contramar | 1.1 km | 5 | 2:45pm | 18 min walk, leave 2:22pm |
| no dest coordinates | n/a | n/a | n/a | null |

Run with `bash scripts/check-all.sh`. Each phase from `/__states` gets a screenshot at 430 and 1860, with countdowns masked. A device check on the iPhone covers the T−15 and T−2 pushes with the phone locked, the calendar alarms under a Focus, and Wake Lock through a 20-minute timer.
