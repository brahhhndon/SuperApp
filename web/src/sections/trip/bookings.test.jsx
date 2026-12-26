/**
 * Bookings from email (Bookings.jsx) and the legs between stops (transit.js): a booking is in the itinerary
 * only after the preview's Confirm, the Unfiled tray and the flight budget are his, a flight's status reads
 * as one line, and a leg is Google's transit time when the server has one and the walk otherwise.
 */
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const FLIGHT = {
  id: 7, kind: 'flight', title: 'Flight TP202 JFK → LIS', state: 'attached', trip_id: 'L', date: '2026-11-30',
  until: '2026-11-30', stop_id: null, cancelled: false,
  fields: { flight_number: 'TP202', from: 'JFK', to: 'LIS', departs: '2026-11-30T19:00', confirmation: 'ABC123' },
};
const STATUS = { booking_id: 7, delay_min: 100, estimated: '2026-12-01T01:40:00Z', origin_tz: 'America/New_York',
  gate: 'B22', terminal: '1', cancelled: false };
const UNFILED = { ...FLIGHT, id: 9, title: 'Flight UA88 EWR → NRT', state: 'unfiled', trip_id: null,
  suggested_trip: 'K', model: true, subject: 'Your itinerary' };

function respond(routes) {
  globalThis.fetch = vi.fn(async (url, init = {}) => {
    const path = String(url).replace(/^.*\/api\/trip/, '').replace(/\?.*$/, '');
    const key = `${(init.method || 'GET').toUpperCase()} ${path}`;
    const body = routes[key];
    if (body === undefined) return { ok: false, status: 404, json: async () => ({ detail: 'Not found.' }), headers: new Headers() };
    return { ok: true, status: 200, json: async () => (typeof body === 'function' ? body(init) : body), headers: new Headers() };
  });
}

async function load(person) {
  vi.resetModules();
  const viewer = await import('../../shared/viewer.js');
  viewer.setViewer({ person, known: true, ownerName: 'Robin', sections: ['trip'] });
  const mod = await import('./Bookings.jsx');
  const { EditContext } = await import('./editing.js');
  // The trip screen's `act`: send the edit (the screen also refreshes and shows the notice).
  const Wrapped = () => (
    <EditContext.Provider value={{ act: async (send) => send(), tripDays: [] }}><mod.default /></EditContext.Provider>
  );
  return { ...mod, default: Wrapped };
}

const paragraph = (re) => (_, el) => el?.tagName === 'P' && re.test(el.textContent);

beforeEach(() => { globalThis.localStorage?.clear(); });
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe('Bookings from email', () => {
  it('lists the trip’s flight with its status and adds it only after the preview is confirmed', async () => {
    const added = vi.fn(() => ({ ...FLIGHT, state: 'added', stop_id: 's1' }));
    respond({
      'GET /bookings': { bookings: [FLIGHT], unfiled: 0, flights: { configured: true, flights: [STATUS],
        budget: { spent_cents: 2, budget_cents: 400, calls: 4 } } },
      'GET /bookings/unfiled': { bookings: [], trips: [] },
      'POST /bookings/7/add': added,
    });
    const { default: Bookings } = await load('owner');
    render(<Bookings />);
    expect(await screen.findByText('Flight TP202 JFK → LIS')).toBeInTheDocument();
    expect(screen.getByText('ABC123')).toBeInTheDocument();
    expect(screen.getByText('Delayed 1h 40m · now 8:40pm · Gate B22 · Terminal 1')).toBeInTheDocument();
    expect(screen.getByText(paragraph(/\$0\.02 of \$4\.00 this month \(4 calls\)/))).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Add to the itinerary' }));
    expect(added).not.toHaveBeenCalled();
    expect(screen.getByText(paragraph(/marked Booked with ABC123/))).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Confirm' }));
    expect(added).toHaveBeenCalledTimes(1);
  });

  it('files an unfiled booking on the trip it suggests', async () => {
    const filed = vi.fn(() => ({ ...UNFILED, state: 'attached', trip_id: 'K' }));
    respond({
      'GET /bookings': { bookings: [], flights: { configured: false, reason: 'Flight status is not configured: set AEROAPI_KEY in .env.', flights: [] } },
      'GET /bookings/unfiled': { bookings: [UNFILED], trips: [{ id: 'L', name: 'Lisbon' }, { id: 'K', name: 'Kyoto' }] },
      'POST /bookings/9/file': filed,
    });
    const { default: Bookings } = await load('owner');
    render(<Bookings />);
    expect(await screen.findByText('Flight UA88 EWR → NRT')).toBeInTheDocument();
    expect(screen.getByText(/Read by the model/)).toBeInTheDocument();
    expect(screen.getByText(/not configured: set AEROAPI_KEY/)).toBeInTheDocument();
    expect(screen.getByRole('combobox', { name: 'Trip for Flight UA88 EWR → NRT' })).toHaveValue('K');
    await userEvent.click(screen.getByRole('button', { name: 'File' }));
    expect(JSON.parse(filed.mock.calls[0][0].body)).toEqual({ trip_id: 'K' });
  });

  it('draws her the trip’s bookings without the tray, the budget or the buttons', async () => {
    respond({ 'GET /bookings': { bookings: [FLIGHT], flights: { configured: true, flights: [STATUS] } } });
    const { default: Bookings } = await load('partner');
    render(<Bookings />);
    expect(await screen.findByText('Flight TP202 JFK → LIS')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Add to the itinerary' })).not.toBeInTheDocument();
    expect(screen.queryByText('Unfiled')).not.toBeInTheDocument();
    expect(screen.queryByText(/this month/)).not.toBeInTheDocument();
    expect(globalThis.fetch.mock.calls.map(([u]) => String(u)).some((u) => u.includes('unfiled'))).toBe(false);
  });
});

describe('a flight’s status line', () => {
  const changed = (over) => ({ ...FLIGHT, state: 'added', stop_id: 's1',
    change: { text: 'Now departs 1:00pm (was 5:00pm)', state: 'offered', reason: 'model', cancelled: false, ...over } });
  const listOf = (booking) => ({ bookings: [booking], unfiled: 0, flights: { configured: false, reason: 'off', flights: [] } });

  it('asks before a change a model read goes on the stop, and sends his answer', async () => {
    const sent = vi.fn((init) => { sent.body = JSON.parse(init.body); return changed({ state: 'applied' }); });
    respond({ 'GET /bookings': listOf(changed()), 'GET /bookings/unfiled': { bookings: [], trips: [] }, 'POST /bookings/7/change': sent });
    const { default: Bookings } = await load('owner');
    render(<Bookings />);
    expect(await screen.findByText('Now departs 1:00pm (was 5:00pm)')).toBeInTheDocument();
    expect(screen.getByText(/nothing has changed yet/)).toBeInTheDocument();
    expect(sent).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole('button', { name: 'Update the itinerary' }));
    expect(sent.body).toEqual({ apply: true });
    await waitFor(() => expect(screen.getByRole('button', { name: 'Leave it' })).toBeEnabled());   // the first is saved
    await userEvent.click(screen.getByRole('button', { name: 'Leave it' }));
    expect(sent.body).toEqual({ apply: false });
  });

  it('says a change already made, with nothing to press; one left can still be made; hers has no buttons', async () => {
    respond({ 'GET /bookings': listOf(changed({ state: 'applied', reason: 'notion' })), 'GET /bookings/unfiled': { bookings: [], trips: [] } });
    let { default: Bookings } = await load('owner');
    render(<Bookings />);
    expect(await screen.findByText('Now departs 1:00pm (was 5:00pm). The itinerary is updated.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Update the itinerary' })).toBeNull();
    cleanup();
    respond({ 'GET /bookings': listOf(changed({ state: 'left' })), 'GET /bookings/unfiled': { bookings: [], trips: [] } });
    ({ default: Bookings } = await load('owner'));
    render(<Bookings />);
    expect(await screen.findByRole('button', { name: 'Update the itinerary' })).toBeEnabled();
    expect(screen.queryByRole('button', { name: 'Leave it' })).toBeNull();
    cleanup();
    respond({ 'GET /bookings': listOf(changed()) });
    ({ default: Bookings } = await load('partner'));
    render(<Bookings />);
    expect(await screen.findByText('Flight TP202 JFK → LIS')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Update the itinerary' })).toBeNull();
  });

  it('says cancelled, on time, or the gate', async () => {
    const { flightLine } = await load('owner');
    expect(flightLine({ cancelled: true })).toEqual({ tone: 'critical', text: 'Cancelled' });
    expect(flightLine({ delay_min: 0, estimated: '2026-12-01T00:00:00Z', gate: 'A1' }).text).toBe('On time · Gate A1');
    expect(flightLine({ delay_min: 0, error: 'FlightAware answered 500' }).text).toBe('FlightAware answered 500');
    expect(flightLine(null)).toBeNull();
  });
});

describe('filing a booking that the server refuses', () => {
  it('says so where the button is', async () => {
    respond({ 'GET /bookings': { bookings: [], unfiled: 1, flights: { configured: false, flights: [] } },
      'GET /bookings/unfiled': { bookings: [UNFILED], trips: [{ id: 'K', name: 'Kyoto' }] } });
    const { default: Bookings } = await load('owner');
    render(<Bookings />);
    await userEvent.click(await screen.findByRole('button', { name: 'Leave it out' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Not found.');
    expect(screen.getByRole('button', { name: 'Leave it out' })).toBeEnabled();
  });
});

describe('legs between stops', () => {
  it('walks when there is no answer and names transit when there is', async () => {
    const { walkingLegs, legLabel } = await import('./transit.js');
    const stops = [
      { id: 'a', places: [{ lat: 38.711, lon: -9.13 }] },
      { id: 'x', places: [] },
      { id: 'b', places: [{ lat: 38.7115, lon: -9.1305 }] },
    ];
    const [leg] = walkingLegs(stops);
    expect(leg.from).toBe('a');
    expect(leg.to).toBe('b');
    expect(legLabel(leg)).toMatch(/^\d+ min walk · \d+ m$/);
    expect(legLabel({ best: { mode: 'transit', minutes: 25, meters: 7400 } })).toBe('25 min by transit · 7.4 km');
  });
});
