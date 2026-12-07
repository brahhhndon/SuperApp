/**
 * The trip's own money and map (2026-11-11): the screen stops carrying Mexico City's pesos and its stay's pin.
 * A Paris trip reads euros and Paris; Mexico City, and an older server with no `config`, read as they always did.
 * And a trip with no stops yet is a plan with its days and a way to add to them, not an error.
 */
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { resetFolds } from '../../shared/folds.js';
import TripApp from './App.jsx';
import { MenuList } from './MenuCard.jsx';
import { dollars, withDollars } from './money.js';
import { recs, whose } from './lib.js';
import { DEFAULT_FRIENDS, MEXICO_CITY, fromPlan, quoteLabel } from './tripConfig.js';

const MEXICO_CONFIG = { city: 'Mexico City', timezone: 'America/Mexico_City', currency: 'MXN', currency_word: 'pesos', currency_symbol: 'MX$',
  fx_quote: 'USD', home: { lat: 19.43260, lon: -99.13320, label: null }, is_default: true };
const PARIS_CONFIG = { city: 'Paris', timezone: 'Europe/Paris', currency: 'EUR', currency_word: 'euros', currency_symbol: '€',
  fx_quote: 'USD', home: { lat: 48.8566, lon: 2.3522, label: 'The flat' }, is_default: false };

describe('the trip’s own money and map', () => {
  it('is Mexico City’s without a config, as an older server answers', () => {
    expect(fromPlan(undefined)).toBe(MEXICO_CITY);
    expect(fromPlan(null)).toBe(MEXICO_CITY);
  });

  it('keeps Mexico City’s middle for Mexico City and opens any other trip on its stay', () => {
    expect(fromPlan(MEXICO_CONFIG)).toMatchObject({ code: 'MXN', word: 'Pesos', symbol: 'MX$', quote: 'US$', center: MEXICO_CITY.center,
      home: [19.43260, -99.13320] });
    expect(fromPlan(PARIS_CONFIG)).toMatchObject({ code: 'EUR', word: 'Euros', symbol: '€', quote: 'US$', center: [48.8566, 2.3522], home: [48.8566, 2.3522] });
  });

  it('falls back to Mexico City’s pin only when the config has none, never half of one', () => {
    expect(fromPlan({ ...PARIS_CONFIG, home: { lat: null, lon: 2 } }).home).toEqual(MEXICO_CITY.home);
  });

  it('shows another quote money by its code', () => {
    expect([quoteLabel('USD'), quoteLabel(undefined), quoteLabel('GBP')]).toEqual(['US$', 'US$', 'GBP']);
    expect(fromPlan({ ...PARIS_CONFIG, fx_quote: 'GBP' }).quote).toBe('GBP');
  });
});

describe('money in notes', () => {
  it('reads pesos as dollars exactly as it did', () => {
    expect(withDollars('Dinner MX$5,500 pp', 0.054)).toBe('Dinner MX$5,500 (≈US$297) pp');
    expect(dollars(85, 0.054)).toBe('US$4.59');
    expect(withDollars('no money here', 0.054)).toBe('no money here');
    expect(withDollars('MX$100', 0)).toBe('MX$100');
  });

  it('reads euros as dollars for a Paris trip, and leaves pesos alone there', () => {
    expect(withDollars('Dinner €45 pp, and MX$100', 1.08, '€')).toBe('Dinner €45 (≈US$48.60) pp, and MX$100');
    expect(withDollars('Taxi £30', 1.3, '£', 'US$')).toBe('Taxi £30 (≈US$39.00)');
    expect(dollars(100, 0.85, 'GBP ')).toBe('GBP 85.00');
  });

  it('is safe for a symbol that means something in a pattern', () => {
    expect(withDollars('a $5 tip and (x) $7', 1, '$')).toBe('a $5 (≈US$5.00) tip and (x) $7 (≈US$7.00)');
    expect(withDollars('3.50 kr', 1, 'kr.*')).toBe('3.50 kr');
  });

  it('shows a menu’s prices in the trip’s own money', () => {
    const result = { model: 'm', items: [{ section: null, original: 'Soupe', english: 'Soup', price: 12, ask: null }] };
    const { rerender } = render(<MenuList result={result} rate={1.08} symbol="€" quote="US$" />);
    expect(screen.getByText(/€12 · ≈US\$12.96/)).toBeInTheDocument();
    rerender(<MenuList result={result} rate={0.054} />);
    expect(screen.getByText(/MX\$12 · ≈US\$0.65/)).toBeInTheDocument();
  });
});

// ── The screen, for a trip with no stops ─────────────────────────────────────

const day = (date, label) => ({ date, label, stops: [], title: '', warnings: [], also_near: [] });
function emptyPlan(config) {
  const success = { id: 3, ok: true, finished_at: new Date().toISOString().replace(/\.\d+Z$/, 'Z'), trip_name: 'Paris',
    itinerary_rows: 0, place_rows: 0, missing_properties: [], error: null };
  return {
    synced: true, configured: true, missing: [], today: '2026-11-11',
    sync: { last_success: success, last_attempt: success },
    trip: { name: 'Paris', start: '2026-12-01', end: '2026-12-04', days_until: 20, timezone: 'Europe/Paris' },
    counts: { stops: 0, places: 0, booked: 0, to_book: 0, issues: 0 }, to_book: [], issues: [], plan_checks: [], reminders: [], events: [],
    days: [day('2026-12-01', 'Tue Dec 1'), day('2026-12-02', 'Wed Dec 2'), day('2026-12-03', 'Thu Dec 3'), day('2026-12-04', 'Fri Dec 4')],
    guide: {}, research: { available: false, runs: {} }, calendar: { enabled: false }, config,
  };
}

function stub(plan, rate = { rate: 1.08, base: 'EUR', quote: 'USD', date: '2026-11-10' }) {
  globalThis.fetch = vi.fn(async (url) => {
    const u = String(url);
    const body = u.endsWith('/api/trip/plan') || u.includes('/api/trip/plan?') ? plan : u.includes('/api/trip/fx') ? rate : {};
    return { ok: true, status: 200, json: async () => body };
  });
}

beforeEach(() => {
  vi.restoreAllMocks();
  resetFolds();
  vi.useFakeTimers({ shouldAdvanceTime: true });
  vi.setSystemTime(new Date(2026, 10, 11, 12, 0));
  globalThis.localStorage?.clear();
  globalThis.history?.replaceState(null, '', '/');
});
afterEach(() => { vi.useRealTimers(); });

describe('a trip with no stops yet', () => {
  it('shows its days, says the first is empty, and offers a stop and a place', async () => {
    stub(emptyPlan(PARIS_CONFIG));
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    expect(await screen.findByText('20 days to go')).toBeInTheDocument();
    expect(await screen.findByText('Nothing is planned for this day yet.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Add a stop' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Add a place' })).toBeInTheDocument();
  });

  it('opens the add form on a tap and keeps the day it was for', async () => {
    stub(emptyPlan(PARIS_CONFIG));
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await userEvent.click(await screen.findByRole('button', { name: 'Add a stop' }));
    expect(await screen.findByRole('form', { name: /Add a stop to/ })).toBeInTheDocument();
  });

  it('calls its money euros on the More tab, with the rate in euros', async () => {
    stub(emptyPlan(PARIS_CONFIG));
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await userEvent.click(await screen.findByRole('button', { name: /^More/ }));
    expect(screen.queryByRole('button', { name: /Pesos/ })).toBeNull();
    await userEvent.click(await screen.findByRole('button', { name: /Euros/ }));
    expect(await screen.findByText(/1 EUR = 1.0800 USD on /)).toBeInTheDocument();
    expect(screen.getByText(/Every € amount in a note shows its dollars too\./)).toBeInTheDocument();
    expect(screen.getByRole('textbox', { name: 'Euros' }).value).toBe('1000');
    expect(screen.getByText('≈ US$1,080')).toBeInTheDocument();
    expect(screen.getByText(/€100 ≈ US\$108/)).toBeInTheDocument();
  });

  it.each([['Mexico City’s own config', MEXICO_CONFIG], ['an older server with no config at all', undefined]])(
    'still calls the money pesos for %s', async (_name, config) => {
      stub(emptyPlan(config), { rate: 0.054, base: 'MXN', quote: 'USD', date: '2026-11-10' });
      render(<MemoryRouter><TripApp /></MemoryRouter>);
      await userEvent.click(await screen.findByRole('button', { name: /^More/ }));
      await userEvent.click(await screen.findByRole('button', { name: /Pesos/ }));
      expect(await screen.findByText(/1 MXN = 0.0540 USD on /)).toBeInTheDocument();
      expect(screen.getByText(/Every MX\$ amount in a note shows its dollars too\./)).toBeInTheDocument();
      expect(screen.getByRole('textbox', { name: 'Pesos' }).value).toBe('1000');
    });
});

describe('the trip’s friends (TRIP_FRIENDS)', () => {
  it('reads them from the plan, the lead first, and falls back to the placeholders', () => {
    expect(fromPlan({ ...MEXICO_CONFIG, friends: ['Ines', 'Ola', 'Pim'] }).friends).toEqual(['Ines', 'Ola', 'Pim']);
    expect(fromPlan(MEXICO_CONFIG).friends).toEqual(DEFAULT_FRIENDS);
    expect(fromPlan({ ...MEXICO_CONFIG, friends: [] }).friends).toEqual(DEFAULT_FRIENDS);
    expect(MEXICO_CITY.friends).toEqual(['Avery', 'Blake', 'Casey']);
  });

  it('names the lead in the legend and lists each friend as a filter', () => {
    const labels = Object.fromEntries(recs('Ines').map((r) => [r.id, r.label]));
    expect(labels.two_lead).toBe('Ines + 1');
    expect(labels.lead).toBe('Ines');
    expect(whose(['Ines', 'Ola'])).toEqual(['Ines', 'Ola', 'Research']);
    expect(whose()).toEqual(['Avery', 'Blake', 'Casey', 'Research']);
  });
});
