/**
 * Where focus goes when something closes, in WebKit above all: Safari does not focus a button
 * that is tapped or clicked, so nothing but the app knows what opened a sheet
 * (web/src/shared/opener.js). On the phone a wrong answer is worse than a lost place: closing a
 * recipe after scrolling focused Search, which reads as an open keyboard, and the bottom bar was
 * gone until an empty part of the page was tapped (review, Dec 24).
 */
import { ROUTES, calm, expect, open, settled, test } from './fixtures.js';

const route = (name) => ROUTES.find((r) => r.name === name);
const isPhone = (info) => Boolean(info.project.use.hasTouch);
const press = (locator, info) => (isPhone(info) ? locator.tap() : locator.click());
const sheet = (page) => page.locator('[role="dialog"].sheet');

/** The owner's phone: 430 wide, where the bottom bar is. */
async function atOwnersSize(page, info) {
  if (isPhone(info)) await page.setViewportSize({ width: 430, height: 932 });
}

async function closed(page) {
  await sheet(page).waitFor({ state: 'detached' });
  await calm(page);
}

/** Scroll down far enough for the tab row to tuck away. */
async function scrollDown(page) {
  await page.evaluate(() => window.scrollTo(0, 500));
  await page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));
  await page.evaluate(() => window.scrollTo(0, 700));
  await calm(page);
}

const WAYS = {
  Close: (page, info) => press(page.locator('.sheet-close'), info),
  Back: (page) => page.goBack(),
  'a tap outside': (page, info) => (isPhone(info) ? page.touchscreen.tap(200, 90) : page.mouse.click(200, 400)),
};

for (const [way, close] of Object.entries(WAYS)) {
  test(`a recipe closed by ${way} gives focus back to its card, and the bar stays`, async ({ page }, info) => {
    await atOwnersSize(page, info);
    await open(page, route('recipes'));
    await scrollDown(page);
    if (isPhone(info)) await expect(page.locator('html')).toHaveAttribute('data-tabs-away', '');
    const cards = page.locator('.card-open');
    // The first sheet of a visit, whose code arrives after the tap, and one after it.
    for (const nth of [0, 1]) {
      const visible = await cards.evaluateAll((all, skip) => {
        // Not one part-way under the pinned filters: Playwright scrolls the page to reach it.
        const clear = (el, r) => el.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2));
        const seen = all.map((el, i) => [i, el.getBoundingClientRect()])
          .filter(([i, r]) => r.top > 160 && r.bottom < innerHeight - 160 && clear(all[i], r));
        return seen[skip]?.[0] ?? -1;
      }, nth);
      expect(visible).toBeGreaterThanOrEqual(0);
      const card = cards.nth(visible);
      // Read before the sheet opens: with the page at its very foot, WebKit at 834 wide says 2px
      // less while a sheet is open and the full number again once it has closed (Dec 2026).
      const y = await page.evaluate(() => window.scrollY);
      await press(card, info);
      await sheet(page).waitFor({ state: 'visible' });
      await settled(sheet(page));
      await close(page, info);
      await closed(page);
      await expect(card).toBeFocused();
      expect(await page.evaluate(() => window.scrollY)).toBe(y);
      if (isPhone(info)) {
        await expect(page.locator('html')).not.toHaveAttribute('data-keyboard');
        await expect(page.locator('.shell-dock')).toBeVisible();
      }
      // A tap leaves no keyboard ring on the card.
      expect(await card.evaluate((el) => el.matches(':focus-visible'))).toBe(false);
    }
  });
}

test('a panel opened from the frame gives focus back to its button', async ({ page }, info) => {
  await atOwnersSize(page, info);
  await open(page, route('today'));
  const button = page.getByRole('button', { name: 'Add', exact: true });
  await press(button, info);
  const dialog = page.getByRole('dialog');
  await dialog.waitFor({ state: 'visible' });
  await calm(page);
  await press(dialog.getByRole('button', { name: 'Close' }), info);
  await dialog.waitFor({ state: 'detached' });
  await expect(button).toBeFocused();
});

test('Cook mode closes back to its button, with the recipe still open and its controls in reach', async ({ page }, info) => {
  await atOwnersSize(page, info);
  await open(page, route('recipes'));
  await press(page.locator('.card-open').first(), info);
  await settled(sheet(page));
  const cook = page.getByRole('button', { name: /^Cook this/ });
  await press(cook, info);
  await press(page.getByRole('button', { name: 'Start cooking' }), info);
  await expect(page.locator('.cook-count')).toBeVisible();
  await page.keyboard.press('Escape');
  await page.locator('.cook').waitFor({ state: 'detached' });
  await expect(sheet(page)).toBeVisible();
  await expect(cook).toBeFocused();
  expect(await page.locator('.sheet-close').evaluate((el) => el.tabIndex)).toBe(0);
});

test('another page opens at its top, with focus on its heading', async ({ page }, info) => {
  await atOwnersSize(page, info);
  await open(page, route('recipes'));
  await scrollDown(page);
  const nav = isPhone(info) ? page.locator('.shell-dock') : page.locator('.shell-side, .shell-nav').locator('visible=true').first();
  await press(nav.getByRole('link', { name: 'Today', exact: true }), info);
  await page.waitForURL('**/today');
  // The address changes first and the page after it, over a second later in WebKit on a busy
  // machine. Focus on the heading is the last step of arriving, so the place is read after it.
  await expect(page).toHaveTitle('Today · Super App');
  await expect(page.locator('#main h1').first()).toBeFocused();
  await calm(page);
  expect(await page.evaluate(() => window.scrollY)).toBe(0);
});

test('servings on This week is a 16px field on a phone, so iOS does not zoom to it', async ({ page }, info) => {
  test.skip(!isPhone(info), 'the phone only');
  await atOwnersSize(page, info);
  await page.goto('/kitchen#week');
  const select = page.locator('.weekserves select').first();
  await select.waitFor({ state: 'visible' });
  expect(await select.evaluate((el) => parseFloat(getComputedStyle(el).fontSize))).toBeGreaterThanOrEqual(16);
});
