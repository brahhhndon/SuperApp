/**
 * The frame's panels, open: the Display menu (with Alerts and shortcuts),
 * Needs-you and the shortcut list. routes.spec.js runs axe on every page with
 * everything closed; these are only on screen once something is pressed.
 */
import AxeBuilder from '@axe-core/playwright';
import { readFileSync } from 'node:fs';
import { ROUTES, expect, open, test } from './fixtures.js';

const TODAY = ROUTES.find((r) => r.name === 'today');
const DATE_NIGHT = ROUTES.find((r) => r.name === 'date-night');
const NIGHT = JSON.parse(readFileSync(new URL('./dining-night.json', import.meta.url), 'utf8'));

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

// A long alert once made the panel as wide as its longest line, off the left of
// the window on a Mac (Dec 29). The demo copy has no alerts, so the test above
// never had a line long enough to show it. The last item has nowhere to break.
const LONG_ALERTS = [
  { id: 'job:long', level: 'fyi', section: 'schedules', at: null,
    title: 'nightly at 4:20am: one tiny prompt to each free rung (never Claude); a rung that answers 402 or fails is '
      + 'skipped by the free ladder until the next probe passes is failing',
    detail: 'skipped by the free ladder until the next probe passes: Provider One (probe failed: 404: not found). '
      + 'answered: Provider Two, Provider Three, Provider Four, Provider Five; no key: Provider Six, Provider Seven',
    actions: [{ label: 'Open Schedules', href: '/schedules' }] },
  { id: 'note:unbroken', level: 'today', section: 'sync', at: null,
    title: `Could not read ${'averylongnamewithnospaces'.repeat(6)}`,
    detail: `https://example.com/${'path'.repeat(40)}`,
    actions: [{ label: 'Open', href: '/today' }, { label: 'Keep mine', op: 'keep' }, { label: 'Keep Notion’s', op: 'drop' }] },
];

test('Needs-you stays inside the window with a long alert, at every width', async ({ page, isMobile }) => {
  await page.route('**/api/attention', (route) => route.fulfill({ json: {
    items: LONG_ALERTS, counts: { now: 0, today: 1, fyi: 1 }, badge: 0, unread_sources: [] } }));
  await open(page, TODAY);
  const size = page.viewportSize();
  await page.locator('button[aria-controls="shell-needs-panel"]').click();
  await expect(page.getByText(/one tiny prompt to each free rung/)).toBeVisible();
  // The project's own size, then the widths either side of where the bar changes.
  const widths = isMobile ? [size.width, 320, 430] : [size.width, 600, 700, 839, 840, 1199, 1200];
  for (const width of widths) {
    await page.setViewportSize({ width, height: size.height });
    const cut = await page.locator('#shell-needs-panel').evaluate((panel) => {
      const box = panel.getBoundingClientRect();
      const out = [];
      if (box.left < 0 || box.right > window.innerWidth + 0.5) out.push(`panel ${box.left} to ${box.right}`);
      if (box.top < 0 || box.bottom > window.innerHeight + 0.5) out.push(`panel ends at ${box.bottom}`);
      if (panel.scrollWidth > panel.clientWidth) out.push(`scrolls sideways: ${panel.scrollWidth} in ${panel.clientWidth}`);
      return out;
    });
    expect(cut, `at ${width}px`).toEqual([]);
  }
});

// A night with enough places to be taller than the window.
const LIKELY = NIGHT.open_now.filter((r) => r.verdict.cls !== 'cold' && r.verdict.speed_used !== 1);
const LONG_NIGHT = { ...NIGHT, open_now: Array.from({ length: 14 }, (_, i) => {
  const row = LIKELY[i % LIKELY.length];
  return { ...row, restaurant: { ...row.restaurant, id: 900 + i } };
}) };

// On the owner's Mac (Dec 29) the docked night slid down over the cards below it, and before the
// page had scrolled its last rows were under the window's foot, where a wheel over it stopped.
test('a long night on a computer covers no other panel, and a wheel over it reaches its end', async ({ page, browserName }) => {
  const { width, height } = page.viewportSize();
  test.skip(width < 1200, 'below Large the night is a sheet (reach.spec.js)');
  await page.route(/\/api\/dining\/nights\//, (r) => r.fulfill({ json: LONG_NIGHT }));
  await open(page, DATE_NIGHT);
  // Linux WebKit scrolls no page by wheel, however bare, once `html` sets this; Safari's does.
  if (browserName === 'webkit' && process.platform === 'linux') {
    await page.addStyleTag({ content: 'html { overscroll-behavior: auto !important; }' });
  }
  const night = page.locator('.dn-detail.is-open');
  const last = night.getByRole('button', { name: 'Show all 14' });
  await expect(last).toBeAttached();
  const box = await night.boundingBox();
  await page.mouse.move(box.x + box.width / 2, Math.min(height - 40, box.y + 150));
  // A new gesture each time: a browser keeps one gesture's wheel on the scroller it began on.
  await expect(async () => {
    await page.mouse.wheel(0, 600);
    await page.waitForTimeout(400);
    const end = await last.boundingBox();
    expect(end.y + end.height).toBeLessThanOrEqual(height);
  }).toPass({ timeout: 15_000, intervals: [100] });

  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  const covered = await page.evaluate(() => {
    const n = document.querySelector('.dn-detail.is-open').getBoundingClientRect();
    return [...document.querySelectorAll('.board-cell')].filter((c) => {
      const r = c.getBoundingClientRect();
      return c.dataset.panel !== 'night' && r.height > 0
        && r.top < n.bottom - 1 && r.bottom > n.top + 1 && r.left < n.right - 1 && r.right > n.left + 1;
    }).map((c) => c.dataset.panel);
  });
  expect(covered).toEqual([]);
});

test('a restaurant card’s buttons start in line with its name', async ({ page }) => {
  await open(page, { path: '/dining#admin', ready: '.dn-card .dn-votes' });
  const off = await page.locator('.dn-card').evaluateAll((cards) => cards.filter((card) => {
    const name = card.querySelector('.dn-cname').getBoundingClientRect();
    const first = card.querySelector('.dn-votes .btn').getBoundingClientRect();
    return Math.abs(first.left - name.left) > 1 || card.getBoundingClientRect().bottom - first.bottom < 8;
  }).map((card) => card.querySelector('.dn-cname').textContent));
  expect(off).toEqual([]);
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
