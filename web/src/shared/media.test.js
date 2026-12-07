/**
 * The four size classes (docs/DESIGN.md §3), and that nothing goes around them.
 *
 * Eleven different width thresholds had grown across the stylesheets (560,
 * 600, 620, 640, 720, 820, 900, 1000, 1100, 1280/1300, 1600, 2000), each one
 * a layout someone looked at once at one width. Four classes, defined in one
 * file and mirrored in one constant, is what keeps that from coming back.
 */
import { readFileSync, readdirSync } from 'node:fs';
import { resolve } from 'node:path';
import postcss from 'postcss';
import postcssCustomMedia from 'postcss-custom-media';
import postcssGlobalData from '@csstools/postcss-global-data';
import { describe, expect, it } from 'vitest';
import { BREAKPOINTS, atLeast } from './breakpoints.js';

const SRC = resolve(process.cwd(), 'src');
const media = readFileSync(resolve(SRC, 'shared/media.css'), 'utf8');

const sheets = [];
(function walk(dir) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const path = resolve(dir, entry.name);
    if (entry.isDirectory()) walk(path);
    else if (entry.name.endsWith('.css') && entry.name !== 'media.css') sheets.push(path);
  }
}(SRC));

const strip = (t) => t.replace(/\/\*[\s\S]*?\*\//g, '');

describe('size classes', () => {
  it('media.css defines exactly four width classes, and BREAKPOINTS agrees', () => {
    const widths = Object.fromEntries([...strip(media).matchAll(
      /@custom-media --([a-z]+)\s+\(width >= (\d+)px\);/g,
    )].map(([, name, px]) => [name, Number(px)]));
    expect(widths).toEqual({ ...BREAKPOINTS });
    expect(Object.keys(widths)).toHaveLength(4);
    expect(atLeast('large')).toBe('(width >= 1200px)');
  });

  it('no stylesheet writes a raw width media query', () => {
    const raw = sheets.flatMap((path) => [...strip(readFileSync(path, 'utf8'))
      .matchAll(/@media[^{]*\b(?:min-|max-)?width\s*[:<>=]/g)]
      .map((m) => `${path.slice(SRC.length + 1)}: ${m[0].trim()}`));
    expect(raw).toEqual([]);
  });

  it('every custom media a stylesheet names is defined', () => {
    const defined = new Set([...media.matchAll(/@custom-media (--[a-z0-9-]+)/g)].map((m) => m[1]));
    const used = new Set(sheets.flatMap((path) => [...strip(readFileSync(path, 'utf8'))
      .matchAll(/@media[^{]*?\((--[a-z0-9-]+)\)/g)].map((m) => m[1])));
    expect([...used].filter((n) => !defined.has(n))).toEqual([]);
    expect(used.size).toBeGreaterThan(2);
  });

  it('the build expands every class to a plain range query', async () => {
    // The plugin is the instrument, so check it does what the stylesheets
    // assume: `not (--medium)` must become "narrower than 600", not vanish.
    const run = (css) => postcss([
      postcssGlobalData({ files: [resolve(SRC, 'shared/media.css')] }),
      postcssCustomMedia(),
    ]).process(css, { from: resolve(SRC, 'x.css') }).then((r) => r.css.trim());
    expect(await run('@media (--large) { a { b: c } }')).toBe('@media (width >= 1200px) { a { b: c } }');
    expect(await run('@media not (--medium) { a { b: c } }')).toBe('@media not (width >= 600px) { a { b: c } }');
    expect(await run('@media (--fine) { a { b: c } }'))
      .toBe('@media (hover: hover) and (pointer: fine) { a { b: c } }');
  });
});

describe('native feel in the stylesheets (DESIGN.md §7)', () => {
  const tokens = readFileSync(resolve(SRC, 'shared/tokens.css'), 'utf8');

  it('hover styles exist only for a mouse or trackpad', () => {
    // A :hover rule outside (--fine) sticks on the iPhone after a tap: the
    // control stays highlighted until something else is touched.
    const loose = [];
    for (const path of sheets) {
      postcss.parse(readFileSync(path, 'utf8')).walkRules((rule) => {
        if (!rule.selector.includes(':hover')) return;
        let fine = false;
        for (let p = rule.parent; p; p = p.parent) {
          if (p.type === 'atrule' && p.name === 'media' && /\(--fine\)|hover:\s*hover/.test(p.params)) fine = true;
        }
        if (!fine) loose.push(`${path.slice(SRC.length + 1)}: ${rule.selector}`);
      });
    }
    expect(loose).toEqual([]);
  });

  it('pressed states come from data-pressed, never :active', () => {
    const active = sheets.flatMap((path) => [...strip(readFileSync(path, 'utf8')).matchAll(/[^{}]*:active[^{}]*\{/g)]
      .map((m) => `${path.slice(SRC.length + 1)}: ${m[0].trim()}`));
    expect(active).toEqual([]);
    expect(tokens).toMatch(/\[data-pressed\] \{\s*transform: translateY\(1px\);/);
  });

  it('the document taps fast, never flashes gray, never rubber-bands', () => {
    const html = /\nhtml \{([^}]*)\}/.exec(strip(tokens))[1];
    expect(html).toContain('touch-action: manipulation');
    expect(html).toContain('-webkit-tap-highlight-color: transparent');
    expect(html).toContain('overscroll-behavior: none');
  });

  it('pads the side safe areas and hard-codes no top inset', () => {
    expect(tokens).toMatch(/padding-left: env\(safe-area-inset-left/);
    expect(tokens).toMatch(/padding-right: env\(safe-area-inset-right/);
    // A fallback constant for the top would push the bar down twice on the
    // iPhones that report 0 under an opaque status bar (WebKit 301994).
    const all = sheets.map((p) => strip(readFileSync(p, 'utf8'))).join('\n');
    expect(all).not.toMatch(/safe-area-inset-top,\s*[1-9]/);
  });
});
