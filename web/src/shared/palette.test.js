/**
 * The generated palette (docs/DESIGN.md §1).
 *
 * Two jobs. First, palette.css must be exactly what the generator writes, so a
 * hand edit fails here instead of being overwritten without anyone noticing
 * the next time someone runs `npm run palette`. Second, the contrast matrix:
 * every text role on every surface it can sit on, for every scale and every
 * theme, including Increase Contrast. This replaced a check that recomputed
 * `color-mix()` surfaces, which only covered the slots someone had listed.
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import {
  buildScales, contrast, renderPalette, SECTION_SCALES, STATUS_SCALES,
} from '../../scripts/palette.mjs';
import { SECTIONS } from './sections.js';

const css = readFileSync(resolve(process.cwd(), 'src/shared/palette.css'), 'utf8');
const scales = buildScales();
const THEMES = ['dark', 'light', 'dark-hc', 'light-hc'];
const rootBody = css.slice(css.indexOf(':root {'), css.indexOf('}', css.indexOf(':root {')));

describe('palette.css is generated', () => {
  it('matches what the generator writes (run `npm run palette`)', () => {
    expect(css === renderPalette(scales), 'palette.css differs from the generator output').toBe(true);
  });

  it('has a scale for every registered section and nothing else', () => {
    expect(Object.keys(SECTION_SCALES).sort()).toEqual(SECTIONS.map((s) => s.id).sort());
  });
});

describe('contrast matrix', () => {
  for (const [name, { kind, themes }] of Object.entries(scales)) {
    for (const theme of THEMES) {
      const steps = themes[theme];
      const hc = theme.endsWith('hc');
      const min = hc ? 7 : 4.5;
      const surfaces = steps.slice(0, 3);

      it(`${name} ${theme}: text steps clear ${min}:1 on surfaces 1–3`, () => {
        // 9 is accent text and links, 11 secondary text, 12 primary text.
        const fails = [];
        for (const step of [9, 11, 12]) {
          surfaces.forEach((s, i) => {
            const r = contrast(steps[step - 1].rgb, s.rgb);
            if (r < min) fails.push(`step ${step} on ${i + 1}: ${r.toFixed(2)}`);
          });
        }
        expect(fails).toEqual([]);
      });

      // The neutral too, since it has an accent of its own (2026-11-06):
      // Search's "File it" and Review's "Next" are filled with it.
      it(`${name} ${theme}: the on-fill ink clears ${min}:1 on steps 9 and 10`, () => {
        const ink = scales.neutral.themes[theme][0].rgb;
        expect(contrast(steps[8].rgb, ink)).toBeGreaterThanOrEqual(min);
        expect(contrast(steps[9].rgb, ink)).toBeGreaterThanOrEqual(min);
      });

      it(`${name} ${theme}: the focus ring (step 9) clears 3:1 on every surface`, () => {
        surfaces.forEach((s) => expect(contrast(steps[8].rgb, s.rgb)).toBeGreaterThanOrEqual(3));
      });

      it(`${name} ${theme}: steps 1–8 run one way, away from the ground`, () => {
        const dark = theme.startsWith('dark');
        for (let i = 1; i < 8; i += 1) {
          expect(dark ? steps[i].L > steps[i - 1].L : steps[i].L < steps[i - 1].L,
            `step ${i + 1} vs ${i}`).toBe(true);
        }
      });

      it(`${name} ${theme}: a card is distinguishable from the page`, () => {
        expect(contrast(steps[0].rgb, steps[1].rgb)).toBeGreaterThan(1.05);
      });
    }

    it(`${name}: the surfaces are tinted, not colored`, () => {
      // Steps 1–8 carry a faint cast of the hue. Felt, not read: past about
      // 0.03 the page itself starts to look colored.
      const cap = kind === 'status' ? 0.09 : 0.03;
      for (const theme of THEMES) {
        themes[theme].slice(0, 8).forEach((s, i) =>
          expect(s.C, `${theme} step ${i + 1}`).toBeLessThanOrEqual(cap));
      }
    });
  }

  it('status text reads on a pale tint of itself (badges, pills)', () => {
    // The pattern axe caught in phase 1.7: a "Free" badge is the status
    // color on a 15–20% tint of the same color. Step 9 failed there in
    // light mode (4.0–4.3:1); the status tokens use step 11, checked here at
    // a 20% tint over the surface, in every theme.
    const mix = (a, b, p) => a.map((v, i) => Math.round(v * p + b[i] * (1 - p)));
    for (const name of Object.keys(STATUS_SCALES)) {
      for (const theme of THEMES) {
        const steps = scales[name].themes[theme];
        const text = steps[10].rgb;
        const tint = mix(text, steps[1].rgb, 0.2);
        expect(contrast(text, tint), `${name} ${theme}`).toBeGreaterThanOrEqual(theme.endsWith('hc') ? 7 : 4.5);
      }
    }
  });

  it('the dark ground is near-black but never black (OLED smear)', () => {
    const ground = scales.neutral.themes.dark[0];
    expect(ground.L).toBeGreaterThanOrEqual(0.15);
    expect(ground.rgb.some((v) => v > 8)).toBe(true);
  });

  it('primary text is never pure white or pure black (halation)', () => {
    for (const { themes } of Object.values(scales)) {
      expect(themes.dark[11].rgb.every((v) => v === 255)).toBe(false);
      expect(themes.light[11].rgb.every((v) => v === 0)).toBe(false);
    }
  });

  it('the status colors are four distinct hues', () => {
    const hues = Object.values(STATUS_SCALES).map((s) => s.hue);
    hues.forEach((a, i) => hues.slice(i + 1).forEach((b) => {
      expect(Math.min(Math.abs(a - b), 360 - Math.abs(a - b))).toBeGreaterThan(40);
    }));
  });
});

describe('the frame has its own accent', () => {
  /* Section-less pages (Today, Search, Review, Schedules) used to paint with
     dining's steps 9–10, so their buttons, tab underlines and focus rings
     were Date Night pink (audit, 2026-11-06). */
  it('the default tone is the neutral scale, accent included', () => {
    for (let i = 1; i <= 12; i += 1) expect(rootBody).toContain(`--tone-${i}: var(--neutral-${i});`);
  });

  it("the neutral's accent is no section's color and no status's", () => {
    const neutral = scales.neutral.themes.dark[8];
    // Chroma low enough to read as graphite, not as a hue.
    expect(neutral.C).toBeLessThanOrEqual(0.03);
    // Every colored scale carries at least four times the chroma.
    for (const { peak } of [...Object.values(SECTION_SCALES), ...Object.values(STATUS_SCALES)]) {
      expect(peak).toBeGreaterThan(neutral.C * 4);
    }
  });
});

describe('glass stays legible over anything (the pill and the command palette)', () => {
  /* The glass (tokens.css, shell.css) is the neutral surface at a fixed
     opacity over a blurred page. A blur averages what is behind, but a big
     enough white photo or card is still white after it, so the worst case is
     the brightest page in dark and the darkest in light: pure white and pure
     black. saturate() leaves both as they are. The palette also sits on its
     own scrim, which is part of what is behind it. Compositing is per
     channel in sRGB, as the browser does it. */
  const tokens = readFileSync(resolve(process.cwd(), 'src/shared/tokens.css'), 'utf8');
  const shell = readFileSync(resolve(process.cwd(), 'src/shared/shell.css'), 'utf8');
  const pct = (name) => {
    const m = new RegExp(`${name}:\\s*color-mix\\(in srgb, var\\(--neutral-(\\d+)\\) (\\d+)%, transparent\\);`).exec(tokens);
    return { step: Number(m[1]), alpha: Number(m[2]) / 100 };
  };
  const scrim = Number(/\.palette-backdrop \{[^}]*var\(--tint-base\) (\d+)%/.exec(shell)[1]) / 100;
  const over = (top, bottom, a) => top.map((v, i) => Math.round(v * a + bottom[i] * (1 - a)));
  const WHITE = [255, 255, 255];
  const BLACK = [0, 0, 0];

  // The glass is the neutral surface, but what is drawn on it is the page's
  // own ink: a section's steps 12, 11 and 9 (or its chosen swatch's) inside a
  // section, the neutral's elsewhere. Every one of them is held to the line.
  const inks = ['neutral', ...Object.keys(SECTION_SCALES), ...Object.keys(scales).filter((k) => k.startsWith('swatch-'))];

  for (const theme of ['dark', 'light']) {
    const n = scales.neutral.themes[theme];
    const worst = theme === 'dark' ? WHITE : BLACK;

    for (const name of inks) {
      const steps = scales[name].themes[theme];
      const ink = steps[11].rgb;
      const dim = steps[10].rgb;

      it(`the pill's ink clears 4.5:1 over a ${theme === 'dark' ? 'white' : 'black'} page (${name}, ${theme})`, () => {
        const { step, alpha } = pct('--glass-fill');
        const fill = over(n[step - 1].rgb, worst, alpha);
        expect(contrast(ink, fill)).toBeGreaterThanOrEqual(4.5);
      });

      it(`the palette's ink and dim ink clear 4.5:1 over the worst page behind its scrim (${name}, ${theme})`, () => {
        const { step, alpha } = pct('--glass-fill-thick');
        const behind = over(n[0].rgb, worst, scrim);
        const fill = over(n[step - 1].rgb, behind, alpha);
        expect(contrast(ink, fill)).toBeGreaterThanOrEqual(4.5);
        expect(contrast(dim, fill)).toBeGreaterThanOrEqual(4.5);
        // Its accent marks the highlighted row and the focus ring: 3:1.
        expect(contrast(steps[8].rgb, fill)).toBeGreaterThanOrEqual(3);
      });
    }
  }
});

describe('palette.css resolves in every theme', () => {
  const names = Object.keys(scales);
  const lightBlocks = [...css.matchAll(
    /(?:@media \(prefers-color-scheme: light\) \{\s*:root:not\(\[data-theme='dark'\]\)|:root\[data-theme='light'\]) \{([\s\S]*?)\n\s*\}/g,
  )].map((m) => m[1].replace(/^[ ]+/gm, '').trim());

  it('every step has a dark and a light literal on :root', () => {
    for (const name of names) {
      for (let i = 1; i <= 12; i += 1) {
        expect(rootBody).toMatch(new RegExp(`--${name}-${i}: #[0-9A-F]{6};`));
        expect(rootBody).toMatch(new RegExp(`--${name}-${i}-light: #[0-9A-F]{6};`));
      }
    }
  });

  it('the two light selectors are identical, alias every step and declare nothing', () => {
    expect(lightBlocks).toHaveLength(2);
    expect(lightBlocks[0]).toBe(lightBlocks[1]);
    expect(lightBlocks[0]).not.toMatch(/#[0-9A-Fa-f]{3,8}\b|color\(/);
    for (const name of names) {
      for (let i = 1; i <= 12; i += 1) {
        expect(lightBlocks[0]).toContain(`--${name}-${i}: var(--${name}-${i}-light);`);
      }
    }
  });

  it('P3 overrides only the accent steps, both themes, inside a gamut query', () => {
    const block = /@media \(color-gamut: p3\) \{([\s\S]*?)\n\}/.exec(css)[1];
    const declared = [...block.matchAll(/(--[a-z]+(?:-[a-z]+)*-\d+(?:-light)?): (color\(display-p3 [0-9. ]+\));/g)];
    expect(declared).toHaveLength(names.length * 3 * 2);
    declared.forEach(([, prop]) => expect(prop).toMatch(/-(9|10|11)(-light)?$/));
  });

  it('Increase Contrast overrides every step, both themes', () => {
    const block = /@media \(prefers-contrast: more\) \{([\s\S]*?)\n\}/.exec(css)[1];
    const declared = [...block.matchAll(/(--[a-z]+(?:-[a-z]+)*-\d+(?:-light)?): #[0-9A-F]{6};/g)];
    expect(declared).toHaveLength(names.length * 12 * 2);
  });

  it('comes after P3, so Increase Contrast wins where both apply', () => {
    expect(css.indexOf('@media (prefers-contrast: more)'))
      .toBeGreaterThan(css.indexOf('@media (color-gamut: p3)'));
  });
});
