# Built to show

To impress in a minute: three rehearsed moments, a demo copy with no real data, and a case-study page with a build log.

## Demo copy

- A separate deployment on its own hostname (for example `demo.`) with no Notion credentials or model keys for personal data. Access can be open or a simple shared link.
- Built on the demo seed started in phase 1.7 and extended screen by screen in phase 3. Seeded with a believable fictional person generated from scratch (never masked real records): a few restaurants with release rules, one drop ten seconds away on load, one sold-out night, one booked night, a recipe mid-cook with a running timer, an overdue shopping list, a small NYC events snapshot, a trip with two days, a short career record for a fictional person.
- A `/reset` link restores the seed before each showing.
- The same seed data is the fixture for Playwright screenshots, so the demo is always tested.
- In the real app, never screen-share private data; if unavoidable, redact with solid blocks, not blur.

## Three signature moments

1. **The drop.** Action button (via the Shortcut) or the next-drop card opens Drop mode; the seeded drop counts down 0:10 → Live; tap Booked 7:30; the row turns Booked. Daily use does the same with real releases.
2. **Phone to big screen.** "Send to big screen" on any object or canonical view (a Date Night night, a trip day) posts its URL to the server; the Mac Mini's Dock app, already open, animates the same object in within a second (server-sent event plus a view transition). Built as a server relay, not Handoff.
3. **AI doing real work, visibly.** Paste a job description; Tailor streams a résumé where every line links to its source record, changes show as accept/reject diffs, and Held back lists what isn't supported. The demo copy uses the fictional person's records.

## The 60-second demo

| Time | You do | They see |
| --- | --- | --- |
| 0–8 s | Open Today on the phone | This morning's brief, ending on purpose, and the table won last week |
| 8–20 s | Press the Action button | A seeded drop counts down from 0:10 to Live; you tap Booked 7:30 |
| 20–35 s | Tap Send to big screen | The same night (`/date-night/nights/2026-11-22`) appears on the Mac in the month view |
| 35–50 s | Paste a job description in Career | A tailored résumé streams in, every line linked to its source |
| 50–60 s | Return to Today | "One person, built with Claude Code; here's the build log" |

Rehearse it out loud, start to finish, on the real devices. Keep a recorded version as backup (Screen Studio records iPhone Mirroring with a device frame and masks; export 16:9 and 9:16).

## Case-study page

- Why I built it, first person, home-cooked-app framing.
- Six section tiles, each a 5–8 second silent loop of the real interface.
- One architecture diagram (phone and Mac, Cloudflare Access, Unraid server, SQLite mirror, Notion, models, event sources).
- A metrics strip with honest numbers from `/vitals`, `usage` and Date Night history (tables booked against releases attempted, sources read per day, p75 load time).
- What I'd do differently; links to the demo and the video.

## Presenting

Share one browser tab, not the screen; Do Not Disturb on; Display text size Large on the 4K laptop; show the phone through iPhone Mirroring beside the tab.

## Acceptance criteria

- [ ] The demo deployment has no access to personal data (no Notion token, no personal model keys) and refuses to start if one is configured.
- [ ] `/reset` restores the seed; the seeded drop is always ten seconds out after a reset.
- [ ] Send to big screen shows the object on another open device within a second on the LAN.
- [ ] The 60-second script runs end to end in a Playwright test against the demo copy (minus the Action button).
