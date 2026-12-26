# Needs you: attention, alerts and connection state

One attention model fed by every section, so nothing urgent hides in a corner.

## Levels

| Level | Examples | Where it shows |
| --- | --- | --- |
| Now | A table releases in 10 minutes; a check-in closes; a cook timer ends | Push (urgent), banner at the top of any screen, app badge, Now strip on Today |
| Today | A dinner to confirm; a shopping list for tonight's recipe; a sync conflict on something you're using today | Top of Today (as brief cards), bell count |
| FYI | A sync failed and retried; a restaurant link broke; an unfiled booking email | Bell only, batched |

- The bell is part of the frame: in the top bar on every screen, phone and desktop (never in the dock). It opens the inbox; each item has one action (Book, Confirm, Retry, File) and clears itself when resolved.
- The home-screen and Dock badge count **Now** items only.
- Conflicts from sync (see `docs/ARCHITECTURE.md`) appear as Today or FYI items showing both values with "Keep mine" and "Keep Notion".

## Push budget

One routine push a day (the brief); urgent pushes only for releases (T−15, T−2), cook-timer ends and trip days (T−3, T−0); everything else batched. Every push is one tap to the right screen (no action buttons on iOS). Mac release pushes set `silent: false`. Settings for each push type are inside the app.

Needs you, pushed (roadmap X4, approved 2026-11-07; `server/needs_push.py`): a new Money or Notion-sync item in the bell reaches each phone once. Today and Now items go at once; FYI items are batched into one push in the first run each morning. Quiet hours (per phone, default 10pm–8am) hold them for morning; a dismissed item is never sent. Lock-screen words name the kind only ("A charge went up", "Card payment due Friday"), never a shop, payee, account or amount. Trip, release and failing-job items are not repeated here: they have their own pushes. Each group (Bills, Charges, Subscriptions, Spending pace, Bank connections, Notion sync) is a switch in Display › Alerts.

## Connection and session state

- Served from the local copy: a quiet "Updated 2 h ago" line on that screen.
- Offline: a plain-language toast when the connection drops and when it returns ("You're offline. Changes won't save until you're back."; nothing is queued, so it no longer promises that they will). No modal, no repeats.
- Pending writes show a pending mark until synced.
- Live checks (Date Night) say plainly when they can't run, never showing stale availability as current.
- Session expired (401): a "Sign in again" banner that navigates to the network.

## Acceptance criteria

- [ ] Every section's alerts flow through one attention store with a level; no section renders its own alert UI.
- [ ] The badge equals the number of open Now items (unit test plus a device check).
- [ ] Toasts and banners use `role="status"`; none are modal.
- [ ] With the network disabled, every read screen renders with an "Updated …" line; writes queue with pending marks and sync on reconnect, foreground or launch.
- [ ] A 401 from any API call shows the banner once and never loops.
