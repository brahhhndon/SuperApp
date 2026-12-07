// @vitest-environment node
/**
 * The pre-push hook's Playwright run and `npm run shots:quick` cover every
 * spec the full matrix runs on a phone, and every spec it runs on a laptop.
 * playwright.config.js moved the phone-only and layout specs to the light
 * phone, while the gate still ran only the dark one: 17 tests, and none of the
 * sweeps, sheets, reach or foot-bar checks (second review, 2026-11-20).
 */
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import config from '../playwright.config.js';

const ROOT = process.cwd();
const SPECS = readdirSync(join(ROOT, 'e2e')).filter((f) => f.endsWith('.spec.js')).sort();
const byName = Object.fromEntries(config.projects.map((p) => [p.name, p]));
const runs = (project, spec) => !(project.testIgnore || []).includes(`**/${spec}`);
const projectsIn = (command) => [...command.matchAll(/--project=(\S+)/g)].map((m) => m[1]);

const isPhone = (p) => p.use.browserName === 'webkit' && p.use.isMobile;
const isLaptop = (p) => p.use.browserName === 'chromium';

function missing(gate) {
  const projects = gate.map((name) => byName[name]);
  expect(projects.every(Boolean), `every project the gate names exists: ${gate}`).toBe(true);
  const out = [];
  for (const [kind, of] of [['phone', isPhone], ['laptop', isLaptop]]) {
    const all = config.projects.filter(of);
    const mine = projects.filter(of);
    for (const spec of SPECS) {
      if (all.some((p) => runs(p, spec)) && !mine.some((p) => runs(p, spec))) out.push(`${kind}: ${spec}`);
    }
  }
  return out;
}

describe('the quick Playwright gate', () => {
  it('the pre-push hook runs every spec on a phone and on a laptop', () => {
    const hook = readFileSync(join(ROOT, '../scripts/git-hooks/pre-push'), 'utf8');
    const gate = projectsIn(hook.slice(hook.indexOf('playwright test')));
    expect(gate.length).toBeGreaterThan(0);
    expect(missing(gate)).toEqual([]);
  });

  it('shots:quick runs every spec on a phone and on a laptop', () => {
    const pkg = JSON.parse(readFileSync(join(ROOT, 'package.json'), 'utf8'));
    const gate = projectsIn(pkg.scripts['shots:quick']);
    expect(gate.length).toBeGreaterThan(0);
    expect(missing(gate)).toEqual([]);
  });

  it('keeps dark contrast on the phone in both', () => {
    const hook = readFileSync(join(ROOT, '../scripts/git-hooks/pre-push'), 'utf8');
    const pkg = JSON.parse(readFileSync(join(ROOT, 'package.json'), 'utf8'));
    for (const gate of [projectsIn(hook.slice(hook.indexOf('playwright test'))), projectsIn(pkg.scripts['shots:quick'])]) {
      expect(gate.map((n) => byName[n]).some((p) => isPhone(p) && p.use.colorScheme === 'dark')).toBe(true);
    }
  });
});

describe('motion in the e2e suite', () => {
  // Reduced motion for the whole suite moved the sheets, reach, transitions
  // and the sweep onto the fade path the owner never sees; only find.spec.js
  // needed it (second review, 2026-11-20).
  it('is the owner\'s by default, on every project', () => {
    expect(config.use.reducedMotion).toBeUndefined();
    for (const p of config.projects) expect([p.name, p.use.reducedMotion]).toEqual([p.name, undefined]);
  });

  it('is off only in the specs that need it', () => {
    const reducing = SPECS.filter((spec) => /reducedMotion:\s*'reduce'/.test(readFileSync(join(ROOT, 'e2e', spec), 'utf8')));
    expect(reducing).toEqual(['find.spec.js']);
  });
});
