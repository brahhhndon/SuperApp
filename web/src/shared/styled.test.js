/**
 * Every class name written as a literal has a rule behind it.
 *
 * A class with no rule fails in the quietest way an interface can: the element
 * renders, the markup looks right in review, and only the pixels are wrong.
 * Nothing throws, no test that asserts on text or roles notices, and the
 * screen just looks like an unstyled document.
 *
 * Two of these shipped. `Results.jsx` asked for `.source-count` while the
 * stylesheet described `.source-chip-count`, so the number beside each source
 * chip lost its pill; and `DropCheckPanel.jsx` used `.dn-panel`,
 * `.dn-panel-title` and `.dn-muted`, none of which ever had rules, so that
 * whole panel rendered as a browser-default <h2> over bare text.
 *
 * Only literals are checked. A class assembled from an expression —
 * `cat-${category}`, `v-${n}` — has its prefix here and its rule under a name
 * this cannot see, and guessing at those would make the guard cry wolf.
 */
import { readFileSync, readdirSync } from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import { SECTIONS as REGISTERED } from './sections.js';

const SRC = path.join(process.cwd(), 'src');

function walk(dir, test, out = []) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(p, test, out);
    else if (test(entry.name)) out.push(p);
  }
  return out;
}

// Derived from the registry rather than written out. The hand-maintained
// version did not grow when a fourth section shipped, which is the same shape
// of hole that let a section's database default off the mounted volume: a
// guard whose scope is a literal list silently stops covering new code.
const SECTIONS = REGISTERED.map((s) => s.id);

// The shell's own components — App.jsx, Shell.jsx, Today.jsx — are not inside
// any section, so nothing checked their class names until `visually-hidden`
// shipped undefined at the document level and rendered "Jump to a date" as
// ordinary text in the middle of the Today header. The guard covered three
// directories and the fourth was the one nobody owned.
const SHARED = 'shared';

// Wrappers and hooks that are deliberately unstyled: the shell queries them,
// or a test does. Listing them is the point — an addition here is a decision.
const NOT_FOR_STYLING = new Set([
  'city-root',    // the section wrapper; scope-section-css keys on .section-city
  'chip-label',   // a bare span inside .chip, which owns the layout
]);

describe.each([...SECTIONS, SHARED])('%s styles every class it names', (section) => {
  const dir = section === SHARED
    ? path.join(SRC, SHARED)
    : path.join(SRC, 'sections', section);

  const css = [
    ...walk(dir, (f) => f.endsWith('.css')),
    ...walk(path.join(SRC, SHARED), (f) => f.endsWith('.css')),
  ].map((f) => readFileSync(f, 'utf8')).join('\n');

  const defined = new Set([...css.matchAll(/\.([A-Za-z][\w-]*)/g)].map((m) => m[1]));

  it('has a rule for every literal class name', () => {
    const orphans = [];
    for (const file of walk(dir, (f) => /\.jsx?$/.test(f) && !/\.test\./.test(f))) {
      const src = readFileSync(file, 'utf8');
      for (const m of src.matchAll(/className=(?:"([^"{}]*)"|\{`([^`]*)`\})/g)) {
        // Mark the interpolations rather than deleting them. `cat-${category}`
        // is one class name whose rule is `.cat-Music`; blanking the expression
        // would leave the fragment `cat-` looking like a complete name with no
        // rule, which is the guard crying wolf at the very pattern it cannot
        // check. Any token still carrying the marker is skipped.
        const literal = (m[1] || m[2] || '').replace(/\$\{[^}]*\}/g, '\u0000');
        for (const name of literal.split(/\s+/)) {
          if (name.includes('\u0000')) continue;
          if (!/^[A-Za-z][\w-]*$/.test(name)) continue;
          if (defined.has(name) || NOT_FOR_STYLING.has(name)) continue;
          const line = src.slice(0, m.index).split('\n').length;
          orphans.push(`${path.relative(SRC, file)}:${line}  .${name}`);
        }
      }
    }
    expect([...new Set(orphans)], 'no rule in this section’s stylesheet').toEqual([]);
  });
});
