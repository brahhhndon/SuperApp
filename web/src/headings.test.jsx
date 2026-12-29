/**
 * No main screen skips a heading level. VoiceOver's heading list is how a
 * screen is skimmed by ear, and an h4 straight under the h1 reads as part of
 * something that is not there (December review: Recipe Box "This week" and
 * "Make something", Date Night "Restaurants").
 *
 * The whole app on the demo copy: every route and every tab in it, as a phone
 * and as a computer, then the parts a screen draws only once pressed or only
 * with data the demo copy lacks. Going deeper may only go one level at a time;
 * coming back up may jump. A sheet is a page of its own to a screen reader, so
 * its headings are left out.
 */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { answer, demoNow, loadDemo } from '../demo/plugin.js';
import App from './App.jsx';
import { SECTIONS } from './shared/sections.js';

const demo = loadDemo();
const NIGHT = JSON.parse(readFileSync(join(process.cwd(), 'e2e', 'dining-night.json'), 'utf8'));
const OTHERS = ['/today', '/search', '/schedules', '/review', '/vitals', '/ai-log', '/widgets'];
const ROUTES = [...SECTIONS.map((s) => s.path), ...OTHERS];

let wide = 393;       // the window's width, as media queries see it
let waiting = 0;      // requests not answered yet
let instead = {};     // `path: body` answered in place of the demo copy's, for that path and what is under it
let failing = '';     // a path the server fails to answer

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] });
  vi.setSystemTime(demoNow(demo.today));
  localStorage.clear();
  window.history.replaceState(null, '', '/');
  wide = 393;
  waiting = 0;
  instead = {};
  failing = '';
  vi.stubGlobal('fetch', async (url, init = {}) => {
    waiting += 1;
    try {
      const at = new URL(String(url), 'http://demo.local');
      if (at.pathname === failing) return new Response('{"detail": "Not now"}', { status: 503, headers: { 'content-type': 'application/json' } });
      const own = Object.keys(instead).find((path) => at.pathname === path || at.pathname.startsWith(`${path}/`));
      const { status, body } = own
        ? { status: 200, body: instead[own] }
        : answer(demo, init.method || 'GET', at.pathname + at.search, typeof init.body === 'string' ? JSON.parse(init.body) : null);
      return new Response(status === 204 ? null : JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
    } finally { waiting -= 1; }
  });
  vi.stubGlobal('matchMedia', (query) => {
    const least = /width >= (\d+)px/.exec(query);
    return { matches: Boolean(least) && wide >= Number(least[1]), media: query, addEventListener() {}, removeEventListener() {} };
  });
  vi.stubGlobal('scrollTo', () => {});
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers(); });

const headings = () => [...document.querySelectorAll('h1, h2, h3, h4, h5, h6')]
  .filter((h) => !h.closest('[hidden], [inert], [aria-hidden="true"], [role="dialog"]'))
  .map((h) => ({ level: Number(h.tagName[1]), text: h.textContent.trim().replace(/\s+/g, ' ').slice(0, 40) }));

/** Each place the list goes down more than one level, in words. */
const skips = (list) => list.flatMap((h, i) => {
  const above = list[i - 1] || { level: 0, text: 'the top of the page' };
  return h.level > above.level + 1 ? [`${above.level ? `h${above.level} ` : ''}"${above.text}" then h${h.level} "${h.text}"`] : [];
});

/** Drawn and still: nothing asked for, nothing loading, the same headings several looks running. */
async function settled() {
  let last = '';
  let same = 0;
  await waitFor(() => {
    const now = JSON.stringify(headings());
    const busy = waiting || document.querySelector('[data-fallback]') || now === '[]' || now.includes('Checking for saved results');
    same = !busy && now === last ? same + 1 : 0;
    last = now;
    expect(same).toBeGreaterThan(3);
  }, { timeout: 15_000 });
}

async function open(path) {
  window.history.replaceState(null, '', path);
  render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>);
  await settled();
}
const tabNames = () => [...document.querySelectorAll('.section-tab')].map((t) => t.textContent);
async function openTab(name) {
  fireEvent.click([...document.querySelectorAll('.section-tab')].find((t) => t.textContent.startsWith(name)));
  await settled();
}
async function press(name) {
  fireEvent.click(await screen.findByRole('button', { name }));
  await settled();
}
const texts = () => headings().map((h) => h.text);

describe.each([['a phone', 393], ['a computer', 1440]])('on %s', (_, px) => {
  it.each(ROUTES)('%s and its tabs skip no heading level', async (path) => {
    wide = px;
    await open(path);
    const found = { [path]: skips(headings()) };
    for (const name of tabNames()) {
      await openTab(name);
      found[`${path} › ${name}`] = skips(headings());
    }
    expect(found).toEqual(Object.fromEntries(Object.keys(found).map((k) => [k, []])));
  }, 60_000);
});

describe('what a press or fuller data adds', () => {
  it('NYC Today: while it looks, with who you follow open, and with results', async () => {
    instead['/api/city/follows'] = { follows: [{ id: 1, kind: 'artist', name: 'A Band' }, { id: 2, kind: 'venue', name: 'A Hall' }], shows: [] };
    window.history.replaceState(null, '', '/city');
    render(<MemoryRouter initialEntries={['/city']}><App /></MemoryRouter>);
    await screen.findByRole('heading', { name: 'Checking for saved results…' });
    expect(skips(headings())).toEqual([]);
    await settled();
    await press(/^Following 2/);
    expect(texts()).toEqual(expect.arrayContaining(['Artists', 'Venues']));
    expect(headings().some((h) => h.level === 4)).toBe(true);     // the events themselves
    expect(skips(headings())).toEqual([]);
  }, 60_000);

  it('Recipe Box: matches, a suggested week with the shelf, and a list with things on it', async () => {
    const line = { source: 'plan', amount: '', forMeals: [], lines: [], checked: false, checkedBy: null, addedBy: 'me', version: 1 };
    instead['/api/kitchen/shopping'] = {
      window: { start: '2026-11-02', end: '2026-11-08' }, stale: false, meals: 1, alreadyHave: 0, withoutRecipe: [], scaled: [],
      aisles: ['Produce', 'Baking'],
      items: [{ ...line, id: 'a', name: 'onions', text: '2 onions', aisle: 'Produce' }, { ...line, id: 'b', name: 'flour', text: 'flour', aisle: 'Baking' }],
    };
    await open('/kitchen');
    await openTab('Make something');
    const before = headings().length;
    await press('Match my recipes');
    expect(headings().length).toBeGreaterThan(before);
    expect(skips(headings())).toEqual([]);
    await openTab('This week');
    await press('Suggest weeknights');
    await press('Quick-plan shelf');
    expect(texts()).toEqual(expect.arrayContaining(['Suggested weeknights', 'Quick-plan shelf']));
    expect(skips(headings())).toEqual([]);
    await openTab('List');
    expect(texts()).toEqual(expect.arrayContaining(['Produce', 'Baking']));
    expect(skips(headings())).toEqual([]);
  }, 60_000);

  it('Date Night: a night with two drops at once, and Measure on Resy', async () => {
    wide = 1440;
    instead['/api/dining/nights'] = NIGHT;
    await open('/dining');
    await press(/Set an alarm/);
    expect(texts()).toContain('Pick one');
    expect(skips(headings())).toEqual([]);
    await openTab('Restaurants');
    await press(/^To measure/);
    expect(texts()).toContain('Measure on Resy');
    expect(skips(headings())).toEqual([]);
  }, 60_000);

  it('Trip: a stop whose terms fold', async () => {
    const [key, plan] = Object.entries(demo.responses).find(([k]) => k.startsWith('GET /api/trip/plan'));
    const full = structuredClone(plan);
    for (const day of full.days) for (const stop of day.stops) stop.reservation.policy = 'No refunds. '.repeat(20).trim();
    instead[key.slice(4).split('?')[0]] = full;
    await open('/trip');
    const first = full.days[0].stops[0].name;
    fireEvent.click((await screen.findAllByRole('button', { name: new RegExp(first.slice(0, 11)) }))[0]);
    await settled();
    expect(headings().find((h) => h.text === 'Policy').level).toBe(3);       // under the day
    expect(skips(headings())).toEqual([]);
  }, 60_000);

  it('Trip: tonight\'s booking has its terms under its name', async () => {
    const [key, plan] = Object.entries(demo.responses).find(([k]) => k.startsWith('GET /api/trip/plan'));
    const full = structuredClone(plan);
    const stop = full.days[0].stops[0];
    Object.assign(stop, { name: 'Dinner at Example', starts: 1200, booking: { ...stop.booking, status: 'booked' } });
    stop.reservation.policy = 'No refunds. '.repeat(20).trim();
    instead[key.slice(4).split('?')[0]] = full;
    await open('/trip');
    const tonight = headings().slice(headings().findIndex((h) => h.text === 'Dinner at Example'));
    expect(tonight.slice(0, 2)).toEqual([{ level: 3, text: 'Dinner at Example' }, { level: 4, text: 'Policy' }]);
    expect(skips(headings())).toEqual([]);
  }, 60_000);

  it.each([
    ['Career, when its record cannot be read', '/career', () => { failing = '/api/career/profile'; }, 'Career'],
    ['Trip, with no trip planned', '/trip', () => { instead['/api/trip/trips'] = { today: demo.today, current: null, pinned: false, trips: [] }; }, 'No trip planned'],
    ['Trip, when the trips cannot be read', '/trip', () => { failing = '/api/trip/trips'; }, 'The trips could not be read'],
  ])('%s: the page still has its h1', async (_, path, arrange, title) => {
    arrange();
    await open(path);
    expect(headings()[0]).toEqual({ level: 1, text: title });
    expect(skips(headings())).toEqual([]);
  }, 60_000);
});
