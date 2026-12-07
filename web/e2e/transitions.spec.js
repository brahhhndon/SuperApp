/**
 * Moving between pages (phase 2.6; .claude/rules/components.md): a tap or
 * click on a section link transitions; the keyboard and Back cut straight to
 * the page. Counted at the browser's own door — document.startViewTransition —
 * so it holds whatever React or the router do inside.
 */
import { expect, open, test } from './fixtures.js';

async function countTransitions(page) {
  await page.evaluate(() => {
    window.__vt = 0;
    const real = document.startViewTransition?.bind(document);
    if (real) document.startViewTransition = (...args) => { window.__vt += 1; return real(...args); };
  });
}
const transitions = (page) => page.evaluate(() => window.__vt);
// Until a transition has changed the DOM, React handles no events and, once it
// has, puts focus back where it was at the commit: a focus() in between is
// undone (2026-10-29, the Unraid runner's Chromium). A person moves on from a
// settled page; so does the test.
const settled = (page) => page.evaluate(() => document.activeViewTransition?.finished.catch(() => {}));

test('a click transitions; the keyboard and Back do not', async ({ page }, info) => {
  const phone = (page.viewportSize()?.width || 0) < 600;
  // On a phone, the 5-slot bottom tab bar moves between sections; wider uses
  // the top tabs or sidebar.
  await open(page, { path: '/today', ready: 'h1' });
  test.skip(!(await page.evaluate(() => 'startViewTransition' in document)), 'no View Transitions in this browser');
  await countTransitions(page);

  const side = !phone && await page.locator('.shell-side').isVisible();
  const link = phone ? '.shell-dock .shell-dock-item' : side ? '.shell-side .shell-side-item' : '.shell-nav .shell-tab';
  await page.locator(link).filter({ hasText: phone ? 'Recipes' : 'Recipe Box' }).click();
  await expect(page).toHaveURL(/\/kitchen/);
  await expect.poll(() => transitions(page)).toBe(1);
  await settled(page);

  // By keyboard: the phone's Today dock tab, or the NYC tab.
  await page.locator(phone ? `${link}:has-text("Today")` : `${link}:has-text("NYC")`).focus();
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(phone ? /\/today/ : /\/city/);
  await page.waitForTimeout(400);
  expect(await transitions(page), `${info.project.name}: keyboard`).toBe(1);

  await page.goBack();
  await expect(page).toHaveURL(/\/kitchen/);
  await page.waitForTimeout(400);
  expect(await transitions(page), `${info.project.name}: Back`).toBe(1);
});

// A link pressed in that gap reached no router and reloaded the whole app
// (pointerNav.js installLinkHold). Pressed here at the first moment of a
// transition, which a slow machine stretches to a frame or more.
test('a link pressed as a transition starts stays in the app', async ({ page }, info) => {
  const phone = (page.viewportSize()?.width || 0) < 600;
  await open(page, { path: '/today', ready: phone ? '.glance-card' : 'h1' });
  test.skip(!(await page.evaluate(() => 'activeViewTransition' in document)), 'no document.activeViewTransition in this browser');
  await countTransitions(page);

  // The second link is one still on the page being left: the new one is not
  // in the DOM until the transition has changed it.
  const nav = !phone && await page.locator('.shell-side').isVisible() ? '.shell-side' : '.shell-nav';
  const [from, to] = phone
    ? ['.glance-card[data-for="kitchen"]', '.glance-card[data-for="city"]']
    : [`${nav} a[href="/kitchen"]`, `${nav} a[href="/city"]`];
  await page.evaluate(async ([fromSel, toSel]) => {
    window.__sameDocument = true;
    document.querySelector(fromSel).dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, detail: 1, button: 0 }));
    await new Promise((resolve) => {
      const wait = () => (document.activeViewTransition ? resolve() : setTimeout(wait, 0));
      wait();
    });
    document.querySelector(toSel).click();
  }, [from, to]);

  await expect(page).toHaveURL(/\/city/);
  expect(await page.evaluate(() => window.__sameDocument), `${info.project.name}: same document`).toBe(true);
  expect(await transitions(page), `${info.project.name}: the held link cuts`).toBe(1);
});
