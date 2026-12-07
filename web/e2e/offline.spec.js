/**
 * Airplane mode (phase 2.4's acceptance): with the network gone, every read
 * screen opens from this device's copy and says how old it is.
 *
 * Against the production build of the demo copy, so the service worker is
 * the real one: open each screen online until the worker controls the page
 * and the copy is saved, then take the network away and reload.
 *
 * Chromium only: Playwright's WebKit does not run service workers, so the
 * iPhone itself is the check for Safari.
 */
import { ROUTES, expect, test } from './fixtures.js';

const READ_SCREENS = ROUTES.filter((r) => ['today', 'date-night', 'recipes', 'nyc-today', 'career', 'trip'].includes(r.name));

// How many GET answers this device has saved (idb-keyval's default store).
function savedCopies() {
  return new Promise((resolve) => {
    const open = indexedDB.open('keyval-store');
    open.onerror = () => resolve(0);
    open.onsuccess = () => {
      const db = open.result;
      if (!db.objectStoreNames.contains('keyval')) { db.close(); resolve(0); return; }
      const get = db.transaction('keyval').objectStore('keyval').get('superapp-copies');
      get.onsuccess = () => { db.close(); resolve(get.result?.entries?.length || 0); };
      get.onerror = () => { db.close(); resolve(0); };
    };
  });
}

test.describe('offline', () => {
  test.skip(({ browserName }) => browserName !== 'chromium', 'service workers run in Chromium here');
  // The suite blocks workers so no screenshot comes from a cache; this one
  // is about the worker, so it lets it run.
  test.use({ serviceWorkers: 'allow' });

  for (const route of READ_SCREENS) {
    test(`${route.name} opens from the device's copy`, async ({ page, context }) => {
      await page.goto(route.path);
      await page.locator(route.ready).first().waitFor({ state: 'visible', timeout: 15_000 });
      // The worker installs on the first load and controls the page from the next.
      await page.evaluate(() => navigator.serviceWorker.ready);
      await page.reload();
      await page.locator(route.ready).first().waitFor({ state: 'visible', timeout: 15_000 });
      await page.waitForLoadState('networkidle');
      // The copy is saved a few seconds later, when the page is idle
      // (shared/store/copies.js): wait until it is there.
      await expect.poll(() => page.evaluate(savedCopies), { timeout: 15_000 }).toBeGreaterThan(0);

      await context.setOffline(true);
      await page.reload();
      await page.locator(route.ready).first().waitFor({ state: 'visible', timeout: 15_000 });
      await expect(page.getByText(/No connection|You’re offline|No signal|copy kept on/i).first()).toBeVisible();
      // Nothing claims to be broken: no section's own "could not load".
      const errors = await page.getByText(/could not (load|reach)|failed to fetch/i).allTextContents();
      expect(errors, 'error text on screen while offline').toEqual([]);
      await context.setOffline(false);
    });
  }
});
