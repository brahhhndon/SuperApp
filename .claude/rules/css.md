---
paths:
  - "web/src/**/*.css"
---

# CSS rules

- Only `tokens.css` (and its generated palette files) may contain raw colors, `oklch()`, `color()`, `rgb()`, `hsl()` or raw pixel values for font-size, radius, z-index, duration or easing. Everywhere else, use `var(--…)`.
- Width media queries use only the custom media `--medium`, `--expanded`, `--large`, `--xl`. Never write a raw `min-width`/`max-width` in `@media`. Container size queries (`@container`) are fine and are how board panels adapt to their own width.
- Never `transition: all` or `transition-property: all`. Name the properties: transform, opacity (and color or background for state changes).
- Animate only `transform` and `opacity`. Set `will-change` only from JS for the length of an animation, never on large containers (on an ancestor, `will-change: opacity` disables `backdrop-filter` below it).
- The frame rests solid (`--frame-bg`, no `backdrop-filter`) at the top of the page (`y <= 4`), and the top bar and phone dock frost into Liquid Glass once scrolled (`:root[data-scrolled]`); the desktop sidebar, Live Pill, Handoff toast, and command palette use frosted glass (DESIGN.md §5): `var(--glass-filter)` (under 16px), never animated, with a solid fallback when unsupported and under Reduce Transparency and Increase Contrast. No section stylesheet may set `backdrop-filter`.
- P3 colors go inside `@media (color-gamut: p3)`, not `@supports`.
- Hover rules only inside `@media (hover: hover) and (pointer: fine)`. Use `:focus-visible`, never `:focus`, for focus rings.
- Every `@keyframes` or transition has a `@media (prefers-reduced-motion: reduce)` branch that removes movement (an opacity fade is allowed).
- `-webkit-tap-highlight-color: transparent` is set once globally; pressed states come from the shared `data-pressed` attribute, not `:active`.
- `user-select: none` and `-webkit-touch-callout: none` only on chrome (tabs, dock, buttons, chips, draggable cards), never on content.
- Inputs: `font-size: max(16px, 1rem)`.
- Don't use `-webkit-font-smoothing: antialiased`; it thins light-on-dark text on the 1x Mac Mini monitor. If a screen genuinely needs it, put it behind a token and compare at 1x first.
