// @vitest-environment node
/**
 * The late-effects run (vitest.late.config.js) takes every test file, and skips only the tests it lists in
 * LATE_SKIPS. This keeps that exact: every test written `it.skipIf(globalThis.__LATE_EFFECTS__)` is on the
 * list and every one on the list is written so; each is in a file that fakes setTimeout (the one reason a
 * test can't run late since the shim captured the real setTimeout, second review Nov 20); and no test
 * file is left out of the run whole.
 */
import { readdirSync, readFileSync } from 'node:fs';
import { join, relative } from 'node:path';
import { describe, expect, it } from 'vitest';
import late, { LATE_SKIPS } from '../vitest.late.config.js';

// The web folder: Vitest runs from it.
const ROOT = process.cwd();

function testFiles(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return testFiles(path);
    return /\.test\.jsx?$/.test(entry.name) && !entry.name.includes('.late.') ? [relative(ROOT, path)] : [];
  });
}

// A call that fakes only Date leaves setTimeout real.
const fakesTimeout = (source) => [...source.matchAll(/vi\.useFakeTimers\(([^)]*)\)/g)]
  .some(([, args]) => !/^\s*\{\s*toFake:\s*\[\s*'Date'\s*\]\s*\}\s*$/.test(args));

const SKIP = /\bskipIf\(\s*globalThis\.__LATE_EFFECTS__\s*\)\(\s*(['"`])(.*?)\1/g;
const key = ({ file, test }) => `${file} :: ${test}`;

describe('the late-effects run', () => {
  const files = testFiles(join(ROOT, 'src')).filter((file) => file !== 'src/lateRun.test.js');
  const source = Object.fromEntries(files.map((file) => [file, readFileSync(join(ROOT, file), 'utf8')]));

  it('skips exactly the tests LATE_SKIPS lists, each with a reason', () => {
    const written = files.flatMap((file) => [...source[file].matchAll(SKIP)].map((m) => key({ file, test: m[2] })));
    expect(written.sort()).toEqual(LATE_SKIPS.map(key).sort());
    for (const skip of LATE_SKIPS) expect(skip.why, key(skip)).toMatch(/\w{3,}/);
  });

  it('skips a test only in a file that fakes setTimeout', () => {
    for (const skip of LATE_SKIPS) expect(fakesTimeout(source[skip.file] || ''), key(skip)).toBe(true);
  });

  it('leaves out no test file whole', () => {
    const excluded = late.test.exclude.filter((pattern) => /\.test\.jsx?$/.test(pattern) && !pattern.includes('*'));
    expect(excluded).toEqual([]);
  });
});
