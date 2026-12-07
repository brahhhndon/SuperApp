// @vitest-environment node
/**
 * No test waits less than the 5-second default (test-setup.js, Nov 11). An explicit
 * timeout of 3000 on a findBy or waitFor overrides it with a shorter wait, which brings back
 * the slow-machine misses the default was raised to stop: 14 did, until Nov 20.
 */
import { readdirSync, readFileSync } from 'node:fs';
import { join, relative } from 'node:path';
import { describe, expect, it } from 'vitest';

// The web folder: Vitest runs from it.
const ROOT = process.cwd();

function testFiles(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return testFiles(path);
    return /\.test\.jsx?$/.test(entry.name) ? [path] : [];
  });
}

// Why a line's wait may be shorter than the default, or '' when it isn't (second review, Nov 20: only
// `timeout: <digits>` was read, so `timeout: SHORT`, `{ timeout }`, `timeout: 3_000` and
// `vi.waitFor(fn, 3000)` all went unseen). A name is flagged whatever it holds: write the number.
function shortWait(line) {
  for (const [, ms] of line.matchAll(/\btimeout\s*:\s*([\d_]+)/g)) {
    if (Number(ms.replaceAll('_', '')) < 5000) return `timeout: ${ms}`;
  }
  const named = line.match(/\btimeout\s*:\s*([A-Za-z_$][\w$.]*)/);
  if (named) return `timeout: ${named[1]} (a name; write the number)`;
  if (/[{,]\s*timeout\s*[,}]/.test(line)) return '{ timeout } (a name; write the number)';
  const second = line.match(/\bwaitFor\(.*,\s*([\d_]+)\s*\)/);
  if (second && Number(second[1].replaceAll('_', '')) < 5000) return `waitFor(…, ${second[1]})`;
  return '';
}

describe('waits in tests', () => {
  it('never set a timeout under the 5-second default', () => {
    const self = join(ROOT, 'src', 'testWaits.test.js');
    const short = testFiles(join(ROOT, 'src')).filter((path) => path !== self)
      .flatMap((path) => readFileSync(path, 'utf8').split('\n')
        .map((line, i) => [shortWait(line), i + 1])
        .filter(([why]) => why)
        .map(([why, n]) => `${relative(ROOT, path)}:${n} ${why}`));
    expect(short).toEqual([]);
  });

  it('sees every way of writing a short wait', () => {
    for (const line of [
      "await screen.findByText('x', {}, { timeout: 3000 });",
      "await waitFor(() => expect(a).toBe(1), { timeout: SHORT });",
      "await waitFor(check, { timeout });",
      "await screen.findByRole('button', {}, { interval: 5, timeout });",
      "await waitFor(check, { timeout: 3_000 });",
      "await vi.waitFor(() => expect(spy).toHaveBeenCalled(), 3000);",
      "await vi.waitFor(check, 1_000)",
    ]) expect(shortWait(line), line).not.toBe('');
  });

  it('leaves the default and longer waits alone', () => {
    for (const line of [
      "await screen.findByText('x', {}, { timeout: 5000 });",
      "await waitFor(check, { timeout: 6_000 });",
      "await vi.waitFor(check, 8000);",
      "await waitFor(() => expect(a).toBe(1));",
      "const timeoutMs = 10;",
    ]) expect(shortWait(line), line).toBe('');
  });
});
