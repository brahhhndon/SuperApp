/**
 * No section may paint text in the same color as the surface behind it.
 *
 * This exists because that shipped. kitchen's ported stylesheet uses `--ink`
 * for its dark *ground* and `--paper` for its light *text* — the opposite of
 * the shared semantic tokens, where `--ink` is the text color. Both sets lived
 * on `[data-section='kitchen']`, so `--ink` had two meanings and one value: the
 * light one. `.card { background: var(--paper); color: var(--ink) }` then
 * resolved to cream on cream.
 *
 * Nothing failed. The page rendered, the elements were there, the data was
 * there — every recipe title, every ingredient and every instruction was simply
 * invisible. What survived was the text with an explicit color of its own (the
 * meta lines, the muted labels), which made it look like missing *data* rather
 * than missing contrast, and sent the first diagnosis in the wrong direction.
 *
 * So: resolve the tokens, find every rule that sets both a background and a
 * color, and check they can actually be told apart.
 */

import { readFileSync, readdirSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, it, expect } from 'vitest';
import { SECTIONS as REGISTERED } from './sections.js';

const TOKENS = readFileSync(resolve(process.cwd(), 'src/shared/tokens.css'), 'utf8');
/* The generated scales. Every color in TOKENS is now a step of one of these,
   so without them nothing resolves and the suite below checks nothing — which
   its own "count must not be zero" assertion caught when the palette moved. */
const PALETTE = readFileSync(resolve(process.cwd(), 'src/shared/palette.css'), 'utf8');
/* From the registry, not a list. This one said dining, kitchen and city long
   after career shipped, so career's text was never checked at all — a guard
   that covers most of what it guards, which is the commonest bug here. */
const SECTIONS = REGISTERED.map((s) => s.id);

/** The block for `selector` in `css`, or '' if it has none. */
function blockIn(css, selector) {
  const start = css.indexOf(`${selector} {`);
  return start === -1 ? '' : css.slice(start, css.indexOf('}', start));
}

/**
 * Every custom property in scope for a section, in the dark theme: the
 * palette's `:root` and section block, then tokens.css's `:root` and section
 * block — the order the browser applies them in.
 */
function tokensFor(section) {
  const paletteRoot = blockIn(PALETTE, ':root');
  const paletteSection = blockIn(PALETTE, `[data-section='${section}']`);
  const root = TOKENS.slice(0, TOKENS.indexOf('[data-section='));
  const block = blockIn(TOKENS, `[data-section='${section}']`);
  const map = {};
  for (const source of [paletteRoot, paletteSection, root, block]) {
    for (const [, name, value] of source.matchAll(/(--[\w-]+)\s*:\s*([^;]+);/g)) {
      map[name] = value.trim();
    }
  }
  return map;
}

/** Split `color-mix` arguments on top-level commas only. */
function splitArgs(text) {
  const out = [];
  let depth = 0;
  let start = 0;
  for (let i = 0; i < text.length; i += 1) {
    const c = text[i];
    if (c === '(') depth += 1;
    else if (c === ')') depth -= 1;
    else if (c === ',' && depth === 0) { out.push(text.slice(start, i)); start = i + 1; }
  }
  out.push(text.slice(start));
  return out.map((x) => x.trim());
}

function hexToRgb(hex) {
  const m = /^#?([0-9a-f]{6})$/i.exec((hex || '').trim());
  if (!m) return null;
  const n = parseInt(m[1], 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

/**
 * Resolve a CSS color to RGB, following `var()` chains and evaluating
 * `color-mix(in srgb, …)` the way the browser does.
 *
 * The mix arithmetic is here because the palette moved to it. Surfaces are now
 * derived — `--surface` is the section accent mixed into a neutral — and a
 * resolver that stops at the first non-hex value quietly skips every rule that
 * paints one. That is what happened: this suite went to **zero** paired rules
 * for dining, and the only reason anyone noticed is the assertion below that
 * the count must not be zero. A contrast suite that checks nothing passes.
 *
 * `transparent` returns null rather than a color. A mix with transparency
 * composites over whatever is behind it, which is not knowable from the
 * stylesheet — so those rules are skipped, as they always were.
 */
function resolveColor(value, map, depth = 0) {
  if (!value || depth > 12) return null;
  const v = value.trim();
  if (v === 'transparent') return null;

  const ref = v.match(/^var\((--[\w-]+)(?:\s*,\s*(.+))?\)$/);
  if (ref) return resolveColor(map[ref[1]] ?? ref[2], map, depth + 1);

  const mix = v.match(/^color-mix\(\s*in\s+srgb\s*,\s*([\s\S]+)\)$/i);
  if (mix) {
    const parts = splitArgs(mix[1]);
    if (parts.length !== 2) return null;
    const read = (raw) => {
      // The percentage can itself be a token — `var(--accent) var(--tone-surface)`
      // — and is, for every tonal surface. Read as a color, that whole string
      // resolves to nothing and the rule is skipped, which left this suite
      // checking no surface in any section. Same failure as above, one level
      // down: it came back when the percentages became tokens.
      const part = raw.replace(/var\((--[\w-]+)\)/g, (whole, name) => {
        let v = map[name];
        for (let i = 0; i < 12 && v && /^var\(--[\w-]+\)$/.test(v.trim()); i += 1) {
          v = map[v.trim().slice(4, -1)];
        }
        return v && /^[0-9.]+%$/.test(v.trim()) ? v.trim() : whole;
      });
      const pm = part.match(/^(.*?)\s+([0-9.]+)%$/) || part.match(/^([0-9.]+)%\s+(.*)$/);
      if (!pm) return { color: part, pct: null };
      const colorFirst = /%$/.test(part);
      return colorFirst
        ? { color: pm[1], pct: parseFloat(pm[2]) / 100 }
        : { color: pm[2], pct: parseFloat(pm[1]) / 100 };
    };
    const a = read(parts[0]);
    const b = read(parts[1]);
    let pa = a.pct;
    let pb = b.pct;
    if (pa == null && pb == null) { pa = 0.5; pb = 0.5; }
    else if (pa == null) pa = 1 - pb;
    else if (pb == null) pb = 1 - pa;
    const total = pa + pb;
    if (!total) return null;
    const ca = resolveColor(a.color, map, depth + 1);
    const cb = resolveColor(b.color, map, depth + 1);
    if (!ca || !cb) return null;        // a transparent side is not resolvable
    return [0, 1, 2].map((i) => (ca[i] * pa + cb[i] * pb) / total);
  }

  return hexToRgb(v);
}

function relativeLuminance([r, g, b]) {
  const f = (v) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
}

function contrast(a, b) {
  const [x, y] = [relativeLuminance(a), relativeLuminance(b)];
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
}

/** Rules that set both a background and a text color, with both resolvable. */
function pairedRules(section) {
  const css = readFileSync(
    resolve(process.cwd(), 'src/sections', section, 'styles.css'), 'utf8',
  ).replace(/\/\*[\s\S]*?\*\//g, '');
  const map = tokensFor(section);
  const out = [];

  for (const [, selector, body] of css.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    const bg = body.match(/(?:^|;)\s*background(?:-color)?\s*:\s*([^;]+)/);
    const fg = body.match(/(?:^|;)\s*color\s*:\s*([^;]+)/);
    if (!bg || !fg) continue;

    // Only the flat token/hex cases. A gradient or a keyword is not something
    // this can reason about, and guessing would produce noise rather than bugs.
    const bgRgb = resolveColor(bg[1].trim(), map);
    const fgRgb = resolveColor(fg[1].trim(), map);
    if (!bgRgb || !fgRgb) continue;
    const show = (c) => '#' + c.map((x) => Math.round(x).toString(16).padStart(2, '0')).join('');
    const bgValue = show(bgRgb);
    const fgValue = show(fgRgb);

    out.push({
      selector: selector.trim().split(',')[0].slice(0, 60),
      background: bgValue,
      color: fgValue,
      ratio: contrast(bgRgb, fgRgb),
    });
  }
  return out;
}

describe('text is distinguishable from the surface behind it', () => {
  for (const section of SECTIONS) {
    describe(section, () => {
      it('has rules setting both a background and a color', () => {
        // If this ever drops to zero the suite below is checking nothing, which
        // is a worse failure than a low-contrast rule.
        expect(pairedRules(section).length).toBeGreaterThan(0);
      });

      it('never paints text on a surface it cannot be read against', () => {
        const unreadable = pairedRules(section)
          .filter((r) => r.ratio < 2)
          .map((r) => `${r.selector}  color ${r.color} on background ${r.background} (${r.ratio.toFixed(2)}:1)`);
        expect(unreadable).toEqual([]);
      });
    });
  }
});

describe('a section stylesheet only reads tokens meant for it', () => {
  // The structural half of the same guard. kitchen reads `--k-*`; the collision
  // that caused the bug is impossible once the namespaces are disjoint.
  const SHARED_SEMANTIC = [
    '--ground', '--surface', '--surface-2', '--rule',
    '--ink', '--ink-dim', '--accent', '--positive', '--warning', '--critical',
  ];

  it('kitchen reads none of the shared semantic color names', () => {
    const css = readFileSync(resolve(process.cwd(), 'src/sections/kitchen/styles.css'), 'utf8');
    const used = [...css.matchAll(/var\((--[\w-]+)\)/g)].map((m) => m[1]);
    const collisions = [...new Set(used.filter((n) => SHARED_SEMANTIC.includes(n)))];
    expect(collisions).toEqual([]);
  });

  it('every token a section stylesheet reads is actually defined for it', () => {
    // A typo'd or dropped token resolves to nothing and the property is simply
    // not applied — silent, and invisible in review.
    for (const section of SECTIONS) {
      const css = readFileSync(resolve(process.cwd(), 'src/sections', section, 'styles.css'), 'utf8');
      const map = tokensFor(section);
      // A section may also define a token of its own, scoped to one component —
      // kitchen derives `--fav-gutter` on the card from the type scale and the
      // spacing scale together, because the two halves of that measurement
      // move on different ladders and a literal would be right at one density
      // and wrong at the other. Those count as defined.
      const local = new Set([...css.matchAll(/^\s*(--[\w-]+)\s*:/gm)].map((m) => m[1]));
      const used = [...new Set([...css.matchAll(/var\((--[\w-]+)\)/g)].map((m) => m[1]))];
      const undefinedTokens = used.filter((n) => !(n in map) && !local.has(n));
      expect(undefinedTokens, `${section} reads tokens nothing defines`).toEqual([]);
    }
  });
});

describe('tokens named from JavaScript', () => {
  /**
   * The rules above read stylesheets. A component can also hand back a token
   * name as a string — `background: coverageColor(pct)` — and nothing in CSS
   * ever mentions it, so a name that does not exist resolves to nothing and
   * the element renders unstyled rather than wrong.
   *
   * That is not hypothetical: coverageColor returned --sky, --herb, --turmeric
   * and --chili, four names the port left behind, and every recipe coverage
   * bar was gray.
   */
  const JS_FILES = [];
  (function walk(dir) {
    for (const entry of readdirSync(resolve(process.cwd(), dir), { withFileTypes: true })) {
      const rel = `${dir}/${entry.name}`;
      if (entry.isDirectory()) walk(rel);
      else if (/\.jsx?$/.test(entry.name) && !/\.test\./.test(entry.name)) JS_FILES.push(rel);
    }
  }('src'));

  it('names only tokens that are defined somewhere', () => {
    const defined = new Set();
    // palette.css too: the generated scales are tokens (`--swatch-teal-9`).
    const sheets = [TOKENS, readFileSync(resolve(process.cwd(), 'src/shared/palette.css'), 'utf8')];
    for (const section of ['dining', 'kitchen', 'city']) {
      sheets.push(readFileSync(
        resolve(process.cwd(), 'src/sections', section, 'styles.css'), 'utf8'));
    }
    for (const css of sheets) {
      for (const m of css.matchAll(/(--[\w-]+)\s*:/g)) defined.add(m[1]);
    }

    const missing = [];
    for (const file of JS_FILES) {
      const src = readFileSync(resolve(process.cwd(), file), 'utf8');
      for (const m of src.matchAll(/var\((--[\w-]+)\)/g)) {
        // A custom property the app publishes at runtime rather than in CSS.
        if (m[1] === '--shell-bar-h') continue;
        if (!defined.has(m[1])) missing.push(`${file}: ${m[1]}`);
      }
    }
    expect(missing).toEqual([]);
  });
});
