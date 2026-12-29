/**
 * Today's sentence (server/brief.py) comes in the day's own answer, so it is
 * on screen with the day rather than arriving after it and pushing it down
 * (Lighthouse measured that shift as CLS 0.0203 against a 0.02 budget).
 */
import { demo, expect, open, test } from './fixtures.js';

test('the day in one sentence leads Today, drawn with the day', async ({ page }) => {
  const asked = [];
  page.on('request', (request) => asked.push(new URL(request.url()).pathname));
  await open(page, { path: '/today', ready: '.today-sentence' });
  const recorded = demo.responses[`GET /api/day/${demo.today}?brief=true`].brief.sentence;
  await expect(page.locator('.today-sentence')).toHaveText(recorded);
  expect(asked).not.toContain('/api/brief');
});

/* The same evening with nothing planned: the demo's day always has something in it. */
const quietDay = async (page) => {
  const json = (body) => (route) => route.fulfill({ json: body });
  const day = structuredClone(demo.responses[`GET /api/day/${demo.today}?brief=true`]);
  Object.assign(day, {
    dining: { planned: null, block: null }, kitchen: { meals: [] }, city: { saved: [] }, trip: { stops: [] },
    brief: { ...day.brief, sentence: 'Nothing planned here today.', parts: [] },
  });
  Object.assign(day.today, {
    agenda: [], lead: null,
    brief: { top: [], ahead: [], handled: [], total: 0, handled_count: 0, empty: 'Nothing needs you today.' },
    shutdown: { happened: ['Nothing was planned here today'], planned: [], dinner: null, first: null, quiet: true, done: false, done_at: null },
  });
  const home = structuredClone(Object.entries(demo.responses).find(([key]) => key.startsWith('GET /api/home'))[1]);
  home.hero = { kind: 'none', label: 'Tonight', title: 'Nothing planned', time: '', detail: '', href: '/today', section: '', quiet: true };
  const nothing = (line, href) => ({ line, more: '', href, quiet: true });
  Object.assign(home.tiles, {
    trip: nothing('No trip planned', '/trip'), kitchen: nothing('Nothing planned', '/kitchen#week'), city: nothing('Nothing saved', '/city'),
  });
  await page.route(new RegExp(`/api/day/${demo.today}\\?brief=true`), json(day));
  await page.route(/\/api\/home/, json(home));
};

test('with nothing planned, Money is on the first screen and "nothing" is said once', async ({ page }) => {
  await quietDay(page);
  await open(page, { path: '/today', ready: '.today-empty' });
  await expect(page.locator('.glance-card.is-money')).toBeInViewport({ ratio: 1 });
  await expect(page.getByText(/nothing (else )?(planned|needs)/i)).toHaveCount(1);
  await expect(page.locator('.today-rail .glance-card')).toHaveCount(1);         // Sunday's table
});
