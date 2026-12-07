/**
 * The icon set's invariants.
 *
 * Two of these replace a failure mode the emoji did not have. `Icon` renders
 * `null` for a name it does not know — which is the right runtime behavior, a
 * missing glyph should not blank the page — but it means a typo'd or renamed
 * icon disappears in silence. A category chip would simply lose its mark and
 * nothing would say so.
 */
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { resolve, join } from 'node:path';
import { describe, expect, it } from 'vitest';
import Icon, { ICON_NAMES } from './Icon.jsx';
import { render } from '@testing-library/react';

const SRC = resolve(process.cwd(), 'src');

function walk(dir) {
  return readdirSync(dir).flatMap((entry) => {
    const p = join(dir, entry);
    if (entry === 'node_modules') return [];
    return statSync(p).isDirectory() ? walk(p) : [p];
  });
}
const sources = walk(SRC).filter((p) => /\.(jsx|js|css)$/.test(p) && !p.includes('.test.'));
const iconSource = readFileSync(resolve(SRC, 'shared/Icon.jsx'), 'utf8');

describe('the icon set is one set', () => {
  it('every icon draws on the same grid', () => {
    // 24×24 for all of them. A glyph drawn on a different grid is optically a
    // different size from the one beside it in the same row of chips, which is
    // most of what makes a hand-assembled set look hand-assembled.
    const viewBoxes = iconSource.match(/viewBox="[^"]+"/g) || [];
    expect(new Set(viewBoxes).size).toBe(1);
    expect(viewBoxes[0]).toBe('viewBox="0 0 24 24"');
  });

  it('every icon is stroked, never filled', () => {
    // One filled glyph beside stroked ones reads as two sets — the mistake the
    // emoji were already making.
    expect(iconSource).not.toMatch(/\bfill="(?!none)[^"]+"/);
    expect(iconSource).toMatch(/stroke="currentColor"/);
  });

  it('no icon names a color', () => {
    // `currentColor` is the whole reason these work across four accents, nine
    // category hues and two themes without a single extra rule. A hex in here
    // would be a glyph that stays dark on the dark theme.
    const paths = iconSource.slice(iconSource.indexOf('const PATHS'));
    expect(paths.match(/#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(/g)).toBeNull();
  });

  it('renders nothing rather than throwing for an unknown name', () => {
    const { container } = render(<Icon name="not-a-real-icon" />);
    expect(container.querySelector('svg')).toBeNull();
  });

  it('sizes itself in em so it tracks the type scale', () => {
    // A pixel size would stop following the desktop bump and the density
    // setting, and the icon would drift out of proportion with its label at
    // exactly the sizes where that is most obvious.
    const { container } = render(<Icon name="clock" />);
    const svg = container.querySelector('svg');
    expect(svg.getAttribute('width')).toMatch(/em$/);
    expect(svg.getAttribute('height')).toBe(svg.getAttribute('width'));
  });
});

describe('every icon the app asks for exists', () => {
  // `Icon` renders null for a name it does not know, so a rename or a typo is
  // silent at runtime: the chip keeps working and simply loses its mark.
  // Reads whole `<Icon ... />` tags rather than only `name="..."`, because an
  // icon is sometimes picked by state — the density control renders the glyph
  // named after the setting it is showing. Pulling every quoted word out of the
  // tag catches the ternary form without the scanner having to understand JSX.
  const used = new Set();
  for (const file of sources) {
    const text = readFileSync(file, 'utf8');
    for (const tag of text.match(/<Icon\b[^>]*\/>/g) || []) {
      for (const m of tag.matchAll(/['"]([a-z][a-z-]*)['"]/g)) used.add(m[1]);
    }
    for (const m of text.matchAll(/icon:\s*'([a-z-]+)'/g)) used.add(m[1]);
    // A component that draws the icon for you (Money's card heading, `<Head icon="trend">`).
    for (const m of text.matchAll(/\bicon="([a-z-]+)"/g)) used.add(m[1]);
  }

  it('finds the names the app actually uses', () => {
    expect(used.size).toBeGreaterThan(12);
  });

  it('defines every one of them', () => {
    const missing = [...used].filter((n) => !ICON_NAMES.includes(n));
    expect(missing, 'referenced but not drawn').toEqual([]);
  });

  it('draws nothing it does not use', () => {
    // The other direction, so the set does not accumulate glyphs nobody asked
    // for — which is how a hand-drawn set stops being worth maintaining.
    const unused = ICON_NAMES.filter((n) => !used.has(n));
    expect(unused, 'drawn but never used').toEqual([]);
  });
});

describe('the emoji do not come back', () => {
  it('no source file carries a pictographic emoji', () => {
    // There were 1,378 rendered on one screen of city's results. The ones kept
    // deliberately — ✓ ⚠ ✕ ★ → — are in the Dingbats and Arrows blocks and are
    // type rather than pictures: they inherit color, they are set in the body
    // face, and they sit inside sentences. This range is the pictographic one.
    const PICTOGRAPH = /[\u{1F300}-\u{1FAFF}]/u;
    const offenders = sources
      .filter((p) => PICTOGRAPH.test(readFileSync(p, 'utf8')))
      .map((p) => p.replace(`${SRC}/`, ''));
    expect(offenders, 'use Icon instead, or just words').toEqual([]);
  });
});
