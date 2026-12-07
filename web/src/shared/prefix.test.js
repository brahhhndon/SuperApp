/**
 * Every URL the frontend builds has to carry its section prefix.
 *
 * The prefix is the whole of what changed when three apps became one, and it is
 * applied in exactly one place per section — `request()` in that section's
 * `api.js`. Anything that builds a URL *without* going through it keeps working
 * perfectly in the standalone app and 404s in the merged one.
 *
 * That is not hypothetical. The .ics download in Planned Nights was written as
 * `<a href="/api/planned-nights/export.ics">`, which was right for a container
 * on its own hostname and wrong the moment dining moved behind `/api/dining`.
 * A plain anchor never touches `request`, never touches `fetch`, and never
 * appears in a mocked call list — so no test saw it, and the button simply
 * returned a JSON 404 to anyone who clicked it.
 */
import { readFileSync, readdirSync } from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';

// vitest runs from `web/`, so this is `web/src`.
const SRC = path.join(process.cwd(), 'src');

function sourceFiles(dir, out = []) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, entry.name);
    if (entry.isDirectory()) sourceFiles(p, out);
    else if (/\.jsx?$/.test(entry.name) && !/\.test\./.test(entry.name)) out.push(p);
  }
  return out;
}

// The files allowed to name `/api/<section>` — each is the one place its
// section's prefix is written down.
const PREFIX_OWNERS = [
  'shared/api.js',
  'sections/dining/api.js',
  'sections/kitchen/api.js',
  'sections/city/api.js',
  // Who is looking (GET /api/me) is asked before the API client can load: the client keeps
  // copies under the looking person's name, so it cannot be what finds out who that is.
  'shared/viewer.js',
];

describe('the section prefix', () => {
  it('is not written into a URL anywhere outside the api clients', () => {
    const offenders = [];
    for (const file of sourceFiles(SRC)) {
      const rel = path.relative(SRC, file);
      if (PREFIX_OWNERS.includes(rel)) continue;
      const src = readFileSync(file, 'utf8');
      // A `/api/...` string literal in an href, src, action or fetch — the
      // shapes that reach the network without passing through `request`.
      const re = /(?:href|src|action)\s*=\s*["'`]\/api\/|fetch\(\s*["'`]\/api\//g;
      for (const m of src.matchAll(re)) {
        const line = src.slice(0, m.index).split('\n').length;
        offenders.push(`${rel}:${line}  ${m[0]}`);
      }
    }
    expect(offenders, 'build the URL through the section api client instead').toEqual([]);
  });

  it('reaches a real route for the .ics download', async () => {
    const { url } = await import('../sections/dining/api.js');
    expect(url('/api/planned-nights/export.ics'))
      .toBe('/api/dining/planned-nights/export.ics');
  });

  it('doubles the prefix if you pass one in — recorded, not endorsed', async () => {
    // `url` and `request` both rewrite a leading `/api`, so a path that already
    // carries its section gets it twice. Written down because the fix looks
    // obvious and is wrong: making the rewrite idempotent would quietly accept
    // both spellings, and then half the call sites would drift to the other
    // one. Every caller passes the bare `/api/...` form; this is the shape that
    // fails loudly if one does not.
    const { url } = await import('../sections/dining/api.js');
    expect(url('/api/dining/nights')).toBe('/api/dining/dining/nights');
  });
});
