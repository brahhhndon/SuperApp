/**
 * Money's share colors (shareColors.js, 2026-11-11): what a pick may be, how it paints, that every
 * choice reads in every theme, and that the first-paint script paints them before the first frame.
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import runInNewContext from 'node:vm';
import { afterEach, describe, expect, it } from 'vitest';
import { buildScales, contrast } from '../../scripts/palette.mjs';
import { applyAccents, cleanAccents } from './accents.js';
import {
  SHARE_CHOICES, SHARE_GRAY, SHARE_KEYS, cleanShares, shareColor, shareOwner, withoutShares,
} from './shareColors.js';
import { SWATCH_IDS } from './swatches.js';

afterEach(() => document.documentElement.removeAttribute('style'));

describe('what a pick may be', () => {
  it('is one of the swatches or gray, for one of the three shares', () => {
    expect(SHARE_KEYS).toEqual(['share-me', 'share-partner', 'share-both']);
    expect(SHARE_CHOICES).toEqual([...SWATCH_IDS, SHARE_GRAY]);
    expect(SHARE_KEYS.map(shareOwner)).toEqual(['me', 'partner', 'both']);
  });

  it('drops what is unknown, and keeps no two shares of one color (the first keeps it)', () => {
    expect(cleanShares({ 'share-me': 'mauve', 'share-nobody': 'teal', 'share-partner': 'sky' })).toEqual({ 'share-partner': 'sky' });
    expect(cleanShares({ 'share-me': 'blue', 'share-partner': 'blue', 'share-both': 'gray' }))
      .toEqual({ 'share-me': 'blue', 'share-both': 'gray' });
    expect(cleanShares(null)).toEqual({});
  });

  it('rides in the accents set beside the section colors, and comes out of it', () => {
    const set = cleanAccents({ dining: 'teal', 'share-me': 'violet', kitchen: 'violet' });
    expect(set).toEqual({ dining: 'teal', 'share-me': 'violet' });
    expect(withoutShares(set)).toEqual({ dining: 'teal' });
  });

  it('is nothing chosen, for anyone, until someone picks: the default is the same for both', () => {
    expect(cleanAccents({})).toEqual({});
    expect(cleanAccents({ dining: 'teal' })).toEqual({ dining: 'teal' });
  });
});

describe('how a pick paints', () => {
  it('sets one variable per share on the root, and removes it for the default', () => {
    const root = document.documentElement;
    applyAccents({ 'share-me': 'violet', 'share-both': 'gray' });
    expect(root.style.getPropertyValue('--share-me')).toBe('var(--swatch-violet-9)');
    expect(root.style.getPropertyValue('--share-both')).toBe('var(--neutral-9)');
    expect(root.style.getPropertyValue('--share-partner')).toBe('');
    applyAccents({ 'share-partner': 'amber' });
    expect(root.style.getPropertyValue('--share-me')).toBe('');
    expect(root.style.getPropertyValue('--share-partner')).toBe('var(--swatch-amber-9)');
    applyAccents({});
    expect(['--share-me', '--share-partner', '--share-both'].map((n) => root.style.getPropertyValue(n))).toEqual(['', '', '']);
  });

  it('names the same colors the picker offers', () => {
    expect(shareColor('teal')).toBe('var(--swatch-teal-9)');
    expect(shareColor(SHARE_GRAY)).toBe('var(--neutral-9)');
  });

  it('reaches Who paid, Who saved and the category bars through one rule each, with today’s colors behind it', () => {
    const css = readFileSync(resolve(process.cwd(), 'src/sections/money/styles.css'), 'utf8');
    for (const [owner, was] of [['me', 'var(--accent)'], ['partner', 'var(--info-9)'], ['both', 'var(--tone-8)']]) {
      expect(css).toContain(`.money-who-seg.is-${owner} { background: var(--share-${owner}, ${was}); }`);
      expect(css).toContain(`.money-who-dot.is-${owner} { background: var(--share-${owner}, ${was}); }`);
    }
  });
});

describe('every choice reads in every theme', () => {
  const scales = buildScales();
  const THEMES = ['dark', 'light', 'dark-hc', 'light-hc'];
  const scaleOf = (choice) => (choice === SHARE_GRAY ? scales.neutral : scales[`swatch-${choice}`]);

  it('has a generated scale for each choice', () => {
    for (const choice of SHARE_CHOICES) expect(scaleOf(choice), choice).toBeTruthy();
  });

  for (const choice of SHARE_CHOICES) {
    for (const theme of THEMES) {
      it(`${choice} ${theme}: the fill (step 9) clears 3:1 on every surface it is drawn on`, () => {
        const steps = scaleOf(choice).themes[theme];
        steps.slice(0, 3).forEach((surface) => {
          expect(contrast(steps[8].rgb, surface.rgb), `${choice} ${theme}`).toBeGreaterThanOrEqual(3);
        });
      });
    }
  }
});

describe('the first-paint script (index.html)', () => {
  const html = readFileSync(resolve(process.cwd(), 'index.html'), 'utf8');
  const script = html.split('<script>').map((part) => part.split('</script>')[0]).find((part) => part.includes('super-app:accents'));

  const paint = (accents) => {
    const style = {};
    const attrs = {};
    const sandbox = {
      localStorage: { getItem: (k) => (k === 'super-app:accents' ? JSON.stringify(accents) : null) },
      document: { documentElement: { style: { setProperty: (n, v) => { style[n] = v; } }, setAttribute: (n, v) => { attrs[n] = v; } } },
    };
    runInNewContext.runInNewContext(script, sandbox);
    return style;
  };

  it('is the one that paints accents', () => {
    expect(script).toBeTruthy();
  });

  it('paints the share colors before the first frame, a swatch’s step 9 or the neutral’s', () => {
    const style = paint({ 'share-me': 'violet', 'share-partner': 'gray', 'share-both': 'amber' });
    expect(style['--share-me']).toBe('var(--swatch-violet-9)');
    expect(style['--share-partner']).toBe('var(--neutral-9)');
    expect(style['--share-both']).toBe('var(--swatch-amber-9)');
  });

  it('still paints a section’s scale, and paints nothing for a name it does not know', () => {
    const style = paint({ dining: 'teal', 'share-nobody': 'teal', 'share-me': 'Not Valid!' });
    expect(style['--dining-9']).toBe('var(--swatch-teal-9)');
    expect(Object.keys(style).filter((n) => n.startsWith('--share'))).toEqual([]);
  });
});
