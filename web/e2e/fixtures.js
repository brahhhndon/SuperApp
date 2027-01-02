/**
 * The shared fixture: every page opens on the demo copy's day, at 6:30 PM in
 * New York, so relative times ("in 2 days", "Synced 1 min ago") are the same
 * on every run and in every screenshot.
 */
import { readFileSync } from 'node:fs';
import { test as base, expect } from '@playwright/test';
import { demoNow as demoTime } from '../demo/plugin.js';

export const demo = JSON.parse(readFileSync(new URL('../demo/api.json', import.meta.url), 'utf8'));

/** 18:30 on the demo day in New York: the demo copy's own clock, which stamps its answers too. */
export function demoNow(today = demo.today) {
  return demoTime(today);
}

export const ROUTES = [
  { path: '/today', name: 'today', ready: 'h1' },
  { path: '/dining', name: 'date-night', ready: 'h1' },
  { path: '/kitchen', name: 'recipes', ready: 'h1' },
  { path: '/city', name: 'nyc-today', ready: '.event-card, .card, h1' },
  { path: '/career', name: 'career', ready: 'h1' },
  { path: '/trip', name: 'trip', ready: 'h1' },
  { path: '/search', name: 'search', ready: 'input' },
  { path: '/schedules', name: 'schedules', ready: 'h1' },
  { path: '/review', name: 'review', ready: '.checkin-spent' },
  { path: '/vitals', name: 'vitals', ready: '.vitals-table' },
  { path: '/ai-log', name: 'ai-log', ready: '.vitals-table' },
  { path: '/__states', name: 'states', ready: '.states-scales' },
];

/* Real screens with no approved picture, so they are not in ROUTES, which
   visual.spec.js photographs. routes.spec.js checks these too: until Dec 27
   the accessibility gate had never opened Money. */
export const UNPICTURED = [
  { path: '/money', name: 'money', ready: 'h1' },
  { path: '/widgets', name: 'widgets', ready: 'h1' },
  // Inside a tab since 2027-01-01, so pressing Date Night's tabs no longer opens them.
  { path: '/dining#discoveries', name: 'discoveries', ready: 'h1' },
  { path: '/dining#launchpad', name: 'launch', ready: 'h1' },
];

/* The phone's text size. The app sets the root with `font: -apple-system-body`
   on a touch screen, which iOS resolves to the Text Size setting, 17px by
   default. Playwright's WebKit is the Mac's, which resolves it to 13px, so
   every phone test and screenshot ran with text a quarter smaller than the
   iPhone shows (Oct 29: Date Night's tabs fit in the test and ran off the
   phone). This puts back the iPhone's default; IPHONE_TEXT_PX tries another
   size by hand, and sweep.spec.js runs every tab at 23px as well. */
const IPHONE_ROOT = `:root { font-size: ${process.env.IPHONE_TEXT_PX || 17}px !important; }`;

export const test = base.extend({
  page: async ({ page }, use, testInfo) => {
    await page.clock.setFixedTime(demoNow());
    if (testInfo.project.use.hasTouch) {
      await page.addInitScript((css) => {
        const add = () => {
          const style = document.createElement('style');
          style.dataset.test = 'iphone-text-size';
          style.textContent = css;
          document.documentElement.append(style);
        };
        if (document.documentElement) add();
        else document.addEventListener('readystatechange', add, { once: true });
      }, IPHONE_ROOT);
    }
    await use(page);
  },
});

/** Open a route on the demo copy and wait until it has drawn its content. */
export async function open(page, route) {
  await page.goto(route.path);
  await page.locator(route.ready).first().waitFor({ state: 'visible', timeout: 15_000 });
  await page.waitForLoadState('networkidle');
  await page.evaluate(() => document.fonts.ready);
}

/**
 * Wait until what `locator` finds has stopped moving: its opening style is
 * gone and its own animations (and its children's) have finished. Counted in
 * frames, not milliseconds: WebKit's animation clock moves only when it draws
 * a frame, and on GitHub's two cores it drew none for 1.4s while a recipe
 * opened, so a sheet measured 500ms after opening was still off the foot of
 * the screen (top 852 on an 852px phone, Nov 1). A finished transition
 * counts until it is gone: WebKit keeps the last frame it drew until it draws
 * another, and a sheet whose slide had finished 400ms earlier still stood
 * 63px short of where it ends (354.9 of 291.8). Endless animations (a
 * spinner) don't count.
 */
export async function settled(locator) {
  await locator.first().evaluate(async (el) => {
    const frame = () => new Promise((done) => requestAnimationFrame(done));
    for (let i = 0; i < 20; i++) {
      await frame();
      await frame();
      const moving = el.getAnimations({ subtree: true })
        .filter((a) => a.effect?.getComputedTiming().iterations !== Infinity);
      if (!moving.length && !el.hasAttribute('data-starting-style')) return;
      await Promise.all(moving.map((a) => a.finished.catch(() => {})));
    }
  });
}

// The page's own requests still in flight, counted from Playwright's side.
// Fetch and XHR, and the code and styles a lazy chunk brings: a dynamic
// import() is a script request, and a tab drawn by one (Trip's Explore,
// City's map) showed its Suspense fallback while no fetch was open (second
// review, 2026-11-20). Not the change feed (EventSource), which never
// finishes by design.
const inFlight = new WeakMap();
const COUNTED = ['fetch', 'xhr', 'script', 'stylesheet'];
function watch(page) {
  if (inFlight.has(page)) return inFlight.get(page);
  const open = new Set();
  const asking = (request) => COUNTED.includes(request.resourceType());
  page.on('request', (request) => { if (asking(request)) open.add(request); });
  page.on('requestfinished', (request) => open.delete(request));
  page.on('requestfailed', (request) => open.delete(request));
  inFlight.set(page, open);
  return open;
}

/**
 * Wait until the page has answered a tap: its effects have run (two frames),
 * every request they started has come back, no Suspense fallback is on screen
 * (each visible one carries `data-fallback`), and nothing on it is still
 * moving (`settled`). In place of a fixed wait after each tab, which on a
 * slow runner was too short and everywhere else was time spent doing nothing
 * (review, 2026-11-20). Quiet means two frames after the last request with
 * none open, since a chunk that has arrived draws a frame or two later and
 * may ask for its own data. Call `calm.watch(page)` before the tap, so a
 * request it starts is seen.
 */
const twoFrames = (page) => page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));
export async function calm(page, { timeout = 10_000 } = {}) {
  const open = watch(page);
  await twoFrames(page);
  await expect.poll(async () => {
    if (open.size) return `${open.size} requests open`;
    await twoFrames(page);
    if (open.size) return `${open.size} requests open`;
    const fallbacks = await page.locator('[data-fallback]').count();
    return fallbacks ? `${fallbacks} fallbacks on screen` : 'quiet';
  }, { timeout, intervals: [25, 50, 100] }).toBe('quiet');
  await settled(page.locator('body'));
}
calm.watch = watch;

export { expect };
