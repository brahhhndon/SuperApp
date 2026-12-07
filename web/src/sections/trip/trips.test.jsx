/**
 * More than one trip (2026-11-11): the trips are Notion's Travel Plans rows. Mexico City leaves
 * the main view once it is over and waits in Past trips; any trip with a plan can be opened or
 * made current, undoably; every request then carries the trip on screen; a trip with no plan yet
 * is an idea; and one trip's offline copy never stands in for another's.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError, getActiveTrip, setActiveTrip, trip as api } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import { recallPlan, rememberPlan } from './lib.js';
import TripShell from './Trips.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, trip: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});
// The trip's own screen is tested in its own files: here it is a marker that says which trip it is for.
vi.mock('./App.jsx', async () => {
  const { getActiveTrip: active } = await import('../../shared/api.js');
  const { Notice } = await vi.importActual('./App.jsx');
  return { default: () => <p>The trip screen for {active()?.id || 'no trip'}</p>, Notice };
});

const MX = '86ed4247-bf7f-4050-a691-ba494af2616c';
const TRIP = (id, name, start, end, state, extra = {}) => ({
  id, name, start, end, state, days_until: null, kind: 'planned', has_plan: true, gone: false, pinned: false,
  url: `https://www.notion.so/${id}`, source: 'notion', synced: true, default: id === MX, ...extra,
});
const MEXICO = TRIP(MX, 'Mexico City', '2026-10-23', '2026-11-02', 'past');
const LISBON = TRIP('lisbon', 'Lisbon', '2026-12-02', '2026-12-04', 'soon', { days_until: 21 });

let list;
const answer = (over) => { list = { today: '2026-11-11', current: null, pinned: false, trips: [], ...over }; };

beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  globalThis.localStorage?.clear();                  // a list one test saved is not the next test's "last saved"
  answer({ current: null, trips: [MEXICO] });
  api.get.mockImplementation((path) => Promise.resolve(path === '/trips' ? list : {}));
  api.post.mockResolvedValue({});
  api.del.mockResolvedValue({});
});
afterEach(() => setActiveTrip(null));

const shell = (entry = '/') => render(<MemoryRouter initialEntries={[entry]}><TripShell /></MemoryRouter>);

describe('the main view', () => {
  it('says no trip is planned once Mexico City is over, and keeps it in Past trips, folded', async () => {
    shell();
    expect(await screen.findByText('No trip planned')).toBeTruthy();
    expect(screen.queryByText(/The trip screen for/)).toBeNull();
    const toggle = screen.getByRole('button', { name: /Past trips/ });
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(toggle);
    const row = screen.getByRole('link', { name: /Mexico City, / });
    expect(row.getAttribute('href')).toBe(`/?trip=${MX}`);
  });

  it('offers a New trip button, and says a trip added in Notion shows up here too (newTrip.test.jsx covers making one)', async () => {
    shell();
    await screen.findByText('No trip planned');
    expect(screen.getAllByRole('button', { name: /New trip/ }).length).toBeGreaterThan(0);
    expect(screen.getByText(/add a trip to Travel Plans in Notion and it shows up here/)).toBeTruthy();
  });

  it('is the current trip, with Mexico City below in Past trips, and the screen is for that trip', async () => {
    answer({ current: 'lisbon', trips: [LISBON, MEXICO] });
    shell();
    expect(await screen.findByText('The trip screen for lisbon')).toBeTruthy();
    expect(screen.getByRole('button', { name: /Past trips/ })).toBeTruthy();
    expect(screen.queryByRole('link', { name: /Lisbon,/ })).toBeNull();          // the trip on screen is not listed again
  });

  it('lists what else is coming up, nearest first, with an idea marked as having no plan', async () => {
    const tokyo = TRIP('tokyo', 'Tokyo', '2027-03-01', '2027-03-09', 'soon', { days_until: 110 });
    const kauai = TRIP('kauai', 'Kauai', null, null, 'soon', { kind: 'idea', has_plan: false });
    answer({ current: 'lisbon', trips: [tokyo, kauai, LISBON, MEXICO] });
    shell();
    const coming = await screen.findByRole('region', { name: 'Coming up' });
    const rows = within(coming).getAllByRole('link');
    expect(rows.map((r) => r.textContent.split(/Mon|Tue|Wed|Thu|Fri|Sat|Sun|Dates/)[0])).toEqual(['Tokyo', 'Kauai']);
    expect(within(coming).getByText(/Dates not set · No plan yet/)).toBeTruthy();
    expect(within(coming).getByText(/In 110 days/)).toBeTruthy();
  });

  it('shows the newest three past trips and a way to the rest', async () => {
    const old = [1, 2, 3, 4, 5].map((n) => TRIP(`t${n}`, `Old ${n}`, `2026-0${n}-01`, `2026-0${n}-03`, 'past'));
    answer({ current: null, trips: [MEXICO, ...old] });
    shell();
    fireEvent.click(await screen.findByRole('button', { name: /Past trips/ }));
    expect(screen.getAllByRole('link').map((l) => l.textContent.split(/Sun|Mon|Tue|Wed|Thu|Fri|Sat/)[0]))
      .toEqual(['Mexico City', 'Old 5', 'Old 4']);
    fireEvent.click(screen.getByRole('button', { name: 'Show all 6' }));
    expect(screen.getAllByRole('link')).toHaveLength(6);
    fireEvent.click(screen.getByRole('button', { name: 'Show fewer' }));
    expect(screen.getAllByRole('link')).toHaveLength(3);
  });

  it('marks a trip Notion no longer has', async () => {
    answer({ current: null, trips: [MEXICO, TRIP('gone', 'Paris', '2026-05-01', '2026-05-04', 'past', { gone: true })] });
    shell();
    fireEvent.click(await screen.findByRole('button', { name: /Past trips/ }));
    expect(screen.getByText(/No longer in Notion/)).toBeTruthy();
  });
});

describe('opening a trip', () => {
  it('opens a past trip with its own screen, says so, and offers the way back and to keep it', async () => {
    answer({ current: 'lisbon', trips: [LISBON, MEXICO] });
    shell(`/?trip=${MX}`);
    expect(await screen.findByText(`The trip screen for ${MX}`)).toBeTruthy();
    expect(screen.getByText(/A past trip\./)).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Back to Lisbon' }).getAttribute('href')).toBe('/');
    expect(screen.getByRole('button', { name: 'Make this the current trip' })).toBeTruthy();
  });

  it('opens an idea as an idea, with the way into Notion, and no plan to open', async () => {
    const kauai = TRIP('kauai', 'Kauai', '2027-01-10', '2027-01-16', 'soon', { kind: 'idea', has_plan: false, days_until: 60 });
    answer({ current: null, trips: [kauai, MEXICO] });
    shell('/?trip=kauai');
    expect(await screen.findByRole('heading', { level: 1, name: 'Kauai' })).toBeTruthy();
    expect(screen.getByText(/no itinerary for this trip yet/)).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Open in Notion' }).getAttribute('href')).toBe('https://www.notion.so/kauai');
    expect(screen.queryByText(/The trip screen for/)).toBeNull();
    expect(screen.queryByRole('button', { name: 'Make this the current trip' })).toBeNull();
  });

  it('an unknown ?trip= falls back to the current trip', async () => {
    answer({ current: 'lisbon', trips: [LISBON, MEXICO] });
    shell('/?trip=nope');
    expect(await screen.findByText('The trip screen for lisbon')).toBeTruthy();
  });
});

describe('keeping a trip as the current one', () => {
  it('pins it and says so, and Undo puts the choice back', async () => {
    answer({ current: 'lisbon', trips: [LISBON, MEXICO] });
    shell(`/?trip=${MX}`);
    fireEvent.click(await screen.findByRole('button', { name: 'Make this the current trip' }));
    await waitFor(() => expect(api.post).toHaveBeenCalledWith(`/trips/${MX}/pin`, undefined, { params: { today: expect.any(String) } }));
    expect(await screen.findByText('Mexico City is now the current trip')).toBeTruthy();
    // The undo: nothing was pinned before, so it lets go of the pin.
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(api.del).toHaveBeenCalledWith('/trips/pin', { params: { today: expect.any(String) } }));
  });

  it('says a trip is kept, and lets go of it', async () => {
    answer({ current: MX, pinned: true, trips: [{ ...MEXICO, pinned: true }, LISBON] });
    shell();
    expect(await screen.findByText(/Kept as the current trip\./)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Choose by date again' }));
    await waitFor(() => expect(api.del).toHaveBeenCalledWith('/trips/pin', { params: { today: expect.any(String) } }));
  });
});

describe('every request is for the trip on screen', () => {
  it('names the trip while it is on screen, marks Mexico City as the default, and lets go on leaving', async () => {
    answer({ current: 'lisbon', trips: [LISBON, MEXICO] });
    const view = shell();
    await screen.findByText('The trip screen for lisbon');
    expect(getActiveTrip()).toEqual({ id: 'lisbon', isDefault: false });
    view.unmount();
    expect(getActiveTrip()).toBeNull();
    const again = shell(`/?trip=${MX}`);
    await screen.findByText(`The trip screen for ${MX}`);
    expect(getActiveTrip()).toEqual({ id: MX, isDefault: true });
    again.unmount();
  });

  it('is for no trip when there is none to show', async () => {
    shell();
    await screen.findByText('No trip planned');
    expect(getActiveTrip()).toBeNull();
  });

  it('opens the screen as it always was on a server that has no trips list at all (a 404: an older server, the demo copy)', async () => {
    // Not a failure to read the list: there is none to read. A current server never answers 404 here, so this is never
    // the Lisbon-offline case that H2 is about (a lost signal or a 5xx), and the demo copy's browser tests rely on it.
    api.get.mockRejectedValue(new ApiError('Not in the demo copy', 404, null));
    shell();
    expect(await screen.findByText('The trip screen for no trip')).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('remembers that a server has no trips list, so the same screen opens with no signal (the demo copy’s offline test)', async () => {
    api.get.mockRejectedValue(new ApiError('Not in the demo copy', 404, null));
    shell().unmount();
    api.get.mockRejectedValue(new Error('offline'));                          // the same device, now with no network at all
    shell();
    expect(await screen.findByText('The trip screen for no trip')).toBeTruthy();
  });

  it('forgets that again once a server does answer with a list', async () => {
    api.get.mockRejectedValue(new ApiError('Not in the demo copy', 404, null));
    shell().unmount();
    answer({ current: null, trips: [MEXICO] });
    api.get.mockImplementation((path) => Promise.resolve(path === '/trips' ? list : {}));
    shell().unmount();                                                        // a list at last: it is saved over the marker
    api.get.mockRejectedValue(new Error('offline'));
    shell();
    expect(await screen.findByText('No trip planned')).toBeTruthy();         // the saved list, not Mexico City's plan
    expect(screen.queryByText(/The trip screen for no trip/)).toBeNull();
  });

  it('never opens a trip it cannot name when the list cannot be read (review H2: it used to open Mexico City)', async () => {
    api.get.mockRejectedValue(new Error('offline'));
    shell();
    expect(await screen.findByRole('alert')).toHaveTextContent(/could not be read/);
    expect(screen.queryByText(/The trip screen for/)).toBeNull();
    expect(getActiveTrip()).toBeNull();
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy();
  });
});

describe('the offline copy of a plan', () => {
  const store = () => {
    const data = new Map();
    return { getItem: (k) => data.get(k) ?? null, setItem: (k, v) => data.set(k, v), keys: () => [...data.keys()] };
  };

  it('keeps Mexico City under the key it always had', () => {
    const storage = store();
    setActiveTrip(MX, true);
    rememberPlan({ trip: { name: 'Mexico City' } }, storage);
    expect(storage.keys()).toEqual(['trip.plan.v1']);
  });

  it('keeps a plan under the trip it was asked for, even when it arrives after the screen has moved on', () => {
    const storage = store();
    const asked = getActiveTrip();                               // nothing on screen: Mexico City's
    setActiveTrip('lisbon', false);                              // the screen moves to Lisbon before the answer lands
    rememberPlan({ trip: { name: 'Mexico City' } }, storage, asked);
    expect(storage.keys()).toEqual(['trip.plan.v1']);
    setActiveTrip('tokyo', false);
    rememberPlan({ trip: { name: 'Lisbon' } }, storage, { id: 'lisbon', isDefault: false });
    expect(storage.keys()).toEqual(['trip.plan.v1', 'trip.plan.v1:lisbon']);
    expect(recallPlan(storage)).toBeNull();                      // Tokyo has none, and is not given another's
  });

  it('keeps another trip under its own, and never answers for it with Mexico City’s', () => {
    const storage = store();
    setActiveTrip(MX, true);
    rememberPlan({ trip: { name: 'Mexico City' } }, storage);
    setActiveTrip('lisbon', false);
    expect(recallPlan(storage)).toBeNull();
    rememberPlan({ trip: { name: 'Lisbon' } }, storage);
    expect(storage.keys()).toEqual(['trip.plan.v1', 'trip.plan.v1:lisbon']);
    expect(recallPlan(storage).plan.trip.name).toBe('Lisbon');
    setActiveTrip(MX, true);
    expect(recallPlan(storage).plan.trip.name).toBe('Mexico City');
  });
});
