/**
 * Opening the app at its start URL ("/"): always lands on Unified Today on
 * both phone and desktop (Wave 2 UX), and /home redirects cleanly to /today.
 */
import { expect, test } from './fixtures.js';

test('a cold start at / opens Unified Today on both phone and desktop', async ({ page }) => {
  await page.goto('/dining');
  await page.locator('h1').first().waitFor();
  await page.waitForLoadState('networkidle');

  await page.goto('/');
  await expect(page).toHaveURL(/\/today$/);
  await expect(page.locator('.today-page h1')).toBeVisible();
});

test('/home redirects cleanly to Unified Today', async ({ page }) => {
  await page.goto('/home');
  await expect(page).toHaveURL(/\/today$/);
  await expect(page.locator('.today-page h1')).toBeVisible();
});

// The first frame at "/" is already the page. Rendering "/" first drew a bar
// titled "Super App" over an empty page, which the redirect then replaced:
// half a second after the launch image (iPhone simulator, Oct 29). This
// watches every title the bar ever shows, from before the app's code runs.
test('the start URL never draws an empty page first', async ({ page }) => {
  await page.addInitScript(() => {
    window.__titles = [];
    new MutationObserver(() => {
      const title = document.querySelector('.shell-bar .shell-brand-name')?.textContent;
      if (title && window.__titles.at(-1) !== title) window.__titles.push(title.trim());
    }).observe(document, { subtree: true, childList: true, characterData: true });
  });
  await page.goto('/');
  await page.locator('main').first().waitFor();
  await page.waitForTimeout(800);
  const titles = await page.evaluate(() => window.__titles);
  expect(titles.some((t) => t.startsWith('Super App'))).toBe(false);
});
