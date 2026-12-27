/**
 * The phone, inside what opens: a recipe and cook mode. (A trip place would
 * belong here too; the demo copy has no places to open.)
 * routes.spec.js checks every page as it loads; these exist only after a
 * tap, and the recipe's stars ran 60px past the sheet's edge without any
 * test seeing it (Oct 29).
 *
 *   - nothing past the right edge of the screen, unless it is inside a row
 *     that scrolls
 *   - every button and field 44px tall, as routes.spec.js asks of the pages
 *   - axe finds nothing in it, on the phone and the laptop: the page checks
 *     run before anything is open
 */
import AxeBuilder from '@axe-core/playwright';
import { ROUTES, calm, expect, open, settled, test } from './fixtures.js';

const route = (name) => ROUTES.find((r) => r.name === name);

const phoneOnly = (info) => test.skip(!info.project.use.hasTouch, 'the phone only');

async function audit(page, selector) {
  return page.locator(selector).first().evaluate((root) => {
    const label = (el) => `${el.tagName.toLowerCase()}.${String(el.className).split(' ')[0]} "${(el.textContent || el.getAttribute('aria-label') || '').trim().slice(0, 30)}"`;
    const scrolls = (el) => {
      for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
        if (getComputedStyle(p).overflowX !== 'visible') return true;
      }
      return false;
    };
    const past = [];
    const short = [];
    for (const el of root.querySelectorAll('*')) {
      const r = el.getBoundingClientRect();
      if (!r.width || !r.height || getComputedStyle(el).visibility === 'hidden') continue;
      if (r.right > innerWidth + 0.5 && !scrolls(el)) past.push(`${label(el)} right=${Math.round(r.right)}`);
      if (!el.matches('button, select, input, a.btn') || el.matches('.chip, .pick, .sort-chip')) continue;
      if (el.matches('input') && /^(checkbox|radio|range|color|file|hidden)$/.test(el.type)) continue;
      // A native select: see routes.spec.js.
      if (el.matches('select') && getComputedStyle(el).appearance !== 'none') continue;
      if (r.height < 43.5) short.push(`${label(el)} ${Math.round(r.width)}×${Math.round(r.height)}`);
    }
    return { past, short };
  });
}

async function openRecipe(page) {
  await open(page, route('recipes'));
  await page.locator('.card-open').first().click();
  await page.locator('[role="dialog"]').first().waitFor({ state: 'visible' });
}

test('a recipe, open, fits the phone and every control is a full target', async ({ page }, info) => {
  phoneOnly(info);
  await openRecipe(page);
  expect(await audit(page, '[role="dialog"]')).toEqual({ past: [], short: [] });
});

test('cook mode fits the phone and every control is a full target', async ({ page }, info) => {
  phoneOnly(info);
  await openRecipe(page);
  await page.getByRole('button', { name: /^Cook this/ }).click();
  await page.locator('.cook').waitFor({ state: 'visible' });
  expect(await audit(page, '.cook')).toEqual({ past: [], short: [] });
});

// A recipe scrolls inside its own card, and the card stays where it opened.
// When the overlay behind it was the scroller, the whole card rode up under
// the status bar, blurred by iOS, with the close button 6px from the top of
// the screen (the owner's iPhone, Oct 29). The test phone has no status bar, so
// this asks for the cause: after scrolling to the end, the card's top has not
// moved and the close button is still inside it. And nothing in it scrolls
// sideways, since a scrolling card would hide what the edge check looks for.
test('a recipe scrolls inside its card, which stays put with its close button', async ({ page }, info) => {
  phoneOnly(info);
  await openRecipe(page);
  const sheet = page.locator('[role="dialog"]').first();
  await settled(sheet);   // the card's rise as it opens
  const before = await sheet.evaluate((el) => el.getBoundingClientRect().top);
  // What a finger's drag scrolls: the nearest box around the recipe's last
  // line that scrolls. (Mobile WebKit has no mouse wheel.)
  await sheet.evaluate((el) => {
    for (let n = el.lastElementChild; n; n = n.parentElement) {
      const cs = getComputedStyle(n);
      if (/(auto|scroll)/.test(cs.overflowY) && n.scrollHeight > n.clientHeight) { n.scrollTop = n.scrollHeight; return; }
    }
  });
  await calm(page);
  const after = await sheet.evaluate((el) => {
    const r = el.getBoundingClientRect();
    const close = el.querySelector('.sheet-close').getBoundingClientRect();
    return {
      top: Math.round(r.top),
      closeInside: close.top >= r.top - 0.5 && close.bottom <= r.bottom + 0.5,
      sideways: el.scrollWidth > el.clientWidth + 1,
    };
  });
  expect({ top: after.top, closeInside: after.closeInside, sideways: after.sideways })
    .toEqual({ top: Math.round(before), closeInside: true, sideways: false });
});

// The sheet opens at its lower height, slid down the screen, and its scroller
// slid with it: the last 38% of a recipe could not be scrolled into view.
// The owner could not reach the cook log's Notes on his iPhone (Oct 30). At
// either height, scrolled to the end, the recipe's last field is on screen.
async function lastOnScreen(page, root = '[role="dialog"]') {
  await settled(page.locator(root));
  return page.locator(`${root} .sheet-body`).first().evaluate(async (body) => {
    // Scrolled to the end and staying there, rather than 300ms after asking:
    // under reduced motion (the suite's default for a day, Nov 20) the sheet
    // was still (settled) before its body had stopped resetting its scroll,
    // and one ask ended 940px short of the end (Section colors). Asked again
    // each frame, for up to 3s, which holds with motion on too.
    const frame = () => new Promise((done) => requestAnimationFrame(done));
    for (let i = 0, at = -1; i < 180; i += 1) {
      body.scrollTop = body.scrollHeight;
      await frame();
      await frame();
      const end = body.scrollTop >= body.scrollHeight - body.clientHeight - 1;
      if (end && body.scrollTop === at) break;
      at = body.scrollTop;
    }
    const fields = [...body.querySelectorAll('textarea, input, select, button')].filter((el) => el.getBoundingClientRect().height);
    const last = fields.at(-1).getBoundingClientRect();
    return { lastOnScreen: last.bottom <= innerHeight + 0.5, lower: body.closest('.sheet').getBoundingClientRect().top > innerHeight * 0.25 };
  });
}

test('a recipe scrolls to its last field at the sheet\'s lower height', async ({ page }, info) => {
  phoneOnly(info);
  await openRecipe(page);
  expect(await lastOnScreen(page)).toEqual({ lastOnScreen: true, lower: true });
});

test('Section colors scrolls to its last swatch at the sheet\'s lower height', async ({ page }, info) => {
  phoneOnly(info);
  await open(page, route('today'));
  await page.getByRole('button', { name: /^Display/ }).click();
  await page.getByRole('button', { name: 'Section colors' }).click();
  // Its own dialog: Display's is still sliding away, first on the page, and
  // was the one measured at GitHub's speed ("lower": false, main ba2d08c).
  expect(await lastOnScreen(page, '[role="dialog"][aria-labelledby="section-colors-title"]'))
    .toEqual({ lastOnScreen: true, lower: true });
});

async function axe(page, selector) {
  await settled(page.locator(selector));
  const results = await new AxeBuilder({ page })
    .include(selector)
    .withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa'])
    .options({ rules: { 'target-size': { enabled: true } } })
    .analyze();
  return results.violations.map((v) =>
    `${v.id} (${v.impact}): ${v.nodes.length} × ${v.nodes.slice(0, 3).map((n) => n.target.join(' ')).join(' | ')}`);
}

// One sheet from each section that has one to open in the demo copy.
const SHEETS = [
  { name: 'a recipe', path: '/kitchen', opener: '.card-open' },
  { name: 'a card in Money', path: '/money', opener: '.money-cardrow-top' },
  { name: 'net worth', path: '/money', opener: '.money-stat-spark' },
];
for (const sheet of SHEETS) {
  test(`${sheet.name}, open: axe finds nothing`, async ({ page }) => {
    calm.watch(page);
    await open(page, { path: sheet.path, ready: sheet.opener });
    await page.locator(sheet.opener).first().click();
    await page.locator('[role="dialog"]').first().waitFor({ state: 'visible' });
    await calm(page);
    expect(await axe(page, '[role="dialog"]')).toEqual([]);
  });
}

test('cook mode: axe finds nothing', async ({ page }) => {
  await openRecipe(page);
  await page.getByRole('button', { name: /^Cook this/ }).click();
  await page.locator('.cook').waitFor({ state: 'visible' });
  expect(await axe(page, '.cook')).toEqual([]);
});
