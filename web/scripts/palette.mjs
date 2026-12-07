#!/usr/bin/env node
/**
 * The palette generator (docs/DESIGN.md §1).
 *
 * Every color scale in the app comes out of this file: one OKLCH hue per
 * section, a neutral for the frame, four status scales. Each becomes a 12-step
 * scale for dark, light and high contrast, plus Display P3 versions of the
 * accent steps. Nothing else picks colors by hand.
 *
 *   npm run palette          writes src/shared/palette.css
 *   npm run palette -- --report   also prints every solved step's contrast
 *
 * The lightness targets are DESIGN.md's starting points. Steps 9–11 are then
 * *solved*: moved the shortest distance that makes them pass the contrast gate
 * against the surfaces they sit on, so a hue whose lightness reads differently
 * (yellow, blue) still clears AA without anyone tuning it by eye.
 * `palette.test.js` regenerates the file and fails if the checked-in copy
 * differs, so editing the output by hand cannot stick.
 */
import { writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { SWATCHES } from '../src/shared/swatches.js';

/* ── Inputs ─────────────────────────────────────────────────────────────── */

/** Section scales: hue from today's accents, peak chroma for steps 9–10. */
export const SECTION_SCALES = {
  dining:  { hue: 357.6, peak: 0.17 },
  kitchen: { hue: 309.1, peak: 0.16 },
  city:    { hue: 42.9,  peak: 0.16 },
  career:  { hue: 256.1, peak: 0.12 },
  trip:    { hue: 131.7, peak: 0.14 },
  // Teal, not green (2026-11-06): green is `good`, so Money's own
  // color made every button look like a status.
  money:   { hue: 180,   peak: 0.12 },
};

/** Fixed status scales. Missed drops use warning (amber), never critical. */
export const STATUS_SCALES = {
  good:     { hue: 155, peak: 0.15 },
  warning:  { hue: 78,  peak: 0.15 },
  critical: { hue: 25,  peak: 0.17 },
  info:     { hue: 235, peak: 0.12 },
};

/**
 * The frame and section-less pages (Today, Search, Review, Schedules).
 *
 * Its steps 9–10 are its own accent, not a section's (2026-11-06):
 * they used to borrow dining's, so Today's tab underline, Search's focus ring
 * and "File it", Review's "Next" and every Schedules button read as Date Night
 * pink on pages that belong to no section. A cool graphite instead: the
 * neutral's hue at a little chroma, near the ink (light on dark, dark on
 * light), so it reads as the frame's own and as nobody's section. `accentL`
 * is where 9 starts in each theme; the solver still moves it until the
 * contrast gate passes, on the surfaces and under the on-fill ink.
 */
export const NEUTRAL = {
  hue: 255.6,
  peak: 0.022,
  accentL: { dark: 0.86, light: 0.33, 'dark-hc': 0.9, 'light-hc': 0.27 },
};

/**
 * Lightness targets, steps 1–12: DESIGN.md's, with one deliberate change.
 *
 * DESIGN.md starts dark at L 0.13 and also says "never #000 (OLED smear)". At
 * L 0.13 OKLCH is #060709, which is that near-black: the two rules disagree.
 * The smear rule is the reason and the number was a starting point, so dark
 * steps 1–8 start at 0.165 (≈ #0E1013, where the hand-picked ground already
 * was) and keep the same spacing between steps.
 */
const LIGHTNESS = {
  dark:  [0.165, 0.195, 0.225, 0.25, 0.275, 0.31, 0.36, 0.44, 0.68, 0.73, 0.77, 0.93],
  light: [0.995, 0.975, 0.955, 0.935, 0.91, 0.88, 0.82, 0.72, 0.53, 0.48, 0.47, 0.22],
  /* Increase Contrast: borders and secondary text move toward the ink, and
     the ink moves to the end of the range. Surfaces stay put. */
  'dark-hc':  [0.15, 0.19, 0.22, 0.245, 0.27, 0.42, 0.52, 0.62, 0.72, 0.77, 0.86, 0.97],
  'light-hc': [0.998, 0.97, 0.95, 0.93, 0.905, 0.72, 0.62, 0.52, 0.47, 0.42, 0.34, 0.12],
};

/** Chroma for steps 1–8 and 11–12 (9–10 take the scale's peak). */
const TINT = {
  section: [0.006, 0.008, 0.010, 0.011, 0.014, 0.015, 0.018, 0.024],
  status:  [0.010, 0.016, 0.026, 0.034, 0.042, 0.050, 0.062, 0.085],
  neutral: [0.004, 0.004, 0.005, 0.005, 0.006, 0.006, 0.007, 0.008],
};
const TEXT_CHROMA = { section: [0.022, 0.008], status: [0.10, 0.03], neutral: [0.008, 0.004] };

/* The gate (DESIGN.md "Contrast"): text 4.5:1. The solver aims a little above
   so that 8-bit rounding can never land a value on the wrong side of it. */
const TEXT_MIN = 4.6;
const TEXT_MIN_HC = 7.1;

/* ── Color maths ───────────────────────────────────────────────────────── */

/** OKLCH → linear sRGB (Björn Ottosson's matrices). */
export function oklchToLinearSrgb(L, C, h) {
  const a = C * Math.cos((h * Math.PI) / 180);
  const b = C * Math.sin((h * Math.PI) / 180);
  const l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3;
  const m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3;
  const s = (L - 0.0894841775 * a - 1.2914855480 * b) ** 3;
  return [
    4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
    -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s,
  ];
}

/** Linear sRGB → linear Display P3, through XYZ (D65). */
function linearSrgbToP3([r, g, b]) {
  const x = 0.4123908 * r + 0.3575843 * g + 0.1804808 * b;
  const y = 0.2126390 * r + 0.7151687 * g + 0.0721923 * b;
  const z = 0.0193308 * r + 0.1191948 * g + 0.9505322 * b;
  return [
    2.4934969 * x - 0.9313836 * y - 0.4027108 * z,
    -0.8294890 * x + 1.7626641 * y + 0.0236247 * z,
    0.0358458 * x - 0.0761724 * y + 0.9568845 * z,
  ];
}

const encode = (v) => (v <= 0.0031308 ? 12.92 * v : 1.055 * v ** (1 / 2.4) - 0.055);
const inUnit = (rgb) => rgb.every((v) => v >= -1e-6 && v <= 1 + 1e-6);

/** The largest chroma ≤ `C` at this L and hue that the gamut can show. */
export function clampChroma(L, C, h, gamut = 'srgb') {
  const fits = (c) => {
    const lin = oklchToLinearSrgb(L, c, h);
    return inUnit(gamut === 'p3' ? linearSrgbToP3(lin) : lin);
  };
  if (fits(C)) return C;
  let lo = 0;
  let hi = C;
  for (let i = 0; i < 30; i += 1) {
    const mid = (lo + hi) / 2;
    if (fits(mid)) lo = mid; else hi = mid;
  }
  return lo;
}

/** 8-bit sRGB for an in-gamut OKLCH color. */
export function toRgb8(L, C, h) {
  return oklchToLinearSrgb(L, C, h).map((v) =>
    Math.round(Math.min(1, Math.max(0, encode(v))) * 255));
}

export const hex = (rgb) =>
  `#${rgb.map((v) => v.toString(16).padStart(2, '0')).join('')}`.toUpperCase();

/** WCAG 2 relative luminance and contrast, from 8-bit sRGB. */
export function luminance(rgb) {
  const [r, g, b] = rgb.map((v) => {
    const c = v / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
export function contrast(a, b) {
  const [x, y] = [luminance(a), luminance(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}

/**
 * APCA Lc (APCA-W3 0.0.98G), text on background. Reported, never gating
 * (DESIGN.md: target Lc 75 for body text, 60 for 24px and up).
 */
export function apca(text, bg) {
  const y = (rgb) => {
    const [r, g, b] = rgb.map((v) => (v / 255) ** 2.4);
    const raw = 0.2126729 * r + 0.7151522 * g + 0.0721750 * b;
    return raw < 0.022 ? raw + (0.022 - raw) ** 1.414 : raw;
  };
  const [yt, yb] = [y(text), y(bg)];
  if (Math.abs(yb - yt) < 0.0005) return 0;
  if (yb > yt) {
    const sapc = (yb ** 0.56 - yt ** 0.57) * 1.14;
    return sapc < 0.1 ? 0 : (sapc - 0.027) * 100;
  }
  const sapc = (yb ** 0.65 - yt ** 0.62) * 1.14;
  return sapc > -0.1 ? 0 : (sapc + 0.027) * 100;
}

/** A color: its OKLCH inputs (chroma already clamped) and its sRGB value. */
function color(L, C, h) {
  const c = clampChroma(L, C, h);
  return { L, C: c, h, rgb: toRgb8(L, c, h) };
}

/**
 * Move L from `start` in `dir` (+1 lighter, −1 darker) in 0.005 steps until
 * `ok(color)` holds. Returns the first color that passes.
 */
function solve(start, C, h, dir, ok) {
  for (let L = start; L >= 0 && L <= 1; L += 0.005 * dir) {
    const c = color(+L.toFixed(3), C, h);
    if (ok(c)) return c;
  }
  throw new Error(`no lightness from ${start} satisfies the gate at hue ${h}`);
}

/* ── Scales ─────────────────────────────────────────────────────────────── */

/**
 * One 12-step scale for one theme.
 *
 * `onFill` is the ink drawn on a solid step-9 fill: the neutral's step 1 in
 * that theme (near-black in dark, near-white in light). Passed in so every
 * scale is solved against the same ink.
 */
function scale({ hue, peak, accentL }, kind, theme, onFill) {
  const Ls = LIGHTNESS[theme];
  const dark = theme.startsWith('dark');
  const min = theme.endsWith('hc') ? TEXT_MIN_HC : TEXT_MIN;
  const tint = TINT[kind];
  const [c11, c12] = TEXT_CHROMA[kind];

  const steps = [];
  for (let i = 0; i < 8; i += 1) steps.push(color(Ls[i], tint[i], hue));
  const surfaces = steps.slice(0, 3);
  const readsOn = (c) => surfaces.every((s) => contrast(c.rgb, s.rgb) >= min);
  // Lighter in dark, darker in light: the direction that adds contrast.
  const dir = dark ? 1 : -1;
  // The ink on a step-9 fill. The neutral is its own: its step 1.
  const ink = onFill || steps[0].rgb;
  const fills = (c) => readsOn(c) && contrast(c.rgb, ink) >= min;

  // 9: the solid accent. Readable as text on 1–3, and its own on-fill ink
  // readable on it. Both constraints push the same way.
  const s9 = solve(accentL?.[theme] ?? Ls[8], peak, hue, dir, fills);
  // 10: hover. At least as far from the surfaces as 9.
  const start10 = dark ? Math.max(Ls[9], s9.L + 0.04) : Math.min(Ls[9], s9.L - 0.04);
  const s10 = solve(start10, peak, hue, dir, fills);
  // 11: secondary text. 12: primary text.
  const s11 = solve(Ls[10], c11, hue, dir, readsOn);
  const s12 = solve(Ls[11], c12, hue, dir, readsOn);
  steps.push(s9, s10, s11, s12);
  return steps;
}

/** P3 versions of steps 9–11: same lightness and hue, the chroma P3 allows. */
function p3Steps(steps, { peak }, kind) {
  return steps.slice(8, 11).map((s, i) => {
    const want = i < 2 ? peak * 1.2 : TEXT_CHROMA[kind][0] * 1.2;
    const c = clampChroma(s.L, want, s.h, 'p3');
    const [r, g, b] = linearSrgbToP3(oklchToLinearSrgb(s.L, c, s.h)).map(encode);
    const f = (v) => Math.min(1, Math.max(0, v)).toFixed(4);
    return `color(display-p3 ${f(r)} ${f(g)} ${f(b)})`;
  });
}

/** Every scale × theme, plus the P3 extras. */
export function buildScales() {
  const all = {};
  const neutral = {};
  for (const theme of Object.keys(LIGHTNESS)) neutral[theme] = scale(NEUTRAL, 'neutral', theme, null);
  all.neutral = { kind: 'neutral', def: NEUTRAL, themes: neutral };
  const add = (name, def, kind) => {
    const themes = {};
    for (const theme of Object.keys(LIGHTNESS)) {
      themes[theme] = scale(def, kind, theme, neutral[theme][0].rgb);
    }
    all[name] = { kind, def, themes };
  };
  for (const [name, def] of Object.entries(SECTION_SCALES)) add(name, def, 'section');
  for (const [name, def] of Object.entries(STATUS_SCALES)) add(name, def, 'status');
  // The colors a section can be given instead of its own (swatches.js): the
  // same scale and the same solved contrast as a section's.
  for (const { id, hue, peak } of SWATCHES) add(`swatch-${id}`, { hue, peak }, 'section');
  for (const s of Object.values(all)) {
    s.p3 = { dark: p3Steps(s.themes.dark, s.def, s.kind), light: p3Steps(s.themes.light, s.def, s.kind) };
  }
  return all;
}

/* ── Output ─────────────────────────────────────────────────────────────── */

const HEADER = `/* GENERATED by web/scripts/palette.mjs. Do not edit; run \`npm run palette\`.
 *
 * Every scale is 12 steps (docs/DESIGN.md §1):
 *   1 app background · 2 surface · 3 component · 4 hover · 5 pressed/selected
 *   6 subtle border · 7 border, focus base · 8 strong border
 *   9 solid accent · 10 accent hover · 11 secondary text · 12 primary text
 *
 * \`--x-N\` is the dark value and \`--x-N-light\` the light one; the two light
 * selectors at the bottom re-point one onto the other, the same shape as
 * tokens.css. \`--tone-N\` is the scale the current section paints with:
 * neutral by default (its own graphite accent), the section's own under
 * [data-section]. The frame reads \`--neutral-N\` directly. */
`;

export function renderPalette(scales = buildScales()) {
  const names = Object.keys(scales);
  const out = [HEADER];
  const decl = (name, value) => `  ${name}: ${value};`;

  out.push(':root {');
  for (const name of names) {
    const { dark, light } = scales[name].themes;
    for (let i = 0; i < 12; i += 1) {
      out.push(decl(`--${name}-${i + 1}`, hex(dark[i].rgb)));
      out.push(decl(`--${name}-${i + 1}-light`, hex(light[i].rgb)));
    }
  }
  out.push('');
  out.push('  /* The scale this page paints with. Section-less pages (Today, Search)');
  out.push('     are neutral, accent included: the frame\'s own graphite, not a section\'s. */');
  for (let i = 1; i <= 12; i += 1) out.push(decl(`--tone-${i}`, `var(--neutral-${i})`));
  out.push('}');
  out.push('');

  for (const name of Object.keys(SECTION_SCALES)) {
    out.push(`[data-section='${name}'] {`);
    for (let i = 1; i <= 12; i += 1) out.push(decl(`--tone-${i}`, `var(--${name}-${i})`));
    out.push('}');
    out.push('');
  }

  out.push('/* Wide-gamut screens (the iPhone, the Mac Mini\'s monitor if it is P3):');
  out.push('   the accent steps take the chroma sRGB cannot show. Same lightness, so');
  out.push('   every contrast figure above still holds. */');
  out.push('@media (color-gamut: p3) {');
  out.push('  :root {');
  for (const name of names) {
    const { dark, light } = scales[name].p3;
    for (let i = 0; i < 3; i += 1) {
      out.push(`  ${decl(`--${name}-${i + 9}`, dark[i])}`);
      out.push(`  ${decl(`--${name}-${i + 9}-light`, light[i])}`);
    }
  }
  out.push('  }');
  out.push('}');
  out.push('');

  out.push('/* Increase Contrast (iOS and macOS). Applied automatically, not a');
  out.push('   Display-menu option. After the P3 block, so it wins where both apply. */');
  out.push('@media (prefers-contrast: more) {');
  out.push('  :root {');
  for (const name of names) {
    const dark = scales[name].themes['dark-hc'];
    const light = scales[name].themes['light-hc'];
    for (let i = 0; i < 12; i += 1) {
      out.push(`  ${decl(`--${name}-${i + 1}`, hex(dark[i].rgb))}`);
      out.push(`  ${decl(`--${name}-${i + 1}-light`, hex(light[i].rgb))}`);
    }
  }
  out.push('  }');
  out.push('}');
  out.push('');

  const aliases = [];
  for (const name of names) {
    for (let i = 1; i <= 12; i += 1) aliases.push(`  --${name}-${i}: var(--${name}-${i}-light);`);
  }
  out.push('@media (prefers-color-scheme: light) {');
  out.push("  :root:not([data-theme='dark']) {");
  out.push(...aliases.map((l) => `  ${l}`));
  out.push('  }');
  out.push('}');
  out.push('');
  out.push(":root[data-theme='light'] {");
  out.push(...aliases);
  out.push('}');
  out.push('');
  return out.join('\n');
}

/**
 * Every solved step's worst WCAG contrast against steps 1–3, and its APCA Lc
 * on step 2 (the surface most text sits on), for the report.
 */
function report(scales) {
  const rows = ['scale     theme     step 9: hex L wcag | 11: hex wcag Lc | 12: hex wcag Lc'];
  for (const [name, { themes }] of Object.entries(scales)) {
    for (const theme of ['dark', 'light', 'dark-hc', 'light-hc']) {
      const s = themes[theme];
      const worst = (c) => Math.min(...s.slice(0, 3).map((x) => contrast(c.rgb, x.rgb))).toFixed(2);
      const lc = (c) => Math.abs(apca(c.rgb, s[1].rgb)).toFixed(0);
      rows.push(`${name.padEnd(9)} ${theme.padEnd(9)} 9 ${hex(s[8].rgb)} L${s[8].L} ${worst(s[8])}  `
        + `11 ${hex(s[10].rgb)} ${worst(s[10])} Lc${lc(s[10])}  12 ${hex(s[11].rgb)} ${worst(s[11])} Lc${lc(s[11])}`);
    }
  }
  return rows.join('\n');
}

const here = dirname(fileURLToPath(import.meta.url));
export const OUTPUT = resolve(here, '../src/shared/palette.css');

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const scales = buildScales();
  writeFileSync(OUTPUT, renderPalette(scales));
  console.log(`wrote ${OUTPUT}`);
  if (process.argv.includes('--report')) console.log(report(scales));
}
