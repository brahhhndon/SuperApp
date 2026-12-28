/**
 * A section's tabs stay in reach on a phone (Robin, Nov 24): the row was only
 * at the top of each page, so moving between a section's tabs meant scrolling
 * all the way back first. Now it pins under the app's bar, tucks behind the bar
 * while the page scrolls down, and comes back on a scroll up (tabsAway.js,
 * shell.css). Recipe Box's row sat in a short header, where sticky could not
 * hold it, and is checked with the rest.
 */
import { expect, test } from './fixtures.js';

const SECTIONS = ['/money', '/dining', '/kitchen', '/career', '/trip'];

async function rowAndBar(page) {
  return page.evaluate(() => {
    const row = document.querySelector('.section-tabs').getBoundingClientRect();
    const bar = document.querySelector('.shell-bar').getBoundingClientRect();
    return { rowTop: Math.round(row.top), rowBottom: Math.round(row.bottom), barBottom: Math.round(bar.bottom) };
  });
}

// Steps, not one jump: the row follows the page's travel, as a thumb moves it. Each step waits
// until the page has heard of it (its scroll event, then the frame tabsAway.js answers in), not a
// fixed 50ms: on a busy server no event came for 200ms, so the last step down and the three up
// arrived as one, 840 to 900, which is still down, and the row rightly stayed away (Dec 2026).
async function scrollBy(page, dy, steps) {
  for (let i = 0; i < steps; i += 1) {
    await page.evaluate((by) => new Promise((done) => {
      const was = window.scrollY;
      const heard = () => requestAnimationFrame(() => done());
      window.addEventListener('scroll', heard, { once: true });
      window.scrollBy(0, by);
      if (window.scrollY !== was) return;
      // Already at the page's end: no event is coming.
      window.removeEventListener('scroll', heard);
      done();
    }), dy);
  }
}

for (const path of SECTIONS) {
  test(`${path}: the tab row tucks away going down and is back going up`, async ({ page }, info) => {
    test.skip(!info.project.use.hasTouch, 'the phone only: from --large the sidebar carries the tabs');
    await page.goto(path);
    await page.locator('.section-tabs').first().waitFor({ state: 'visible', timeout: 15_000 });
    await page.waitForLoadState('networkidle');

    await scrollBy(page, 120, 8);
    await expect.poll(async () => {
      const r = await rowAndBar(page);
      return r.rowBottom <= r.barBottom + 1;
    }, { message: 'tucked behind the bar' }).toBe(true);

    await scrollBy(page, -20, 3);
    await expect.poll(async () => {
      const r = await rowAndBar(page);
      return Math.abs(r.rowTop - r.barBottom) <= 1;
    }, { message: 'back, pinned under the bar' }).toBe(true);
  });
}
