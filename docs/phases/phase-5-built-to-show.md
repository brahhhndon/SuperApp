# Phase 5: Built to show

Goal: a demo anyone can see without private data, three moments that land, and the story of how it was built. Spec: `docs/specs/showcase.md`.

## 5.1 Demo copy

- Separate deployment on its own hostname; refuses to start if a Notion token or personal model key is configured.
- Fictional seed (generated, never masked real data) covering every section and status, with the drop ten seconds out after `/reset`.
- The seed is also the Playwright fixture.

## 5.2 Send to big screen

- "Send to big screen" on every object; server relay over SSE; the receiving device animates the object in with a view transition.
- Accept: under a second on the LAN between the phone and the Mac Dock app.

## 5.3 Vitals and metrics

- `/vitals` screen polished: p75 per route and device, plus honest product numbers (tables booked against releases attempted, sources read per day).

## 5.4 Case study and build log

- A case-study page (inside the demo copy or as its own artifact): why, six section loops, architecture diagram, metrics strip, the build log from `docs/build-log.md`, what I'd do differently, links.
- Accept: the owner reviews the copy; every number comes from logged data.

## 5.5 Video and rehearsal

- 60-second hero cut (Screen Studio: iPhone Mirroring plus the Mac), 16:9 and 9:16, masks on anything real; one loop per signature moment.
- The 60-second script as a Playwright test against the demo copy.
- Accept: rehearsed out loud on the real devices; backup video ready.
