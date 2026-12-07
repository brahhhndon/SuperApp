/**
 * Everything that opens over a page on the phone can be scrolled to its
 * start and to its end. The owner could not reach a recipe's cook-log Notes or
 * the last Section colors (Oct 30): the sheet's lower height slid its
 * scroller below the screen. This asks the same of every overlay, at the
 * iPhone's default Text Size, a large one and the largest:
 *
 *   - scrolled to the end, nothing in it ends below the screen (or below the
 *     keyboard, where one is up)
 *   - scrolled to the start, nothing in it starts above the screen
 *
 * The page itself is routes.spec.js and sweep.spec.js; the foot bar and the
 * pill over a page's end are sheets.spec.js and the sweep's underPill.
 */
import { readFileSync } from 'node:fs';
import { ROUTES, calm, demo, expect, open, settled, test } from './fixtures.js';

// A night as the Date Night server answers for its seed data (the demo copy
// records no night): recorded from apps/dining's own test client, Oct 30.
const NIGHT = JSON.parse(readFileSync(new URL('./dining-night.json', import.meta.url), 'utf8'));

const route = (name) => ROUTES.find((r) => r.name === name);

// A tap the page itself may cover (Recipe Box's foot bar over a card at the
// largest Text Size): pressed directly, since what is tested is what opens.
const press = (locator) => locator.first().evaluate((el) => el.click());

// A trip place, from a stop on the Plan (the demo's Explore has no places).
// Its day comes from the demo copy, which a re-record moves to new dates
// ("Sat 24 October" until Nov 6): the plan's day button reads "Sun 8 November".
const almanegraDay = (() => {
  const places = Object.entries(demo.responses).find(([k]) => k.startsWith('GET /api/trip/places'))[1];
  const day = new Date(`${places.places.find((p) => p.id === 'almanegra').days[0]}T12:00:00`);
  return day.toLocaleDateString('en-US', { weekday: 'short', day: 'numeric', month: 'long' })
    .replace(/^(\w+), (\w+) (\d+)$/, '$1 $3 $2');
})();

async function openPlace(page) {
  await page.getByRole('button', { name: almanegraDay }).click();
  await press(page.locator('.trip-stop-row', { hasText: 'Almanegra' }));
  await press(page.locator('.trip-placelink', { hasText: 'Almanegra' }));
}

// The demo's places have no address, and Show driver needs one: the owner's
// own Hanky Panky, as long as a real one is.
async function withAddress(page) {
  await page.route(/\/api\/trip\/plan/, async (r) => {
    const response = await r.fetch();
    const plan = await response.json();
    for (const day of plan.days) {
      for (const stop of day.stops) {
        for (const place of stop.places || []) place.address = 'Turín 52, Juárez, Cuauhtémoc, 06600 Ciudad de México, CDMX';
      }
    }
    return r.fulfill({ response, json: plan });
  });
}

const OVERLAYS = [
  { name: 'a recipe', route: 'recipes', root: '[role="dialog"]',
    open: (p) => press(p.locator('.card-open')) },
  { name: 'a new recipe', route: 'recipes', root: '[role="dialog"]',
    open: (p) => press(p.getByRole('button', { name: /^\+ ?Add$/ })) },
  { name: 'cook mode', route: 'recipes', root: '.cook',
    open: async (p) => {
      await press(p.locator('.card-open'));
      await press(p.getByRole('button', { name: /^Cook this/ }));
    } },
  { name: 'Display', route: 'today', root: '[role="dialog"]',
    open: (p) => p.getByRole('button', { name: /^Display/ }).click() },
  // Its own dialog: choosing it closes Display's, and for that slide both are
  // on the page with Display's first (main, Nov 2, at GitHub's speed only).
  { name: 'Section colors', route: 'today', root: '[role="dialog"][aria-labelledby="section-colors-title"]',
    open: async (p) => {
      await p.getByRole('button', { name: /^Display/ }).click();
      // Section colors is low in Display's sheet, and Playwright's own scroll put
      // it on the screen's last row (y 851 of 852). The sheet's content moved a
      // pixel between the press and the release, the release landed on the row
      // around the button, and the click went to their parent: Display stayed
      // open and Section colors never did (1 run in 12 under load, on main too;
      // Nov 24, logged pointer events). In the middle of the sheet, at rest.
      const choose = p.getByRole('button', { name: 'Section colors' });
      await choose.evaluate((el) => el.scrollIntoView({ block: 'center' }));
      await settled(p.locator('[role="dialog"]').first());
      await choose.click();
    } },
  { name: 'the sample sheet', route: 'states', root: '[role="dialog"]',
    open: (p) => press(p.getByRole('button', { name: 'Open a sample sheet' })) },
  { name: 'Needs you', route: 'today', root: '#shell-needs-panel',
    open: (p) => p.getByRole('button', { name: /^Needs you/ }).click() },
  // The keyboard is up while searching: the list has to end above it.
  { name: 'search, with the keyboard up', route: 'recipes', root: '.palette', keyboard: 336,
    open: async (p) => {
      await press(p.getByRole('button', { name: 'Search' }));
      await p.keyboard.type('e');
    } },
  { name: 'a trip place', route: 'trip', root: '[role="dialog"]', open: openPlace },
  { name: 'Show driver', route: 'trip', root: '.trip-driver', setup: withAddress,
    open: async (p) => {
      await openPlace(p);
      await press(p.getByRole('button', { name: 'Show driver' }));
    } },
  { name: 'a night in Date Night', route: 'date-night', root: '.dn-detail.is-open',
    setup: (p) => p.route(/\/api\/dining\/nights\//, (r) => r.fulfill({ json: NIGHT })),
    open: (p) => press(p.locator('.dn-agenda-row')) },
];

/** Scroll everything in `root` to its end, then to its start, and say what is out of reach. */
async function reach(page, selector) {
  return page.locator(selector).first().evaluate(async (root) => {
    // Each scroller at where it was sent and staying there, rather than 350ms
    // after: under reduced motion (the suite's default for a day, Nov 20) an
    // overlay was still before it had stopped moving its own scroll, and
    // Display's ended 20px short. Sent again each frame, for up to 3s, until
    // two reads agree, which holds with motion on too.
    const frame = () => new Promise((done) => requestAnimationFrame(done));
    const scrollAll = async (scrollers, toEnd) => {
      let last = '';
      for (let i = 0; i < 180; i += 1) {
        for (const s of scrollers) s.scrollTop = toEnd ? s.scrollHeight : 0;
        await frame();
        await frame();
        const there = scrollers.every((s) => (toEnd ? s.scrollTop >= s.scrollHeight - s.clientHeight - 1 : s.scrollTop <= 0));
        const now = scrollers.map((s) => s.scrollTop).join(',');
        if (there && now === last) return;
        last = now;
      }
    };
    const kb = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--kb-inset')) || 0;
    const floor = innerHeight - kb;
    const shown = (el) => {
      const r = el.getBoundingClientRect();
      return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden';
    };
    const name = (el) => `${el.tagName.toLowerCase()}.${String(el.className).split(' ')[0]} "${(el.textContent || el.placeholder || el.getAttribute('aria-label') || '').trim().slice(0, 24)}"`;
    const all = [root, ...root.querySelectorAll('*')];
    const scrollers = all.filter((el) => /(auto|scroll)/.test(getComputedStyle(el).overflowY) && el.scrollHeight > el.clientHeight + 1);
    // What a reader reaches: text and controls, not the boxes around them.
    const leaves = () => all.filter((el) => shown(el) && (el.matches('input, textarea, select, button, a, img, svg')
      || [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim())));
    const out = [];
    await scrollAll(scrollers, true);
    const low = leaves().sort((a, b) => b.getBoundingClientRect().bottom - a.getBoundingClientRect().bottom)[0];
    if (low && low.getBoundingClientRect().bottom > floor + 0.5) {
      out.push(`end: ${name(low)} at ${Math.round(low.getBoundingClientRect().bottom)}, below ${Math.round(floor)}`);
    }
    await scrollAll(scrollers, false);
    const high = leaves().sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top)[0];
    if (high && high.getBoundingClientRect().top < -0.5) {
      out.push(`start: ${name(high)} at ${Math.round(high.getBoundingClientRect().top)}, above the screen`);
    }
    return out;
  });
}

for (const px of [17, 23, 53]) {
  for (const o of OVERLAYS) {
    test(`${o.name} scrolls to its start and its end at ${px}px`, async ({ page }, info) => {
      test.skip(!info.project.use.hasTouch, 'the phone');
      page.setDefaultTimeout(8000);
      if (o.setup) await o.setup(page);
      await open(page, route(o.route));
      await page.evaluate((size) => document.documentElement.style.setProperty('font-size', `${size}px`, 'important'), px);
      await calm(page);
      await o.open(page);
      await page.locator(o.root).first().waitFor({ state: 'visible' });
      if (o.keyboard) {
        await page.evaluate((h) => document.documentElement.style.setProperty('--kb-inset', `${h}px`), o.keyboard);
      }
      await settled(page.locator(o.root));
      expect(await reach(page, o.root), 'what cannot be scrolled into view').toEqual([]);
    });
  }
}
