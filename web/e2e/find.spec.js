/**
 * Date Night's Restaurants tab, finding a place by neighborhood: "Italian in
 * Williamsburg" (2026-11-03). The demo copy's ten places are spread
 * over nine neighborhoods, two of them in the West Village.
 */
import { expect, settled, test } from './fixtures.js';

// Motion off here, as a person who has asked for it sees the app. Opening a
// disclosure smooth-scrolled the page 60ms later (shared/reveal.js), while the
// test was already clicking inside it: the Queens test's Easy landed where the
// chip had been. Under reduce the page jumps, and tokens.css shortens every
// transition. Only this spec: the rest of the suite keeps the owner's motion
// (second review, 2026-11-20).
test.use({ reducedMotion: 'reduce' });

const chips = (page, label) => page.getByRole('group', { name: label });
const count = (page) => page.locator('.dn-find-count');

/**
 * Until the disclosure named `title` is open and shared/reveal.js has nothing
 * left to scroll: the panel fits above the screen's foot, or the trigger is
 * already at the top, or the page cannot scroll further. reveal.js's own rule,
 * to within a pixel: WebKit stops a scroll on a whole one, so a panel that
 * asked for 190.6px is left 0.6px short (2027-01-01).
 */
async function revealed(page, title) {
  await expect.poll(() => page.evaluate((name) => {
    const trigger = [...document.querySelectorAll('[aria-expanded="true"]')]
      .find((el) => el.textContent.includes(name));
    if (!trigger) return false;
    const panel = document.getElementById(trigger.getAttribute('aria-controls')) || trigger.nextElementSibling;
    if (!panel) return false;
    const sticky = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--shell-bar-h')) || 0;
    const fits = panel.getBoundingClientRect().bottom - innerHeight + 16 < 1;
    const topped = trigger.getBoundingClientRect().top - sticky < 1;
    const end = scrollY + innerHeight >= document.documentElement.scrollHeight - 1;
    return fits || topped || end;
  }, title)).toBe(true);
}

async function openRestaurants(page, query = '') {
  await page.goto(`/dining#admin${query}`);
  await page.getByRole('heading', { name: 'Restaurants' }).waitFor();
  // Loaded once the neighborhood row has a place in it. Not a named one: a
  // place with nothing under the address's filters has no pill (counts of 0
  // are hidden since 2026-11-06), so West Village is absent under ?michelin=stars.
  await expect(chips(page, 'Neighborhood').getByRole('button').nth(1)).toBeVisible();
}

test('a neighborhood from the address is chosen, and the list is only that', async ({ page }) => {
  await openRestaurants(page, '?neighborhood=West+Village');
  await expect(chips(page, 'Neighborhood').getByRole('button', { name: /^West Village/ }))
    .toHaveAttribute('aria-pressed', 'true');
  await expect(count(page)).toHaveText('2 of 10 · places in West Village');
  await expect(page.locator('.dn-cname')).toContainText(['Via Carota', 'Don Angie']);
});

test('tapping a neighborhood narrows the list and goes in the address', async ({ page }) => {
  await openRestaurants(page);
  await chips(page, 'Cuisine').getByRole('button', { name: /^Italian/ }).click();
  await chips(page, 'Neighborhood').getByRole('button', { name: /^Williamsburg/ }).click();
  await expect(page).toHaveURL(/#admin\?cuisine=Italian&neighborhood=Williamsburg$/);
  await expect(count(page)).toHaveText('1 of 10 · Italian places in Williamsburg');
  await expect(page.locator('.dn-cname')).toContainText(['Lilia']);

  await chips(page, 'Neighborhood').getByRole('button', { name: 'Anywhere' }).click();
  await expect(page).toHaveURL(/#admin\?cuisine=Italian$/);
  await expect(page.locator('.dn-cname')).toHaveCount(3);
});

test('"italian in the west village" in the search box offers both filters', async ({ page }) => {
  await openRestaurants(page);
  await page.getByRole('searchbox', { name: 'Search restaurants' }).fill('italian in the west village');
  await expect(page.locator('.words-said')).toContainText('Italian');
  await expect(page.locator('.words-said')).toContainText('in West Village');
  await page.getByRole('button', { name: 'Use these filters' }).click();
  await expect(page).toHaveURL(/#admin\?cuisine=Italian&neighborhood=West\+Village$/);
  await expect(page.getByRole('searchbox', { name: 'Search restaurants' })).toHaveValue('');
  await expect(page.locator('.dn-cname')).toContainText(['Via Carota', 'Don Angie']);
});

// Added 2026-11-03 with Michelin, Booking and the boroughs. The demo copy has
// three starred places (Atomix, Cote, Le Bernardin), one easy to book (Kiki's)
// and three medium, and is in Manhattan but for Lilia (Brooklyn) and Rolo's
// (Queens).
test('a Michelin choice from the address is chosen, and the list is only that', async ({ page }) => {
  await openRestaurants(page, '?michelin=stars');
  await page.getByRole('button', { name: 'More filters' }).click();
  await expect(chips(page, 'Michelin').getByRole('button', { name: /^Stars/ })).toHaveAttribute('aria-pressed', 'true');
  await expect(count(page)).toHaveText('3 of 10 · Michelin-starred places');
  await expect(page.locator('.dn-cname')).toContainText(['Atomix', 'Cote', 'Le Bernardin']);
});

test('easy or medium to book in Queens, by tapping', async ({ page }) => {
  await openRestaurants(page);
  await page.getByRole('button', { name: 'More filters' }).click();
  // The panel opens and 60ms later the page scrolls to show it
  // (shared/reveal.js): the first tap inside waits until that scroll has
  // happened, or it lands where the chip was (the Queens flake, review
  // 2026-11-20).
  await revealed(page, 'More filters');
  await settled(chips(page, 'Booking'));
  await chips(page, 'Booking').getByRole('button', { name: /^Easy/ }).click();
  await chips(page, 'Booking').getByRole('button', { name: /^Medium/ }).click();
  await expect(page).toHaveURL(/#admin\?difficulty=easy,medium$/);
  await expect(page.locator('.dn-cname')).toHaveCount(4);
  // A borough leads the neighborhood row.
  await expect(chips(page, 'Neighborhood').getByRole('button').nth(1)).toHaveText(/^Manhattan/);
  await chips(page, 'Neighborhood').getByRole('button', { name: /^Queens/ }).click();
  await expect(page).toHaveURL(/#admin\?neighborhood=Queens&difficulty=easy,medium$/);
  await expect(count(page)).toHaveText('1 of 10 · places in Queens, easy or medium to book');
  await expect(page.locator('.dn-cname')).toContainText(['Rolo']);
});

test('"michelin star in manhattan" in the search box offers both filters', async ({ page }) => {
  await openRestaurants(page);
  await page.getByRole('searchbox', { name: 'Search restaurants' }).fill('michelin star in manhattan');
  await expect(page.locator('.words-said')).toContainText('Michelin-starred');
  await expect(page.locator('.words-said')).toContainText('in Manhattan');
  await page.getByRole('button', { name: 'Use these filters' }).click();
  await expect(page).toHaveURL(/#admin\?neighborhood=Manhattan&michelin=stars$/);
  await expect(page.locator('.dn-cname')).toHaveCount(3);
});
