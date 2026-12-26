/**
 * The guide inside the trip screen: a day at a time with its headline and
 * warnings, what else is near, the crawls, the season and the booking count —
 * against the shapes `/api/trip/plan` returns with its `guide`.
 */
import { fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import TripApp from './App.jsx';

const minutesAgo = (n) => new Date(Date.now() - n * 60000).toISOString().replace(/\.\d+Z$/, 'Z');

function place(id, name, extra = {}) {
  return { id, url: null, name, type: 'Restaurants', zone: 'Coyoacán', neighborhood: 'Coyoacán', priority: null,
    status: null, hours: '', how_to_book: '', reserve: false, friends: [], lists: [], rec: 'research',
    tier: 'none', lat: 19.35, lon: -99.16, google_place_id: null, ...extra };
}

const MAGUEY = place('maguey', 'Corazón de Maguey', { google_place_id: 'ChIJmaguey' });
const DANZANTES = place('danzantes', 'Los Danzantes', { tier: 'must', lists: ['Avery'], rec: 'lead',
  website: 'https://losdanzantes.com', phone: '+52 55 5658 6054', rating: 4.5, reviews: 6180, price: '$$$',
  review_summary: 'Praised for the mezcal; slow service at peak.', categories: ['Restaurant', 'Mezcalería'],
  friends: [{ who: 'Avery', said: 'The mezcal list is the point.' }], accolades: 'Michelin recommended',
  reserve: true, how_to_book: 'opentable.com.mx/r/los-danzantes-coyoacan' });
const SAINT = place('saint', 'Saint', { google_place_id: 'ChIJsaint', neighborhood: 'Condesa' });

function stop(id, name, date, extra = {}) {
  return { id, url: null, name, date, day: null, time: '', order: 1, kind: 'Eat', address: '', link: null,
    notes: '', cost: '', optional: false, booking_state: 'No booking needed', confirmation: '', places: [], open: [],
    booking: { status: 'none-needed', detail: '', by: null, phrase: '', rank: 9, place: null }, ...extra };
}

function plan() {
  const success = { id: 3, ok: true, finished_at: minutesAgo(5), trip_name: 'Mexico City',
    itinerary_rows: 3, place_rows: 875, missing_properties: [], error: null };
  return {
    synced: true, configured: true, missing: [], today: '2026-10-18',
    sync: { last_success: success, last_attempt: success },
    trip: { name: 'Mexico City', start: '2026-10-28', end: '2026-10-31', days_until: 10 },
    counts: { stops: 3, places: 875, booked: 1, to_book: 0, issues: 0 },
    to_book: [], issues: [], events: [],
    reminders: [{ stop: 'Ballet Folklórico on the lake', stop_id: 'b1', date: '2026-10-30', minute: 1230, kind: 'cancel',
      text: 'Last moment to cancel or change without a fee. No refunds.', days_left: 12 }],
    days: [
      { date: '2026-10-28', label: 'Wed Oct 28', title: 'Coyoacán + Em’s counter',
        warnings: ['Early start tomorrow: Templo Mayor at 06:30.'],
        also_near: [{ place_id: 'danzantes', near: 'Lunch at Corazón de Maguey', distance_m: 60, walk_min: 1 }],
        stops: [stop('w1', 'Lunch at Corazón de Maguey', '2026-10-28', { time: '13:00', places: [MAGUEY],
          notes: 'Coffee after at Café Avellaneda.' })] },
      { date: '2026-10-31', label: 'Sat Oct 31', title: 'Parade, Ballet Folklórico, Voraz', warnings: [], also_near: [],
        stops: [stop('b1', 'Ballet Folklórico on the lake', '2026-10-31', { time: '19:00', kind: 'Día de Muertos',
          booking_state: 'Booked', booking: { status: 'booked', detail: 'booked', by: null, phrase: '', rank: 8, place: null },
          reservation: { status: 'Booked', number: '5-10000/MX2', platform: 'Ticketmaster', party: 2, name: 'Alex Rivera',
            deposit: 'None', policy: 'No refunds.', contact: '', manage: 'https://www.ticketmaster.com.mx/my-account',
            cancel_by: { date: '2026-10-30', minute: 1230 }, reconfirm_by: null } }),
        stop('v1', 'Voraz', '2026-10-31', { booking_state: 'To book',
          booking: { status: 'open', detail: 'bookable now', by: null, phrase: '', rank: 2, place: null } })] },
    ],
    guide: {
      place_index: { danzantes: DANZANTES, saint: SAINT },
      worth_booking: ['danzantes'],
      crawls: [{ id: 'condesa', name: 'Condesa from your door', when: 'Any evening', stops: [
        { name: 'Saint', tip: 'pastry stop', place_id: 'saint' },
        { name: 'Corazón de Maguey', tip: 'mezcal', place_id: 'maguey' },
        { name: 'Fünk Club', tip: 'techno, if you’re still going', place_id: null },
      ] }],
      muertos: [
        { from: '2026-10-31', to: '2026-10-31', when: 'Sat Oct 31', time: '7:00pm', name: 'Ballet Folklórico on the lake',
          note: 'Arrive 6:00–6:15.', skipped: '', big: true, place_ids: [], state: 'booked', on_now: false,
          stop: { id: 'b1', date: '2026-10-31', time: '19:00', name: 'Ballet Folklórico on the lake', starts: 1140 } },
        { from: '2026-10-31', to: '2026-11-02', when: 'Oct 31 → Nov 2', time: 'night', name: 'Mixquic vigil',
          note: 'Candle-lit.', skipped: 'The Nov 1 night clashes with Sartoria.', big: false, place_ids: [],
          state: 'skipped', on_now: false, stop: null },
      ],
    },
  };
}

beforeEach(() => {
  vi.restoreAllMocks();
  // The phone's clock is the fixture's day (plan().today), not the real one:
  // on Oct 28 the real clock reached the fixture's trip and its day strip
  // said "Today" where the test reads "Wed 28 October".
  vi.useFakeTimers({ shouldAdvanceTime: true });
  vi.setSystemTime(new Date(2026, 9, 18, 12, 0));
  globalThis.localStorage?.clear();
  globalThis.history?.replaceState(null, '', '/');
  globalThis.fetch = vi.fn(async () => ({ ok: true, status: 200, json: async () => plan() }));
});afterEach(() => { vi.useRealTimers(); });


async function openTab(name) {
  await userEvent.click(await screen.findByRole('button', { name: new RegExp(`^${name}`) }));
}

describe('a day at a time', () => {
  it('opens on the first day before the trip, with its headline and warning', async () => {
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    expect(await screen.findByRole('heading', { name: 'Coyoacán + Em’s counter' })).toBeInTheDocument();
    expect(screen.getByRole('note')).toHaveTextContent('Early start tomorrow: Templo Mayor at 6:30am.');
    // The note shows, cut short, without opening the stop.
    expect(screen.getByText('Coffee after at Café Avellaneda.')).toBeInTheDocument();
  });

  it('another day from the strip, remembered on this phone', async () => {
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await userEvent.click(await screen.findByRole('button', { name: 'Sat 31 October' }));
    expect(screen.getByRole('heading', { name: 'Parade, Ballet Folklórico, Voraz' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Sat 31 October' })).toHaveAttribute('aria-pressed', 'true');
    expect(JSON.parse(globalThis.localStorage.getItem('trip.day')).day).toBe('2026-10-31');
  });

  it('a day chosen yesterday is not today’s: the Plan opens on its own day again', async () => {
    globalThis.localStorage.setItem('trip.day', JSON.stringify({ day: '2026-10-31', on: '2026-10-17' }));
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    expect(await screen.findByRole('heading', { name: 'Coyoacán + Em’s counter' })).toBeInTheDocument();
  });

  it('a mouse drags the strip without choosing the day it lets go on', async () => {
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    const sat = await screen.findByRole('button', { name: 'Sat 31 October' });
    const strip = screen.getByRole('navigation', { name: 'Days' });
    const mouse = { pointerType: 'mouse', pointerId: 1, button: 0 };
    fireEvent.pointerDown(sat, { ...mouse, clientX: 300 });
    fireEvent.pointerMove(strip, { ...mouse, clientX: 220 });
    fireEvent.pointerUp(strip, { ...mouse, clientX: 220 });
    fireEvent.click(sat);
    expect(sat).toHaveAttribute('aria-pressed', 'false');
    // A click that was not the end of a drag still chooses.
    fireEvent.click(sat);
    expect(sat).toHaveAttribute('aria-pressed', 'true');
  });

  it('a tap that barely moves is still a tap', async () => {
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    const sat = await screen.findByRole('button', { name: 'Sat 31 October' });
    const mouse = { pointerType: 'mouse', pointerId: 1, button: 0 };
    fireEvent.pointerDown(sat, { ...mouse, clientX: 300 });
    fireEvent.pointerMove(sat, { ...mouse, clientX: 302 });
    fireEvent.pointerUp(sat, { ...mouse, clientX: 302 });
    fireEvent.click(sat);
    expect(sat).toHaveAttribute('aria-pressed', 'true');
  });

  it('the arrows only show when there are days to that side', async () => {
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await screen.findByRole('navigation', { name: 'Days' });
    // Nothing is laid out here, so nothing overflows and both stay hidden.
    const before = document.querySelector('button[aria-label="Earlier days"]');
    const after = document.querySelector('button[aria-label="Later days"]');
    expect(before).not.toBeNull();
    expect(after).not.toBeNull();
    expect(before.hidden).toBe(true);
    expect(after.hidden).toBe(true);
  });

  it('what else is near opens its sheet, friend’s words first', async () => {
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    const near = (await screen.findByRole('heading', { name: /Also good near/ })).closest('section');
    expect(within(near).getByText(/60 m from Corazón de Maguey/)).toBeInTheDocument();
    await userEvent.click(within(near).getByRole('button', { name: /Los Danzantes/ }));
    const sheet = await screen.findByRole('dialog', { name: /Los Danzantes/ });
    expect(within(sheet).getByText('The mezcal list is the point.')).toBeInTheDocument();
    expect(within(sheet).getByText('Michelin recommended')).toBeInTheDocument();
    expect(within(sheet).getByText('Reserve ahead')).toBeInTheDocument();
    expect(within(sheet).getByText('★ 4.5 (6,180) · $$$ on Google')).toBeInTheDocument();
    expect(within(sheet).getByText('Praised for the mezcal; slow service at peak.')).toBeInTheDocument();
    expect(within(sheet).getByText(/Restaurant, Mezcalería/)).toBeInTheDocument();
    expect(within(sheet).getByRole('link', { name: 'Website →' })).toHaveAttribute('href', 'https://losdanzantes.com');
    expect(within(sheet).getByRole('link', { name: 'Call →' })).toHaveAttribute('href', 'tel:+525556586054');
    await userEvent.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('a stop’s place opens its sheet, which leads back to the day', async () => {
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await userEvent.click(await screen.findByRole('button', { name: /Sat 31 October/ }));
    await userEvent.click(await screen.findByRole('button', { name: 'Wed 28 October' }));
    await userEvent.click(screen.getByRole('button', { name: /Lunch at Corazón de Maguey/ }));
    await userEvent.click(screen.getByRole('button', { name: /^Corazón de Maguey/ }));
    const sheet = await screen.findByRole('dialog', { name: /Corazón de Maguey/ });
    await userEvent.click(within(sheet).getByRole('button', { name: /Wed Oct 28 · 1:00pm — Lunch at Corazón de Maguey/ }));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(screen.getByRole('heading', { name: 'Coyoacán + Em’s counter' })).toBeInTheDocument();
  });
});

describe('outside Notion', () => {
  it('the day carries its forecast, and peso amounts their dollars', async () => {
    const p = plan();
    p.days[0].stops[0].notes = 'Tasting menu MX$5,500 pp.';
    globalThis.fetch = vi.fn(async (url) => {
      const u = String(url);
      if (u.includes('/api/trip/weather')) {
        return { ok: true, status: 200, json: async () => ({ source: 'Open-Meteo', days: { '2026-10-28': {
          high: 75.9, low: 52.9, summary: '76°F / 53°F · rain likely from 15:00',
          hours: [{ h: 15, rain: 70 }, { h: 16, rain: 80 }, { h: 17, rain: 40 }] } } }) };
      }
      if (u.includes('/api/trip/fx')) {
        return { ok: true, status: 200, json: async () => ({ rate: 0.05427, date: '2026-10-18' }) };
      }
      return { ok: true, status: 200, json: async () => p };
    });
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    expect(await screen.findByText(/76°F \/ 53°F · rain likely from 3:00pm \(3:00pm–5:00pm\)/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Open-Meteo' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /Lunch at Corazón de Maguey/ }));
    expect(await screen.findByText(/MX\$5,500 \(≈US\$298\) pp/)).toBeInTheDocument();
    await openTab('More');
    await userEvent.click(screen.getByRole('button', { name: /^Pesos/ }));
    const box = screen.getByRole('textbox', { name: 'Pesos' });
    await userEvent.clear(box);
    await userEvent.type(box, '850');
    expect(screen.getByText('≈ US$46.13')).toBeInTheDocument();
  });
});

describe('crawls', () => {
  it('walks the route in order on Google Maps, from wherever you are', async () => {
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await userEvent.click(await screen.findByRole('button', { name: 'Crawls' }));
    await userEvent.click(screen.getByRole('button', { name: /Condesa from your door/ }));
    const route = new URL(screen.getByRole('link', { name: 'Walk the route →' }).href);
    expect(route.searchParams.get('travelmode')).toBe('walking');
    expect(route.searchParams.has('origin')).toBe(false);
    expect(route.searchParams.get('destination')).toMatch(/^Fünk Club/);
    expect(route.searchParams.get('waypoints').split('|').map((w) => w.split(',')[0])).toEqual(['Saint', 'Corazón de Maguey']);
    // Place ids only when every waypoint has one — Google matches them one for one.
    expect(route.searchParams.get('waypoint_place_ids')).toBe('ChIJsaint|ChIJmaguey');
    // A name Notion no longer has still shows, as text.
    expect(screen.getByText('Fünk Club')).toBeInTheDocument();
  });
});

describe('the season, booking and the rest', () => {
  it('the not-to-miss list, booked from the plan, and the crossed-off', async () => {
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await openTab('Muertos');
    expect(screen.getByText('Not to miss').closest('section')).toHaveTextContent('Ballet Folklórico on the lake');
    const ballet = screen.getAllByText('Ballet Folklórico on the lake').at(-1).closest('li');
    expect(within(ballet).getByText('Booked')).toBeInTheDocument();
    const mixquic = screen.getByText('Mixquic vigil').closest('li');
    expect(mixquic).toHaveClass('is-skipped');
    expect(within(mixquic).getByText('The Nov 1 night clashes with Sartoria.')).toBeInTheDocument();
  });

  it('how much is booked, and what is worth booking if a night opens up', async () => {
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await openTab('Book');
    expect(screen.getByText('1 of 2')).toBeInTheDocument();
    expect(screen.getByRole('progressbar', { name: 'Bookings made' })).toHaveAttribute('aria-valuenow', '1');
    const worth = screen.getByRole('heading', { name: /Worth booking if a night opens up/ }).closest('section');
    expect(within(worth).getByRole('button', { name: /Los Danzantes/ })).toBeInTheDocument();
    expect(within(worth).getByRole('link', { name: /OpenTable/ })).toBeInTheDocument();
  });

  it('a booking card carries what the venue asks for, and the deadline leads the Book tab', async () => {
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await openTab('Book');
    const deadlines = screen.getByRole('heading', { name: /Deadlines/ }).closest('section');
    expect(within(deadlines).getByText('Oct 30 8:30pm', { exact: false })).toBeInTheDocument();
    expect(within(deadlines).getByText('Cancel by')).toBeInTheDocument();
    const booked = screen.getByRole('heading', { name: /^Booked/ }).closest('section');
    expect(within(booked).getByText('#5-10000/MX2 · Ticketmaster · 2 people · under Alex Rivera')).toBeInTheDocument();
    expect(within(booked).getByText('Fri Oct 30, 8:30pm')).toBeInTheDocument();
    expect(within(booked).getByText('No refunds.')).toBeInTheDocument();
    expect(within(booked).queryByText('None')).toBeNull();          // "None" is not a deposit worth a line
    expect(within(booked).getByRole('link', { name: 'Manage booking →' }))
      .toHaveAttribute('href', 'https://www.ticketmaster.com.mx/my-account');
  });

  // The owner on the phone (2026-10-29): Hanky Panky's open stop said its booking
  // twice and its cancel terms four times, under labels too small to find.
  it('an open booked stop says each fact once, under a label, and folds the long terms', async () => {
    const p = plan();
    const ballet = p.days.find((d) => d.date === '2026-10-31').stops[0];
    Object.assign(ballet, {
      confirmation: 'Ticketmaster #5-10000/MX2, 2 people, under Alex Rivera',
      cost: 'MX$1,200 for the two seats, paid',
      places: [place('lake', 'Lago de Chapultepec', { how_to_book: 'ticketmaster.com.mx/ballet' })],
    });
    ballet.reservation.policy = 'Tickets are final: no refunds or exchanges, and a lost ticket is not replaced. '
      + 'Arrive 30 minutes before; the doors close at the start.';
    globalThis.fetch = vi.fn(async () => ({ ok: true, status: 200, json: async () => p }));
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await userEvent.click(await screen.findByRole('button', { name: /Sat 31 October/ }));
    const row = screen.getAllByRole('button', { name: /Ballet Folklórico on the lake/ })
      .find((b) => b.classList.contains('trip-stop-row'));
    await userEvent.click(row);
    const open = row.closest('li');
    expect(within(open).getAllByText(/5-10000\/MX2/)).toHaveLength(1);   // the Confirmation repeated it
    expect(within(open).queryByText('Confirmation')).toBeNull();
    expect(within(open).getByText('Cost')).toBeInTheDocument();
    expect(within(open).queryByText('How to book')).toBeNull();            // booked: the booking says how
    expect(within(open).queryByText(/doors close at the start/)).toBeNull();
    await userEvent.click(within(open).getByRole('button', { name: 'Policy' }));
    expect(within(open).getByText(/doors close at the start/)).toBeInTheDocument();
  });

  it('a cancel-by is listed on Book but not pushed on the Plan tab; a reconfirmation is both, and one tap', async () => {
    const p = plan();
    p.reminders = [
      { stop: 'Rosetta', stop_id: 'r1', date: '2026-10-26', minute: 885, kind: 'cancel', task: false,
        text: 'Last moment to cancel or change without a fee.', days_left: 8 },
      { stop: 'Em', stop_id: 'em', date: '2026-10-26', minute: 1290, kind: 'reconfirm', task: true,
        text: 'Reconfirm the booking: +52 55 5010 2030', days_left: 8 },
    ];
    const posts = [];
    globalThis.fetch = vi.fn(async (url, options = {}) => {
      if (options.method === 'POST') posts.push([String(url), JSON.parse(options.body)]);
      return { ok: true, status: 200, json: async () => (options.method === 'POST' ? {} : p) };
    });
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    const forgot = (await screen.findByRole('heading', { name: /Don’t forget/ })).closest('section');
    expect(within(forgot).getByText('Em')).toBeInTheDocument();
    expect(within(forgot).queryByText('Rosetta')).toBeNull();
    await openTab('Book');
    const deadlines = screen.getByRole('heading', { name: /Deadlines/ }).closest('section');
    expect(within(deadlines).getByText('Rosetta')).toBeInTheDocument();
    await userEvent.click(within(deadlines).getByRole('button', { name: 'Mark reconfirmed' }));
    expect(posts).toEqual([['/api/trip/stops/em/reservation', { status: 'Reconfirmed' }]]);
    expect(await screen.findByText('Em: reconfirmed')).toBeInTheDocument();
  });

  it('tonight: the evening booking, and what is open near it afterwards', async () => {
    const p = plan();
    p.days[1].stops[0].starts = 1140;
    p.days[1].stops[0].ends = 1260;
    p.days[1].stops[0].places = [place('lake', 'Lago Chapultepec', { lat: 19.4204, lon: -99.1906, zone: 'Chapultepec & Tacubaya' })];
    const asked = [];
    globalThis.fetch = vi.fn(async (url) => {
      if (String(url).includes('/api/trip/nearby')) {
        asked.push(new URL(String(url), 'http://x').searchParams);
        return { ok: true, status: 200, json: async () => ({ places: [{ id: 'fifty', name: 'Fifty Mils', priority: '🥈 Worth it',
          type: 'Bars & cantinas', neighborhood: 'Polanco', walk_min: 9, approximate: false, friends: [],
          open: { status: 'open', minutes_left: 120, closing_soon: false }, endorsement: { group: 'lead', lists: ['Avery'] } }] }) };
      }
      return { ok: true, status: 200, json: async () => p };
    });
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await userEvent.click(await screen.findByRole('button', { name: 'Sat 31 October' }));
    const tonight = screen.getByRole('complementary', { name: 'Tonight' });
    expect(within(tonight).getByRole('heading', { name: 'Ballet Folklórico on the lake' })).toBeInTheDocument();
    expect(await within(tonight).findByText('Fifty Mils')).toBeInTheDocument();
    // Asked at the booking's end, on its night, around its place, for bars that are open.
    const q = asked[0];
    expect([q.get('date'), q.get('minute'), q.get('kind'), q.get('open_only')]).toEqual(['2026-10-31', '1260', 'drink', 'true']);
    expect(Number(q.get('lat'))).toBeCloseTo(19.4204);
  });

  it('says which of the guide’s Notion databases were read, and how to fix one that was not', async () => {
    const p = plan();
    p.sync.last_success.guide = { days: { rows: 11 }, muertos: { rows: 14 }, crawls: { rows: 7 },
      crawl_stops: { error: 'Notion cannot see the database x.' } };
    globalThis.fetch = vi.fn(async () => ({ ok: true, status: 200, json: async () => p }));
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await openTab('More');
    const status = screen.getByRole('region', { name: 'The guide in Notion' });
    expect(within(status).getByText('11 rows')).toBeInTheDocument();
    expect(within(status).getByText(/Notion cannot see the database x/)).toBeInTheDocument();
    expect(within(status).getByText(/Connections/)).toBeInTheDocument();
  });

  it('a link to #explore opens that tab', async () => {
    globalThis.history.replaceState(null, '', '/trip#muertos');
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    expect(await screen.findByText('Not to miss')).toBeInTheDocument();
  });
});
