/**
 * A phone screen must not scroll sideways.
 *
 * jsdom performs no layout, so `scrollWidth` is always zero and the real check
 * — does the document overflow its viewport — cannot run in this suite. It is
 * checked by hand against a running app instead. What *can* be checked here is
 * the CSS mistake that caused it, which is specific and repeatable enough to be
 * worth a rule.
 *
 * The mistake: a horizontally scrolling row inside a flex column sizes to
 * max-content unless told not to. A `.facet-chips` row of nineteen
 * neighborhood chips measured 797px inside a 375px screen and took the whole
 * page with it. The `overflow-x: auto` above it did nothing, because nothing
 * was overflowing — the row genuinely was that wide.
 *
 * `min-width: 0` is what lets a flex item be narrower than its content, and it
 * is the half everyone forgets.
 */

import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { SECTIONS as REGISTERED } from './sections.js';

/* career joined late and was not on this list, which is why a six-tab nav
   shipped with its last tab off the right edge of a phone. A guard that
   covers three of four sections is a guard for whichever section you are not
   working on. So it reads the registry now, and a fifth section — trip — was
   covered by being registered rather than by being remembered. */
const SECTIONS = REGISTERED.map((s) => s.id);

/** Crude but sufficient: split a stylesheet into `selector { body }` pairs. */
function rules(css) {
  const out = [];
  const re = /([^{}]+)\{([^{}]*)\}/g;
  let m;
  while ((m = re.exec(css)) !== null) {
    out.push({ selector: m[1].trim().replace(/\s+/g, ' '), body: m[2] });
  }
  return out;
}

describe('horizontally scrolling rows', () => {
  for (const section of SECTIONS) {
    it(`${section}: every scrolling row can be narrower than its content`, () => {
      const css = readFileSync(
        resolve(process.cwd(), 'src/sections', section, 'styles.css'), 'utf8');

      const offenders = rules(css)
        .filter((r) => /overflow-x:\s*(auto|scroll)/.test(r.body))
        // A rule that also sets nowrap is the flex case this is about. One
        // without it is an ordinary block, which cannot have the problem.
        .filter((r) => /flex-wrap:\s*nowrap/.test(r.body))
        .filter((r) => !/min-width:\s*0/.test(r.body))
        .map((r) => r.selector);

      expect(offenders).toEqual([]);
    });
  }
});


describe('the shell', () => {
  const shell = () =>
    readFileSync(resolve(process.cwd(), 'src/shared/shell.css'), 'utf8');

  it('a scrolling row that is also a flex item can shrink', () => {
    /* The section loop above never covered the shell, and the shell is where
       this happened: `.shell-nav` scrolls, and once it became a flex item
       beside the settings link it sized to all five tabs and pushed the link
       off the row. `min-width: 0` is what lets a flex item be narrower than
       its content, and it is the half everyone forgets. */
    const offenders = rules(shell())
      .filter((r) => /overflow-x:\s*(auto|scroll)/.test(r.body))
      .filter((r) => /flex:\s*1/.test(r.body))
      .filter((r) => !/min-width:\s*0/.test(r.body))
      .map((r) => r.selector);

    expect(offenders).toEqual([]);
  });

  it('the settings link is pinned rather than pushed', () => {
    /* `margin-left: auto` inside a scrolling flex container pushes to the end
       of the scrollable line, not to the right edge of the viewport — so on a
       phone the link sat past five tabs and off the screen. A settings link
       you have to scroll a nav to find is one you do not find, which is how
       the sixth career tab went missing once already. */
    /* Read out of the text rather than through `rules()`: that parser does
       not handle nested braces, so inside an @media block it returns the
       phone override and not the rule being asserted about. */
    const css = shell();
    const at = css.indexOf('\n.shell-settings {');
    expect(at, '.shell-settings has no top-level rule').toBeGreaterThan(-1);
    const base = css.slice(at, css.indexOf('}', at));

    expect(base).not.toMatch(/margin-left:\s*auto/);
    expect(base).toMatch(/flex:\s*0 0 auto/);
  });
});
