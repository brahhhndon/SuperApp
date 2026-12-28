---
paths:
  - "web/src/**/*.{ts,tsx,js,jsx}"
---

# Component and client rules

- Overlays: Base UI only (`@base-ui/react`): Drawer for sheets, Menu, Combobox (also the command palette), Toast, Tabs where useful. Native `popover` is for tooltips only. Don't add cmdk, vaul, Radix or another overlay system.
- Navigation transitions: wrap the router outlet in React's `<ViewTransition>`. Animate pointer-initiated navigations only (tag them with `addTransitionType('pointer')`); keyboard and palette jumps cut instantly. Never combine React Router's `viewTransition` prop with `<ViewTransition>`.
- `<Activity>` may keep hidden tabs alive, but never wrap the Leaflet map in it: a hidden Activity runs effect cleanup, which removes the map. Keep the map mounted and hide it with CSS.
- Every sheet and pushed detail adds a history entry, so the iOS edge-swipe and the in-app Back both close it. Every pushed page has a visible Back button.
- Data: read through the section's API client, which goes through `apiFetch` (`web/src/shared/api.js`) and so keeps the saved copy screens are drawn from offline. Never `fetch` app data directly in components.
- API calls send `X-Requested-With: XMLHttpRequest` and `credentials: 'same-origin'`. A 401 shows the shared "Sign in again" banner; never retry in a loop.
- Countdowns read from the shared server-offset clock (`useNow()`), not `Date.now()`, and render with `tabular-nums`.
- Single-key shortcuts go through the shared shortcut registry, which ignores them while focus is in an editable field and respects the "Single-key shortcuts" setting.
- Every object (Place, Plan, Event, Recipe, Trip, Person, Collection) renders through its shared row, card and detail components. A section may choose which fields to show, never restyle the object.
- AI output renders only through the typed component catalog (see `docs/specs/ai.md`) and is visually distinct from verified data (dimmer ink plus a label). Never render model text as raw HTML.
