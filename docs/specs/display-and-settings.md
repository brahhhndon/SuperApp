# Display menu and settings

**As built** (`web/src/shared/DisplayMenu.jsx`): Text size, Spacing, Page width, Single-key shortcuts, Alerts on this device, Gmail, Section colors and Speed. Theme is its own button in the top bar (in More on a phone). Spacing starts Roomy everywhere. The brief's time is on `/schedules` (07:30), evening starts at 17:30 for everyone, and the alert choices are Morning brief, Trip days, Table releases, Cook timers, New shows, Needs you and quiet hours. While no phone has alerts on, Today says so on the owner's phone, with the button (`AlertsOff.jsx`). The table below is the original plan.

All settings live in one Display menu in the top bar (phone and desktop). They're stored per device in local storage (wrapped in try/catch, with defaults when unavailable), except push preferences, which the server needs and stores per subscription. No other settings screens.

| Setting | Options | Default | Notes |
| --- | --- | --- | --- |
| Theme | Auto, Light, Dark | Auto | High contrast applies automatically under `prefers-contrast: more`; not an option here |
| Text size | Phone: Follow iPhone (only option shown). Mac and laptop: Small, Normal, Large | Follow iPhone / Normal | Follow iPhone uses the iOS text-size setting; on the phone it replaces the manual sizes rather than multiplying with them |
| Density | Roomy, Compact | Roomy on the phone, Compact on desktop | Reads the spacing ladder |
| Page width | Standard, Wide | Standard | Wide lets boards use the XL width; prose stays capped at ~70ch |
| Single-key shortcuts | On, Off | On | WCAG 2.1.4; when off only Cmd/Ctrl shortcuts work |
| Morning brief time | Time picker | 07:00 | Drives the brief push and "Brief at {briefTime}" |
| Evening starts | Time picker | 17:30 | Today's Evening mode |
| Push: brief | On, Off | On | One a day |
| Push: releases | T−15 and T−2, T−2 only, Off | T−15 and T−2 | Calendar backup event is separate (on by default, phase 4) |
| Push: cook timers | On, Off | On | |
| Push: trip days | On, Off | On | T−3 and T−0 |
| Send test push | Button | | Confirms the device receives pushes |

Out of scope: per-device dock customization, a Present layout.

## Acceptance criteria

- [ ] Every setting applies instantly without a reload and survives a relaunch on the same device.
- [ ] With storage unavailable (private mode, cleared data) the app renders with defaults and no errors.
- [ ] Push preferences round-trip through the server and are respected by the scheduler.
- [ ] Text size: on the phone, changing the iOS text size changes the app's type; on the Mac, Small/Normal/Large changes it; the 11px floor holds in both.
