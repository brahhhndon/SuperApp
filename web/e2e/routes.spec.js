/**
 * Every route, every size, both themes: the layout checks that need no
 * baseline (docs/QUALITY.md, "Playwright").
 *
 *   - no horizontal overflow
 *   - no text under 11px
 *   - interactive targets at least 24px (WCAG 2.5.8), Home's tiles and buttons at least 44px
 *   - under a finger, every button and field at least 44px tall (DESIGN.md §3)
 *   - axe: wcag2a, wcag2aa, wcag21aa, wcag22aa, with target-size switched on
 */
import AxeBuilder from '@axe-core/playwright';
import { ROUTES, UNPICTURED, expect, open, settled, test } from './fixtures.js';

// Buttons, fields and tabs under 44px tall, for the touch project. Exempt by
// design (DESIGN.md §3): chips in a scrolling filter row are 36px
// (--row-h-xs), Money's among them, and a card's footer links buy height with padding.
function shortUnderAFinger() {
  const CHIP_ROW = '.chip, .money-chip, .money-clear-chip, .sort-chip, .source-chip, .clear-all, .pick, .ics-link, .more-link, .shell-skip';
  const out = [];
  for (const el of document.querySelectorAll('button, select, input, [role="tab"], a.btn')) {
    if (el.matches(CHIP_ROW) || el.closest('[aria-hidden="true"], [inert]')) continue;
    if (el.matches('input') && /^(checkbox|radio|range|color|file|hidden)$/.test(el.type)) continue;
    // Not a native select: Playwright's WebKit (the Mac's) draws one at
    // its own height whatever the CSS, which iOS does not. iOS sizes it
    // from its line and padding (tokens.css), and the iPhone simulator
    // checks that (QUALITY.md, Oct 29).
    if (el.matches('select') && getComputedStyle(el).appearance !== 'none') continue;
    let r = el.getBoundingClientRect();
    if (!r.width || !r.height || getComputedStyle(el).visibility === 'hidden') continue;
    const after = getComputedStyle(el, '::after');
    if (after.content !== 'none' && after.position === 'absolute' && el.offsetParent) {
      r = el.offsetParent.getBoundingClientRect();
    }
    if (r.height < 43.5) {
      out.push(`${el.tagName.toLowerCase()}.${String(el.className).split(' ')[0]} ${Math.round(r.width)}×${Math.round(r.height)} "${(el.textContent || el.getAttribute('aria-label') || '').trim().slice(0, 30)}"`);
    }
  }
  return out;
}

// What each check reads off a page that is already open. Each was a test of
// its own and opened the route again: four loads a route on a computer and
// seven on the phone, x 13 routes x 16 projects, most of main's 45-minute e2e
// job (review, 2026-11-20). Now a route opens once (and once more on its side,
// on the phone), and every check runs as a step on it. A failing check is a
// soft failure, so one finding does not hide the others.

function spillAndSmallText() {
  const doc = document.documentElement;
  const small = [...document.querySelectorAll('body *')]
    .filter((el) => el.offsetParent !== null
      && [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim())
      && parseFloat(getComputedStyle(el).fontSize) < 11)
    .map((el) => `${el.tagName.toLowerCase()}.${el.className}`.slice(0, 80));
  // The deepest elements that reach past the right edge: what to fix.
  const wide = [...document.querySelectorAll('body *')]
    .filter((el) => el.getBoundingClientRect().right > doc.clientWidth + 0.5
      && getComputedStyle(el).position !== 'fixed'
      && ![...el.children].some((c) => c.getBoundingClientRect().right > doc.clientWidth + 0.5))
    .slice(0, 6)
    .map((el) => `${el.tagName.toLowerCase()}.${String(el.className).split(' ')[0]} right=${Math.round(el.getBoundingClientRect().right)} "${(el.textContent || '').trim().slice(0, 30)}"`);
  return { overflow: doc.scrollWidth - doc.clientWidth, small, wide };
}

// The bar's tabs scroll sideways below a laptop's width. At 834px Trip's own
// tab was scrolled out of view once the bar settled (2026-10-28).
function currentTabOutside() {
  const nav = document.querySelector('.shell-nav');
  const tab = nav?.querySelector('.is-active');
  if (!nav || !tab || !nav.offsetParent) return null;
  const outer = nav.getBoundingClientRect();
  const inner = tab.getBoundingClientRect();
  return Math.max(0, outer.left - inner.left, inner.right - outer.right);
}

function smallTargets() {
  const out = [];
  for (const el of document.querySelectorAll('button, a[href], [role="tab"], [role="radio"], input, select, summary')) {
    let r = el.getBoundingClientRect();
    // A visually hidden file field inside its label (the Photo button): the label is what a
    // finger presses, so measure the label.
    if (el.matches('input.visually-hidden') && el.closest('label')) r = el.closest('label').getBoundingClientRect();
    if (!r.width || !r.height || getComputedStyle(el).visibility === 'hidden') continue;
    // A stretched link (::after absolutely covering a card) is as big
    // as the card it covers: measure that.
    const after = getComputedStyle(el, '::after');
    if (after.content !== 'none' && after.position === 'absolute' && el.offsetParent) {
      r = el.offsetParent.getBoundingClientRect();
    }
    // Inline links inside a sentence are exempt from 2.5.8.
    if (el.tagName === 'A' && getComputedStyle(el).display === 'inline') continue;
    // The phone's primary actions: the bottom tab bar's items.
    const min = el.closest('.shell-dock-item') ? 44 : 24;
    if (r.width < min || r.height < min) {
      out.push(`${el.tagName.toLowerCase()}.${String(el.className).split(' ')[0]} ${Math.round(r.width)}×${Math.round(r.height)} "${(el.textContent || el.getAttribute('aria-label') || '').trim().slice(0, 30)}"`);
    }
  }
  return out;
}

function sectionTabRows() {
  return [...document.querySelectorAll('.section-tabs')]
    .filter((bar) => bar.offsetParent)
    .map((bar) => {
      const box = bar.getBoundingClientRect();
      const tabs = [...bar.querySelectorAll('.section-tab')].map((t) => t.getBoundingClientRect());
      return {
        label: bar.getAttribute('aria-label'),
        count: tabs.length,
        rows: new Set(tabs.map((t) => Math.round(t.top))).size,
        past: tabs.filter((t) => t.right > box.right + 0.5 || t.right > document.documentElement.clientWidth + 0.5).length,
      };
    });
}

for (const route of [...ROUTES, ...UNPICTURED]) {
  test(`${route.name}: layout and accessibility`, async ({ page }, info) => {
    test.setTimeout(90_000);
    const finger = Boolean(info.project.use.hasTouch);
    await open(page, route);

    await test.step('nothing spills sideways and no text is under 11px', async () => {
      const found = await page.evaluate(spillAndSmallText);
      expect.soft(found.overflow, `horizontal overflow (px); sticking out: ${found.wide.join(' | ')}`).toBeLessThanOrEqual(0);
      expect.soft(found.small, 'text under 11px').toEqual([]);
    });

    await test.step('the current section\'s tab is in view', async () => {
      expect.soft(await page.evaluate(currentTabOutside) ?? 0, 'px of the current tab outside the bar').toBeLessThanOrEqual(1);
    });

    await test.step('targets are big enough to hit', async () => {
      expect.soft(await page.evaluate(smallTargets), 'targets under 24px (44px on Home)').toEqual([]);
    });

    // 2026-10-28: "a lot of these buttons feel less mobile friendly". The 24px
    // floor above is WCAG's; this is the phone's. Exempt by design (DESIGN.md
    // §3): chips in a scrolling filter row are 36px (--row-h-xs), and a card's
    // footer links buy height with padding.
    if (finger) {
      await test.step('under a finger, buttons and fields are 44px tall', async () => {
        expect.soft(await page.evaluate(shortUnderAFinger), 'under a finger, under 44px').toEqual([]);
      });

      // Five tabs at most and no carousel (DESIGN.md §6): every section's set
      // on one row of a phone at its default text size, nothing past the edge.
      // Date Night's "Launch pad" ran off a 393pt phone, and Money's Settings
      // dropped to a second row at 430 (2026-11-06).
      await test.step('a section\'s tabs fit on one row on the phone', async () => {
        for (const bar of await page.evaluate(sectionTabRows)) {
          expect.soft(bar.count, `${bar.label}: tabs`).toBeLessThanOrEqual(5);
          expect.soft(bar.rows, `${bar.label}: rows`).toBe(1);
          expect.soft(bar.past, `${bar.label}: tabs past the edge`).toBe(0);
        }
      });
    }

    await test.step('axe finds nothing', async () => {
      // Date Night's calendar fades in cell by cell. Text measured part-way through reads as too faint,
      // which failed a push on Dec 23 with nothing wrong on the page.
      await settled(page.locator('body'));
      const results = await new AxeBuilder({ page })
        .withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa'])
        .options({ rules: { 'target-size': { enabled: true } } })
        .analyze();
      const summary = results.violations.map((v) =>
        `${v.id} (${v.impact}): ${v.nodes.length} × ${v.nodes.slice(0, 3).map((n) => n.target.join(' ')).join(' | ')}`);
      expect.soft(summary, 'axe').toEqual([]);
    });

    // A phone on its side is 932 x 430: wider than --medium, so a touch size
    // written for a width rather than for a finger is gone. Recipe Box's heart
    // went back to 24px and NYC's Today / Tomorrow / Weekend to 29 there
    // (iPhone simulator, Oct 29). Last, because it opens the route again.
    if (finger) {
      await test.step('on its side, under a finger, buttons and fields are still 44px tall', async () => {
        await page.setViewportSize({ width: 932, height: 430 });
        await open(page, route);
        expect.soft(await page.evaluate(shortUnderAFinger), 'on its side, under 44px').toEqual([]);
      });
    }
  });
}
