/**
 * What a stylesheet is allowed to hide.
 *
 * This began as a guard on one media query: the phone stylesheet hid the
 * standfirst, and the first version of that rule hid every `.dn-sub` — a class
 * worn by five things, four of which are load-bearing. One carries the detail
 * of a fatal error, so a phone showing "Can't reach the API" would have shown
 * no reason. Another tells you to leave the launch pad awake, which is how the
 * feature works rather than a description of it. A shared class is not a
 * category.
 *
 * The standfirst itself is gone now, at every width — it said what the app is,
 * which is worth reading once and was read on every open, and the media query
 * that hid it on phones had already conceded the point. So the marker it keyed
 * on is gone too, and what is left to guard is the part that was always the
 * real risk: `.dn-sub` must never be hidden as a class, and the four elements
 * wearing it are each saying something a reader needs.
 */

import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

const read = (f) => readFileSync(resolve(process.cwd(), f), 'utf8');
const app = read('src/sections/dining/App.jsx');
const css = read('src/sections/dining/styles.css');

describe('.dn-sub is never hidden as a class', () => {
  it('no rule hides it, qualified or not', () => {
    // With no intro left, *any* rule hiding a `.dn-sub` is hiding something
    // load-bearing. The qualified form was the fix for the bare one; now both
    // are wrong.
    const hides = [...css.matchAll(/\.section-dining \.dn-sub[^{,]*\{[^}]*display:\s*none/g)];
    expect(hides.map((m) => m[0].slice(0, 60))).toEqual([]);
  });

  it('nothing is marked as the intro any more', () => {
    // The marker existed only so one element could be hidden. Leaving it would
    // invite the rule back.
    expect(css).not.toContain('.dn-sub.intro');
    expect(app).not.toContain('dn-sub intro');
  });

  it('the fatal error keeps its detail', () => {
    // The one that would have been worst: an error with its reason hidden.
    expect(app).toContain('<p className="dn-sub">{fatal}</p>');
  });

  it('the other three still say what they say', () => {
    // A standfirst that explains the app is decoration. One that tells you how
    // a feature works is not, and these three are the second kind.
    const others = [
      'src/sections/dining/components/AdminScreen.jsx',
      'src/sections/dining/components/DiscoveriesScreen.jsx',
      'src/sections/dining/components/Launchpad.jsx',
    ];
    others.forEach((f) => expect(read(f), f).toContain('className="dn-sub"'));
  });
});
