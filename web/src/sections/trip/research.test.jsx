/**
 * What the research pass of 2026-10-22 wrote into Notion, as the trip screen
 * shows it: the day's weather and notes, the stop's hours check, getting
 * there, what to bring and its backup, the extra plan checks, the place
 * card's honors and closed days, and the Muertos 2026 status. Values are the
 * live databases' own, shortened.
 */
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import TripApp from './App.jsx';
import { noteItems, sentences } from './Guide.jsx';

const minutesAgo = (n) => new Date(Date.now() - n * 60000).toISOString().replace(/\.\d+Z$/, 'Z');

function place(id, name, extra = {}) {
  return { id, url: null, name, type: 'Restaurants', zone: 'Centro', neighborhood: 'Centro', priority: null,
    status: null, hours: '', how_to_book: '', reserve: false, friends: [], lists: [], rec: 'research',
    tier: 'none', lat: 19.43, lon: -99.13, google_place_id: null, closed_days: [], michelin: [], good_for: [], ...extra };
}

function stop(id, name, date, extra = {}) {
  return { id, url: null, name, date, day: null, time: '', order: 1, kind: 'See', address: '', link: null,
    notes: '', cost: '', optional: false, booking_state: 'No booking needed', confirmation: '', places: [], open: [],
    who: ['Alex', 'Sam'], hours_check: null, getting_there: '', calendar_clash: '', setting: 'Indoor',
    duration: null, bring: [], backup: '',
    booking: { status: 'none-needed', detail: '', by: null, phrase: '', rank: 9, place: null }, ...extra };
}

const MAXIMO = place('maximo', 'Máximo Bistrot', {
  michelin: ['★'], fifty_best: "World's 50 Best Restaurants 2025 #46 · Latin America's 50 Best 2025 #39 (2025 = latest)",
  price: '$$$$', price_pp: 'Over MX$500 (OpenTable price band, Oct 2026)',
  closed_days: ['10-25', '11-01'], closed_on_trip_days: 'Closed Sun Oct 25, Sun Nov 1 (regular hours)',
  hours: 'Tue-Sat 13:00-23:00; Sun 13:00-17:00', holiday_hours: 'Nov 1: closed for the holiday',
});

function plan() {
  const success = { id: 3, ok: true, finished_at: minutesAgo(5), trip_name: 'Mexico City',
    itinerary_rows: 3, place_rows: 876, missing_properties: [], error: null };
  return {
    synced: true, configured: true, missing: [], today: '2026-10-22',
    sync: { last_success: success, last_attempt: success },
    trip: { name: 'Mexico City', start: '2026-10-25', end: '2026-11-01', days_until: 3 },
    counts: { stops: 3, places: 876, booked: 0, to_book: 0, issues: 0 },
    to_book: [], issues: [], events: [], reminders: [],
    plan_checks: [
      { kind: 'hours', severity: 'closed', stop: 'Anahuacalli', stop_id: 'a1', date: '2026-10-25', day: null, time: '',
        detail: 'Not open Mon morning: Mon 12:00–14:00' },
      { kind: 'calendar', stop: 'Anahuacalli', stop_id: 'a1', date: '2026-10-25', day: null, time: '',
        detail: 'Sam’s optional Zoom 11:00–12:00' },
    ],
    days: [
      { date: '2026-10-25', label: 'Sun Oct 25', title: 'Templo Mayor and Centro', warnings: ['F1 race day.'], also_near: [],
        weather: { high: 75, low: 52, rain: 62, forecast: 'Afternoon showers (AccuWeather, loaded Oct 22)',
          sunrise: '06:35', sunset: '18:06', sun_calc: true },
        notes: { bookings: 'Lunch at Máximo 13:30', closures: 'Reforma car-free 08:00–14:00' },
        stops: [
          stop('t1', 'Templo Mayor ruins', '2026-10-25', { time: '9:00', setting: 'Mixed', duration: 120,
            hours_check: { state: 'warning', text: 'Closes 16:30 but planned ~18:00' },
            backup: 'Palacio Nacional murals next door', getting_there: 'From home: Uber ~29 min — estimate',
            bring: ['Cash', 'Rain layer'] }),
          stop('t2', 'Walk the Alameda', '2026-10-25', { time: 'Afternoon', setting: 'Outdoor', who: ['Alex'],
            hours_check: { state: 'none', text: 'Not a venue' }, backup: 'Bellas Artes, inside' }),
          stop('t3', 'Lunch at Máximo', '2026-10-25', { time: '13:30', places: [MAXIMO],
            hours_check: { state: 'open', text: 'Open — Sun 13:00–17:00' }, backup: 'Contramar' }),
        ] },
    ],
    guide: {
      place_index: { maximo: MAXIMO }, worth_booking: [], crawls: [],
      muertos: [
        { from: '2026-10-28', to: '2026-10-28', when: 'Wed Oct 28', time: 'night', name: 'Noche de Museos', note: '',
          big: false, place_ids: [], state: 'optional', on_now: false, stop: null, status_2026: 'unannounced',
          cost: '', best_time: '' },
        { from: '2026-11-02', to: '2026-11-02', when: 'Mon Nov 2', time: 'night', name: 'La Alumbrada, Mixquic', note: '',
          big: false, place_ids: [], state: 'optional', on_now: false, stop: null, status_2026: 'conflict',
          cost: 'Free', best_time: 'Night of Nov 2' },
      ],
    },
  };
}

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  vi.setSystemTime(new Date(2026, 9, 22, 12, 0));
  globalThis.localStorage?.clear();
  globalThis.history?.replaceState(null, '', '/');
  globalThis.fetch = vi.fn(async () => ({ ok: true, status: 200, json: async () => plan() }));
});
afterEach(() => { vi.useRealTimers(); });

async function openTab(name) {
  await userEvent.click(await screen.findByRole('button', { name: new RegExp(`^${name}`) }));
}

describe('the day', () => {
  it('carries Notion’s weather, and the bookings and closures under the warning', async () => {
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await screen.findByRole('heading', { name: 'Templo Mayor and Centro' });
    expect(screen.getByText('75°F / 52°F')).toBeInTheDocument();
    expect(screen.getByText('62%')).toBeInTheDocument();
    expect(screen.getByText('6:35am')).toBeInTheDocument();
    expect(screen.getByText('6:06pm')).toBeInTheDocument();
    expect(screen.getByText('Lunch at Máximo 1:30pm')).toBeInTheDocument();
    expect(screen.getByText('Reforma car-free 8:00am–2:00pm')).toBeInTheDocument();
    expect(screen.queryByText('Events')).not.toBeInTheDocument();
  });
});

describe('a stop', () => {
  it('shows the research’s hours warning, its backup, getting there and what to bring', async () => {
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    const row = await screen.findByRole('button', { name: /Templo Mayor ruins/ });
    expect(within(row).getByText('Check hours')).toBeInTheDocument();
    expect(within(row).getByText(/2 h/)).toBeInTheDocument();
    await userEvent.click(row);
    expect(screen.getByText('Closes 4:30pm but planned ~6:00pm')).toBeInTheDocument();
    expect(screen.getByText('Palacio Nacional murals next door')).toBeInTheDocument();
    expect(screen.getByText('From home: Uber ~29 min — estimate')).toBeInTheDocument();
    const cash = screen.getByRole('checkbox', { name: 'Cash' });
    await userEvent.click(cash);
    expect(cash).toBeChecked();
    expect(JSON.parse(localStorage.getItem('trip.bring.v1'))).toEqual({ t1: ['Cash'] });
  });

  it('an outdoor stop on a rainy day shows its backup; an open indoor one does not', async () => {
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    const walk = await screen.findByRole('button', { name: /Walk the Alameda/ });
    expect(within(walk).getByText(/Alex only/)).toBeInTheDocument();
    await userEvent.click(walk);
    expect(screen.getByText('Bellas Artes, inside')).toBeInTheDocument();
    expect(screen.getByText(/outdoors, and rain is likely/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /Lunch at Máximo/ }));
    expect(screen.queryByText('Contramar')).not.toBeInTheDocument();
  });

  it('a place closed on the stop’s day says so', async () => {
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await userEvent.click(await screen.findByRole('button', { name: /Lunch at Máximo/ }));
    expect(screen.getAllByText('Closed Sun Oct 25').length).toBeGreaterThan(0);
  });
});

describe('the place card', () => {
  it('shows Michelin and 50 Best, the price per person, and the planned day it is shut', async () => {
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await userEvent.click(await screen.findByRole('button', { name: /Lunch at Máximo/ }));
    await userEvent.click(screen.getByRole('button', { name: /^Máximo Bistrot/ }));
    const sheet = await screen.findByRole('dialog');
    expect(within(sheet).getByText('Michelin ★')).toBeInTheDocument();
    expect(within(sheet).getByText('World’s 50 Best #46')).toBeInTheDocument();
    expect(within(sheet).getByText('Latin America’s 50 Best #39')).toBeInTheDocument();
    expect(within(sheet).getByText('Per person: Over MX$500 (OpenTable price band, Oct 2026)')).toBeInTheDocument();
    expect(within(sheet).getByText('Closed Sun Oct 25')).toBeInTheDocument();
  });
});

describe('plan checks and the season', () => {
  it('lists the research’s hours warnings and calendar clashes', async () => {
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await openTab('More');
    expect(await screen.findByText('Not open Mon morning: Mon 12:00pm–2:00pm')).toBeInTheDocument();
    expect(screen.getByText('Sam’s optional Zoom 11:00am–12:00pm')).toBeInTheDocument();
    expect(screen.getByText('Hours')).toBeInTheDocument();
    expect(screen.getByText('Calendar')).toBeInTheDocument();
  });

  it('marks events not announced for 2026 and those whose sources conflict, with cost and best time', async () => {
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await openTab('Muertos');
    expect(await screen.findByText('Not announced yet')).toBeInTheDocument();
    expect(screen.getByText('Sources conflict')).toBeInTheDocument();
    expect(screen.getByText('Night of Nov 2')).toBeInTheDocument();
    expect(screen.getByText('Free')).toBeInTheDocument();
  });
});

describe('reading at the door', () => {
  it('a warning splits into sentences, and keeps times and dates whole', () => {
    expect(sentences('Very early start: pickup ~4:30am, back ~1:30pm, so Campobaja 14:15 is tight (modify on OpenTable if late). '
      + 'Nap, then be at the Ángel by 18:00. Handshake free cancellation ends 22:30 tonight.')).toEqual([
      'Very early start: pickup ~4:30am, back ~1:30pm, so Campobaja 14:15 is tight (modify on OpenTable if late).',
      'Nap, then be at the Ángel by 18:00.',
      'Handshake free cancellation ends 22:30 tonight.',
    ]);
  });

  it('the research’s " · " items are one to a line', () => {
    expect(noteItems('Mega Procesión 18:00 (N+ says 18:30); stage 14:00–20:00 · Reforma bike ride · La Lagunilla'))
      .toEqual(['Mega Procesión 18:00 (N+ says 18:30); stage 14:00–20:00', 'Reforma bike ride', 'La Lagunilla']);
  });
});
