/**
 * The trip screen, against the shapes `/api/trip/plan` returns.
 *
 * The behaviors worth pinning are the ones that decide whether the screen can
 * be trusted ten days out: it syncs itself when its copy is old and only then;
 * a failed sync leaves the last good trip up *and says so*; and the two action
 * lists come in the server's order of urgency, not re-sorted here.
 */
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, useNavigate } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import TripApp from './App.jsx';
import { recallPlaces, recallPlan, rememberPlaces, rememberPlan } from './lib.js';
import { setActiveTrip } from '../../shared/api.js';
import { connection } from '../../shared/store/status.js';
import { setViewer } from '../../shared/viewer.js';
import { drafts } from './drafts.js';

const minutesAgo = (n) => new Date(Date.now() - n * 60000).toISOString().replace(/\.\d+Z$/, 'Z');

function place(name, extra = {}) {
  return { id: `p-${name}`, url: null, name, type: 'Restaurants', zone: 'Roma Norte',
    priority: '🥇 Must', status: null, hours: '', how_to_book: '', reserve: true, ...extra };
}

function stop(id, name, date, extra = {}) {
  return {
    id, url: `https://www.notion.so/${id}`, name, date, day: null, time: 'Dinner', order: 1,
    kind: 'Eat', address: '', link: null, notes: '', cost: '', optional: false,
    booking_state: 'To book', confirmation: '', places: [], open: [],
    booking: { status: 'unknown', detail: 'no booking window stated', by: null, phrase: '', rank: 4, place: null },
    ...extra,
  };
}

const ROSETTA = stop('s1', 'Restaurante Rosetta', '2026-10-29', {
  places: [place('Restaurante Rosetta', { hours: 'Mon-Sat 13:00-17:30 & 18:30-23:00 · Closed: Sun',
    how_to_book: 'OpenTable. Weekend dinners fill 4–6 weeks out.' })],
  open: [{ place: 'Restaurante Rosetta', status: 'open', detail: 'open 18:30–23:00' }],
  booking: { status: 'late', detail: 'usually fills 6 weeks ahead — 16 days left', by: '2026-09-17',
    phrase: '4–6 weeks out', rank: 0, place: 'Restaurante Rosetta' },
});
const CONTRAMAR = stop('s2', 'Contramar', '2026-10-27', {
  time: '~2:00pm',
  booking: { status: 'open', detail: 'bookable now', by: '2026-09-27', phrase: '30-day window', rank: 2, place: null },
});
const SUNDAY = stop('s3', 'Rosetta again', '2026-10-25', {
  booking_state: 'Booked', confirmation: 'OT-4471',
  places: [place('Restaurante Rosetta', { hours: 'Mon-Sat 13:00-23:00 · Closed: Sun' })],
  open: [{ place: 'Restaurante Rosetta', status: 'closed', detail: 'closed on Sundays' }],
  booking: { status: 'booked', detail: 'booked', by: null, phrase: '', rank: 8, place: 'Restaurante Rosetta' },
});

function syncedPlan({ finished = minutesAgo(5), attempt } = {}) {
  const success = { id: 3, ok: true, finished_at: finished, trip_name: 'Mexico City',
    itinerary_rows: 3, place_rows: 875, missing_properties: [], error: null };
  return {
    synced: true, configured: true, missing: [], today: '2026-10-13',
    sync: { last_success: success, last_attempt: attempt || success },
    trip: { name: 'Mexico City', start: '2026-10-23', end: '2026-11-02', days_until: 10 },
    counts: { stops: 3, places: 875, booked: 1, to_book: 2, issues: 1 },
    to_book: [ROSETTA, CONTRAMAR],
    issues: [{ stop: 'Rosetta again', stop_id: 's3', date: '2026-10-25', day: null, time: 'Dinner',
      place: 'Restaurante Rosetta', status: 'closed', detail: 'closed on Sundays' }],
    days: [
      { date: '2026-10-25', label: 'Sun Oct 25', stops: [SUNDAY] },
      { date: '2026-10-27', label: 'Tue Oct 27', stops: [CONTRAMAR] },
      { date: '2026-10-29', label: 'Thu Oct 29', stops: [ROSETTA] },
    ],
  };
}

let plans;
let syncs;
let syncReply;

function stub(sequence, reply = { status: 200, body: {} }) {
  plans = [...sequence];
  syncs = 0;
  syncReply = reply;
  globalThis.fetch = vi.fn(async (url, options = {}) => {
    if (String(url).endsWith('/api/trip/sync') && options.method === 'POST') {
      syncs += 1;
      return { ok: syncReply.status < 400, status: syncReply.status, statusText: '',
        json: async () => syncReply.body };
    }
    const body = plans.length > 1 ? plans.shift() : plans[0];
    return { ok: true, status: 200, json: async () => body };
  });
}

beforeEach(() => {
  vi.restoreAllMocks();
  // The phone's clock is the fixture's day (syncedPlan's `today`), not the
  // real one: on Oct 27 the real clock fell inside the fixture's trip, Plan
  // opened on that day, and three tests lost the Sunday stop they look for.
  vi.useFakeTimers({ shouldAdvanceTime: true });
  vi.setSystemTime(new Date(2026, 9, 13, 12, 0));
  // The tab and the day are remembered per phone; each test starts fresh.
  globalThis.localStorage?.clear();
  globalThis.history?.replaceState(null, '', '/');
});
afterEach(() => { vi.useRealTimers(); });

/** Move to one of the trip's tabs, as a tap would. */
async function openTab(name) {
  await userEvent.click(await screen.findByRole('button', { name: new RegExp(`^${name}`) }));
}

describe('a link to a tab from elsewhere in the app', () => {
  it('opens that tab even when the trip is already open, every time it is followed', async () => {
    /* Oct 25: Needs-you's "Open the trip" (/trip#book) did nothing on the
       trip itself — the router moves with pushState, which fires no hashchange. */
    stub([syncedPlan()]);
    function Bell() {
      const navigate = useNavigate();
      return <button type="button" onClick={() => navigate('/trip#book')}>Open the trip</button>;
    }
    render(<MemoryRouter initialEntries={['/trip']}><Bell /><TripApp /></MemoryRouter>);
    const bar = await screen.findByRole('navigation', { name: 'Trip' });
    const tab = (name) => within(bar).getByRole('button', { name: new RegExp(`^${name}`) });
    await userEvent.click(tab('Plan'));
    expect(tab('Book')).not.toHaveAttribute('aria-current');
    await userEvent.click(screen.getByRole('button', { name: 'Open the trip' }));
    expect(tab('Book')).toHaveAttribute('aria-current', 'page');
    await userEvent.click(tab('Plan'));
    expect(tab('Plan')).toHaveAttribute('aria-current', 'page');
    await userEvent.click(screen.getByRole('button', { name: 'Open the trip' }));
    expect(tab('Book')).toHaveAttribute('aria-current', 'page');
  });
});

describe('choosing a tab (review, 2026-11-20)', () => {
  it('writes the tab into the address and keeps React Router\'s entry state', async () => {
    // A null state wiped {usr, key, idx}, and Shell's edge swipe went Home instead of back.
    stub([syncedPlan()]);
    globalThis.history.replaceState({ usr: null, key: 'k1', idx: 2 }, '', '/');
    render(<MemoryRouter initialEntries={['/trip']}><TripApp /></MemoryRouter>);
    const bar = await screen.findByRole('navigation', { name: 'Trip' });
    await userEvent.click(within(bar).getByRole('button', { name: /^Book/ }));
    expect(globalThis.location.hash).toBe('#book');
    expect(globalThis.history.state).toEqual({ usr: null, key: 'k1', idx: 2 });
  });
});

describe('a trip that is no longer there for this person (review, 2026-12-24)', () => {
  it('goes from the screen and from this phone, not redrawn as a saved copy', async () => {
    setActiveTrip('lisbon', false);
    try {
      const answers = [404, 503];
      for (const status of answers) {
        rememberPlan(syncedPlan());
        rememberPlaces([{ id: 'p', name: 'Rosetta' }]);
        globalThis.fetch = vi.fn(async () => ({ ok: false, status, statusText: '', json: async () => ({ detail: 'No such trip.' }) }));
        const { unmount } = render(<MemoryRouter><TripApp /></MemoryRouter>);
        if (status === 404) {
          expect(await screen.findByText('This trip isn’t here any more.')).toBeInTheDocument();
          expect(screen.queryByRole('heading', { name: 'Mexico City' })).toBeNull();
          expect(recallPlan()).toBeNull();
          expect(recallPlaces()).toBeNull();
        } else {
          // Any other failure still has the copy to fall back on.
          expect(await screen.findByRole('heading', { name: 'Mexico City' })).toBeInTheDocument();
          expect(recallPlan()).not.toBeNull();
        }
        unmount();
      }
    } finally {
      setActiveTrip(null);
    }
  });
});

describe('before anything is connected', () => {
  it('says how to connect it, names what is missing, and never calls Notion', async () => {
    stub([{ synced: false, configured: false, missing: ['NOTION_TOKEN', 'TRIP_NOTION_PLACES'],
      today: '2026-10-13', sync: { last_attempt: null, last_success: null } }]);
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    expect(await screen.findByText('Connect your trip in Notion')).toBeInTheDocument();
    expect(screen.getByText(/NOTION_TOKEN/)).toBeInTheDocument();
    expect(screen.getByText(/TRIP_NOTION_PLACES/)).toBeInTheDocument();
    expect(syncs).toBe(0);
  });
});

describe('keeping the copy fresh', () => {
  it('syncs on arrival when nothing has been read yet, then shows the trip', async () => {
    stub([{ synced: false, configured: true, missing: [], today: '2026-10-13',
      sync: { last_attempt: null, last_success: null } }, syncedPlan()]);
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    expect(await screen.findByRole('heading', { name: 'Mexico City' })).toBeInTheDocument();
    expect(syncs).toBe(1);
  });

  it('does not sync a copy that is minutes old', async () => {
    stub([syncedPlan({ finished: minutesAgo(5) })]);
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await screen.findByRole('heading', { name: 'Mexico City' });
    expect(syncs).toBe(0);
    expect(screen.getByText('Synced 5 min ago')).toBeInTheDocument();
  });

  it('syncs a stale copy, once', async () => {
    stub([syncedPlan({ finished: minutesAgo(90) }), syncedPlan()]);
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await waitFor(() => expect(syncs).toBe(1));
    await screen.findByText('Synced 5 min ago');
    expect(syncs).toBe(1);
  });

  it('a failed sync keeps the last good trip on screen and says why', async () => {
    const attempt = { id: 4, ok: false, finished_at: minutesAgo(1), error:
      'Notion cannot see the database x. Open the trip’s page in Notion, then ••• → Connections.' };
    stub([syncedPlan({ attempt })]);
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    expect(await screen.findByText('The last sync failed.')).toBeInTheDocument();
    expect(screen.getByText(/Connections/)).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Mexico City' })).toBeInTheDocument();
  });

  it('the sync button reports Notion’s own reason', async () => {
    stub([syncedPlan()], { status: 502, body: { detail: 'Notion refused the token (unauthorized).' } });
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await screen.findByRole('heading', { name: 'Mexico City' });
    await userEvent.click(screen.getByRole('button', { name: 'Refresh from Notion' }));
    expect(await screen.findByText('Notion refused the token (unauthorized).')).toBeInTheDocument();
  });
});

describe('the trip', () => {
  it('counts down and states the range', async () => {
    stub([syncedPlan()]);
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    expect(await screen.findByText('10 days to go')).toBeInTheDocument();
    expect(screen.getByText(/Fri Oct 23 – Mon Nov 2/)).toBeInTheDocument();
  });

  it('says where we are staying above the tabs, with the way home', async () => {
    // 2026-10-25: the address was nowhere in the app.
    const p = syncedPlan();
    p.trip.stay = { address: 'Calle Ejemplo 123, Depto 3, Condesa, 06100 CDMX', note: 'A home swap', lat: 19.43260, lon: -99.13320 };
    stub([p]);
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    const card = (await screen.findByRole('heading', { name: 'Home' })).closest('section');
    expect(within(card).getByText('Calle Ejemplo 123, Depto 3')).toBeInTheDocument();      // folded: the short form
    await userEvent.click(within(card).getByRole('button', { name: 'Home' }));
    expect(within(card).getByText('Calle Ejemplo 123, Depto 3, Condesa, 06100 CDMX')).toBeInTheDocument();
    const walk = within(card).getByRole('link', { name: /Walk/ });
    expect(new URL(walk.getAttribute('href')).searchParams.get('destination'))
      .toBe('Calle Ejemplo 123, Depto 3, Condesa, 06100 CDMX');      // it names its city: no second one after it
    expect(within(card).getByRole('link', { name: 'Uber' })).toBeInTheDocument();
    expect(within(card).getByRole('button', { name: 'Copy address' })).toBeInTheDocument();
    // The taxi home: the address full screen, in Spanish.
    await userEvent.click(within(card).getByRole('button', { name: 'Show driver' }));
    expect(screen.getByRole('dialog', { name: /For the driver/ })).toHaveTextContent('Por favor, lléveme a:');
    await userEvent.click(screen.getByRole('button', { name: 'Done' }));
    expect(screen.queryByRole('dialog', { name: /For the driver/ })).toBeNull();
  });

  it('shows no Home card when the trip page has no home callout', async () => {
    stub([syncedPlan()]);
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await screen.findByText('10 days to go');
    expect(screen.queryByRole('heading', { name: 'Home' })).toBeNull();
  });

  it('lists what to book in the server’s order, most urgent first', async () => {
    stub([syncedPlan()]);
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await openTab('Book');
    const panel = (await screen.findByRole('heading', { name: /^Book next/ })).closest('section');
    const items = within(panel).getAllByRole('listitem');
    expect(items.map((li) => within(li).getByText(/Rosetta|Contramar/).textContent))
      .toEqual(['Restaurante Rosetta', 'Contramar']);
    expect(within(items[0]).getByText('Past window')).toBeInTheDocument();
    expect(within(items[1]).getByText('Bookable now')).toBeInTheDocument();
  });

  it('flags a booked dinner at a place shut that day', async () => {
    stub([syncedPlan()]);
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await openTab('More');
    const panel = (await screen.findByRole('heading', { name: /^Hours to check/ })).closest('section');
    expect(within(panel).getByText('Closed that day')).toBeInTheDocument();
    expect(within(panel).getByText('closed on Sundays')).toBeInTheDocument();
  });

  it('a stop opens in place to show its hours and confirmation', async () => {
    stub([syncedPlan()]);
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    const row = await screen.findByRole('button', { name: /Rosetta again/ });
    expect(row).toHaveAttribute('aria-expanded', 'false');
    await userEvent.click(row);
    expect(row).toHaveAttribute('aria-expanded', 'true');
    const opened = row.closest('li');
    expect(within(opened).getByText('OT-4471')).toBeInTheDocument();
    expect(within(opened).getByText(/Closed: Sun/)).toBeInTheDocument();
  });

  it('shows a priority as a word, without the research emoji', async () => {
    stub([syncedPlan()]);
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await userEvent.click(await screen.findByRole('button', { name: /Rosetta again/ }));
    expect(screen.getByText('· Must')).toBeInTheDocument();
    expect(screen.queryByText(/🥇/)).toBeNull();
  });
});

describe('research', () => {
  const READY = { ok: true, search: ['brave'], models: ['groq'], reasons: [] };
  const idle = { hours: null, events: null };

  const finding = {
    id: 9, kind: 'hours', subject: 'p-Restaurante Rosetta', name: 'Restaurante Rosetta',
    status: 'problem', found: 'Wed-Sun 13:00-23:00 · Closed: Mon, Tue',
    quote: 'Horario: miércoles a domingo de 13:00 a 23:00', source_url: 'https://www.timeout.example/rosetta',
    source_title: 'Rosetta — Time Out', as_of: null, provider: 'groq', created_at: minutesAgo(2),
    detail: { why: 'Thu Oct 29 Dinner: closed on Thursdays' },
  };

  function planWith({ research = { available: READY, runs: idle }, events = [], withFinding = false } = {}) {
    const p = syncedPlan();
    p.research = research;
    p.events = events;
    if (withFinding) {
      p.days = p.days.map((d) => ({
        ...d,
        stops: d.stops.map((s) => ({
          ...s, places: s.places.map((pl) => ({ ...pl, finding })),
        })),
      }));
    }
    return p;
  }

  function stubResearch({ plans: sequence, runs: runSequence = [], start }) {
    const queue = [...sequence];
    const runQueue = [...runSequence];
    const posts = [];
    globalThis.fetch = vi.fn(async (url, options = {}) => {
      const path = String(url);
      if (path.includes('/api/trip/research/') && options.method === 'POST') {
        posts.push(path);
        return { ok: true, status: 200, json: async () => start };
      }
      if (path.endsWith('/api/trip/research')) {
        const body = { available: READY, runs: runQueue.length > 1 ? runQueue.shift() : runQueue[0] };
        return { ok: true, status: 200, json: async () => body };
      }
      const body = queue.length > 1 ? queue.shift() : queue[0];
      return { ok: true, status: 200, json: async () => body };
    });
    return posts;
  }

  it('a check that cannot run here says why, and cannot be pressed', async () => {
    stubResearch({ plans: [planWith({ research: {
      available: { ok: false, search: [], models: ['groq'],
        reasons: ['no web search backend is configured (SearXNG, Brave or Tavily)'] },
      runs: idle } })] });
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await openTab('More');
    const button = await screen.findByRole('button', { name: /check online/i });
    expect(button).toBeDisabled();
    expect(screen.getAllByText(/no web search backend is configured/).length).toBeGreaterThan(0);
  });

  it('starts, shows progress, and shows what it found when it finishes', async () => {
    const running = { id: 1, kind: 'hours', state: 'running', total: 2, done: 0 };
    const done = { id: 1, kind: 'hours', state: 'done', total: 2, done: 2,
      finished_at: minutesAgo(0), summary: '1 problem, 1 agrees' };
    const posts = stubResearch({
      plans: [planWith(), planWith({ withFinding: true,
        research: { available: READY, runs: { hours: done, events: null } } })],
      runs: [{ hours: done, events: null }],
      start: running,
    });
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await openTab('More');
    await userEvent.click(await screen.findByRole('button', { name: /check online/i }));
    expect(posts).toEqual(['/api/trip/research/hours']);
    expect(await screen.findByText('Checking 1 of 2 places…')).toBeInTheDocument();
    await openTab('Plan');

    // The poll reports it finished; the plan is reloaded with the finding.
    await userEvent.click(await screen.findByRole('button', { name: /Rosetta again/ }, { timeout: 6000 }));
    await waitFor(() => expect(screen.getAllByText('Source disagrees').length).toBeGreaterThan(0),
      { timeout: 6000 });
    expect(screen.getAllByText('Horario: miércoles a domingo de 13:00 a 23:00').length).toBeGreaterThan(0);
    expect(screen.getAllByRole('link', { name: 'Rosetta — Time Out →' })[0])
      .toHaveAttribute('href', 'https://www.timeout.example/rosetta');
  }, 15000);

  it('lists the events found, and the one whose time the plan has wrong', async () => {
    const desfile = {
      id: 3, kind: 'event', subject: 'desfile gran|2026-10-31', name: 'Gran Desfile de Día de Muertos',
      status: 'time-differs', quote: 'será el sábado 31 de octubre a las 14:00 horas',
      source_url: 'https://www.cdmx.gob.mx/desfile', created_at: minutesAgo(5),
      detail: { why: 'the plan says 12:00 → 2:00pm, the source says 14:00',
        event: { date: '2026-10-31', time: '14:00', place: 'Estela de Luz → Zócalo' } },
    };
    stubResearch({ plans: [planWith({ events: [desfile] })] });
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await openTab('Muertos');
    const panel = (await screen.findByRole('heading', { name: /^Found online/ })).closest('section');
    expect(within(panel).getByText('Time differs')).toBeInTheDocument();
    expect(within(panel).getByText(/the plan says 12:00pm \(noon\) → 2:00pm, the source says 2:00pm/)).toBeInTheDocument();   // all 12-hour (2026-10-25)
    expect(within(panel).getByRole('link', { name: 'cdmx.gob.mx →' })).toBeInTheDocument();
  });
});

describe('on the ground', () => {
  const place = (name, extra = {}) => ({
    id: `p-${name}`, url: null, name, type: 'Restaurants', zone: 'Roma Norte', neighborhood: 'Roma Norte',
    priority: '🥇 Must', status: null, hours: '', how_to_book: '', reserve: true, friends: [],
    lat: 19.42, lon: -99.16, address: null, google_place_id: null, ...extra,
  });
  const tue = (id, name, time, starts, extra = {}) => ({
    ...stop(id, name, '2026-10-27', { time, starts, ends: starts == null ? null : starts + 60, exact: true,
      booking: { status: 'booked', detail: 'booked', by: null, phrase: '', rank: 8, place: null }, ...extra }),
  });

  const ROSETTA_LUNCH = tue('t3', 'Lunch at Restaurante Rosetta', '14:45', 885, {
    confirmation: 'Tock TOCK-R-EXAMPLE2, 2 in the indoor Dining Room',
    notes: 'Contacts: +52 55 5010 6070, WhatsApp +52 55 5010 8090.',
    address: 'Colima 166, Roma Norte',
    places: [place('Restaurante Rosetta', { google_place_id: 'ChIJrosetta',
      friends: [{ who: 'Blake', said: 'The bread alone is worth it.' }] })],
  });

  function tripDayPlan() {
    const p = syncedPlan();
    p.today = '2026-10-27';
    p.reminders = [{ stop: 'Em: kitchen counter', stop_id: 'em', date: '2026-10-26', days_left: 1,
      text: 'RECONFIRM 48h ahead (by Mon Oct 26): +52 55 5010 2030 / reservas@em.example.' }];
    p.days = [{ date: '2026-10-27', label: 'Tue Oct 27', stops: [
      tue('t1', 'Chapultepec Castle at opening', '9:00', 540),
      tue('t2', 'Museo Nacional de Antropología', '11:00', 660),
      ROSETTA_LUNCH,
      tue('t4', 'Baltra Bar', '19:30', 1170, { confirmation: 'OpenTable #51831, 2 at the bar counter' }),
    ] }];
    p.to_book = [stop('m', 'Aperitivo at Bar Mauro', '2026-10-24', {
      booking: { status: 'pending', detail: 'requested — waiting on a reply', by: null, phrase: '', rank: 3, place: null } })];
    return p;
  }

  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date(2026, 9, 27, 12, 0));   // Tue Oct 27, noon, the phone's own clock
    globalThis.localStorage?.clear();
  });
  afterEach(() => { vi.useRealTimers(); });

  it('opens on what is next, with everything needed at the door', async () => {
    stub([tripDayPlan()]);
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    const card = await screen.findByRole('region', { name: 'Now' });
    expect(within(card).getByText('Next · in 2 h 45 min')).toBeInTheDocument();
    expect(within(card).getByRole('heading', { name: 'Lunch at Restaurante Rosetta' })).toBeInTheDocument();
    expect(within(card).getByText('Tock TOCK-R-EXAMPLE2, 2 in the indoor Dining Room')).toBeInTheDocument();
    // The contacts in the note are things to tap, not to copy.
    expect(within(card).getByRole('link', { name: '+52 55 5010 6070' })).toHaveAttribute('href', 'tel:+525550106070');
    expect(within(card).getByRole('link', { name: 'WhatsApp +52 55 5010 8090' }))
      .toHaveAttribute('href', 'https://wa.me/525550108090');
    const directions = within(card).getByRole('link', { name: /Walk/ });
    expect(new URL(directions.href).searchParams.get('destination_place_id')).toBe('ChIJrosetta');
    // Coyoacán is not a walk: transit and an Uber sit beside it, to the same pin.
    expect(new URL(within(card).getByRole('link', { name: 'Transit' }).href).searchParams.get('travelmode')).toBe('transit');
    const uber = new URL(within(card).getByRole('link', { name: 'Uber' }).href);
    expect(uber.host).toBe('m.uber.com');
    expect(JSON.parse(uber.searchParams.get('drop[0]'))).toEqual({ latitude: 19.42, longitude: -99.16 });
  });

  it('drops one stop’s tickets when the card moves on to the next', async () => {
    const p = tripDayPlan();
    p.days = [{ date: '2026-10-27', label: 'Tue Oct 27', stops: [
      tue('n1', 'Museo Uno', '12:30', 750, { ends: 765, tickets: 1 }), tue('n2', 'Museo Dos', '14:00', 840, { ends: 900, tickets: 1 })] }];
    stub([p]);
    const plain = globalThis.fetch;
    globalThis.fetch = vi.fn(async (url, options) => (String(url).includes('/stops/n1/tickets')
      ? { ok: true, status: 200, json: async () => ({ tickets: [{ name: 'uno.pdf', url: 'https://files.example/uno.pdf' }] }) }
      : plain(url, options)));
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    const card = await screen.findByRole('region', { name: 'Now' });
    await userEvent.click(within(card).getByRole('button', { name: /Open the ticket/ }));
    expect(await within(card).findByRole('link', { name: /uno\.pdf/ })).toBeInTheDocument();
    // 95 minutes later the first is over. The clock jumps and one minute runs: every tick between took 20 seconds.
    vi.setSystemTime(Date.now() + 94 * 60 * 1000);
    await act(async () => { await vi.advanceTimersByTimeAsync(60 * 1000); });
    expect(within(card).getByRole('heading', { name: 'Museo Dos' })).toBeInTheDocument();
    expect(within(card).queryByRole('link', { name: /uno\.pdf/ })).toBeNull();
    expect(within(card).getByRole('button', { name: /Open the ticket/ })).toBeInTheDocument();
  });

  it('directions on another trip end with that trip’s city, not Mexico City', async () => {
    const p = tripDayPlan();
    p.config = { is_default: false, city: 'Lisbon', map_city: 'Lisbon, Portugal', timezone: 'Europe/Lisbon', currency: 'EUR' };
    p.days[0].stops[2] = { ...ROSETTA_LUNCH, name: 'A Cevicheria', address: '', notes: 'OpenTable.', link: null,
      booking: { ...ROSETTA_LUNCH.booking, status: 'open' }, places: [place('A Cevicheria', { neighborhood: 'Príncipe Real' })] };
    stub([p]);
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    const card = await screen.findByRole('region', { name: 'Now' });
    expect(new URL(within(card).getByRole('link', { name: /Walk/ }).href).searchParams.get('destination'))
      .toBe('A Cevicheria, Príncipe Real, Lisbon, Portugal');
    expect(card.innerHTML).not.toMatch(/M%C3%A9xico|México/);
  });

  it('the Now card folds to what and where, and stays folded', async () => {
    stub([tripDayPlan()]);
    const { unmount } = render(<MemoryRouter><TripApp /></MemoryRouter>);
    const card = await screen.findByRole('region', { name: 'Now' });
    const where = card.querySelector('.trip-meta').textContent;
    expect(where).not.toBe('');
    await userEvent.click(within(card).getByRole('button', { name: 'Lunch at Restaurante Rosetta' }));
    expect(within(card).getByRole('button', { name: 'Lunch at Restaurante Rosetta' })).toHaveAttribute('aria-expanded', 'false');
    expect(within(card).queryByRole('link', { name: 'Uber' })).not.toBeInTheDocument();
    // Folded, it still says when and where.
    expect(within(card).getByText(where)).toBeInTheDocument();
    unmount();
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    const again = await screen.findByRole('region', { name: 'Now' });
    expect(within(again).getByRole('button', { name: 'Lunch at Restaurante Rosetta' })).toHaveAttribute('aria-expanded', 'false');
  });

  it('a stop booked on Ticketmaster with nothing attached says where the tickets are, and does not offer to buy', async () => {
    const p = tripDayPlan();
    const show = tue('t5', 'Lucha libre at Arena México', '20:30', 1230, {
      booking_state: 'Booked', tickets: 0, link: null,
      notes: 'Ticketmaster order #43-10000/MXC. Tickets in the Ticketmaster app.',
      reservation: { status: 'Booked', number: '43-10000/MXC', platform: 'Ticketmaster', party: 2 },
    });
    p.days[0].stops.push(show);
    stub([p]);
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await userEvent.click(await screen.findByRole('button', { name: /Lucha libre at Arena México/ }));
    const row = screen.getByRole('button', { name: /Lucha libre at Arena México/ }).closest('li');
    expect(within(row).getByText(/Tickets are in the Ticketmaster app/)).toBeInTheDocument();
    expect(within(row).queryByRole('link', { name: /Find on Ticketmaster/ })).toBeNull();
  });

  it('says when to leave for what is next, from where the phone is', async () => {
    stub([tripDayPlan()]);
    // 2 km from Rosetta: a 33-minute walk to a 14:45 lunch, so leave by 14:07.
    Object.defineProperty(globalThis.navigator, 'geolocation', { configurable: true, value: {
      getCurrentPosition: (ok) => ok({ coords: { latitude: 19.42, longitude: -99.141 } }),
    } });
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    const card = await screen.findByRole('region', { name: 'Now' });
    await userEvent.click(within(card).getByRole('button', { name: /When should I leave/ }));
    expect(within(card).getByText(/Leave by 2(:0\d)?pm/)).toBeInTheDocument();
    expect(within(card).getByText(/min walk/)).toBeInTheDocument();
  });

  it('leaves by the transit time when the server has one (Google Routes), sending the location in the body', async () => {
    stub([tripDayPlan()]);
    const withPlan = globalThis.fetch;
    const sent = [];
    globalThis.fetch = vi.fn(async (url, options = {}) => {
      if (String(url).includes('/api/trip/transit/leave')) {
        sent.push({ url: String(url), body: JSON.parse(options.body) });
        return { ok: true, status: 200, headers: new Headers(), json: async () => ({
          best: { mode: 'transit', minutes: 14, meters: 2100, source: 'google' },
          walk: { mode: 'walk', minutes: 33, meters: 2000, source: 'estimate' }, leave: 14 * 60 + 26 }) };
      }
      return withPlan(url, options);
    });
    Object.defineProperty(globalThis.navigator, 'geolocation', { configurable: true, value: {
      getCurrentPosition: (ok) => ok({ coords: { latitude: 19.42, longitude: -99.141 } }),
    } });
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    const card = await screen.findByRole('region', { name: 'Now' });
    await userEvent.click(within(card).getByRole('button', { name: /When should I leave/ }));
    expect(await within(card).findByText(/14 min by transit \(a 33 min walk\)/)).toBeInTheDocument();
    expect(within(card).getByText(/Leave by 2:26pm/)).toBeInTheDocument();
    expect(sent[0].body).toMatchObject({ lat: 19.42, lon: -99.141 });
    expect(sent[0].url).not.toMatch(/19\.42/);
  });

  it('fetches the tickets only when asked, with links good for an hour', async () => {
    const p = tripDayPlan();
    p.days[0].stops[2].tickets = 2;
    const plain = globalThis.fetch;
    stub([p]);
    const withPlan = globalThis.fetch;
    globalThis.fetch = vi.fn(async (url, options) => (String(url).includes('/tickets')
      ? { ok: true, status: 200, json: async () => ({ tickets: [
        { name: 'lucha.pdf', url: 'https://s3.test/lucha?sig=1', expires: null },
        { name: 'qr.png', url: 'https://s3.test/qr?sig=2', expires: null }] }) }
      : withPlan(url, options)));
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    const card = await screen.findByRole('region', { name: 'Now' });
    expect(globalThis.fetch.mock.calls.some(([u]) => String(u).includes('/tickets'))).toBe(false);
    await userEvent.click(within(card).getByRole('button', { name: 'Open 2 tickets' }));
    expect(await within(card).findByRole('link', { name: /lucha.pdf/ })).toHaveAttribute('href', 'https://s3.test/lucha?sig=1');
    globalThis.fetch = plain;
  });

  it('reads the write-up on the Notion page on a tap, and renders it as text, never HTML', async () => {
    stub([tripDayPlan()]);
    const withPlan = globalThis.fetch;
    globalThis.fetch = vi.fn(async (url, options) => (String(url).includes('/body')
      ? { ok: true, status: 200, json: async () => ({ markdown: '## Plan\nArrive **early**.\n- Ask for the [terrace](https://x.test)\n- <img src=x onerror=alert(1)>',
        skipped: 1, cached: false, fetched_at: new Date().toISOString() }) }
      : withPlan(url, options)));
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    const card = await screen.findByRole('region', { name: 'Now' });
    await userEvent.click(within(card).getByRole('button', { name: 'The plan for this stop' }));
    const writeup = await within(card).findByRole('region', { name: 'Write-up' });
    expect(within(writeup).getByRole('heading', { name: 'Plan' })).toBeInTheDocument();
    expect(within(writeup).getByRole('link', { name: 'terrace' })).toHaveAttribute('href', 'https://x.test');
    expect(writeup.querySelector('img')).toBeNull();
    expect(within(writeup).getByText(/<img src=x/)).toBeInTheDocument();
    expect(within(writeup).getByText(/1 thing on the page the app does not show/)).toBeInTheDocument();
  });

  it('on an iPhone, Directions hands straight to Google Maps instead of a new tab', async () => {
    const real = Object.getOwnPropertyDescriptor(Navigator.prototype, 'userAgent');
    Object.defineProperty(globalThis.navigator, 'userAgent', { configurable: true,
      value: 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15' });
    try {
      stub([tripDayPlan()]);
      render(<MemoryRouter><TripApp /></MemoryRouter>);
      const card = await screen.findByRole('region', { name: 'Now' });
      expect(within(card).getByRole('link', { name: /Walk/ })).not.toHaveAttribute('target');
      expect(within(card).getByRole('link', { name: 'Notion →' })).toHaveAttribute('target', '_blank');
    } finally {
      delete globalThis.navigator.userAgent;
      if (real) Object.defineProperty(Navigator.prototype, 'userAgent', real);
    }
  });

  it('asks for the phone’s own date, not the server’s', async () => {
    stub([tripDayPlan()]);
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await screen.findByRole('region', { name: 'Now' });
    expect(globalThis.fetch.mock.calls.some(([url]) => String(url).includes('/api/trip/plan?today=2026-10-27'))).toBe(true);
  });

  it('marks today, and dims what is over', async () => {
    stub([tripDayPlan()]);
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    // During the trip the plan opens on today.
    expect(await screen.findByText('Today · Tuesday, October 27')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Today 27 October' })).toHaveAttribute('aria-current', 'date');
    const castle = screen.getByRole('button', { name: /Chapultepec Castle/ }).closest('li');
    expect(castle).toHaveClass('is-past');
  });

  it('a deadline from the notes, the day before', async () => {
    stub([tripDayPlan()]);
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    const panel = (await screen.findByRole('heading', { name: /^Don’t forget/ })).closest('section');
    expect(within(panel).getByText('Tomorrow')).toBeInTheDocument();
    expect(within(panel).getByRole('link', { name: 'reservas@em.example' })).toBeInTheDocument();
  });

  it('a request out is shown as requested, not as a lapse', async () => {
    stub([tripDayPlan()]);
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await openTab('Book');
    const panel = (await screen.findByRole('heading', { name: /^Book next/ })).closest('section');
    expect(within(panel).getByText('Requested')).toBeInTheDocument();
  });

  it('with no signal, the copy kept on the phone, said to be one', async () => {
    stub([tripDayPlan()]);
    const first = render(<MemoryRouter><TripApp /></MemoryRouter>);
    await screen.findByRole('region', { name: 'Now' });
    first.unmount();

    globalThis.fetch = vi.fn(async () => { throw new TypeError('Failed to fetch'); });
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    // Since phase 2.4 the plan comes from the device's shared copy, and the
    // shell's banner (not rendered here) says so; this is the state it reads.
    expect(await screen.findByRole('region', { name: 'Now' })).toBeInTheDocument();
    await waitFor(() => expect(connection().savedAt).not.toBeNull());
  });

  it('around me: asks once, lists what is near with a friend’s word on it', async () => {
    stub([tripDayPlan()]);
    const nearbyBody = { radius_m: 1500, count: 1, approximate: false, places: [{
      ...place('Bijou Drinkery Room', { type: 'Bars & cantinas', google_place_id: 'ChIJbijou',
        friends: [{ who: 'Blake', said: 'My favorite speakeasy in the city.' }] }),
      distance_m: 420, walk_min: 7, approximate: false, rank: 1,
      open: { status: 'open', detail: 'open 19:00–02:00', minutes_left: 300, closing_soon: false },
    }] };
    const plain = globalThis.fetch;
    globalThis.fetch = vi.fn(async (url, options) => (String(url).includes('/api/trip/nearby')
      ? { ok: true, status: 200, json: async () => nearbyBody }
      : plain(url, options)));
    Object.defineProperty(globalThis.navigator, 'geolocation', { configurable: true, value: {
      getCurrentPosition: (ok) => ok({ coords: { latitude: 19.4128, longitude: -99.1718 } }),
    } });

    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await userEvent.click(await screen.findByRole('button', { name: /What’s near me/ }));
    const panel = screen.getByRole('heading', { name: 'Around me' }).closest('section');
    const row = (await within(panel).findByText('Bijou Drinkery Room')).closest('li');
    expect(within(row).getByText('Open now')).toBeInTheDocument();
    expect(within(row).getByRole('link', { name: 'Go →' }).href).toContain('destination_place_id=ChIJbijou');
    expect(within(panel).getByText(/My favorite speakeasy/)).toBeInTheDocument();
    expect(within(panel).getByText(/7 min walk/)).toBeInTheDocument();
    // The position goes in the body.
    const [url, sent] = globalThis.fetch.mock.calls.find(([u]) => String(u).includes('/nearby'));
    expect(String(url)).not.toContain('lat');
    expect(sent.method).toBe('POST');
    expect(JSON.parse(sent.body)).toMatchObject({ lat: 19.4128, lon: -99.1718, date: '2026-10-27', minute: 720 });
  });

  it('around me: a blocked location says how to fix it', async () => {
    stub([tripDayPlan()]);
    Object.defineProperty(globalThis.navigator, 'geolocation', { configurable: true, value: {
      getCurrentPosition: (_ok, fail) => fail({ code: 1 }),
    } });
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await userEvent.click(await screen.findByRole('button', { name: /What’s near me/ }));
    expect(await screen.findByText(/Location is blocked for this site/)).toBeInTheDocument();
  });
});


describe('refresh and the calendar', () => {
  const OFF = { enabled: false, events: 0, last: null, available: { ok: true, reason: '' } };

  function withCalendar(calendar) {
    const p = syncedPlan();
    p.calendar = calendar;
    return p;
  }

  function route(plans, { syncBody = {}, calendarBody } = {}) {
    const queue = [...plans];
    const posts = [];
    globalThis.fetch = vi.fn(async (url, options = {}) => {
      const path = String(url);
      if (options.method === 'POST') {
        posts.push([path, options.body ? JSON.parse(options.body) : null]);
        const body = path.endsWith('/sync') ? syncBody : calendarBody;
        return { ok: true, status: 200, json: async () => body };
      }
      const body = queue.length > 1 ? queue.shift() : queue[0];
      return { ok: true, status: 200, json: async () => body };
    });
    return posts;
  }

  it('refresh pulls from Notion however recent the last sync, and says what changed', async () => {
    const posts = route([withCalendar(OFF)], { syncBody: { last_success: { changes: {
      itinerary: { added: 0, changed: 2, removed: 0 }, places: { added: 0, changed: 0, removed: 0 },
      stops: ['Voraz', 'Ballet Folklórico'] } } } });
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await screen.findByText('Synced 5 min ago');
    await userEvent.click(screen.getByRole('button', { name: 'Refresh from Notion' }));
    expect(posts.map(([p]) => p)).toEqual(['/api/trip/sync']);
    expect(await screen.findByText('From Notion: 2 stops changed — Voraz, Ballet Folklórico.')).toBeInTheDocument();
  });

  it('a refresh that finds nothing new in Notion still brings the phone the plan the server has', async () => {
    const none = { added: 0, changed: 0, removed: 0 };
    const success = { ok: true, finished_at: new Date().toISOString(), trip_name: 'Mexico City',
      missing_properties: [], changes: { itinerary: none, places: none, days: none, stops: [], first: false } };
    // Read from Notion since this phone drew its plan, by the hourly sync say: an extra stop.
    const newer = withCalendar(OFF);
    newer.sync = { last_attempt: success, last_success: success };
    newer.days[0].stops.push({ ...newer.days[0].stops[0], id: 's9', name: 'Added elsewhere' });
    newer.trip.name = 'Mexico City, again';
    route([withCalendar(OFF), newer], { syncBody: { last_attempt: success, last_success: success } });
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await screen.findByText('Synced 5 min ago');
    const plansBefore = globalThis.fetch.mock.calls.filter(([u]) => String(u).includes('/api/trip/plan')).length;
    await userEvent.click(screen.getByRole('button', { name: 'Refresh from Notion' }));
    expect(await screen.findByText('Already up to date with Notion.')).toBeInTheDocument();
    expect(await screen.findByText('Synced just now')).toBeInTheDocument();
    const plansAfter = globalThis.fetch.mock.calls.filter(([u]) => String(u).includes('/api/trip/plan')).length;
    expect(plansAfter).toBe(plansBefore + 1);
    expect(await screen.findByRole('heading', { name: 'Mexico City, again' })).toBeInTheDocument();
  });

  it('turns the calendar on with one tap', async () => {
    const ON = { enabled: true, events: 23, available: { ok: true, reason: '' },
      last: { ok: true, at: minutesAgo(0), message: '23 added, 0 updated, 0 removed' } };
    const posts = route([withCalendar(OFF), withCalendar(ON)], { calendarBody: ON });
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await openTab('More');
    await userEvent.click(await screen.findByRole('button', { name: /Add the trip to my calendar/ }));
    expect(posts).toEqual([['/api/trip/calendar', { enabled: true }]]);
    expect(await screen.findByText(/23 events in Google Calendar/)).toBeInTheDocument();
  });

  it('cannot be turned on before Google Calendar is connected, and says where', async () => {
    route([withCalendar({ ...OFF, available: { ok: false,
      reason: 'Google Calendar is not connected. Connect it once in Date Night’s settings; the trip uses the same account.' } })]);
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await openTab('More');
    expect(await screen.findByRole('button', { name: /Add the trip to my calendar/ })).toBeDisabled();
    expect(screen.getByText(/Connect it once in Date Night’s settings/)).toBeInTheDocument();
  });

  it('turning off takes two taps, because it removes events', async () => {
    const ON = { enabled: true, events: 23, available: { ok: true, reason: '' }, last: { ok: true, at: minutesAgo(1), message: 'already up to date' } };
    const posts = route([withCalendar(ON), withCalendar(OFF)], { calendarBody: OFF });
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await openTab('More');
    await userEvent.click(await screen.findByRole('button', { name: 'Turn off' }));
    expect(posts).toEqual([]);
    await userEvent.click(screen.getByRole('button', { name: 'Remove all 23 from my calendar' }));
    expect(posts).toEqual([['/api/trip/calendar', { enabled: false }]]);
  });
});

describe('editing from the app', () => {
  // The fixture's stop is on Sat Oct 24; from that day on the plan opens on
  // today and the stop was off screen, so these failed from Oct 25, 2026 by
  // the calendar alone. The clock is the day before the trip, when they
  // were written.
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date(2026, 9, 22, 12, 0));
  });
  afterEach(() => { vi.useRealTimers(); });

  function editPlan() {
    const p = syncedPlan();
    p.calendar = { enabled: false, events: 0, last: null, available: { ok: true, reason: '' } };
    const mauro = stop('m', 'Aperitivo at Bar Mauro', '2026-10-24', { booking_state: 'To book', starts: 1110, ends: 1170,
      exact: true, time: '~6:30pm', notes: 'Tiny seated bar.',
      booking: { status: 'pending', detail: 'requested', by: null, phrase: '', rank: 3, place: null } });
    p.days = [{ date: '2026-10-24', label: 'Sat Oct 24', stops: [mauro] }, ...p.days];
    return p;
  }

  function routes() {
    const calls = [];
    globalThis.fetch = vi.fn(async (url, options = {}) => {
      const method = options.method || 'GET';
      const path = String(url);
      if (path.includes('/api/trip/nearby')) {
        return { ok: true, status: 200, json: async () => ({ radius_m: 1500, count: 1, approximate: false, places: [{
          id: 'place-bijou', name: 'Bijou Drinkery Room', status: 'Want to go', type: 'Bars & cantinas', friends: [],
          lat: 19.41, lon: -99.17, distance_m: 400, walk_min: 6, approximate: false, rank: 1,
          open: { status: 'open', minutes_left: 200, closing_soon: false }, endorsement: { lists: ['Blake'] } }] }) };
      }
      if (method !== 'GET') {
        calls.push([method, path, options.body ? JSON.parse(options.body) : null]);
        const body = path.endsWith('/api/trip/stops') ? { id: 'new-stop' } : path.endsWith('/booked') ? { undo: 'press-1' } : {};
        return { ok: true, status: 200, json: async () => body };
      }
      return { ok: true, status: 200, json: async () => editPlan() };
    });
    return calls;
  }

  it('marks a stop booked, with its confirmation, and Undo takes that back', async () => {
    const calls = routes();
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await userEvent.click(await screen.findByRole('button', { name: /Aperitivo at Bar Mauro/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Mark booked' }));
    await userEvent.type(screen.getByRole('textbox', { name: 'Confirmation' }), 'WhatsApp OK for 2');
    await userEvent.click(screen.getByRole('button', { name: 'Save as booked' }));
    expect(calls).toEqual([['POST', '/api/trip/stops/m/booked', { confirmation: 'WhatsApp OK for 2', opened: '' }]]);
    expect(await screen.findByText('Aperitivo at Bar Mauro: booked')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(screen.queryByText('Aperitivo at Bar Mauro: booked')).not.toBeInTheDocument());
    expect(calls[1]).toEqual(['POST', '/api/trip/stops/m/booked/undo', { undo: 'press-1' }]);
  });

  it('marks a stop booked with the confirmation untouched, and leaves it out', async () => {
    const calls = routes();
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await userEvent.click(await screen.findByRole('button', { name: /Aperitivo at Bar Mauro/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Mark booked' }));
    await userEvent.click(screen.getByRole('button', { name: 'Save as booked' }));
    expect(await screen.findByText('Aperitivo at Bar Mauro: booked')).toBeInTheDocument();
    expect(calls).toEqual([['POST', '/api/trip/stops/m/booked', {}]]);
  });

  it('refused because Notion has another confirmation: says which, keeps what was typed, and a second press replaces it', async () => {
    const calls = routes();
    const plain = globalThis.fetch;
    let inNotion = '';                                          // what the plan says; the server's copy follows the refusal
    globalThis.fetch = vi.fn(async (url, options = {}) => {
      const answer = await plain(url, options);
      if ((options.method || 'GET') === 'GET') {
        if (String(url).includes('/nearby')) return answer;
        const plan = await answer.json();
        plan.days[0].stops[0].confirmation = inNotion;
        return { ok: true, status: 200, json: async () => plan };
      }
      if (!String(url).endsWith('/booked') || calls.at(-1)[2].opened === 'XYZ-9') return answer;
      inNotion = 'XYZ-9';
      return { ok: false, status: 409, statusText: 'Conflict',
        json: async () => ({ detail: { error: 'Notion now says “XYZ-9”.', confirmation: 'XYZ-9' } }) };
    });
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await userEvent.click(await screen.findByRole('button', { name: /Aperitivo at Bar Mauro/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Mark booked' }));
    await userEvent.type(screen.getByRole('textbox', { name: 'Confirmation' }), 'ABC-1');
    await userEvent.click(screen.getByRole('button', { name: 'Save as booked' }));
    expect(await screen.findByText('Notion now says “XYZ-9”.')).toBeInTheDocument();
    expect(await screen.findByText('XYZ-9')).toBeInTheDocument();                       // the plan was read again
    expect(screen.getByRole('textbox', { name: 'Confirmation' })).toHaveValue('ABC-1');
    await userEvent.click(screen.getByRole('button', { name: 'Save as booked' }));
    expect(await screen.findByText('Aperitivo at Bar Mauro: booked')).toBeInTheDocument();
    expect(calls.map((c) => c[2])).toEqual([{ confirmation: 'ABC-1', opened: '' }, { confirmation: 'ABC-1', opened: 'XYZ-9' }]);
  });

  it('fills the confirmation when Mark booked is tapped, not when the stop was first drawn', async () => {
    routes();
    const plain = globalThis.fetch;
    let inNotion = '';
    globalThis.fetch = vi.fn(async (url, options = {}) => {
      const answer = await plain(url, options);
      if ((options.method || 'GET') !== 'GET' || String(url).includes('/nearby')) return answer;
      const plan = await answer.json();
      plan.days[0].stops[0].confirmation = inNotion;
      return { ok: true, status: 200, json: async () => plan };
    });
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await userEvent.click(await screen.findByRole('button', { name: /Aperitivo at Bar Mauro/ }));
    await screen.findByRole('button', { name: 'Mark booked' });
    inNotion = 'XYZ-9';
    act(() => { document.dispatchEvent(new Event('visibilitychange')); });
    await screen.findByText('XYZ-9');
    await userEvent.click(screen.getByRole('button', { name: 'Mark booked' }));
    expect(screen.getByRole('textbox', { name: 'Confirmation' })).toHaveValue('XYZ-9');
  });

  it('changes a time, which goes to Notion as a clock time', async () => {
    const calls = routes();
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await userEvent.click(await screen.findByRole('button', { name: /Aperitivo at Bar Mauro/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Edit time & notes' }));
    const clock = screen.getByLabelText('Time');
    await userEvent.clear(clock);
    await userEvent.type(clock, '19:00');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(calls[0][0]).toBe('PATCH');
    expect(calls[0][1]).toBe('/api/trip/stops/m');
    // Only what changed: an untouched Date keeps its end, untouched Notes keep Notion's copy (review 2026-11-15).
    expect(calls[0][2]).toEqual({ clock: '19:00' });
  });

  it('changes only the notes, and sends nothing else', async () => {
    const calls = routes();
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await userEvent.click(await screen.findByRole('button', { name: /Aperitivo at Bar Mauro/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Edit time & notes' }));
    await userEvent.type(screen.getByRole('textbox', { name: 'Notes' }), ' Cash only.');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(calls).toEqual([['PATCH', '/api/trip/stops/m', { notes: 'Tiny seated bar. Cash only.' }]]);
  });

  it('offers Undo after an edit, which writes back only what was changed', async () => {
    const calls = routes();
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await userEvent.click(await screen.findByRole('button', { name: /Aperitivo at Bar Mauro/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Edit time & notes' }));
    const clock = screen.getByLabelText('Time');
    await userEvent.clear(clock);
    await userEvent.type(clock, '19:00');
    await userEvent.type(screen.getByRole('textbox', { name: 'Notes' }), ' Cash only.');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByText('Aperitivo at Bar Mauro: saved')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(screen.queryByText('Aperitivo at Bar Mauro: saved')).not.toBeInTheDocument());
    expect(calls).toEqual([
      ['PATCH', '/api/trip/stops/m', { clock: '19:00', notes: 'Tiny seated bar. Cash only.' }],
      ['PATCH', '/api/trip/stops/m', { clock: '18:30', notes: 'Tiny seated bar.' }],
    ]);
  });

  // Taking the time out drops the end with it, and the server's edit has no way to write an end: an Undo would
  // bring the stop back an hour long.
  it.each([[60, true], [90, false]])('taking the time out of a stop %i minutes long: Undo offered is %s', async (length, offered) => {
    routes();
    const plain = globalThis.fetch;
    globalThis.fetch = vi.fn(async (url, options = {}) => {
      const answer = await plain(url, options);
      if ((options.method || 'GET') !== 'GET' || String(url).includes('/nearby')) return answer;
      const plan = await answer.json();
      plan.days[0].stops[0].ends = plan.days[0].stops[0].starts + length;
      return { ok: true, status: 200, json: async () => plan };
    });
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await userEvent.click(await screen.findByRole('button', { name: /Aperitivo at Bar Mauro/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Edit time & notes' }));
    await userEvent.clear(screen.getByLabelText('Time'));
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByText('Aperitivo at Bar Mauro: saved')).toBeInTheDocument();
    expect(Boolean(screen.queryByRole('button', { name: 'Undo' }))).toBe(offered);
  });

  async function removeAnAddedStop() {
    const calls = routes();
    const plain = globalThis.fetch;
    globalThis.fetch = vi.fn(async (url, options = {}) => {
      const answer = await plain(url, options);
      if ((options.method || 'GET') !== 'GET' || String(url).includes('/nearby')) return answer;
      const plan = await answer.json();
      plan.days[0].stops[0].added_here = true;
      return { ok: true, status: 200, json: async () => plan };
    });
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await userEvent.click(await screen.findByRole('button', { name: /Aperitivo at Bar Mauro/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Remove' }));
    expect(await screen.findByText('Aperitivo at Bar Mauro: removed')).toBeInTheDocument();
    return calls;
  }

  it('offers Undo after a stop is removed, which puts it back', async () => {
    const calls = await removeAnAddedStop();
    await userEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(screen.queryByText('Aperitivo at Bar Mauro: removed')).not.toBeInTheDocument());
    expect(calls.map(([method, path]) => [method, path])).toEqual([
      ['DELETE', '/api/trip/stops/m'], ['POST', '/api/trip/stops/m/restore']]);
  });

  it('offers the partner Undo for a stop they removed', async () => {
    setViewer({ person: 'partner' });
    try {
      const calls = await removeAnAddedStop();
      await userEvent.click(screen.getByRole('button', { name: 'Undo' }));
      await waitFor(() => expect(calls.at(-1)).toEqual(expect.arrayContaining(['POST', '/api/trip/stops/m/restore'])));
    } finally {
      setViewer({ person: 'owner' });
    }
  });

  it('says so when the server cannot undo a booking, and offers no Undo', async () => {
    routes();
    const plain = globalThis.fetch;
    globalThis.fetch = vi.fn(async (url, options = {}) => (String(url).endsWith('/booked')
      ? { ok: true, status: 200, json: async () => ({ undo: null }) } : plain(url, options)));
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await userEvent.click(await screen.findByRole('button', { name: /Aperitivo at Bar Mauro/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Mark booked' }));
    await userEvent.click(screen.getByRole('button', { name: 'Save as booked' }));
    expect(await screen.findByText('Aperitivo at Bar Mauro: booked. This one can only be undone in Notion.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Undo' })).not.toBeInTheDocument();
  });

  it('offers the partner Undo for a booking they made', async () => {
    setViewer({ person: 'partner' });
    try {
      const calls = routes();
      render(<MemoryRouter><TripApp /></MemoryRouter>);
      await userEvent.click(await screen.findByRole('button', { name: /Aperitivo at Bar Mauro/ }));
      await userEvent.click(screen.getByRole('button', { name: 'Mark booked' }));
      await userEvent.click(screen.getByRole('button', { name: 'Save as booked' }));
      expect(await screen.findByText('Aperitivo at Bar Mauro: booked')).toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', { name: 'Undo' }));
      await waitFor(() => expect(calls.at(-1)).toEqual(['POST', '/api/trip/stops/m/booked/undo', { undo: 'press-1' }]));
    } finally {
      setViewer({ person: 'owner' });
    }
  });

  it('saves nothing when nothing was changed', async () => {
    const calls = routes();
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await userEvent.click(await screen.findByRole('button', { name: /Aperitivo at Bar Mauro/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Edit time & notes' }));
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(calls).toEqual([]);
    expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument();
  });

  describe('what was typed and not saved (2026-12-28)', () => {
    beforeEach(() => { drafts.clear(); });

    /** The screen over a stop whose fields a test may change, as Notion or the other phone would. */
    function screenOf(first = {}) {
      const calls = routes();
      const plain = globalThis.fetch;
      const now = { fields: first, answer: null };
      globalThis.fetch = vi.fn(async (url, options = {}) => {
        const answer = await plain(url, options);
        if ((options.method || 'GET') !== 'GET') return now.answer ? now.answer(answer) : answer;
        if (String(url).includes('/nearby')) return answer;
        const plan = await answer.json();
        Object.assign(plan.days[0].stops[0], now.fields);
        return { ok: true, status: 200, json: async () => plan };
      });
      render(<MemoryRouter><TripApp /></MemoryRouter>);
      return { calls, now };
    }
    const toggle = async () => userEvent.click(await screen.findByRole('button', { name: /Aperitivo at Bar Mauro/ }));
    const press = async (name) => userEvent.click(await screen.findByRole('button', { name }));
    const EDIT = 'Edit time & notes';
    const notes = () => screen.getByRole('textbox', { name: 'Notes' });
    const field = () => screen.getByRole('textbox', { name: 'Confirmation' });
    const change = async (now, fields) => {
      now.fields = { ...now.fields, ...fields };
      await act(async () => { document.dispatchEvent(new Event('visibilitychange')); });
    };
    const slow = (now) => {
      let finish;
      now.answer = (answer) => new Promise((resolve) => { finish = () => resolve(answer); });
      return () => act(async () => { now.answer = null; finish(); });
    };
    const closed = (name) => waitFor(() => expect(screen.queryByRole('group', { name })).not.toBeInTheDocument());

    it('is filled in when Edit is opened again after the stop was closed, says so, and saves only that', async () => {
      const { calls } = screenOf();
      await toggle();
      await press(EDIT);
      await userEvent.type(notes(), ' Cash only.');
      await toggle();
      await closed('Edit time and notes');
      await toggle();
      await press(EDIT);
      expect(notes()).toHaveValue('Tiny seated bar. Cash only.');
      expect(screen.getByText(/What you typed before/)).toHaveTextContent(/^What you typed before and didn’t save is filled in\.$/);
      await press('Save');
      await closed('Edit time and notes');
      expect(calls).toEqual([['PATCH', '/api/trip/stops/m', { notes: 'Tiny seated bar. Cash only.' }]]);
      expect(drafts.size).toBe(0);
    });

    it('is forgotten on Discard it, which shows the stop as it is, and on Cancel', async () => {
      screenOf();
      await toggle();
      for (const forget of ['Discard it', 'Cancel']) {
        await press(EDIT);
        await userEvent.type(notes(), ' Cash only.');
        await toggle();
        await toggle();
        await press(EDIT);
        await press(forget);
        if (forget === 'Discard it') {
          expect(notes()).toHaveValue('Tiny seated bar.');
          expect(screen.queryByText(/What you typed before/)).not.toBeInTheDocument();
          await press('Cancel');
        }
        expect(drafts.size).toBe(0);
      }
      await press(EDIT);
      expect(notes()).toHaveValue('Tiny seated bar.');
    });

    it('says what changed since, goes on saying it, and leaves the newer values elsewhere alone', async () => {
      const { calls, now } = screenOf();
      await toggle();
      await press(EDIT);
      await userEvent.type(notes(), ' Cash only.');
      await toggle();
      await change(now, { time: 'after dark' });
      await toggle();
      await press(EDIT);
      expect(screen.getByText(/didn’t save is filled in\. The stop has changed since\./)).toBeInTheDocument();
      expect(screen.getByLabelText('Time, in words')).toHaveValue('after dark');
      await toggle();
      await change(now, { notes: 'Now a bigger bar.' });
      for (const more of [' Really.', ' Yes.']) {
        await toggle();
        await press(EDIT);
        expect(screen.getByText(/Some of what you typed was changed since, so check before you save\./)).toBeInTheDocument();
        await userEvent.type(notes(), more);
        await toggle();
      }
      await toggle();
      await press(EDIT);
      await press('Save');
      expect(calls[0][2]).toEqual({ notes: 'Tiny seated bar. Cash only. Really. Yes.' });
    });

    it('Mark booked: the typing comes back over the value it began from, so a newer one is still refused', async () => {
      const { calls, now } = screenOf({ confirmation: 'OLD-1' });
      await toggle();
      await press('Mark booked');
      await userEvent.clear(field());
      await userEvent.type(field(), 'ABC-1');
      await toggle();
      await change(now, { confirmation: 'XYZ-9' });
      await toggle();
      await press('Mark booked');
      expect(field()).toHaveValue('ABC-1');
      expect(screen.getByText(/Some of what you typed was changed since/)).toBeInTheDocument();
      now.answer = () => ({ ok: false, status: 409, statusText: 'Conflict',
        json: async () => ({ detail: { error: 'Notion now says “XYZ-9”.', confirmation: 'XYZ-9' } }) });
      await press('Save as booked');
      expect(await screen.findByText('Notion now says “XYZ-9”.')).toBeInTheDocument();
      now.answer = null;
      // Shown, it is what the typing is over now: after another visit too.
      await toggle();
      await toggle();
      await press('Mark booked');
      await press('Save as booked');
      await closed('Mark booked');
      expect(calls.map((c) => c[2])).toEqual([{ confirmation: 'ABC-1', opened: 'OLD-1' }, { confirmation: 'ABC-1', opened: 'XYZ-9' }]);
      expect(drafts.size).toBe(0);
    });

    it('a refusal that comes after the stop was closed was not seen, and does not count as seen', async () => {
      const { calls, now } = screenOf();
      await toggle();
      await press('Mark booked');
      await userEvent.type(field(), 'ABC-1');
      const finish = slow(now);
      const late = now.answer;
      now.answer = () => late({ ok: false, status: 409, statusText: 'Conflict',
        json: async () => ({ detail: { error: 'Notion now says “XYZ-9”.', confirmation: 'XYZ-9' } }) });
      await press('Save as booked');
      await toggle();
      await finish();
      await toggle();
      await press('Mark booked');
      await press('Save as booked');
      expect(calls.at(-1)[2]).toEqual({ confirmation: 'ABC-1', opened: '' });
    });

    it('typed while a save was going, it outlives that save, whose own values are not news', async () => {
      const { calls, now } = screenOf();
      await toggle();
      await press(EDIT);
      await userEvent.type(notes(), ' One. ');               // Notion answers without the last space
      const finish = slow(now);
      await press('Save');
      await userEvent.type(notes(), 'Two.');
      now.fields = { notes: 'Tiny seated bar. One.' };
      await finish();
      expect(await screen.findByText('Aperitivo at Bar Mauro: saved')).toBeInTheDocument();
      expect(notes()).toHaveValue('Tiny seated bar. One. Two.');
      await toggle();
      await toggle();
      await press(EDIT);
      expect(notes()).toHaveValue('Tiny seated bar. One. Two.');
      expect(screen.queryByText(/changed since/)).not.toBeInTheDocument();
      await press('Save');
      expect(calls.at(-1)[2]).toEqual({ notes: 'Tiny seated bar. One. Two.' });
    });

    it('opened again and left alone while a save was going, the save closes it', async () => {
      const { now } = screenOf();
      await toggle();
      await press(EDIT);
      await userEvent.type(notes(), ' One.');
      const finish = slow(now);
      await press('Save');
      await toggle();
      await toggle();
      await press(EDIT);
      await finish();
      await closed('Edit time and notes');
      expect(drafts.size).toBe(0);
    });

    it('a confirmation typed before the stop was booked elsewhere can still be reached', async () => {
      const { now } = screenOf();
      await toggle();
      await press('Mark booked');
      await userEvent.type(field(), 'ABC-1');
      await toggle();
      await change(now, { booking_state: 'Booked', confirmation: 'XYZ-9', booking: { status: 'booked', detail: '', by: null, phrase: '', rank: 9, place: null } });
      await toggle();
      await press('Mark booked');
      expect(field()).toHaveValue('ABC-1');
      expect(screen.getByText(/Some of what you typed was changed since/)).toBeInTheDocument();
    });
  });

  const BIJOU = { id: 'place-bijou', name: 'Bijou Drinkery Room', status: 'Want to go', type: 'Bars & cantinas',
    zone: 'Condesa (home)', neighborhood: 'Hipódromo', tier: 'worth', rec: 'two', lists: ['Blake', 'Casey'],
    friends: [{ who: 'Blake', said: 'My favorite speakeasy.' }], lat: 19.41, lon: -99.17, days: [], open: 'open' };

  function withPlaces(calls) {
    const plain = globalThis.fetch;
    globalThis.fetch = vi.fn(async (url, options = {}) => (String(url).includes('/api/trip/places?')
      ? { ok: true, status: 200, json: async () => ({ places: [BIJOU] }) }
      : plain(url, options)));
    return calls;
  }

  async function openBijou() {
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await openTab('Explore');
    await userEvent.click(await screen.findByRole('button', { name: /Bijou Drinkery Room/ }));
    return screen.findByRole('dialog', { name: /Bijou Drinkery Room/ });
  }

  it('adds a place to a day from its sheet, and Undo takes it back out', async () => {
    const calls = withPlaces(routes());
    const sheet = await openBijou();
    await userEvent.click(within(sheet).getByRole('button', { name: 'Add to a day' }));
    await userEvent.selectOptions(within(sheet).getByRole('combobox'), '2026-10-24');
    await userEvent.click(within(sheet).getByRole('button', { name: 'Add to the plan' }));
    expect(calls[0]).toEqual(['POST', '/api/trip/stops', { place_id: 'place-bijou', day: '2026-10-24', clock: null }]);
    await screen.findByText('Added Bijou Drinkery Room to Sat Oct 24');
    await userEvent.click(screen.getByRole('button', { name: 'Undo' }));
    expect(calls[1]).toEqual(['DELETE', '/api/trip/stops/new-stop', null]);
  });

  it('Show driver opens over the sheet, and closing it leaves the sheet where it was', async () => {
    withPlaces(routes());
    const withAddress = globalThis.fetch;
    globalThis.fetch = vi.fn(async (url, options = {}) => (String(url).includes('/api/trip/places?')
      ? { ok: true, status: 200, json: async () => ({ places: [{ ...BIJOU, address: 'Tabasco 300' }] }) }
      : withAddress(url, options)));
    const sheet = await openBijou();
    await userEvent.click(within(sheet).getByRole('button', { name: 'Show driver' }));
    const card = screen.getByRole('dialog', { name: /For the driver/ });
    expect(card).toHaveTextContent('Tabasco 300');
    await userEvent.click(within(card).getByRole('button', { name: 'Done' }));
    expect(screen.queryByRole('dialog', { name: /For the driver/ })).toBeNull();
    expect(screen.getByRole('dialog', { name: /Bijou Drinkery Room/ })).toBeInTheDocument();
  });

  it('Skip, and Undo puts back what was there', async () => {
    const calls = withPlaces(routes());
    const sheet = await openBijou();
    await userEvent.click(within(sheet).getByRole('button', { name: 'Skip' }));
    expect(calls[0]).toEqual(['POST', '/api/trip/places/place-bijou/status', { status: 'Skip' }]);
    await userEvent.click(await screen.findByRole('button', { name: 'Undo' }));
    expect(calls[1]).toEqual(['POST', '/api/trip/places/place-bijou/status', { status: 'Want to go' }]);
  });

  it('the ♥ is Notion’s Want to go, so tapping a saved place clears it', async () => {
    const calls = withPlaces(routes());
    const sheet = await openBijou();
    const save = within(sheet).getByRole('button', { name: /Saved/ });
    expect(save).toHaveAttribute('aria-pressed', 'true');
    await userEvent.click(save);
    expect(calls[0]).toEqual(['POST', '/api/trip/places/place-bijou/status', { status: null }]);
  });
});
