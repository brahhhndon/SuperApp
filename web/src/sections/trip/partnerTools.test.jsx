/**
 * Trip's AI and research tools for his partner (the owner, 2026-11-14: "Let her use the AI budget wherever it is
 * applicable"): Read a menu, Check online (hours) and Find events are drawn for her as for him; the calendar
 * switch stays his (it writes his Google Calendar). The server holds the same line (core/access.py).
 */
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const PARTNER = { person: 'partner', known: true, ownerName: 'Robin', sections: ['today', 'dining', 'kitchen', 'city', 'trip', 'money'] };
const OWNER = { person: 'owner', known: true, ownerName: 'Robin', sections: ['today', 'dining', 'kitchen', 'city', 'trip', 'money', 'career'] };

const now = new Date(Date.now() - 5 * 60000).toISOString().replace(/\.\d+Z$/, 'Z');
function plan() {
  const success = { id: 3, ok: true, finished_at: now, trip_name: 'Mexico City', itinerary_rows: 1, place_rows: 1,
    missing_properties: [], error: null };
  return {
    synced: true, configured: true, missing: [], today: '2026-10-22',
    sync: { last_success: success, last_attempt: success },
    trip: { name: 'Mexico City', start: '2026-10-25', end: '2026-11-01', days_until: 3 },
    counts: { stops: 0, places: 0, booked: 0, to_book: 0, issues: 0 },
    to_book: [], issues: [], events: [], reminders: [], plan_checks: [], days: [],
    guide: { place_index: {}, worth_booking: [], crawls: [], muertos: [] },
    research: { available: { ok: true, reasons: [] }, runs: {} },
    calendar: { enabled: false, events: 0, last: null, available: true },
  };
}

async function as(person) {
  vi.resetModules();
  const viewer = await import('../../shared/viewer.js');
  viewer.setViewer(person);
  return (await import('./App.jsx')).default;
}

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  vi.setSystemTime(new Date(2026, 9, 22, 12, 0));
  globalThis.localStorage?.clear();
  globalThis.history?.replaceState(null, '', '/');
  globalThis.fetch = vi.fn(async () => ({ ok: true, status: 200, json: async () => plan(), headers: new Headers() }));
});
afterEach(() => { cleanup(); vi.useRealTimers(); });

const openTab = async (name) => userEvent.click(await screen.findByRole('button', { name: new RegExp(`^${name}`) }));

describe('Trip’s AI tools, to his partner', () => {
  it('draws Read a menu and Check online for her, and not the calendar switch', async () => {
    const TripApp = await as(PARTNER);
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await openTab('More');
    expect(await screen.findByText('Read a menu')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Check online/ })).toBeInTheDocument();
    expect(screen.queryByText('Phone & watch alerts')).not.toBeInTheDocument();
  });

  it('draws Find events for her', async () => {
    const TripApp = await as(PARTNER);
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await openTab('Muertos');
    expect(await screen.findByRole('button', { name: /Find events/ })).toBeInTheDocument();
  });

  it('still draws the calendar switch for him', async () => {
    const TripApp = await as(OWNER);
    render(<MemoryRouter><TripApp /></MemoryRouter>);
    await openTab('More');
    expect(await screen.findByText('Phone & watch alerts')).toBeInTheDocument();
  });
});
