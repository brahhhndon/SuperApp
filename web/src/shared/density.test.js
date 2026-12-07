/**
 * The density setting, and the ladder it moves.
 *
 * The behavioral tests are short because the logic is shared with the theme
 * (`prefs.js`). What is worth testing here is the *shape of the ladder* — that
 * compact is genuinely tighter at every step, that it never collapses two steps
 * into one, and that it does not touch the type.
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { afterEach, describe, expect, it } from 'vitest';
import {
  DENSITIES, DEFAULT_DENSITY, DENSITY_KEY,
  applyDensity, nextDensity, readDensity, writeDensity,
} from './density.js';

const css = readFileSync(resolve(process.cwd(), 'src/shared/tokens.css'), 'utf8');
const memory = (init = {}) => {
  const data = { ...init };
  return { getItem: (k) => (k in data ? data[k] : null),
           setItem: (k, v) => { data[k] = String(v); },
           removeItem: (k) => { delete data[k]; }, data };
};

afterEach(() => document.documentElement.removeAttribute('data-density'));

describe('choosing a density', () => {
  it('defaults to comfortable and stamps nothing for it', () => {
    expect(readDensity(memory())).toBe(DEFAULT_DENSITY);
    applyDensity(DEFAULT_DENSITY, document.documentElement);
    expect(document.documentElement.hasAttribute('data-density')).toBe(false);
  });

  it('stamps an explicit choice', () => {
    applyDensity('compact', document.documentElement);
    expect(document.documentElement.getAttribute('data-density')).toBe('compact');
  });

  it('stores compact and clears the key for comfortable', () => {
    const store = memory();
    writeDensity('compact', store);
    expect(store.data[DENSITY_KEY]).toBe('compact');
    writeDensity('comfortable', store);
    expect(DENSITY_KEY in store.data).toBe(false);
  });

  it('ignores a value it does not recognize', () => {
    expect(readDensity(memory({ [DENSITY_KEY]: 'tiny' }))).toBe(DEFAULT_DENSITY);
  });

  it('cycles through both and back', () => {
    expect(nextDensity('comfortable')).toBe('compact');
    expect(nextDensity('compact')).toBe('comfortable');
    expect(DENSITIES).toHaveLength(2);
  });
});

describe('the compact ladder', () => {
  const read = (block) => Object.fromEntries(
    [...block.matchAll(/(--space-[0-9-]+):\s*([0-9.]+)px/g)].map((m) => [m[1], parseFloat(m[2])]));
  const rootBody = (() => {
    const m = /^:root \{/m.exec(css);
    const open = m.index + m[0].length - 1;
    return css.slice(open + 1, css.indexOf('\n}', open));
  })();
  const compactBody = /:root\[data-density='compact'\] \{([\s\S]*?)\n\}/.exec(css)[1];
  const base = read(rootBody);
  const compact = read(compactBody);

  it('redefines every step the base ladder has', () => {
    // A step left out keeps its comfortable value, so one piece of the layout
    // silently refuses to get denser — which reads as a bug in the setting
    // rather than as a gap in the ladder.
    expect(Object.keys(compact).sort()).toEqual(Object.keys(base).sort());
    expect(Object.keys(base).length).toBeGreaterThan(8);
  });

  it('is never looser than comfortable', () => {
    Object.entries(base).forEach(([step, v]) => {
      expect(compact[step], `${step} is not tighter`).toBeLessThanOrEqual(v);
    });
  });

  it('is actually tighter where it matters', () => {
    // `--space-0-5` is a hairline inset and stays 2px at both densities, so
    // "tighter overall" is the claim, not "tighter everywhere".
    const tightened = Object.keys(base).filter((k) => compact[k] < base[k]);
    expect(tightened.length).toBeGreaterThan(8);
  });

  it('keeps the steps in order and distinct', () => {
    // Two steps rounding to the same number would make the compact layout lose
    // a distinction the comfortable one draws — a card's padding and the gap
    // between cards becoming the same value, so the grid reads as one block.
    const ordered = Object.keys(base).sort((a, b) => base[a] - base[b]);
    const values = ordered.map((k) => compact[k]);
    expect(values).toEqual([...values].sort((a, b) => a - b));
    expect(new Set(values).size).toBe(values.length);
  });

  it('renders on whole pixels', () => {
    // A 2.25px gap renders as 2 or 3 depending on where the box falls, so a
    // row of chips ends up unevenly spaced at one density and not the other.
    Object.values(compact).forEach((v) => expect(Number.isInteger(v)).toBe(true));
  });

  it('the desktop ladder has the same steps and is never tighter', () => {
    // The base ladder is the phone. A step missing from the desktop block keeps
    // its phone value on a monitor — silently, and only for the rules that use
    // that step, which is the hardest kind of spacing bug to see.
    // By content, not by position: type and spacing each have their own block.
    const blocks = [...css.matchAll(/@media \(--[a-z]+\) \{\n\s*:root \{\n([\s\S]*?)\n {2}\}/g)]
      .map((x) => x[1]).filter((b) => b.includes('--space-'));
    expect(blocks, 'no desktop spacing block').toHaveLength(1);
    const desktop = read(blocks[0]);
    expect(Object.keys(desktop).sort()).toEqual(Object.keys(base).sort());
    Object.entries(base).forEach(([step, v]) => {
      expect(desktop[step], `${step} is tighter on a desktop`).toBeGreaterThanOrEqual(v);
    });
    // ...and it must actually be more generous somewhere, or it is dead code.
    expect(Object.keys(base).filter((k) => desktop[k] > base[k]).length).toBeGreaterThan(4);
  });

  it('does not touch the type scale', () => {
    // Density is the space between things, never the size of the things. A
    // compact setting that shrank the type would be a zoom control.
    expect(compactBody).not.toMatch(/--text-/);
  });
});
