// @vitest-environment node
/**
 * Every Suspense fallback that draws something carries `data-fallback`, which
 * the e2e wait after a tap (e2e/fixtures.js `calm`) waits to be gone. A
 * fallback without it is a page the sweep can inspect half-drawn and pass
 * (second review, 2026-11-20). `fallback={null}` draws nothing; a component
 * fallback is checked where it is defined (App.jsx `Loading`).
 */
import { readdirSync, readFileSync } from 'node:fs';
import { join, relative } from 'node:path';
import { describe, expect, it } from 'vitest';

const ROOT = process.cwd();

function sources(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return sources(path);
    return /\.jsx$/.test(entry.name) && !/\.test\.jsx$/.test(entry.name) ? [path] : [];
  });
}

describe('Suspense fallbacks', () => {
  it('mark themselves for the e2e wait', () => {
    const unmarked = sources(join(ROOT, 'src')).flatMap((path) => readFileSync(path, 'utf8').split('\n')
      .map((line, i) => [line, i + 1])
      .filter(([line]) => /fallback=\{<(?![A-Z])/.test(line) && !line.includes('data-fallback'))
      .map(([, n]) => `${relative(ROOT, path)}:${n}`));
    expect(unmarked).toEqual([]);
  });

  it('the shared Loading fallback is marked too', () => {
    const app = readFileSync(join(ROOT, 'src/App.jsx'), 'utf8');
    expect(app).toMatch(/function Loading\(\) \{\n\s*return <div [^>]*data-fallback/);
  });
});
