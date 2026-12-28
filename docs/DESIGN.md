# SuperApp: design system

Keep the identity (dark-first, tonal, one accent per section) and make it precise: every palette generated from a few inputs in OKLCH, a calm and solid frame, vividness and motion spent only on status, selection and rare moments. Sources for every rule are in `docs/research/uiux-plan.md` (sections "Design language", "Quality bar", "Native feel checklist").

## 1. Color

### Generator

Each section is one OKLCH hue. A script (`web/scripts/palette.mjs`) generates, for each section × theme (dark, light, and a high-contrast variant kept available but not shipped in the Display menu), a 12-step scale plus alpha variants, and writes `web/src/shared/palette.css`. Nothing else hand-picks colors.

Starting hues, from today's accents:

| Section | Today's light accent | OKLCH hue |
| --- | --- | --- |
| Date Night | `#b5306c` | 357.6 |
| Recipe Box | `#8a46b8` | 309.1 |
| NYC Today | `#b4480e` | 42.9 |
| Career | `#3d679f` | 256.1 |
| Trip | `#4f7a1f` | 131.7 |
| Frame and Today (neutral) | `#0f1216` ground | 255.6, near-zero chroma; steps 9–10 a cool graphite (chroma 0.022) |

Starting lightness targets (tune until the contrast tests pass; don't hand-edit outputs):

| Step | Role | Dark L | Light L | Chroma |
| --- | --- | --- | --- | --- |
| 1 | App background | 0.13 | 0.995 | neutral, 0.004–0.010 tinted by hue |
| 2 | Surface (cards, sheets) | 0.16 | 0.975 | same |
| 3 | Component, rest | 0.19 | 0.955 | same |
| 4 | Component, hover | 0.22 | 0.935 | same |
| 5 | Component, pressed or selected | 0.25 | 0.91 | slightly higher |
| 6 | Subtle border, divider | 0.29 | 0.88 | low |
| 7 | Border, focus ring base | 0.34 | 0.82 | low |
| 8 | Strong border | 0.42 | 0.72 | low |
| 9 | Solid accent fill | ≈0.68 | ≈0.55 | 0.13–0.19, gamut-clamped |
| 10 | Accent fill, hover | ≈0.73 | ≈0.50 | same |
| 11 | Secondary text | ≈0.80 | ≈0.45 | low |
| 12 | Primary text | 0.93 | 0.22 | very low |

Rules:
- Dark background near `oklch(0.13 0 0)`, never `#000` (OLED smear); primary text 92–94% lightness, never pure white (halation).
- Section tint: steps 1–8 carry a faint cast of the section hue, as today. The frame uses the neutral scale in every section.
- The neutral has its own accent (2026-11-06): steps 9–10 are a cool graphite near the ink, light on dark and dark on light, solved against the same gate and on-fill ink as any section's. Section-less pages (Home, Today, Search, Review, Schedules) paint with it, so their selected tab, focus ring and primary button no longer borrow Date Night's pink. One primary button per screen there too: Schedules' per-job Change is a quiet `btn`.
- Accent (steps 9–10) only on primary actions and selection, never on large surfaces.
- P3: the generator also emits `color(display-p3 …)` versions of steps 9–11, applied inside `@media (color-gamut: p3)`. Base tokens stay sRGB.
- Status colors are separate fixed scales: good (green), warning (amber), critical (red), info (blue). Missed drops are amber, not red.
- High contrast: the generator's high-contrast variant applies automatically under `@media (prefers-contrast: more)` (iOS and macOS Increase Contrast). It isn't a Display-menu option.
- Section colors (Display › Section colors, 2026-10-29): each section can take one of twelve curated swatches (`swatches.js`) instead of its own hue. The generator builds every swatch as a full section scale (`--swatch-<id>-1…12`, dark, light, high contrast, P3), solved against the same contrast gate, so any pick stays readable; the five section hues are among them. A choice re-points the section's 24 tokens (`--dining-9: var(--swatch-teal-9)`, and the `-light` twins) on `<html>`'s style, painted before the first frame from this device's copy (`index.html`) and kept the same on every device by the server (`/api/prefs/accents`, `core/accents.py`). Curated rather than a free picker, by the owner's choice: a free pick would need adjusting to stay readable and would not look like what was picked.

### Contrast (enforced by tests)

- Hard gate: WCAG 1.4.3, 4.5:1 for text under 24px (or 18.66px bold), 3:1 above; 3:1 for borders that convey state and for focus rings.
- Design target, reported but not gating: APCA Lc 75 for body text, Lc 60 for text 24px and up.
- Step 11 is used as text only where it passes 4.5:1 on steps 1–3 of the same scale.
- The test runs every text role × surface role × section × theme × density.

## 2. Type

- Families: Geist (variable, self-hosted WOFF2, one file preloaded) for all text and numbers; Geist Mono only for clock times, countdowns, IDs and code (countdowns are clock readouts; durations inside sentences use Geist). Geist ships tabular figures: use `font-variant-numeric: tabular-nums` for anything that changes or is compared.
- Times of day (2026-10-29): "8:00pm". 12-hour, lowercase, no space, always the minutes; a range shares its half of the day ("7:00–9:00pm"); twelve o'clock on its own says which, "12:00am (midnight)" and "12:00pm (noon)", but not inside a range or in a value written to Notion. One formatter per side, `web/src/shared/time.js` and `core/clock.py`, held to the same examples (`tests/clock_examples.json`); text from Notion or a listing is rewritten as it is shown, never in Notion. The @sweep's `clockStyle` check flags any other way on screen.
- iPhone text size: on the root, only under `@supports (font: -apple-system-body) and (hover: none)`, set `font: -apple-system-body` and then restore `font-family`. This makes 1rem follow the iPhone's text-size setting (default 17px). Unscoped it makes 1rem 13px in Safari on the Mac. On the phone "Follow iPhone" replaces the Small/Normal/Large setting; the Mac keeps it.
- Ladder in `rem`, in two sets and two steps up. The compact set (below `--expanded`) is written against the iPhone root of 17px; the expanded set (from `--expanded`) redefines the same variables against a 16px root. From `--large` the steps rows and cards are made of move up one, and at `--xl` to the phone's own sizes, because a 27" 1440p monitor at 1x (the Mac Mini) and a 4K laptop at 2x are read from about twice a phone's distance (the audit, 2026-11-06: 12px row subtext, 15px body and 17px card titles there). Those two blocks restate only the steps that change. Each token is clamped so the floor holds at any iOS text size:

| Token | Use | Compact (px at 17 root) | Expanded (px at 16 root) | Large | XL |
| --- | --- | --- | --- | --- | --- |
| `--text-2xs` | Smallest captions, badges | 11 | 11 | 11 | 12 |
| `--text-xs` | Captions, meta | 13 | 12 | 13 | 14 |
| `--text-sm` | Labels, secondary | 15 | 13 | 14 | 15 |
| `--text-md` | Body | 17 | 15 | 16 | 17 |
| `--text-lg` | Card titles | 20 | 17 | 18 | 20 |
| `--text-xl` | Section titles | 22 | 20 | 20 | 22 |
| `--text-2xl` | Screen titles | 26 | 26 | 26 | 28 |
| `--text-3xl` | Hero numbers, countdowns in rows | 32 | 34 | 34 | 34 |
| `--text-display` | Drop mode countdown, cook-mode step headline | 48 | 56 | 56 | 56 |
| `--text-step` | Cook-mode step body | 21 | 22 | 22 | 22 |
| `--text-input` | Every input, textarea, select | `max(16px, 1rem)` | `max(16px, 1rem)` | same | same |

```css
:root {
  --text-2xs: max(11px, 0.647rem); /* 11px at a 17px root */
  --text-md: 1rem;                 /* follows iPhone text size */
  /* … */
}
@media (--expanded) {
  :root {
    --text-2xs: max(11px, 0.6875rem);
    --text-md: 0.9375rem;          /* 15px at a 16px root */
    /* … */
  }
}
```

- Large and XL are px at the Mac's 16px root; the Display menu's Text size moves them like every other step.
- Floors (tested): nothing under 11px anywhere at any root size; inputs at least 16px; cook-mode step body 21–22px.
- Sentence case everywhere; no uppercase monospace eyebrows. Eyebrows and labels are Geist, 12–13px, medium weight, step-11 ink.
- `text-wrap: balance` for headings, `pretty` for paragraphs. Reading width capped near 70ch.
- Headings go down one level at a time (h1, then h2, then h3): the level says where a part sits, a class says how it looks. `headings.test.jsx` checks every main screen.
- 1x screens (the Mac Mini): no `-webkit-font-smoothing: antialiased`; one weight step heavier for text under 13px at 1x if screenshots show it thin.

## 3. Space, size, layout

- Keep the existing spacing ladder (2, 4, 6, 8, 10, 12, 16, 24, 32, 48…) and the density setting (roomy, compact).
- Size classes from four thresholds, defined once in `web/src/shared/media.css` and mirrored in `BREAKPOINTS`:

```css
@custom-media --medium   (width >= 600px);
@custom-media --expanded (width >= 840px);
@custom-media --large    (width >= 1200px);
@custom-media --xl       (width >= 1600px);
@custom-media --fine     (hover: hover) and (pointer: fine);
@custom-media --p3       (color-gamut: p3);
```

| Class | Width | Device | Layout |
| --- | --- | --- | --- |
| Compact | < 600 | iPhone (393) | Phone layouts, Home, sheets |
| Medium | 600–839 | Narrow window | One column, top tabs |
| Expanded | 840–1199 | Laptop or iPad-sized window | Larger type steps, sheets for detail |
| Large | 1200–1599 | Half-screen Mac (1280), laptop | Sidebar, side-panel detail, boards |
| XL | ≥ 1600 | Usual Mac window (~1860) to full screen (2560) | More board columns; prose still capped |

- Unified Today (`/today`, default start screen on both phone and desktop since 2026-11-22): from `--large`, Today runs a two-column Command Center layout up to `--shell-max` (primary left column: live elevated `HeroCard`, one-sentence brief, inline Morning Brief/Shutdown, and chronological `DayTimeline` rail; sticky right rail: `GlanceGrid` with Money pay-period pacing bar + `GoalsStrip`). Below `--large`, the same rhythm stacks cleanly in one column. Career's Coach pairs its cards two to a row (the gaps table keeps the full width), and Identity's openings go two to a row.

- Layout widths: phone gutter 16px; desktop gutter 24px; content max about 1600px centered on XL; reading column about 680px.
- Targets: 24px minimum, 44px for the phone's bottom tab bar and other phone primary actions. Since 2026-10-28 every button, field, tab and frame tool is 44px under a finger (`button.css`, the touch block in `tokens.css`), as is every card's heading (`Fold`); a one-glyph button (‹ › ✕) is `.btn-icon`, a 44px square. Only filter chips (36px) and a card's footer links are smaller, and `routes.spec.js` holds the rest to 44 on the phone. iOS draws selects and date fields itself and ignores `min-height` on them: a select gets the padding that makes up 44 (`tokens.css`, a floor under every section's own), date and time fields 6px of padding (`button.css`). Not a block size: Linux WebKit draws a select taller than iOS and cut its words off.
- Sticky chrome: `--topbar-h` and `--dock-h` tokens drive `scroll-padding-top/bottom`. `--dock-h` is what fixed things at the bottom must clear: on a phone the bottom tab bar and the home indicator's inset; 0 elsewhere. Recipe Box's foot bar is gone (2026-11-24). Below `--large` the section's tab row is sticky chrome too: `--section-tabs-h` (published by `SectionTabs`) and `--tabs-shown-h` (that, or 0 while the row is tucked away) let a section's own sticky bar sit under it and add to `scroll-padding-top`.
- Radii and z-index are closed scales (tested).
- `--hairline`: 1px by default, 0.5px only under `(min-resolution: 2dppx)`, so dividers stay visible at 1x on the Mac Mini.
- Row heights: `--row-h-xs` 36px (chips in a scrolling filter row, under a finger), `--row-h-sm` 44px, `--row-h-md` 56px, `--row-h-lg` 64px (Date Night drops).
- Fixed sizes that don't follow density: `--safe-top-gap` (12px under the status bar), `--chevron` 8px and `--chevron-stroke` 2px (a card's fold chevron).
- Disabled controls: `--opacity-disabled` 0.5.

## 4. Motion

| Token | Value | Use |
| --- | --- | --- |
| `--dur-instant` | 0ms | Palette, menus, keyboard actions, anything repeated many times a day |
| `--dur-fast` | 150ms | Pressed states, chips, toggles |
| `--dur-base` | 200ms | Small enters and exits |
| `--dur-sheet` | 280ms | Sheets, route changes |
| `--ease-out` | `cubic-bezier(0.2, 0.8, 0.2, 1)` | Default |
| `--ease-spring` | see below, with `--ease-out` fallback | Sheets, dock selection, section changes only |

```css
:root { --ease-spring: var(--ease-out); }
@supports (transition-timing-function: linear(0, 1)) {
  :root {
    /* underdamped spring, ζ≈0.74, ~3% overshoot, use with --dur-sheet */
    --ease-spring: linear(0, 0.0184, 0.0663, 0.1345, 0.2153, 0.3026, 0.3916, 0.4789, 0.5618, 0.6385, 0.708,
      0.7696, 0.8234, 0.8694, 0.9081, 0.9399, 0.9656, 0.9858, 1.0013, 1.0128, 1.0208, 1.026, 1.0289, 1.0301,
      1.0299, 1.0288, 1.0269, 1.0245, 1.022, 1.0193, 1.0166, 1.0141, 1.0117, 1.0095, 1.0076, 1.0058, 1.0044,
      1.0031, 1.0021, 1.0013, 1);
  }
}
```

Rules: transform and opacity only; things enter from where they came from; gestures are interruptible (CSS transitions, not keyframes); under reduced motion, movement becomes a short opacity fade. The iPhone renders web animation at about 60 fps; design for that. View transitions animate pointer-initiated navigations only.

## 5. The frame

- Liquid Glass chrome (`tokens.css`, `shell.css`, updated 2026-11-26): the top bar and 5-slot phone dock rest solid (`--frame-bg`, no `backdrop-filter`) at the top of the page (`y <= 4`) and frost into floating Liquid Glass capsules once scrolled (`:root[data-scrolled]`); on desktop from `--large`, the sidebar uses translucent glass; the Live Pill, Handoff toast, Command Palette, and Today surfaces pair depth tokens over a fixed `--ambient-glow` section-hue wash (`--glass-capsule`, `--glass-card`, `--glass-rim`, `--glass-filter` blur < 16px, `--pill-slide`). A fixed `--frame-bg` strip covers the safe-area top status-bar inset on notched phones. Every glass surface has a solid fallback when `backdrop-filter` is unsupported and under `prefers-reduced-transparency: reduce` and `prefers-contrast: more`.
- Phone (`< 600px`, updated 2026-11-26): 5-slot bottom tab bar (`BottomNav.jsx`): **Today**, **Money**, **Date Night**, **Recipes**, and **More** (opens a Sheet with Trip, NYC Today, Career [owner only], Weekly review, Schedules, and Appearance). Floats with `env(safe-area-inset-bottom)` clearance; hidden while typing (`[data-keyboard]`). `--shell-dock-base` and `--shell-dock-h` reserve room for the bottom tab bar so content never collides or overlaps; running timers live in the top-bar `LivePill` rather than a separate bottom tray. Tapping the tab you are on scrolls back to the top (2026-11-24).
- Phone top bar: sits below the status-bar safe-area inset (`--safe-top`). Leading: current screen title (updating to the scrolled page title when it adds detail). Trailing: Ambient `LivePill` (when active), Needs-you bell, `+` (owner only, opens in-place Quick Capture sheet), `Search` (opens in-place Command Palette), and `Display` (hosts per-screen `Arrange` plus display settings). No duplicate Search buttons.
- Desktop: collapsible sidebar (two levels) from `--large`; top bar holds Needs-you bell, `+ Add` (`N`, opens in-place Capture dialog), `Search` (`⌘K`, opens in-place Command Palette), `Display` (also hosts per-screen `Arrange` / Board rearrange), theme toggle, and `Schedules`.
- As built (2026-11-06, `Sidebar.jsx`, `sidebar.js`; Live Pill added 2026-11-24): from `--large` the sidebar replaces the top bar's row of sections. First level: Today and the sections, each its icon and name. Second level: the open section's own tabs, which are its `SectionTabs` handed over (the same ids, labels, counts, order, hidden tabs and handler), so the two can never disagree and a section with no tabs, or not drawn yet, has none; while the sidebar is open the row of tabs above the page is not drawn (one place to choose a tab). Selected: the icon at 2px in the section's accent and the name in medium weight; a selected tab adds the accent's 2px stripe. Everything else is the neutral frame in Geist, identical in every section. Collapsed, it is a rail of icons (each still named, with a tooltip) and each section draws its own tabs again; the choice is kept per device (`super-app:sidebar`, `data-sidebar` on `<html>`, stamped before first paint like the Display choices). The toggle is the top bar's leading button, centered over the rail. Sticky under the top bar, so the page keeps the window's one scroller. Opened or collapsed by a pointer, its list fades in from the side (transform and opacity; opacity only under reduced motion); by a key it cuts; the column's width changes at once. The top bar's tools all show their names from `--large`, and Add (+) joins them (a button that opens Add in place; never marked as the current page). The sidebar's column is `--shell-side-w` (`tokens.css`). Ambient running cook timers, imminent drops, and active trip legs live in the top-bar `LivePill`; Cmd K opens the palette from anywhere. Below `--large` nothing changed, except that the section tabs' subtitles ("All three", "Reservations") are gone at every width.
- The body background equals the top bar color per theme, so the iPhone status bar area and the Mac title bar match.

## 6. Shared components

| Component | Behavior |
| --- | --- |
| `SectionTabs` | Local navigation. Each tab is a route (the address's hash). Max five, sentence case, underline plus weight for the selected tab. No overflow carousel. One geometry in every section, Date Night and Trip included since 2026-11-06, at the content column's width (Trip's ran edge to edge). On a phone `--text-sm` with 4px either side of each word, so the widest set (Money's five) fits a 393pt phone at the 17px root on one row; past the default text size the row wraps rather than hiding a tab (`routes.spec.js` holds every set to one row at 17px). Below `--large` the row is sticky under the top bar in every section, tucks behind it while the page scrolls down and comes back on any scroll up (`tabsAway.js`, `tabs.spec.js`; 2026-11-24). A tab may be a link (`href`, Date Night's screens). In a section it hands its tabs to the sidebar's second level, which shows them instead from `--large` while open. Career's six became five on 2026-11-06: History, Tailor, Coach, Talks, More (Compare and Identity, each still at its own `#compare`, `#identity`) |
| Sidebar | The desktop's navigation from `--large`, two levels (§5). Neutral frame; the selected item takes the section's accent. Collapsible to a rail, per device |
| `Sheet` | Base UI Drawer. Snap points, swipe to dismiss, visible Close, adds a history entry, never stacks (a new object replaces the content, with an in-sheet back chevron). `modal={false}` for the map. Keyboard provider when it contains fields |
| `ListDetail` | ≥ `--large`: detail in a side panel. Smaller: short read-mostly detail in a Sheet, long or editable detail as a pushed page with Back. Selection in the URL; when widening with nothing selected, select the first or last-touched item |
| `Pending` | Shows after 200ms, then stays at least 400ms. For AI work (`variant="ai"`): nothing for the first second, then named steps ("Reading menu… Matching Notion…") |
| `Toast` | (Not one shared component yet: each section draws its own.) Base UI Toast with `role="status"`; Undo for 8 seconds on every user edit |
| `Fold` | A card that folds to its heading, remembered per device (`folds.js`, one map keyed `<section>:<card>`). The heading is the button; `aside` sits beside it; `summary` is the one line a folded card still shows. Every card in every section folds except Home's (2026-10-28) |
| Button (`button.css`) | The app's only button: `.btn` (a quiet pill), `.btn-primary`, `.btn-accent`, `.btn-ghost`, `.btn-danger`; `aria-pressed="true"` shows filled. 44px under a finger, as tall as its text with a mouse. Sections set layout only |
| `Banner` | Connection and session state ("Updated 2 h ago", "Sign in again"). Never modal |
| `StatusPill` | Word plus color plus optional icon; never color alone |
| `Countdown` | (Not built.) Reads `useNow()`; tiers: "Fri 10:00 ET · 1d 14h", "10:00 · 2h 14m", ticking mm:ss in the last hour; absolute time beside relative; `role="timer"`, announces at thresholds |
| Object row, card, detail | (Not built.) One set per object type, used in every section. Detail ends with "Appears in" (up to about seven labeled links) |
| `Palette` | Base UI Combobox; recents when empty; groups Go to, Find (by object type, scope all), Do; shortcuts shown inline |
| `AIBlock` | (Not built.) Wraps any model output: dimmer ink, a small "AI" label, "Context used" chip, source chips |
| `/__states` page | Every shared component in empty, sparse, dense, error, loading and offline states; snapshotted |

## 7. Native feel (P0 items; the full list is in `docs/research/uiux-plan.md`, "Native feel checklist", updated for §5 Liquid Glass on scrolled chrome, sidebar, Live Pill, Handoff toast, and Command Palette)

- Before the owner reinstalls: viewport `width=device-width, initial-scale=1, viewport-fit=cover`; `apple-mobile-web-app-status-bar-style` = `black-translucent`; manifest with `display: standalone`, `id`, `start_url`, `scope` covering every route; opaque 180px `apple-touch-icon`; launch images per device. These are read only at install. The launch images are dark only, on purpose. Tested in the iPhone Simulator on 2026-10-29: a light and dark pair with `(prefers-color-scheme: …)` in the media query does work, but iOS picks one when the app is added and keeps it, so the other appearance gets the wrong splash and a flash. The owner's phone is usually Always Dark and sometimes Automatic, so dark only is right.
- All four safe-area insets padded; guard the top inset reading 0.
- Fixed shell, one inner scroller; `overscroll-behavior: none` on the page, `contain` on scrollers and sheets.
- `touch-action: manipulation`; no tap highlight; custom pressed state on pointer down, canceled on scroll.
- Left 20px free of horizontal gestures (edge-swipe Back). Every pushed page has a Back button.
- Keyboard: `visualViewport` handling; re-measure on blur.
- Mac Dock app: release pushes `silent: false`; badge permission requested inside the Dock app; avoid Cmd-[, Cmd-], Cmd-comma.

### Platform notes verified 2026-10-22 (iOS 27 and Safari 27, shipped Sep 14)

From `docs/research/2026-10-22-verification.md`; additions to the list above.

- Since iOS 26, `theme-color` no longer tints the status bar. Safari takes the color from the body background and fixed elements at the top and bottom, so `html` and `body` are painted in the top bar's color (`--frame-bg`, phase 1.5). The `theme-color` tags stay for other browsers.
- In Home Screen apps, `env(safe-area-inset-top)` can return 0 while the status bar stays an opaque block (WebKit 301994, regressed in 26.5 and 27). The top bar pads by the inset and never by a constant, which is right in both cases. Device check: status bar and top inset.
- iOS reports an installed app as `display-mode: fullscreen`, not `standalone` (WebKit 264218). Installed means `(display-mode: standalone)` or `(display-mode: fullscreen)` or `navigator.standalone` (`isInstalled()` in `push.js`).
- Keyboard: after it closes, `visualViewport.offsetTop` can stay above 0 and fixed bars misalign (unfixed in 27). No fixed bottom bar next to inputs; `keyboard.js` re-aligns on `visualViewport` `resize` and `scroll` and resets when the keyboard closes.
- Not in Safari, so only behind `@supports` or with a fallback: `interestfor`, CSS `if()`, scroll-state container queries, element-scoped view transitions, `dialog closedby`, `requestIdleCallback` (fall back to `setTimeout`).
- Safari 27 turns scroll anchoring on by default. Use `overflow-anchor: none` anywhere our own scroll code positions content.
- The manifest `shortcuts` member works in Mac Dock apps (not on iOS): Today first, then the sections. Add a capture shortcut when Add exists (phase 2).
- Push: Declarative Web Push is supported on iOS 18.4+ and macOS Safari 18.5+. Every push must show a notification or Safari revokes permission; ask for permission only from a tap.
- Badges: clear with `clearAppBadge()`, never `setAppBadge(0)`.

## 8. Icons and illustration

- One icon set (`web/src/shared/Icon.jsx`), 1.5px stroke at 20px. Selected dock and sidebar items: 2px stroke plus the accent color plus the label in medium weight.
- Home Screen icon: a simple glyph on a solid fill (iOS tints web-app icons automatically; dark and tinted variants aren't available to web apps).
