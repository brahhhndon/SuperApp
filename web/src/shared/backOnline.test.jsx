/**
 * "Part of this screen is what this device saved" goes once the screen has been read again (review,
 * Dec 28 2026). An address stops counting only when it is answered live, and each screen left some out
 * of what it reads again when the network is back, so the line stayed until the page was left.
 */
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CHECK_AFTER_MS, apiFetch, setActiveTrip } from './api.js';
import Today from './Today.jsx';
import { resetSentLayouts, useSentLayout } from './arrange.js';
import { __testing as copies, recallCopy as copyOf, rememberCopy } from './store/copies.js';
import { __testing as status, connection, copiesShown } from './store/status.js';
import { setViewer } from './viewer.js';
import CityApp from '../sections/city/App.jsx';
import DiningApp from '../sections/dining/App.jsx';
import { api as kitchen } from '../sections/kitchen/api.js';
import KitchenApp from '../sections/kitchen/App.jsx';
import TripShell from '../sections/trip/Trips.jsx';

const MONTH = { year: 2026, month: 9, month_name: 'September', lead_blanks: 2, days: [10, 11].map((n) => ({
  date: `2026-09-${n}`, day: n, is_past: false, is_today: false, block_type: null, block_label: null,
  planned_name: null, winnable: 1, selectable: true })) };
const SYNC = { authorized: true, message: '', jobs: [], last_run: null, last_synced_row_at: null, next_sync: null,
  scheduler_running: true, sync_scheduled: false };
const ALARMS = { enabled: true, authorized: true, horizon_days: 21, reminder_minutes: 10, starred_count: 0, message: '',
  alarms: [], pending: [] };
const LISBON = { id: 'lisbon', name: 'Lisbon', start: '2026-10-23', end: '2026-10-25', state: 'soon', days_until: 10,
  kind: 'planned', has_plan: true, gone: false, pinned: false, setup: null, settings: null, url: null, source: 'notion',
  synced: true, default: false };
const SYNCED = { id: 1, ok: true, finished_at: new Date().toISOString(), trip_name: 'Lisbon', itinerary_rows: 0, place_rows: 0,
  missing_properties: [], error: null };

const ANSWERS = [
  [/^\/api\/day\/([\d-]+)/, (m) => ({ date: m[1], dining: { planned: null, block: null }, kitchen: { meals: [] }, city: { saved: [] }, trip: { stops: [] } })],
  [/^\/api\/week-strip/, () => ({ days: [] })],
  [/^\/api\/review/, () => ({ goals: [] })],
  [/^\/api\/dining\/first-screen/, () => ({ months: [MONTH], plans: [], status: SYNC, alarms: ALARMS, drop_checks: [], drop_proposals: [] })],
  [/^\/api\/dining\/calendar\/months/, () => [MONTH]],
  [/^\/api\/dining\/planned-nights/, () => []],
  [/^\/api\/dining\/restaurants/, () => []],
  [/^\/api\/dining\/discoveries\/status/, () => ({})],
  [/^\/api\/dining\/discoveries/, () => []],
  [/^\/api\/dining\/alarms/, () => ALARMS],
  [/^\/api\/dining\/nights\/([\d-]+)/, (m) => ({ date: m[1], date_label: `Night ${m[1]}`, days_out: 9, block: null, plan: null,
    scans: [], alarm: [], open_now: [], out: [], clashes: [] })],
  [/^\/api\/city\/boroughs/, () => ({ default: 'brooklyn', boroughs: [{ key: 'brooklyn', label: 'Brooklyn', enabled: true, neighborhoods: [] }] })],
  [/^\/api\/city\/events/, () => ({ success: true, data: { not_searched: true, events: [] } })],
  [/^\/api\/city\/follows/, () => ({ follows: [], shows: [] })],
  [/^\/api\/city\/saved/, () => ({ events: [] })],
  [/^\/api\/kitchen\/(recipes|pantry|plan)/, () => []],
  [/^\/api\/trip\/trips/, () => ({ today: '2026-10-13', current: 'lisbon', pinned: false, trips: [LISBON] })],
  [/^\/api\/trip\/plan/, () => ({ synced: true, configured: true, missing: [], today: '2026-10-13',
    sync: { last_success: SYNCED, last_attempt: SYNCED }, trip: { name: 'Lisbon', start: '2026-10-23', end: '2026-10-25', days_until: 10 },
    counts: { stops: 0, places: 0, booked: 0, to_book: 0, issues: 0 }, to_book: [], issues: [], days: [] })],
  [/^\/api\/trip\/bookings/, () => ({ bookings: [], trips: [], flights: {} })],
  [/^\/api\/trip\/weather/, () => ({ days: [] })],
  [/^\/api\/trip\/fx/, () => ({ rate: 1.1, base: 'EUR', quote: 'USD' })],
];

const online = () => { globalThis.fetch = vi.fn(async (url) => {
  const hit = ANSWERS.map(([re, answer]) => [re.exec(String(url)), answer]).find(([m]) => m);
  return new Response(JSON.stringify(hit ? hit[1](hit[0]) : {}), { status: 200, headers: { 'Content-Type': 'application/json' } });
}); };
const offline = () => { globalThis.fetch = vi.fn(async () => { throw new TypeError('Load failed'); }); };
const settle = () => act(async () => { await new Promise((ok) => { setTimeout(ok, 400); }); });

beforeEach(() => {
  status.reset(); copies.reset(); localStorage.clear(); setViewer({ person: 'owner' });
  window.history.replaceState(null, '', '/');
});
afterEach(() => { setActiveTrip(null); vi.restoreAllMocks(); });

/** Opened with a network, so the device has its copies; then opened again without one. */
async function openOffline(Screen, entry, look) {
  const draw = async () => {
    window.history.replaceState(null, '', entry);
    render(<MemoryRouter initialEntries={[entry]}><Screen /></MemoryRouter>);
    await settle();
    await look?.();
  };
  online();
  await draw();
  cleanup();
  status.reset();
  offline();
  await draw();
  expect(connection().savedAt).not.toBeNull();
}

/** The network is back: the bell's own read is answered, and each screen reads itself again. */
async function backOnline() {
  online();
  await act(async () => { await apiFetch('/api/attention', {}, { keep: false }); });
  await waitFor(() => expect(copiesShown()).toEqual([]));
  expect(connection().savedAt).toBeNull();
}

const toCalendar = () => act(async () => {
  window.history.replaceState(null, '', '/dining');
  window.dispatchEvent(new Event('popstate'));
  await new Promise((ok) => { setTimeout(ok, 400); });
});
const swipe = async (by) => {
  const page = document.querySelector('.today-page');
  fireEvent.pointerDown(page, { clientX: 300, clientY: 200, pointerType: 'touch' });
  fireEvent.pointerUp(page, { clientX: 300 + by, clientY: 200, pointerType: 'touch' });
  await settle();
};
const press = async (name) => { fireEvent.click(screen.getAllByRole('button', { name })[0]); await settle(); };

describe('back online, the saved-copy line goes once the screen is current', () => {
  it.each([
    ['Today', Today, '/today'],
    ['Today, after looking at other days', Today, '/today', async () => { await swipe(-180); await swipe(-180); await swipe(180); }],
    ['Date Night', DiningApp, '/dining'],
    ['Date Night, after looking at two nights', DiningApp, '/dining', async () => { await press(/10/); await press(/11/); }],
    ['NYC Today', CityApp, '/city'],
    ['Recipe Box', KitchenApp, '/kitchen'],
    ['Trip', TripShell, '/trip'],
    ['Trip, on Book', TripShell, '/trip#book'],
    ['Restaurants', DiningApp, '/dining#admin'],
    ['Discoveries', DiningApp, '/dining#discoveries'],
    ['Date Night, after Restaurants', DiningApp, '/dining#admin', toCalendar],
    ['Date Night, after Discoveries', DiningApp, '/dining#discoveries', toCalendar],
  ])('%s', async (_name, Screen, entry, look) => {
    await openOffline(Screen, entry, look);
    await backOnline();
  });
});

describe('what is read once per launch and drawn nowhere on the page', () => {
  it('never makes the screen an old one: the layouts other devices sent, and the model families', async () => {
    rememberCopy('/api/prefs/layouts', { layouts: {} });
    rememberCopy('/api/kitchen/generate/providers', { providers: [] });
    offline();
    resetSentLayouts();
    renderHook(() => useSentLayout({ scope: 'today', all: [] }));
    await kitchen.freeProviders().catch(() => {});
    await settle();
    expect(globalThis.fetch).toHaveBeenCalledTimes(2);
    expect(copiesShown()).toEqual([]);
  });
});

describe('an address no screen reads again', () => {
  // What a place costs, a stop's write-up, a card opened by hand: each is asked for once.
  const missed = async (live) => {
    vi.useFakeTimers();
    rememberCopy('/api/nights/costs', { places: { 7: 138 } });
    offline();
    await apiFetch('/api/nights/costs');
    globalThis.fetch = vi.fn(async (url) => new Response(JSON.stringify(url === '/api/nights/costs' ? live : {}), { status: 200 }));
    await apiFetch('/api/attention', {}, { keep: false });
    expect(copiesShown()).toEqual(['/api/nights/costs']);
    await vi.advanceTimersByTimeAsync(CHECK_AFTER_MS);
    vi.useRealTimers();
  };

  it('stops counting when the server still says the same: what is drawn is current', async () => {
    await missed({ places: { 7: 138 } });
    expect(connection().savedAt).toBeNull();
  });

  it('still counts when the server says something else: what is drawn is old', async () => {
    await missed({ places: { 7: 150 } });
    expect(connection().savedAt).not.toBeNull();
    // And it is not taken for current by a later look, which must still compare with what was drawn.
    expect(copyOf('/api/nights/costs').data).toEqual({ places: { 7: 138 } });
  });
});
