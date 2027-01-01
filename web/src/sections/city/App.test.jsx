/**
 * NYC Today, end to end in jsdom.
 *
 * The original page had no tests of any kind, so these are the first coverage
 * its interface has ever had. They exercise the parts that were previously only
 * verifiable by clicking: that a search reaches the right endpoint with the
 * right body, that the filters actually remove cards, and that the empty state
 * names the filter responsible rather than implying the scrapers broke.
 */

import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import CityApp from './App.jsx';

// The map wrapper is the one file that touches MapLibre (WebGL, which jsdom
// lacks): faked, so the map screen's own behavior is what is under test.
const mapEngine = vi.hoisted(() => ({ last: null, options: null }));
vi.mock('./components/mapEngine.js', () => ({
  createMap: (container, options) => {
    mapEngine.options = options;
    mapEngine.last = { setPins: vi.fn(), fit: vi.fn(), showMe: vi.fn(), destroy: vi.fn(), resize: vi.fn() };
    return mapEngine.last;
  },
}));

const BOROUGHS = {
  success: true,
  default: 'brooklyn',
  boroughs: [
    {
      key: 'brooklyn', label: 'Brooklyn', enabled: true,
      neighborhoods: [
        { key: 'williamsburg', label: 'Williamsburg', zips: ['11211', '11249'] },
        { key: 'greenpoint', label: 'Greenpoint', zips: ['11222'] },
      ],
    },
    // Returned by the server with enabled:false. It must not reach the picker —
    // searching a disabled borough returns nothing and looks like an outage.
    { key: 'queens', label: 'Queens', enabled: false, neighborhoods: [] },
  ],
};

const event = (title, over = {}) => ({
  // The server stamps this on every result; the browser never derives it.
  title, event_key: 'k-' + title,
  source: 'Luma', category: 'Music', price: '$20',
  venue: 'The Bell House', address: '149 7th St, Brooklyn, NY 11215',
  zip_code: '11222', neighborhood_keys: ['greenpoint'], time_of_day: 'Evening',
  indoor_outdoor: 'indoor', time: '8:00 PM', _event_date: '2026-09-12',
  description: 'A night out.', url: 'https://example.test/x', ...over,
});

const DEFAULT_EVENTS = [
  event('Fake Fruit'),
  event('Sunset Market', {
    source: 'Do NYC', category: 'Market', price: 'Free',
    indoor_outdoor: 'outdoor', time: '11:00 AM', time_of_day: 'Morning',
  }),
  event('Reddit thread', { source: 'Reddit', _event_date: '', time: '', price: '' }),
];

let searchBodies;
let sourcesBlock;
// The follows the stub server holds, and every follows call made.
let followState;
let followCalls;
let savedRows;
// Whether the server already has an answer for the day (what opening the tab
// asks for, `cached_only`), and how old it is.
let cachedAnswer;
let cachedExtra;

function stubApi(events = DEFAULT_EVENTS, sources = undefined, { cached = true, extra = {} } = {}) {
  searchBodies = [];
  sourcesBlock = sources;
  savedRows = [];
  followState = { follows: [], shows: [] };
  followCalls = [];
  cachedAnswer = cached;
  cachedExtra = extra;
  globalThis.fetch = vi.fn(async (url, options) => {
    const ok = (payload) => ({
      ok: true, status: 200, json: async () => payload,
    });
    if (String(url).endsWith('/api/city/boroughs')) return ok(BOROUGHS);
    if (String(url).endsWith('/api/city/events')) {
      const body = JSON.parse(options.body);
      searchBodies.push(body);
      if (body.cached_only && !cachedAnswer) {
        return ok({ success: true, data: { not_searched: true, events: [], neighborhood: 'Brooklyn, NY' } });
      }
      return ok({
        success: true,
        data: {
          neighborhood: 'Brooklyn, NY',
          summary: `Found ${events.length} events.`,
          events,
          sources: sourcesBlock,
          ...(body.cached_only ? { refreshing: false, ...cachedExtra } : {}),
        },
      });
    }
    if (String(url).endsWith('/api/city/digest')) return ok({ success: true });
    if (String(url).includes('/api/city/saved')) {
      if (options?.method === 'POST') {
        const body = JSON.parse(options.body);
        savedRows.push({ ...body, event_key: body.event_key });
        return ok({ success: true, event_key: body.event_key });
      }
      if (options?.method === 'DELETE') {
        const key = decodeURIComponent(String(url).split('/').pop());
        const before = savedRows.length;
        savedRows = savedRows.filter((r) => r.event_key !== key);
        return ok({ success: true, removed: before - savedRows.length });
      }
      return ok({ success: true, events: savedRows });
    }
    if (String(url).includes('/api/city/follows')) {
      const method = options?.method || 'GET';
      const body = options?.body ? JSON.parse(options.body) : null;
      followCalls.push([method, String(url).replace(/^.*\/api\/city/, ''), body]);
      if (String(url).endsWith('/follows/lidarr')) {
        return ok({ success: true, added: [91], said: 'Following 1 new artist from Lidarr (1 in its library)' });
      }
      if (method === 'POST' && String(url).endsWith('/follows')) {
        const made = { id: followState.follows.length + 10, kind: body.kind, name: body.name };
        followState = { ...followState, follows: [...followState.follows, made] };
        return ok({ success: true, follow: made, created: true });
      }
      if (method === 'DELETE') {
        const id = Number(String(url).split('/').pop());
        followState = { ...followState, follows: followState.follows.filter((f) => f.id !== id) };
        return ok({ success: true, removed: 1, undo: `tok-${id}` });
      }
      if (method === 'POST') return ok({ success: true, removed: 1 });
      return ok({ success: true, ...followState });
    }
    if (String(url).endsWith('/api/city/venues/locate')) {
      return ok({ success: true, pins: JSON.parse(options.body).venues.map(() => null), pending: 0 });
    }
    throw new Error(`unexpected fetch: ${url}`);
  });
}

// The page writes its filters into the address (urlState.js); each test starts at a plain /city.
beforeEach(() => { window.history.replaceState(null, '', '/'); stubApi(); });

/** The page asks for a saved answer on arrival (the stub has one), so "search" is just waiting for it. */
async function search() {
  // Every search waits out `SEARCH_SETTLE_MS` (250ms) before it is even sent,
  // and testing-library's default is one second — which leaves 750ms for a
  // mock fetch, a state update and a render. That is enough alone and not
  // always enough inside the full suite, where eighteen files each run their
  // own jsdom; this failed about one run in four and passed every time it was
  // run on its own. The debounce is behavior under test, the machine's speed
  // is not.
  await screen.findByRole('heading', { name: 'Brooklyn, NY' }, { timeout: 5000 });
}

/** Source chips live behind a disclosure — muting a scraper is occasional,
    not something to read past on every visit. */
async function openSources(user) {
  const toggle = screen.getAllByRole('button')
    .find((b) => b.className.includes('source-toggle'));
  if (toggle && toggle.getAttribute('aria-expanded') === 'false') await user.click(toggle);
}

/** A facet chip, found by its visible label. */
const chip = (label) => screen.getAllByRole('button')
  .find((b) => b.className.includes('chip') && b.textContent.includes(label));

describe('arriving at the page', () => {
  it('searches immediately rather than waiting for a button', async () => {
    // The old interface showed an invitation and a Find Events button. That is
    // an onboarding screen, and this app has one user who opens it to see what
    // is on today.
    render(<CityApp />);
    await search();
    expect(screen.getByText('Fake Fruit')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /find events/i })).toBeNull();
  });

  it('asks the server for the whole day, unfiltered', async () => {
    // Filtering is the browser's job. If the request carried the filters too,
    // a chip would be narrowing a set the server had already narrowed on other
    // terms, and turning it off could not restore what it hid.
    //
    // Asserted as absence, not as empty values. The request used to send
    // `categories: []`, four false booleans, `zip_codes: []` and
    // `time_of_day: []` — and the server read all seven out of the body,
    // passed them into `search_events_free`, and applied none of them. Sending
    // an ignored filter is how a request comes to look like it scopes a search
    // it does not scope, so the shape of the body is the thing worth pinning.
    render(<CityApp />);
    await search();
    expect(searchBodies).toHaveLength(1);
    expect(searchBodies[0]).toMatchObject({ borough: 'brooklyn', is_weekend: false });
    for (const dead of ['categories', 'free_only', 'paid_only', 'indoor_only',
                        'outdoor_only', 'zip_codes', 'time_of_day']) {
      expect(searchBodies[0]).not.toHaveProperty(dead);
    }
  });

  it('refetches when the day changes, and only then', async () => {
    const user = userEvent.setup();
    render(<CityApp />);
    await search();
    expect(searchBodies).toHaveLength(1);

    await user.click(chip('Music'));           // instant, no request
    expect(searchBodies).toHaveLength(1);

    await user.click(screen.getByRole('button', { name: 'Tomorrow' }));
    await waitFor(() => expect(searchBodies).toHaveLength(2));
  });
});

describe('stepping through days quickly', () => {
  it('fires one search for a burst of clicks, not one each', async () => {
    const user = userEvent.setup();
    render(<CityApp />);
    await search();
    expect(searchBodies).toHaveLength(1);

    const next = screen.getByRole('button', { name: 'Next day' });
    await user.click(next);
    await user.click(next);
    await user.click(next);

    // Three clicks, one intended day. Firing all three would spend three days
    // of every free tier to show the last one.
    await waitFor(() => expect(searchBodies).toHaveLength(2));
    expect(searchBodies[1].date).not.toEqual(searchBodies[0].date);
  });

  it('paints the day asked for last, not the reply that arrives last', async () => {
    // A search costs twelve upstream fetches and a model call, so an earlier
    // request finishing after a later one is ordinary rather than exotic.
    //
    // The timing has to be arranged deliberately, and two earlier attempts at
    // this test passed with the guard removed because they did not overlap the
    // requests at all. Waiting for the first reply before clicking means there
    // is nothing in flight to be raced; clicking inside the settle delay means
    // the first request is canceled and never sent. The click has to land
    // after the first request is away and before it comes back.
    //
    // So the first reply is held until the test lets it go (Nov 20). It was a
    // 900ms sleep, and on a busy machine the click landed after it: the stale
    // day drew and was replaced, and the test passed with no guard at all.
    const user = userEvent.setup({ advanceTimers: null, delay: null });
    let sent = 0;
    let releaseFirst;
    let staleRead = false;
    globalThis.fetch = vi.fn(async (url, options) => {
      const ok = (payload, read = () => {}) => ({ ok: true, status: 200, json: async () => { read(); return payload; } });
      if (String(url).endsWith('/api/city/boroughs')) return ok(BOROUGHS);
      JSON.parse(options.body);
      sent += 1;
      const first = sent === 1;
      if (first) await new Promise((r) => { releaseFirst = r; });
      return ok({
        success: true,
        data: {
          neighborhood: 'Brooklyn, NY',
          summary: 'x',
          events: [event(first ? 'STALE DAY' : 'CURRENT DAY')],
        },
      }, first ? () => { staleRead = true; } : undefined);
    });

    render(<CityApp />);
    // Past the settle delay, so the first request is away and still in flight.
    await waitFor(() => expect(sent).toBe(1));

    await user.click(screen.getByRole('button', { name: 'Next day' }));
    await screen.findByText('CURRENT DAY');

    // Now the slow first reply arrives, after the newer one, and is read.
    act(() => { releaseFirst(); });
    await waitFor(() => expect(staleRead).toBe(true));
    await act(async () => { await new Promise((r) => { setTimeout(r, 0); }); });
    expect(screen.queryByText('STALE DAY')).toBeNull();
    expect(screen.getByText('CURRENT DAY')).toBeTruthy();
  });
});

describe('the picked borough', () => {
  it('shows only that borough, and says which one', async () => {
    // Dec 8, 2026: with Manhattan picked, Brooklyn events stayed on the page
    // under a "Brooklyn, NY" heading. One harvest covers every enabled borough,
    // so the browser has to narrow it.
    const two = {
      ...BOROUGHS,
      boroughs: [...BOROUGHS.boroughs, {
        key: 'manhattan', label: 'Manhattan', enabled: true,
        neighborhoods: [{ key: 'chinatown', label: 'Chinatown', zips: ['10002'] }],
      }],
    };
    stubApi([
      event('IN BROOKLYN', { borough: 'Brooklyn' }),
      event('IN MANHATTAN', { borough: 'Manhattan', zip_code: '10002', neighborhood_keys: ['chinatown'] }),
      event('NO ADDRESS', { borough: '', address: '', zip_code: '', neighborhood_keys: [] }),
    ]);
    const base = globalThis.fetch;
    globalThis.fetch = vi.fn(async (url, options) => (
      String(url).endsWith('/api/city/boroughs')
        ? { ok: true, status: 200, json: async () => two }
        : base(url, options)));
    window.history.replaceState(null, '', '/?b=manhattan');
    render(<CityApp />);
    expect(await screen.findByText('IN MANHATTAN', {}, { timeout: 5000 })).toBeTruthy();
    expect(screen.getByText('NO ADDRESS')).toBeTruthy();
    expect(screen.queryByText('IN BROOKLYN')).toBeNull();
    expect(screen.getByRole('heading', { name: 'Manhattan, NY' })).toBeTruthy();
  });
});

describe('copy that names a place', () => {
  it('takes the borough from the registry rather than hardcoding one', async () => {
    // "Searching Brooklyn…" was written when Brooklyn was the only borough.
    // Enabling a second is one line in .env, and prose does not follow.
    stubApi(DEFAULT_EVENTS, undefined, { cached: false });
    render(<CityApp />);
    expect(await screen.findByText('Nothing searched yet for Brooklyn', {}, { timeout: 5000 })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Find events' }));
    expect(await screen.findByText(/Searching Brooklyn/)).toBeTruthy();
  });

  it('shows something immediately rather than a blank page', async () => {
    // status used to start 'idle', which rendered nothing while the settle
    // delay ran — a blank flash on every arrival.
    render(<CityApp />);
    expect(screen.getByRole('heading', { name: 'Checking for saved results…' })).toBeTruthy();
  });

  it('names no place until it knows one', () => {
    // Rather than a fallback that gets replaced: "Searching the city…"
    // followed by "Searching Brooklyn…" reads as the app changing its mind.
    render(<CityApp />);
    expect(screen.queryByText(/Brooklyn/)).toBeNull();
  });
});

describe('opening the tab asks no source (2026-11-06)', () => {
  it('asks only for an answer already saved, and shows it', async () => {
    render(<CityApp />);
    await search();
    expect(searchBodies).toHaveLength(1);
    expect(searchBodies[0].cached_only).toBe(true);
  });

  it('with nothing saved, waits for Find events', async () => {
    stubApi(DEFAULT_EVENTS, undefined, { cached: false });
    render(<CityApp />);
    const find = await screen.findByRole('button', { name: 'Find events' }, { timeout: 5000 });
    expect(searchBodies.every((b) => b.cached_only)).toBe(true);
    fireEvent.click(find);
    await search();
    expect(searchBodies.at(-1).cached_only).toBeUndefined();
    expect(searchBodies.at(-1).refresh).toBeUndefined();
  });

  it('a saved answer hours old offers Refresh, which asks every source again', async () => {
    stubApi(DEFAULT_EVENTS, undefined, { extra: { stale_seconds: 7200 } });
    render(<CityApp />);
    await search();
    expect(screen.getByText(/2 hr old/)).toBeTruthy();
    expect(screen.queryByText(/refreshing/)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Refresh' }));
    await waitFor(() => expect(searchBodies.at(-1).refresh).toBe(true));
  });
});

describe('coming back to a tab left open (2026-12-28)', () => {
  const back = () => act(() => { document.dispatchEvent(new Event('visibilitychange')); });
  const asked = () => searchBodies.map((b) => [b.date, Boolean(b.cached_only)]);
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date(2026, 8, 12, 21, 0));
  });
  afterEach(() => { vi.useRealTimers(); });

  it('moves from yesterday to today, asking only for a saved answer', async () => {
    render(<CityApp />);
    await search();
    vi.setSystemTime(new Date(2026, 8, 13, 8, 0));
    back();
    await waitFor(() => expect(asked()).toEqual([['2026-09-12', true], ['2026-09-13', true]]));
    expect(screen.getByRole('button', { name: 'Today' })).toHaveClass('on');
  });

  it('stays put the same evening, and on a day chosen that is still ahead', async () => {
    const user = userEvent.setup();
    render(<CityApp />);
    await search();
    back();
    await user.click(screen.getByRole('button', { name: 'Next day' }));
    await user.click(screen.getByRole('button', { name: 'Next day' }));
    await waitFor(() => expect(asked()).toEqual([['2026-09-12', true], ['2026-09-14', true]]));
    vi.setSystemTime(new Date(2026, 8, 13, 8, 0));
    back();
    await new Promise((done) => { setTimeout(done, 400); });      // past the settle delay
    expect(asked()).toHaveLength(2);
  });

  it('leaves a past day alone when it was already past when chosen', async () => {
    const user = userEvent.setup();
    render(<CityApp />);
    await search();
    await user.click(screen.getByRole('button', { name: 'Previous day' }));
    await waitFor(() => expect(asked()).toHaveLength(2));
    vi.setSystemTime(new Date(2026, 8, 13, 8, 0));
    back();
    await new Promise((done) => { setTimeout(done, 400); });
    expect(asked().map(([d]) => d)).toEqual(['2026-09-12', '2026-09-11']);
  });
});

describe('the borough registry', () => {
  it('offers only the boroughs the server has enabled', async () => {
    render(<CityApp />);
    await search();
    // One enabled borough, so no picker at all — a single-option control is a
    // label pretending to be a choice.
    expect(screen.queryByRole('button', { name: 'Queens' })).toBeNull();
  });

  it('offers a chip per neighborhood the search found something in, and none for the rest', async () => {
    render(<CityApp />);
    await search();
    expect(chip('Greenpoint')).toBeTruthy();
    expect(chip('Williamsburg')).toBeUndefined();
  });
});

describe('facet counts', () => {
  it('shows how many events each option would leave', async () => {
    render(<CityApp />);
    await search();
    // Two Music events and one Market in the default set.
    expect(chip('Music').textContent).toMatch(/2/);
    expect(chip('Markets').textContent).toMatch(/1/);
  });

  it('grays out an option that would return nothing', async () => {
    render(<CityApp />);
    await search();
    expect(chip('Comedy').className).toContain('out');
    expect(chip('Comedy').disabled).toBe(true);
  });

  it('narrows the other counts once one is picked, without a request', async () => {
    const user = userEvent.setup();
    render(<CityApp />);
    await search();

    await user.click(chip('Morning'));
    // Only the Market event is in the morning, so Music drops to zero.
    await waitFor(() => expect(chip('Markets').textContent).toMatch(/1/));
    expect(chip('Music').className).toContain('out');
    expect(searchBodies).toHaveLength(1);
  });

  it('keeps a picked option clickable so it can be unpicked', async () => {
    const user = userEvent.setup();
    render(<CityApp />);
    await search();

    await user.click(chip('Morning'));
    const morning = chip('Morning');
    expect(morning.disabled).toBe(false);
    await user.click(morning);
    await waitFor(() => expect(screen.getByText('Fake Fruit')).toBeTruthy());
  });
});

describe('searching', () => {

  it('renders a card per event with its source attributed', async () => {
    render(<CityApp />);
    await waitFor(() => expect(globalThis.fetch).toHaveBeenCalled());
    await search();

    expect(screen.getByText('Fake Fruit')).toBeTruthy();
    expect(screen.getByText('Sunset Market')).toBeTruthy();
    expect(screen.getByText('via Luma')).toBeTruthy();
  });

  it('shows the server error instead of an empty page', async () => {
    globalThis.fetch = vi.fn(async (url) => ({
      ok: true,
      status: 200,
      json: async () => (String(url).endsWith('/boroughs')
        ? BOROUGHS
        : { success: false, error: 'Upstream is having a moment' }),
    }));
    render(<CityApp />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Upstream is having a moment');
  });

  it('offers Try again when looking for a saved answer fails, and still asks no source', async () => {
    stubApi();
    const working = globalThis.fetch;
    let down = true;
    globalThis.fetch = vi.fn((url, options) => (down && String(url).endsWith('/api/city/events')
      ? Promise.reject(new Error('No signal')) : working(url, options)));
    render(<CityApp />);
    await screen.findByRole('alert');
    down = false;
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('Fake Fruit')).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull();
    // The owner, Nov 6: this screen searches only when told to.
    expect(searchBodies).toHaveLength(1);
    expect(searchBodies[0].cached_only).toBe(true);
  });

  it('Try again after a failed search searches again', async () => {
    stubApi(DEFAULT_EVENTS, undefined, { cached: false });
    const working = globalThis.fetch;
    let down = false;
    globalThis.fetch = vi.fn((url, options) => (down && String(url).endsWith('/api/city/events')
      ? Promise.reject(new Error('No signal')) : working(url, options)));
    render(<CityApp />);
    const find = await screen.findByRole('button', { name: 'Find events' });
    down = true;
    await userEvent.click(find);
    await screen.findByRole('alert');
    down = false;
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('Fake Fruit')).toBeTruthy();
    expect(searchBodies.at(-1).cached_only).toBeUndefined();
    expect(searchBodies.at(-1).refresh).toBeUndefined();
  });
});

describe('filtering a result set', () => {
  it('sorting by time puts an undated event last', async () => {
    // The bug this encodes: an empty `_event_date` sorts before every real one,
    // so a reddit thread outranked the morning market until cmpWhen was fixed.
    const user = userEvent.setup();
    render(<CityApp />);
    await waitFor(() => expect(globalThis.fetch).toHaveBeenCalled());
    await search();

    await user.click(screen.getByRole('button', { name: 'Time' }));
    const titles = screen.getAllByRole('heading', { level: 4 }).map((h) => h.textContent);
    expect(titles).toEqual(['Sunset Market', 'Fake Fruit', 'Reddit thread']);
  });

  it('muting a source hides its events and updates the count', async () => {
    const user = userEvent.setup();
    render(<CityApp />);
    await waitFor(() => expect(globalThis.fetch).toHaveBeenCalled());
    await search();

    expect(screen.getByText('3 events')).toBeTruthy();
    await openSources(user);
    await user.click(screen.getByRole('button', { name: /Luma 1/ }));
    expect(screen.getByText('2 of 3')).toBeTruthy();
    expect(screen.queryByText('Fake Fruit')).toBeNull();
  });

  it('a new search clears the source chips from the previous one', async () => {
    // Otherwise a source muted for last night's results is silently hidden from
    // tonight's, and the reader never muted it for this search.
    const user = userEvent.setup();
    render(<CityApp />);
    await search();

    await openSources(user);
    await user.click(screen.getByRole('button', { name: /Luma 1/ }));
    expect(screen.getByText('2 of 3')).toBeTruthy();

    // Changing the day is what starts a new search now.
    await user.click(screen.getByRole('button', { name: 'Tomorrow' }));
    await waitFor(() => expect(screen.getByText('3 events')).toBeTruthy());
  });
});

describe('the empty result state', () => {
  it('cannot be reached by the facet chips at all', async () => {
    // Worth stating as a property rather than a hope. Every chip carries its
    // own count and a zero-count chip is disabled, so no combination of them
    // can empty the page — the state the old interface made easy to fall into,
    // and which then read as a broken scraper, is now unreachable by clicking.
    const user = userEvent.setup();
    render(<CityApp />);
    await search();

    const chips = screen.getAllByRole('button').filter((b) => b.className.includes('chip'));
    for (const c of chips) {
      if (c.className.includes('out')) expect(c.disabled).toBe(true);
    }

    // Pick every enabled chip in turn; the page still shows something.
    for (const c of chips.filter((b) => !b.disabled).slice(0, 3)) await user.click(c);
    expect(screen.queryByText(/none match your filters/i)).toBeNull();
  });

  it('still names the source responsible when muting empties the page', async () => {
    // Source chips are the one control that can reach zero, because muting is
    // about trusting a scraper rather than narrowing a search — so it has no
    // count to disable it with.
    const user = userEvent.setup();
    render(<CityApp />);
    await search();

    await openSources(user);
    for (const name of [/Luma 1/, /Do NYC 1/, /Reddit 1/]) {
      await user.click(screen.getByRole('button', { name }));
    }

    expect(await screen.findByText(/none match your filters/i)).toBeTruthy();
    expect(screen.getAllByText(/3 sources hidden/).length).toBeGreaterThan(0);
  });

  it('says so plainly when the search itself found nothing', async () => {
    stubApi([]);
    render(<CityApp />);
    await waitFor(() => expect(globalThis.fetch).toHaveBeenCalled());
    await search();

    expect(screen.getByText(/no events found for this date/i)).toBeTruthy();
    expect(screen.queryByText(/none match your filters/i)).toBeNull();
  });
});

describe('the results header', () => {
  it('keeps the source chips out of the way until asked for', async () => {
    // Muting a scraper is something you do when one misbehaves, not something
    // to read past on every visit. Eleven chips sat between the filters and
    // the first event.
    render(<CityApp />);
    await search();
    expect(screen.queryByRole('button', { name: /Luma 1/ })).toBeNull();
    expect(screen.getByRole('button', { name: /3 sources/ })).toBeTruthy();
  });

  it('says how many are hidden rather than only how many exist', async () => {
    // A short count with no reason attached reads as a bad day.
    const user = userEvent.setup();
    render(<CityApp />);
    await search();
    await openSources(user);
    await user.click(screen.getByRole('button', { name: /Luma 1/ }));
    expect(screen.getByRole('button', { name: /1 source hidden/ })).toBeTruthy();
  });
});

describe('grouping the day', () => {
  it('splits the results into the parts of a day, in order', async () => {
    // A hundred cards in one grid is a list you scroll past. The question
    // being asked of it is almost always "what is on when I am free".
    render(<CityApp />);
    await search();
    const bands = screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent);
    // The default set has a morning market and two evening events.
    expect(bands[0]).toMatch(/Morning/);
    expect(bands.some((b) => /Evening/.test(b))).toBe(true);
  });

  it('shows a count on each band', async () => {
    render(<CityApp />);
    await search();
    const morning = screen.getAllByRole('heading', { level: 3 })
      .find((h) => /Morning/.test(h.textContent));
    expect(morning.textContent).toMatch(/1/);
  });

  it('does not render a band with nothing in it', async () => {
    render(<CityApp />);
    await search();
    const bands = screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent);
    expect(bands.some((b) => /Afternoon/.test(b))).toBe(false);
  });
});

describe('the card', () => {
  it('offers a calendar download only for a dated event', async () => {
    render(<CityApp />);
    await waitFor(() => expect(globalThis.fetch).toHaveBeenCalled());
    await search();

    const dated = screen.getByText('Fake Fruit').closest('article');
    expect(within(dated).getByRole('button', { name: /add/i })).toBeTruthy();

    const undated = screen.getByText('Reddit thread').closest('article');
    expect(within(undated).queryByRole('button', { name: /add/i })).toBeNull();
  });

  it('falls back to a search link when an event has no url', async () => {
    stubApi([event('No Link Show', { url: '' })]);
    render(<CityApp />);
    await waitFor(() => expect(globalThis.fetch).toHaveBeenCalled());
    await search();

    const link = screen.getByRole('link', { name: /search/i });
    expect(link.getAttribute('href')).toContain('google.com/search');
    expect(link.getAttribute('href')).toContain('No%20Link%20Show');
  });

  it('marks a sold-out event on the card itself', async () => {
    stubApi([event('Gone', { tickets_sold_out: true })]);
    render(<CityApp />);
    await waitFor(() => expect(globalThis.fetch).toHaveBeenCalled());
    await search();

    expect(screen.getByText('Gone').closest('article').className).toContain('sold-out');
    expect(screen.getByText(/sold out/i)).toBeTruthy();
  });

  it('says cancelled and moved as themselves, not as sold out', async () => {
    stubApi([
      event('Called Off', { event_status: 'cancelled', tickets_sold_out: false }),
      event('Next Month', { event_status: 'moved', tickets_sold_out: false }),
    ]);
    render(<CityApp />);
    await waitFor(() => expect(globalThis.fetch).toHaveBeenCalled());
    await search();

    const off = screen.getByText('Called Off').closest('article');
    expect(within(off).getByText('Cancelled')).toBeTruthy();
    expect(off.className).toContain('sold-out');
    const moved = screen.getByText('Next Month').closest('article');
    expect(within(moved).getByText('Moved')).toBeTruthy();
    expect(moved.className).not.toContain('sold-out');
    expect(screen.queryByText(/sold out/i)).toBeNull();
  });
});

describe('adding one event to a calendar', () => {
  /**
   * The button used to build the .ics here, wrap it in a Blob, mint an object
   * URL and click a synthetic `<a download>`. Desktop only, effectively: iOS
   * Safari does not reliably honor `download` on a blob: URL, so the tap
   * showed "Added to your downloads" and often produced neither a file nor a
   * calendar entry. The phone browser is a first-class target here.
   *
   * It submits a real form now, because a navigation is the only way the
   * browser applies `Content-Disposition` itself — which is what makes iOS
   * offer to open a text/calendar response in Calendar. `fetch` would hand back
   * bytes and land straight back on the blob problem.
   *
   * So what these assert is the shape of the submission, not the file: the file
   * is the server's, and is pinned in apps/city/tests/test_event_ics.py.
   */
  function captureSubmit() {
    const submitted = [];
    const realSubmit = globalThis.HTMLFormElement.prototype.submit;
    globalThis.HTMLFormElement.prototype.submit = function () {
      submitted.push({
        method: this.method,
        action: this.getAttribute('action'),
        target: this.target,
        fields: Object.fromEntries(
          [...this.querySelectorAll('input')].map((i) => [i.name, i.value]),
        ),
      });
    };
    return { submitted, restore: () => { globalThis.HTMLFormElement.prototype.submit = realSubmit; } };
  }

  async function clickAdd(user, cardTitle) {
    // `closest('article')` and nothing else. An earlier version fell back to
    // "the first Add button on the page" when it could not find the card, and
    // that is not a fallback — results are grouped by time band, so the first
    // button belongs to the morning, and two of these tests passed against the
    // wrong event without noticing.
    const card = screen.getByText(cardTitle).closest('article.event-card');
    expect(card, `no event card for ${cardTitle}`).toBeTruthy();
    await user.click(within(card).getByRole('button', { name: /add/i }));
  }

  it('posts the event to the server rather than building a file here', async () => {
    const user = userEvent.setup();
    const { submitted, restore } = captureSubmit();
    try {
      render(<CityApp />);
      await search();
      await clickAdd(user, 'Fake Fruit');

      expect(submitted).toHaveLength(1);
      expect(submitted[0].method).toBe('post');
      expect(submitted[0].action).toBe('/api/city/event.ics');
    } finally {
      restore();
    }
  });

  it('opens in a new tab so the app is not navigated away from', async () => {
    const user = userEvent.setup();
    const { submitted, restore } = captureSubmit();
    try {
      render(<CityApp />);
      await search();
      await clickAdd(user, 'Fake Fruit');
      expect(submitted[0].target).toBe('_blank');
    } finally {
      restore();
    }
  });

  it('sends every field the calendar entry is built from', async () => {
    const user = userEvent.setup();
    const { submitted, restore } = captureSubmit();
    try {
      render(<CityApp />);
      await search();
      await clickAdd(user, 'Fake Fruit');
      expect(submitted[0].fields).toMatchObject({
        title: 'Fake Fruit',
        date: '2026-09-12',
        time: '8:00 PM',
        venue: 'The Bell House',
        address: '149 7th St, Brooklyn, NY 11215',
        url: 'https://example.test/x',
        source: 'Luma',
      });
    } finally {
      restore();
    }
  });

  it('leaves no form behind in the document', async () => {
    const user = userEvent.setup();
    const { restore } = captureSubmit();
    try {
      render(<CityApp />);
      await search();
      await clickAdd(user, 'Fake Fruit');
      expect(document.querySelectorAll('form[action*="event.ics"]')).toHaveLength(0);
    } finally {
      restore();
    }
  });
});

describe('a source that came back with nothing', () => {
  /**
   * The chips came from the events, so a scraper returning zero simply had no
   * chip — indistinguishable from a quiet day. That is how Reddit stayed
   * blocked for three days with this screen looking entirely normal.
   */
  const SILENT = {
    counts: { Luma: 2, 'Do NYC': 1, Reddit: 1, Dice: 0, Eventbrite: 0 },
    unconfigured: ['Ticketmaster'],
  };

  it('says how many of the sources answered', async () => {
    stubApi(DEFAULT_EVENTS, SILENT);
    render(<CityApp />);
    await search();
    expect(screen.getByRole('button', { name: /3 of 5 sources answered/i })).toBeTruthy();
  });

  it('shows the silent ones as chips rather than leaving them out', async () => {
    const user = userEvent.setup();
    stubApi(DEFAULT_EVENTS, SILENT);
    render(<CityApp />);
    await search();
    await openSources(user);
    expect(screen.getByTitle(/Dice returned nothing/i)).toBeTruthy();
    expect(screen.getByTitle(/Eventbrite returned nothing/i)).toBeTruthy();
  });

  it('does not let you mute a source that has nothing to mute', async () => {
    const user = userEvent.setup();
    stubApi(DEFAULT_EVENTS, SILENT);
    render(<CityApp />);
    await search();
    await openSources(user);
    expect(screen.getByTitle(/Dice returned nothing/i).disabled).toBe(true);
  });

  it('marks a source nobody configured as not asked, not as failed', async () => {
    const user = userEvent.setup();
    stubApi(DEFAULT_EVENTS, SILENT);
    render(<CityApp />);
    await search();
    await openSources(user);
    const chip = screen.getByTitle(/Ticketmaster needs a key/i);
    expect(chip.className).toContain('unconfigured');
    expect(chip.className).not.toContain('silent');
  });

  it('says nothing unusual when every source answered', async () => {
    stubApi(DEFAULT_EVENTS, {
      counts: { Luma: 2, 'Do NYC': 1, Reddit: 1 }, unconfigured: [],
    });
    render(<CityApp />);
    await search();
    expect(screen.getByRole('button', { name: /^3 sources/i })).toBeTruthy();
    expect(screen.queryByText(/answered/i)).toBeNull();
  });
});

describe('a search that no source answered', () => {
  const NOBODY = { counts: { Luma: 0, 'Do NYC': 0, Dice: 0 }, unconfigured: ['Ticketmaster'] };

  it('says so, rather than that there are no events, and Try again asks every source', async () => {
    const user = userEvent.setup();
    stubApi([], NOBODY);
    render(<CityApp />);
    const said = await screen.findByText(/None of the 3 sources answered/);
    expect(screen.queryByText(/No events found/)).toBeNull();
    stubApi(DEFAULT_EVENTS, { counts: { Luma: 2, 'Do NYC': 1, Dice: 0 } });
    await user.click(within(said.closest('[role="alert"]')).getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('Fake Fruit')).toBeTruthy();
    expect(searchBodies.at(-1)).toMatchObject({ refresh: true });
    expect(screen.queryByText(/sources answered,/)).toBeNull();
  });

  it('is not blamed on a filter that is still on', async () => {
    stubApi([], NOBODY);
    window.history.replaceState(null, '', '/city?free=1');
    try {
      render(<CityApp />);
      expect(await screen.findByText(/None of the 3 sources answered/)).toBeTruthy();
      expect(screen.queryByText(/none match your filters/)).toBeNull();
    } finally {
      window.history.replaceState(null, '', '/');
    }
  });

  it('is not claimed of a day the sources did answer, with nothing in this borough', async () => {
    stubApi([], { counts: { Luma: 4, 'Do NYC': 0 }, unconfigured: [] });
    render(<CityApp />);
    expect(await screen.findByText(/No events found for this date/)).toBeTruthy();
    expect(screen.queryByText(/sources answered,/)).toBeNull();
  });
});

describe('an empty neighborhood', () => {
  /**
   * "I have a free afternoon and I don't want to drive to a different
   * neighborhood" is the question this app is being asked. The honest answer
   * is sometimes "nothing here" — but an empty Greenpoint reads as a broken
   * scraper unless the page can say Williamsburg has some. It already knows:
   * `facetCounts` lifts the neighborhood filter to count each chip, so the
   * numbers existed and were only never shown at the moment they answer
   * something.
   *
   * Note how the empty state is reached. A neighborhood with no events has a
   * *disabled* chip, so you cannot select your way into an empty Greenpoint —
   * you arrive by stacking filters, which is exactly the case where the reason
   * is hardest to see. Writing the first version of this test the naive way
   * clicked a disabled chip and asserted against a page that had not changed.
   */
  const SPREAD = [
    event('Greenpoint Gig', { neighborhood_keys: ['greenpoint'], zip_code: '11222', price: '$20' }),
    event('Loft Show', { neighborhood_keys: ['williamsburg'], zip_code: '11211', price: 'Free' }),
    event('Warehouse', { neighborhood_keys: ['williamsburg'], zip_code: '11211', price: 'Free' }),
  ];

  /**
   * Reaching an empty page is harder than it looks, and the reason is a good
   * property of the interface: a chip whose count is zero is *disabled*, so you
   * cannot stack facets into nothing. The first two versions of this test tried
   * and silently asserted against a page that had not changed.
   *
   * The text query is the honest route — it is deliberately never lifted when
   * counting facets, so it can empty a neighborhood the chips say has events.
   * (A day change does it too: the selection survives, and tomorrow may have
   * nothing there.)
   */
  it('keeps a neighborhood chip in place, disabled, when other filters empty it', async () => {
    // Hiding it instead (Wave 3's first cut) reflowed the Where row on every tap of
    // another filter, and moved everything under it.
    const user = userEvent.setup();
    stubApi(SPREAD);
    render(<CityApp />);
    await search();
    expect(chip('Greenpoint').disabled).toBe(false);
    await user.type(screen.getByRole('searchbox'), 'loft');
    expect(chip('Greenpoint')).toBeTruthy();
    expect(chip('Greenpoint').disabled).toBe(true);
    expect(chip('Williamsburg').disabled).toBe(false);
  });

  async function emptyOutGreenpoint(user) {
    await user.click(chip('Greenpoint'));
    await user.type(screen.getByRole('searchbox'), 'loft');
  }

  it('offers the neighborhoods that do have something', async () => {
    const user = userEvent.setup();
    stubApi(SPREAD);
    render(<CityApp />);
    await search();
    await emptyOutGreenpoint(user);

    const nearby = screen.getByText(/nearby tonight/i).closest('.empty-elsewhere');
    expect(within(nearby).getByRole('button', { name: /williamsburg/i })).toBeTruthy();
  });

  it('counts what you would actually get there', async () => {
    const user = userEvent.setup();
    stubApi(SPREAD);
    render(<CityApp />);
    await search();
    await emptyOutGreenpoint(user);

    const nearby = screen.getByText(/nearby tonight/i).closest('.empty-elsewhere');
    // One Williamsburg event matches "loft", and the query stays on when you
    // move — so the count has to respect it, or it promises a number that
    // changes the moment you tap.
    expect(within(nearby).getByRole('button', { name: /williamsburg/i }).textContent)
      .toMatch(/\b1\b/);
  });

  it('switches to one when you tap it', async () => {
    const user = userEvent.setup();
    stubApi(SPREAD);
    render(<CityApp />);
    await search();
    await emptyOutGreenpoint(user);

    const nearby = screen.getByText(/nearby tonight/i).closest('.empty-elsewhere');
    await user.click(within(nearby).getByRole('button', { name: /williamsburg/i }));
    expect(screen.getByText('Loft Show')).toBeTruthy();
    expect(screen.queryByText(/nearby tonight/i)).toBeNull();
  });

  it('does not offer the neighborhood already chosen', async () => {
    const user = userEvent.setup();
    stubApi(SPREAD);
    render(<CityApp />);
    await search();
    await emptyOutGreenpoint(user);

    const nearby = screen.getByText(/nearby tonight/i).closest('.empty-elsewhere');
    expect(within(nearby).queryByRole('button', { name: /greenpoint/i })).toBeNull();
  });

  it('stays quiet when the emptiness is not about geography', async () => {
    // No neighborhood chosen and nothing found: "try another day" is the right
    // answer, and a list of equally empty neighborhoods is noise.
    stubApi([]);
    render(<CityApp />);
    await search();
    expect(screen.queryByText(/nearby tonight/i)).toBeNull();
  });
});

describe('an answer served from cache while a fresh one is fetched', () => {
  /**
   * A full harvest is twelve sources over the network and the cache holds for
   * fifteen minutes, so before this every visit outside that window paid the
   * whole wait — which is most visits, because nobody opens this app four times
   * an hour.
   *
   * The age is shown rather than hidden. A listing quietly a few minutes old is
   * fine; a listing quietly a few hours old is not, and the only way to tell
   * them apart is to be told which one you are looking at.
   */
  function stubWithAge(stale_seconds) {
    globalThis.fetch = vi.fn(async (url) => {
      const ok = (payload) => ({ ok: true, status: 200, json: async () => payload });
      if (String(url).endsWith('/api/city/boroughs')) return ok(BOROUGHS);
      if (String(url).endsWith('/api/city/events')) {
        return ok({
          success: true,
          data: {
            neighborhood: 'Brooklyn, NY', summary: 'x',
            events: DEFAULT_EVENTS, stale_seconds,
          },
        });
      }
      throw new Error(`unexpected fetch: ${url}`);
    });
  }

  it('says how old it is, in minutes', async () => {
    stubWithAge(1080);
    render(<CityApp />);
    await search();
    expect(screen.getByText(/18 min old/)).toBeTruthy();
  });

  it('switches to hours once minutes stop being useful', async () => {
    stubWithAge(7200);
    render(<CityApp />);
    await search();
    expect(screen.getByText(/2 hr old/)).toBeTruthy();
  });

  it('says nothing at all when the answer is fresh', async () => {
    stubWithAge(undefined);
    render(<CityApp />);
    await search();
    expect(screen.queryByText(/old/)).toBeNull();
  });
});

describe('keeping one event', () => {
  /**
   * Everything else this app persists is a whole day — a digest is forty events
   * and a sentence. "I want to go to this one thing on Thursday" had nowhere to
   * live, so the choice was save the entire list or lose it.
   *
   * The key is never derived here. The server stamps `event_key` on search
   * results and on saved rows, because a second implementation of that hash in
   * JavaScript would fail by silently never matching — which looks exactly like
   * "saving is broken" and is much harder to see than an error.
   */
  const starFor = (title) =>
    within(screen.getByText(title).closest('article.event-card'))
      .getByRole('button', { name: /save|remove/i });

  it('stars an event and shows it in the saved list', async () => {
    const user = userEvent.setup();
    render(<CityApp />);
    await search();
    await user.click(starFor('Fake Fruit'));

    await screen.findByRole('button', { name: /1 saved/i });
  });

  it('flips the star immediately rather than after the round trip', async () => {
    // A tap that does nothing for 300ms reads as a tap that missed.
    const user = userEvent.setup();
    render(<CityApp />);
    await search();
    const star = starFor('Fake Fruit');
    expect(star.getAttribute('aria-pressed')).toBe('false');
    await user.click(star);
    expect(starFor('Fake Fruit').getAttribute('aria-pressed')).toBe('true');
  });

  it('puts the star back if the server refuses', async () => {
    // The only honest way to be optimistic.
    const user = userEvent.setup();
    render(<CityApp />);
    await search();

    const realFetch = globalThis.fetch;
    globalThis.fetch = vi.fn(async (url, options) => {
      if (String(url).includes('/api/city/saved') && options?.method === 'POST') {
        return { ok: false, status: 503, json: async () => ({ error: 'Saving is unavailable right now.' }) };
      }
      return realFetch(url, options);
    });

    await user.click(starFor('Fake Fruit'));
    await screen.findByText(/unavailable/i);
    expect(starFor('Fake Fruit').getAttribute('aria-pressed')).toBe('false');
  });

  it('unstars from the saved list', async () => {
    const user = userEvent.setup();
    render(<CityApp />);
    await search();
    await user.click(starFor('Fake Fruit'));
    await user.click(await screen.findByRole('button', { name: /1 saved/i }));

    const list = document.querySelector('.saved-list');
    await user.click(within(list).getByRole('button', { name: /remove/i }));
    await waitFor(() =>
      expect(screen.queryByRole('button', { name: /saved/i })).toBeNull());
  });

  it('removing one says so with Undo, which keeps it again as it was, results or not', async () => {
    const user = userEvent.setup();
    stubApi([]);                                       // not among the results: no star to tap again
    savedRows = [event('Called Off', { event_status: 'cancelled', saved_id: 4 })];
    render(<CityApp />);
    await user.click(await screen.findByRole('button', { name: /1 saved/i }));
    await user.click(screen.getByRole('button', { name: 'Remove Called Off from saved' }));
    await waitFor(() => expect(savedRows).toHaveLength(0));

    await user.click(await screen.findByRole('button', { name: 'Undo' }));
    await screen.findByRole('button', { name: /1 saved/i });
    expect(savedRows[0]).toMatchObject({ title: 'Called Off', event_status: 'cancelled', _event_date: '2026-09-12' });
  });

  it('a later message does not carry the Undo of an earlier one', async () => {
    const user = userEvent.setup();
    render(<CityApp />);
    await search();
    await user.click(starFor('Fake Fruit'));
    await screen.findByRole('button', { name: /1 saved/i });
    await user.click(starFor('Fake Fruit'));
    await screen.findByRole('button', { name: 'Undo' });
    await user.click(screen.getByRole('button', { name: /save digest/i }));
    await screen.findByText('Digest saved');
    expect(screen.queryByRole('button', { name: 'Undo' })).toBeNull();
  });

  it('offers no star on an event with no date', async () => {
    // A reddit post carries none, and there is nothing to file it under.
    render(<CityApp />);
    await search();
    const card = screen.getByText('Reddit thread').closest('article.event-card');
    expect(within(card).queryByRole('button', { name: /save/i })).toBeNull();
  });

  it('says a saved event is cancelled, moved or sold out, in words', async () => {
    const user = userEvent.setup();
    stubApi([
      event('Called Off', { event_status: 'cancelled' }),
      event('Next Month', { event_status: 'moved' }),
      event('Gone', { tickets_sold_out: true }),
      event('Fake Fruit'),
    ]);
    render(<CityApp />);
    await search();
    for (const title of ['Called Off', 'Next Month', 'Gone', 'Fake Fruit']) {
      await user.click(starFor(title));
    }
    await user.click(await screen.findByRole('button', { name: /4 saved/i }));

    const list = document.querySelector('.saved-list');
    const row = (title) => within(list).getByText(title).closest('li');
    expect(within(row('Called Off')).getByText('Cancelled')).toBeTruthy();
    expect(within(row('Next Month')).getByText('Moved')).toBeTruthy();
    expect(within(row('Gone')).getByText('Sold out')).toBeTruthy();
    expect(row('Fake Fruit').querySelector('.saved-status')).toBeNull();
  });

  it('says nothing about saving when nothing is saved', async () => {
    render(<CityApp />);
    await search();
    expect(screen.queryByRole('button', { name: /saved/i })).toBeNull();
  });
});


describe('follows', () => {
  // Opening the list writes `?following=1`; each test starts from a bare address.
  beforeEach(() => window.history.replaceState(null, '', '/'));
  const toastSays = async (text) => waitFor(() => expect(
    screen.getAllByRole('status').some((el) => el.textContent.includes(text))).toBe(true));
  it('follows an act from a card, says so with Undo, and lists it', async () => {
    stubApi([event('Caribou: Honey Tour', { venue: 'Brooklyn Steel', lineup: ['Jayda G'] })]);
    const user = userEvent.setup();
    render(<CityApp />);
    await search();
    await user.click(screen.getByRole('button', { name: /^Follow the artist or venue of Caribou/ }));
    const sheet = await screen.findByRole('dialog');
    // The tour name is not offered as an act; the headline and the line-up are, and the venue.
    expect(within(sheet).getByRole('button', { name: /Caribou/ })).toBeInTheDocument();
    expect(within(sheet).queryByRole('button', { name: /Honey Tour/ })).toBeNull();
    expect(within(sheet).getByRole('button', { name: /Jayda G/ })).toBeInTheDocument();
    await user.click(within(sheet).getByRole('button', { name: /Caribou/ }));
    const post = followCalls.find(([m, path]) => m === 'POST' && path === '/follows');
    expect(post[2]).toMatchObject({ kind: 'artist', name: 'Caribou', event: { title: 'Caribou: Honey Tour' } });
    await toastSays('Following Caribou');
    await waitFor(() => expect(within(sheet).getByRole('button', { name: /Caribou/ })).toHaveAttribute('aria-pressed', 'true'));
    await user.click(within(sheet).getByRole('button', { name: /Brooklyn Steel/ }));
    await waitFor(() => expect(followCalls.filter(([m]) => m === 'POST')).toHaveLength(2));
    expect(followCalls.filter(([m]) => m === 'POST')[1][2]).toMatchObject({ kind: 'venue', name: 'Brooklyn Steel' });
  });

  it('shows who you follow and what is new, and unfollows with Undo', async () => {
    stubApi();
    followState = {
      follows: [{ id: 3, kind: 'artist', name: 'Caribou' }],
      shows: [{ id: 7, follow_id: 3, title: 'Caribou', venue: 'Kings Theatre', event_date: '2027-04-02', new: true }],
    };
    const user = userEvent.setup();
    render(<CityApp />);
    const toggle = await screen.findByRole('button', { name: /Following 1 · 1 new/ });
    await user.click(toggle);
    expect(screen.getByText('Kings Theatre')).toBeInTheDocument();
    expect(screen.getByText('New')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Import from Lidarr' })).toBeNull();   // not set up
    await user.click(screen.getByRole('button', { name: 'Unfollow Caribou' }));
    await toastSays('Unfollowed Caribou');
    await user.click(screen.getByRole('button', { name: 'Undo' }));
    // Put back as it was (Nov 15): not followed again from scratch.
    await waitFor(() => expect(followCalls.filter(([m]) => m === 'POST').pop())
      .toEqual(['POST', '/follows/restore', { undo: 'tok-3' }]));
  });

  it('offers Import from Lidarr only when the server says it is set up', async () => {
    stubApi();
    followState = { follows: [], shows: [], lidarr: { configured: true } };
    const user = userEvent.setup();
    render(<CityApp />);
    await user.click(await screen.findByRole('button', { name: /Following 0/ }));
    await user.click(screen.getByRole('button', { name: 'Import from Lidarr' }));
    await toastSays('Following 1 new artist from Lidarr');
    await user.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(followCalls.pop()).toEqual(['POST', '/follows/lidarr/undo', { ids: [91] }]));
  });

  it('opens the list from the push link', async () => {
    stubApi();
    followState = { follows: [{ id: 3, kind: 'venue', name: 'Elsewhere' }], shows: [] };
    window.history.replaceState(null, '', '/city?following=1');
    try {
      render(<CityApp />);
      expect(await screen.findByRole('button', { name: 'Unfollow Elsewhere' })).toBeInTheDocument();
    } finally {
      window.history.replaceState(null, '', '/');
    }
  });
});


// ── List | Map, the address, and the Filters sheet (docs/specs/nyc-today.md) ──

describe('the map', () => {
  const PLACED = [
    event('Fake Fruit', { lat: 40.7066, lon: -73.9232, venue: 'Elsewhere' }),
    event('Second Set', { lat: 40.7066, lon: -73.9232, venue: 'Elsewhere' }),
    event('Sunset Market', { lat: 40.6735, lon: -73.9916, category: 'Market', price: 'Free' }),
  ];

  it('toggles List | Map, says so in the address, and draws the shown events as pins', async () => {
    stubApi(PLACED);
    const user = userEvent.setup();
    render(<CityApp />);
    await search();
    const view = screen.getByRole('group', { name: 'View' });
    expect(within(view).getByRole('button', { name: 'List' })).toHaveAttribute('aria-pressed', 'true');
    await user.click(within(view).getByRole('button', { name: 'Map' }));
    expect(await screen.findByRole('region', { name: 'Map of the events shown' })).toBeInTheDocument();
    expect(window.location.search).toContain('view=map');
    await waitFor(() => expect(mapEngine.last.setPins).toHaveBeenCalled());
    expect(mapEngine.last.setPins.mock.calls.at(-1)[0].features).toHaveLength(2);
    // The list stays beside it (the desktop's split view; CSS hides it on a phone).
    expect(screen.getByText('Fake Fruit')).toBeInTheDocument();

    // A filter narrows the pins as it narrows the list.
    await user.click(chip('Free'));
    await waitFor(() => expect(mapEngine.last.setPins.mock.calls.at(-1)[0].features).toHaveLength(1));

    await user.click(within(view).getByRole('button', { name: 'List' }));
    expect(screen.queryByRole('region', { name: 'Map of the events shown' })).toBeNull();
    expect(window.location.search).not.toContain('view=');
  });

  it('opens a tapped pin’s events in a sheet, and the link to it reopens it', async () => {
    stubApi(PLACED);
    const user = userEvent.setup();
    window.history.replaceState(null, '', '/?view=map');
    const { unmount } = render(<CityApp />);
    await search();
    await waitFor(() => expect(mapEngine.last?.setPins).toHaveBeenCalled());
    const elsewhere = mapEngine.last.setPins.mock.calls.at(-1)[0].features.find((f) => f.properties.count === 2);
    act(() => mapEngine.options.onPick(elsewhere.properties.id));
    const sheet = await screen.findByRole('dialog');
    expect(within(sheet).getByText('Fake Fruit')).toBeInTheDocument();
    expect(within(sheet).getByText('Second Set')).toBeInTheDocument();
    expect(window.location.search).toContain('ev=k-Fake+Fruit');

    // A reload (or the link, shared) opens the same place.
    unmount();
    render(<CityApp />);
    await search();
    const again = await screen.findByRole('dialog');
    expect(within(again).getByText('Second Set')).toBeInTheDocument();
    await user.click(within(again).getByRole('button', { name: 'Close place' }));
    await waitFor(() => expect(window.location.search).not.toContain('ev='));
  });
});

describe('the address', () => {
  it('restores the filters on a reload', async () => {
    window.history.replaceState(null, '', '/?c=Market&sort=time');
    render(<CityApp />);
    await search();
    expect(screen.queryByText('Fake Fruit')).toBeNull();
    expect(screen.getByText('Sunset Market')).toBeInTheDocument();
    expect(chip('Markets')).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('button', { name: 'Time' }).className).toContain('active');
  });

  it('follows the filters as they change, without adding history', async () => {
    const user = userEvent.setup();
    const before = window.history.length;
    render(<CityApp />);
    await search();
    await user.click(chip('Free'));
    expect(window.location.search).toContain('free=1');
    await user.click(chip('Free'));
    expect(window.location.search).not.toContain('free=');
    expect(window.history.length).toBe(before);
  });
});

describe('the Filters sheet', () => {
  it('changes nothing until Show N, and N is the count it shows', async () => {
    const user = userEvent.setup();
    render(<CityApp />);
    await search();
    expect(screen.getByText('Fake Fruit')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /^Filters/ }));
    const sheet = await screen.findByRole('dialog');
    expect(within(sheet).getByRole('button', { name: 'Show 3' })).toBeInTheDocument();
    const price = within(sheet).getByRole('group', { name: 'Price' });
    await user.click(within(price).getByRole('button', { name: /Free/ }));
    // Under the sheet, the list is as it was.
    expect(screen.getByText('Fake Fruit')).toBeInTheDocument();
    expect(window.location.search).not.toContain('free=');
    // Free is Sunset Market and the unpriced Reddit thread (an unknown price counts as free). The
    // count follows the tap a render later, which a loaded machine (the pre-push run) can see first.
    await waitFor(() => expect(within(sheet).getByRole('button', { name: /^Show / })).toHaveTextContent('Show 2'));
    const show = within(sheet).getByRole('button', { name: /^Show / });
    await user.click(show);
    await waitFor(() => expect(screen.queryByText('Fake Fruit')).toBeNull());
    expect(document.querySelectorAll('article.event-card')).toHaveLength(2);
    // The address is written after the list, a tick later: wait for it rather than race it.
    await waitFor(() => expect(window.location.search).toContain('free=1'));
    expect(screen.getByRole('button', { name: /^Filters/ })).toHaveTextContent('1');
  });

  it('closing it keeps the page’s filters', async () => {
    const user = userEvent.setup();
    render(<CityApp />);
    await search();
    await user.click(screen.getByRole('button', { name: /^Filters/ }));
    const sheet = await screen.findByRole('dialog');
    await user.click(within(within(sheet).getByRole('group', { name: 'Category' })).getByRole('button', { name: /Markets/ }));
    expect(within(sheet).getByRole('button', { name: 'Show 1' })).toBeInTheDocument();
    await user.click(within(sheet).getByRole('button', { name: 'Close filters' }));
    expect(screen.getByText('Fake Fruit')).toBeInTheDocument();
    expect(chip('Markets')).toHaveAttribute('aria-pressed', 'false');
  });
});
