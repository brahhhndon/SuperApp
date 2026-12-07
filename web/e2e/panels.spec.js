/**
 * The frame's panels, open: the Display menu (with Alerts and shortcuts),
 * Needs-you and the shortcut list. routes.spec.js runs axe on every page with
 * everything closed; these are only on screen once something is pressed.
 */
import AxeBuilder from '@axe-core/playwright';
import { ROUTES, expect, open, test } from './fixtures.js';

const TODAY = ROUTES.find((r) => r.name === 'today');

async function axe(page, include) {
  const results = await new AxeBuilder({ page })
    .include(include)
    .withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa'])
    .options({ rules: { 'target-size': { enabled: true } } })
    .analyze();
  return results.violations.map((v) =>
    `${v.id} (${v.impact}): ${v.nodes.length} × ${v.nodes.slice(0, 3).map((n) => n.target.join(' ')).join(' | ')}`);
}

/** Every part of the panel inside the window, so nothing is cut off on a phone. */
async function inView(page, selector) {
  return page.locator(selector).evaluate((el) => {
    const r = el.getBoundingClientRect();
    return r.left >= 0 && r.right <= window.innerWidth + 0.5 && r.top >= 0;
  });
}

test('the Display menu, open, is accessible and on screen', async ({ page }) => {
  await open(page, TODAY);
  // On a phone the button is its icon, named by its title; found by what it opens.
  await page.locator('button[aria-controls="shell-display-panel"]').click();
  const panel = page.locator('#shell-display-panel');
  await expect(panel).toBeVisible();
  await expect(panel.getByText('Alerts on this device')).toBeVisible();
  expect(await axe(page, '#shell-display-panel')).toEqual([]);
  expect(await inView(page, '#shell-display-panel')).toBe(true);
});

test('Needs-you, open, is accessible and on screen', async ({ page }) => {
  await open(page, TODAY);
  await page.locator('button[aria-controls="shell-needs-panel"]').click();
  await expect(page.locator('#shell-needs-panel')).toBeVisible();
  expect(await axe(page, '#shell-needs-panel')).toEqual([]);
  expect(await inView(page, '#shell-needs-panel')).toBe(true);
});

test('the shortcut list opens with ?, is accessible, and G then D goes to Date Night', async ({ page, isMobile }) => {
  test.skip(isMobile, 'shortcuts are for a keyboard');
  await open(page, TODAY);
  await page.keyboard.press('Shift+Slash');
  const sheet = page.getByRole('dialog', { name: 'Keyboard shortcuts' });
  await expect(sheet).toBeVisible();
  expect(await axe(page, '.shell-keys-panel')).toEqual([]);
  await page.keyboard.press('Escape');
  await expect(sheet).toBeHidden();
  await page.keyboard.press('g');
  await page.keyboard.press('d');
  await expect(page).toHaveURL(/\/dining$/);
});

// Phase 2.7's bell took the room the sixth tab needed: at 1440 the top bar
// showed Career and a sliver of Trip (seen in the baseline review,
// 2026-10-22). From a laptop's width (--large) the sections are in the
// sidebar instead (2026-11-06): every one is there, wholly on screen.
test('every section is wholly on screen in the sidebar on a laptop and up', async ({ page }) => {
  const width = page.viewportSize().width;
  test.skip(width < 1200, 'below a laptop the tabs scroll, and the active one is kept in view');
  await open(page, TODAY);
  await expect(page.locator('nav.shell-nav')).toBeHidden();
  const found = await page.locator('nav.shell-side').evaluate((nav) => {
    const box = nav.getBoundingClientRect();
    const links = [...nav.querySelectorAll('a.shell-side-item')];
    return {
      names: links.map((a) => a.textContent),
      cut: links.filter((a) => {
        const r = a.getBoundingClientRect();
        return r.left < box.left - 0.5 || r.right > box.right + 0.5 || r.bottom > window.innerHeight + 0.5;
      }).map((a) => a.textContent),
    };
  });
  expect(found.names).toEqual(['Today', 'Date Night', 'Recipe Box', 'NYC Today', 'Career', 'Trip', 'Money']);
  expect(found.cut).toEqual([]);
});
