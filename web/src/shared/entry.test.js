// @vitest-environment node
/**
 * What the first download may not contain. Every module main.jsx reaches by
 * a static import lands in the entry chunk (vite.config.js puts Rolldown's
 * `$initial` in `core`), so one `import Sheet` in the top bar's Display menu
 * put Base UI's Drawer, about 33 kB gzip, in front of every screen: Date
 * Night's and Trip's Lighthouse LCP went over 3 s in CI (Oct 30). The entry
 * stayed under size-limit's 150 kB, so nothing else noticed.
 *
 * A static walk of the source, not the build, so it runs with the unit tests;
 * the first test checks the walk itself finds the shell.
 */
import { existsSync, readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

const SRC = resolve(dirname(fileURLToPath(import.meta.url)), '..');

// Packages a screen loads after its first paint, through lazy() or import().
const LATER = [/^@base-ui\//];

// `import x from '…'`, `import '…'` and `export … from '…'`, not `import('…')`.
const STATIC = /(?:^|[\s;])(?:import|export)\s+(?:[^'"();]*?\sfrom\s+)?['"]([^'"]+)['"]/g;

const resolveFile = (from, spec) => {
  const base = resolve(dirname(from), spec);
  return ['', '.js', '.jsx', '/index.js', '/index.jsx'].map((ext) => base + ext)
    .find((path) => existsSync(path) && !path.endsWith('/') && /\.(js|jsx)$/.test(path));
};

function staticGraph(entry) {
  const seen = new Map();   // file -> the file that first imported it
  const packages = new Map();   // package -> the file that imported it
  const queue = [entry];
  seen.set(entry, null);
  while (queue.length) {
    const file = queue.shift();
    const source = readFileSync(file, 'utf8').replace(/\/\*[\s\S]*?\*\/|\/\/[^\n]*/g, '');
    for (const [, spec] of source.matchAll(STATIC)) {
      if (spec.startsWith('.')) {
        const next = resolveFile(file, spec);
        if (next && !seen.has(next)) { seen.set(next, file); queue.push(next); }
      } else if (!packages.has(spec)) {
        packages.set(spec, file);
      }
    }
  }
  return { seen, packages };
}

describe('the entry chunk', () => {
  const { seen, packages } = staticGraph(join(SRC, 'main.jsx'));

  it('reaches the shell through static imports (the walk itself works)', () => {
    expect(seen.has(join(SRC, 'shared/Shell.jsx'))).toBe(true);
    expect(seen.has(join(SRC, 'shared/DisplayMenu.jsx'))).toBe(true);
    expect(packages.has('react')).toBe(true);
  });

  it('leaves the lazy screens and sheets out', () => {
    expect(seen.has(join(SRC, 'shared/Sheet.jsx'))).toBe(false);
    expect(seen.has(join(SRC, 'sections/dining/index.jsx'))).toBe(false);
    // The shell's panels and Search, opened on demand (Nov 2).
    for (const file of ['Search.jsx', 'Capture.jsx', 'NeedsList.jsx', 'ShortcutsPanel.jsx']) {
      expect(seen.has(join(SRC, 'shared', file)), file).toBe(false);
    }
  });

  it('holds no package a screen loads after its first paint', () => {
    expect(later(seen, packages)).toEqual([]);
  });
});

// The same for each screen Lighthouse measures: its chunk loads beside the
// entry, before its data and its first paint. The Recipe Box imported Sheet
// directly (Oct 29) and fetched Base UI ahead of the recipes.
describe.each(['dining', 'trip', 'kitchen', 'city'])('the %s chunk', (section) => {
  it('holds no package a screen loads after its first paint', () => {
    const { seen, packages } = staticGraph(join(SRC, `sections/${section}/index.jsx`));
    expect(later(seen, packages)).toEqual([]);
  });
});

function later(seen, packages) {
  const chain = (file) => {
    const out = [];
    for (let at = file; at; at = seen.get(at)) out.unshift(at.slice(SRC.length + 1));
    return out.join(' → ');
  };
  return [...packages].filter(([spec]) => LATER.some((re) => re.test(spec)))
    .map(([spec, file]) => `${spec} via ${chain(file)}`);
}
