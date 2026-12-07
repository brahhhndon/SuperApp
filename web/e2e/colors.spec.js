/**
 * Display › Section colors, end to end: a pick paints the section at once,
 * and the next load paints it before the app runs (index.html), so a section
 * never flashes its own color first. The server half is core/accents.py's
 * tests; the demo copy has no server for it, which is the offline case.
 */
import { expect, open, test } from './fixtures.js';

const accent = (page) => page.evaluate(() => getComputedStyle(document.documentElement)
  .getPropertyValue('--accent-kitchen').trim().toUpperCase());

test('a section color chosen in Display paints at once and on the next load', async ({ page }) => {
  await open(page, { path: '/today', ready: 'h1' });
  const before = await accent(page);

  await page.getByRole('button', { name: /^Display/ }).click();
  await page.getByRole('button', { name: 'Section colors' }).click();
  const group = page.getByRole('radiogroup', { name: 'Recipe Box color' });
  await group.getByRole('radio', { name: 'Teal' }).click();
  await expect(group.getByRole('radio', { name: 'Teal' })).toHaveAttribute('aria-checked', 'true');

  const teal = await page.evaluate(() => {
    const probe = document.createElement('span');
    probe.style.color = 'var(--swatch-teal-9)';
    document.body.append(probe);
    const value = getComputedStyle(probe).color;
    probe.remove();
    return value;
  });
  const painted = await page.evaluate(() => {
    const probe = document.createElement('span');
    probe.style.color = 'var(--accent-kitchen)';
    document.body.append(probe);
    const value = getComputedStyle(probe).color;
    probe.remove();
    return value;
  });
  expect(painted).toBe(teal);
  expect(await accent(page)).not.toBe(before);

  // The next load: painted by index.html before the app's code runs.
  await page.reload();
  const first = await page.evaluate(() => document.documentElement.style.getPropertyValue('--kitchen-9'));
  expect(first).toBe('var(--swatch-teal-9)');
});
