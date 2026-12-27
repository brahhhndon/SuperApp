/**
 * What the pre-deploy review (2026-11-11) found in the trips screen, through the REAL api client over a
 * stand-in server that answers as the real one does (a trip it has hidden, or does not have, is a 404 on any
 * request that names it with `?trip=`). The older tests mock the client itself, so the `?trip=` the screen
 * adds on its own, which is where H1 lives, was never exercised.
 */
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { getActiveTrip, setActiveTrip } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import { setViewer } from '../../shared/viewer.js';
import { offlineStatus } from './Offline.jsx';
import { readBring, readExplore, writeBring, writeExplore, tripKey } from './lib.js';
import TripShell from './Trips.jsx';

// The trip's own screen is tested in its own files: here it is a marker that says which trip it is for, and how
// many times it was made (a trip that changed must be drawn again).
const mounts = [];
vi.mock('./App.jsx', async () => {
  const { getActiveTrip: active } = await import('../../shared/api.js');
  const { Notice } = await vi.importActual('./App.jsx');
  const React = await import('react');
  function Marker() {
    React.useEffect(() => { mounts.push(active()?.id || 'none'); }, []);
    return <p>The trip screen for {active()?.id || 'no trip'}</p>;
  }
  return { default: Marker, Notice };
});

const MX = '86ed4247-bf7f-4050-a691-ba494af2616c';
const DONE = { state: 'done', step: 'finish', error: null, done: 10, total: 10, by_app: true };
const TRIP = (id, name, start, end, state, extra = {}) => ({
  id, name, start, end, state, days_until: null, kind: 'planned', has_plan: true, gone: false, pinned: false, setup: null,
  settings: null, url: `https://www.notion.so/${id}`, source: 'notion', synced: true, default: id === MX, ...extra,
});
const MEXICO = TRIP(MX, 'Mexico City', '2026-10-23', '2026-11-02', 'past');
const LISBON = TRIP('lisbon', 'Lisbon', '2026-12-02', '2026-12-04', 'soon', {
  days_until: 21, setup: DONE, settings: { timezone: 'Europe/Lisbon', currency: 'EUR', home: { lat: 38.7, lon: -9.1, label: 'Alfama flat' } },
});
const STOPPED = TRIP('paris', 'Paris', '2027-02-01', '2027-02-04', 'soon', {
  days_until: 82, has_plan: false, kind: 'idea', setup: { state: 'failed', step: 'places', error: 'A step stopped.', done: 3, total: 10, by_app: true },
});

/** The stand-in server: what the trips routes answer, and every request it was asked. */
let state;
let calls;
let fetchMock;
const fresh = (over = {}) => ({ today: '2026-11-11', current: null, pinned: false, trips: [MEXICO], ...over });

function install() {
  state = { list: fresh(), hidden: new Set(), failList: false, trashRefusal: null, pinRefusal: null, patches: [], listGate: null, patchRefusal: null, patchAnswer: { ok: true }, trashAnswer: { ok: true } };
  calls = [];
  fetchMock = vi.fn(async (url, init = {}) => {
    const u = new URL(url, 'http://app.test');
    const method = (init.method || 'GET').toUpperCase();
    const path = u.pathname.replace('/api/trip', '');
    const asked = u.searchParams.get('trip');
    calls.push({ method, path, trip: asked });
    const reply = (body, status = 200) => ({ ok: status < 400, status, statusText: status < 400 ? 'OK' : 'Error',
      headers: new Headers({ 'Content-Type': 'application/json' }), json: async () => body });
    // The real dependency: a trip the section does not have (or has trashed) is a 404 on any request that names it.
    if (asked && (state.hidden.has(asked) || !state.list.trips.some((t) => t.id === asked))) return reply({ detail: 'No such trip.' }, 404);
    if (method === 'GET' && path === '/trips') {
      if (state.failList) return reply({ detail: 'The trips could not be read.' }, 503);
      if (state.listGate) return state.listGate(reply);
      return reply(state.list);
    }
    const trash = path.match(/^\/trips\/([^/]+)\/trash$/);
    if (method === 'POST' && trash) {
      if (state.trashRefusal) return reply({ detail: state.trashRefusal }, 409);
      state.hidden.add(trash[1]);
      state.list = { ...state.list, trips: state.list.trips.filter((t) => t.id !== trash[1]), current: state.list.current === trash[1] ? null : state.list.current };
      return reply(state.trashAnswer);
    }
    const pin = path.match(/^\/trips\/([^/]+)\/pin$/);
    if (method === 'POST' && pin) {
      if (state.pinRefusal) return reply({ detail: state.pinRefusal }, 403);
      state.list = { ...state.list, current: pin[1], pinned: true };
      return reply({ ok: true });
    }
    if (method === 'DELETE' && path === '/trips/pin') { state.list = { ...state.list, pinned: false }; return reply({ ok: true }); }
    if (method === 'POST' && /\/setup$/.test(path)) return reply({ ok: true });
    const patch = path.match(/^\/trips\/([^/]+)$/);
    if (method === 'PATCH' && patch) {
      const changes = JSON.parse(init.body);
      state.patches.push(changes);
      if (state.patchRefusal && state.patches.length > (state.refuseAfter ?? 0)) return reply({ detail: state.patchRefusal }, 409);
      state.list = { ...state.list, trips: state.list.trips.map((t) => (t.id === patch[1] ? { ...t, ...(changes.name ? { name: changes.name } : {}), settings: { ...t.settings, ...(changes.currency ? { currency: changes.currency } : {}), ...(changes.timezone ? { timezone: changes.timezone } : {}) } } : t)) };
      return reply(state.patchAnswer);
    }
    return reply({});
  });
  globalThis.fetch = fetchMock;
}

beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  globalThis.localStorage?.clear();
  mounts.length = 0;
  setViewer({ person: 'owner' });
  install();
});
afterEach(() => { setActiveTrip(null); setViewer({ person: 'owner' }); vi.useRealTimers(); });

const shell = (entry = '/') => render(<MemoryRouter initialEntries={[entry]}><TripShell /></MemoryRouter>);
const press = (name) => fireEvent.click(screen.getByRole('button', { name }));
const kind = (c) => `${c.method} ${c.path}`;

describe('H1: trashing the trip that is open', () => {
  it('leaves for the empty view and never asks for the trashed trip again', async () => {
    state.list = fresh({ current: 'lisbon', trips: [LISBON, MEXICO] });
    shell('/?trip=lisbon');
    await screen.findByText('The trip screen for lisbon');
    press('Edit trip');
    fireEvent.click(await screen.findByRole('button', { name: 'Move this trip to the trash' }));
    fireEvent.click(screen.getByRole('button', { name: 'Yes, move it to the trash' }));
    expect(await screen.findByText('No trip planned')).toBeTruthy();
    expect(screen.queryByText('The trip screen for lisbon')).toBeNull();
    expect(getActiveTrip()).toBeNull();
    const after = calls.slice(calls.findIndex((c) => kind(c) === 'POST /trips/lisbon/trash') + 1);
    expect(after.length).toBeGreaterThan(0);
    expect(after.filter((c) => c.trip === 'lisbon')).toEqual([]);
  });
});

describe('H2: when the list of trips cannot be read', () => {
  it('says so with Try again, opens no trip (Mexico City least of all) and offers nothing to write', async () => {
    state.failList = true;
    shell();
    expect(await screen.findByRole('alert')).toHaveTextContent(/could not be read|Could not/i);
    expect(screen.queryByText(/The trip screen for/)).toBeNull();
    expect(screen.queryByRole('button', { name: 'New trip' })).toBeNull();
    state.failList = false;
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('No trip planned')).toBeTruthy();
  });

  it('shows the trips as last saved when there are some, for the trip it was on, and never as Mexico City', async () => {
    state.list = fresh({ current: 'lisbon', trips: [LISBON, MEXICO] });
    const first = shell();
    await screen.findByText('The trip screen for lisbon');
    first.unmount();
    state.failList = true;
    shell();
    expect(await screen.findByText('The trip screen for lisbon')).toBeTruthy();
    expect(screen.getByText(/as last saved/i)).toBeTruthy();
    expect(getActiveTrip()).toEqual({ id: 'lisbon', isDefault: false });
    // Not a time to make, change, pin or trash a trip.
    expect(screen.queryByRole('button', { name: 'New trip' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Edit trip' })).toBeNull();
  });
});

describe('M2: moving a stopped trip to the trash from the list', () => {
  const open = async () => {
    state.list = fresh({ current: 'lisbon', trips: [LISBON, STOPPED, MEXICO] });
    shell();
    await screen.findByText('The trip screen for lisbon');
  };

  it('asks first: the first tap sends nothing', async () => {
    await open();
    press('Move to the trash');
    expect(calls.filter((c) => kind(c) === 'POST /trips/paris/trash')).toEqual([]);
    expect(screen.getByRole('button', { name: 'Yes, move it to the trash' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'No, keep it' }));
    expect(screen.queryByRole('button', { name: 'Yes, move it to the trash' })).toBeNull();
  });

  it('says what the server said when it refuses, and does not say it was trashed', async () => {
    state.trashRefusal = 'That trip is still being set up; try again in a minute.';
    await open();
    press('Move to the trash');
    fireEvent.click(screen.getByRole('button', { name: 'Yes, move it to the trash' }));
    expect(await screen.findByText(/still being set up/)).toBeTruthy();
    expect(screen.queryByText(/was moved to Notion's trash/)).toBeNull();
  });

  it('says it was trashed only when it was', async () => {
    await open();
    press('Move to the trash');
    fireEvent.click(screen.getByRole('button', { name: 'Yes, move it to the trash' }));
    expect(await screen.findByText("Paris was moved to Notion's trash")).toBeTruthy();
    expect(calls.some((c) => kind(c) === 'POST /trips/paris/trash')).toBe(true);
  });
});

describe('M3: the partner is offered only what the server lets her do', () => {
  beforeEach(() => setViewer({ person: 'partner' }));

  it('has no pin, no choosing by date, no retry and no trash', async () => {
    state.list = fresh({ current: MX, pinned: true, trips: [{ ...MEXICO, pinned: true }, LISBON, STOPPED] });
    const view = shell();
    await screen.findByText(/Kept as the current trip\./);
    expect(screen.queryByRole('button', { name: 'Choose by date again' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Move to the trash' })).toBeNull();
    view.unmount();
    state.list = fresh({ current: 'lisbon', trips: [LISBON, MEXICO] });
    shell(`/?trip=${MX}`);
    await screen.findByText(/A past trip\./);
    expect(screen.getByRole('link', { name: 'Back to Lisbon' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Make this the current trip' })).toBeNull();
  });
});

describe('M3: a pin that fails says so', () => {
  it('shows the server’s words and leaves the button to try again', async () => {
    state.pinRefusal = 'There is no plan to open yet.';
    state.list = fresh({ current: 'lisbon', trips: [LISBON, MEXICO] });
    const unhandled = vi.fn();
    process.on('unhandledRejection', unhandled);
    shell(`/?trip=${MX}`);
    fireEvent.click(await screen.findByRole('button', { name: 'Make this the current trip' }));
    expect(await screen.findByText(/no plan to open yet/)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Make this the current trip' })).not.toBeDisabled();
    await new Promise((r) => setTimeout(r, 20));
    process.off('unhandledRejection', unhandled);
    expect(unhandled).not.toHaveBeenCalled();
  });
});

describe('M4: changing the trip on screen', () => {
  const edit = async () => {
    state.list = fresh({ current: 'lisbon', trips: [LISBON, MEXICO] });
    shell('/?trip=lisbon');
    await screen.findByText('The trip screen for lisbon');
    press('Edit trip');
    const name = await screen.findByLabelText('Name');
    fireEvent.change(name, { target: { value: 'Lisbon and Sintra' } });
    fireEvent.change(screen.getByLabelText('Currency'), { target: { value: 'GBP' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
  };

  it('draws the trip again so its money, zone and pin are the new ones, and names it by its new name', async () => {
    await edit();
    expect(await screen.findByText('Lisbon and Sintra was changed')).toBeTruthy();
    await waitFor(() => expect(mounts.filter((m) => m === 'lisbon').length).toBe(2));
  });

  it('can be undone: the changed fields go back as they were', async () => {
    await edit();
    fireEvent.click(await screen.findByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(state.patches.length).toBe(2));
    expect(state.patches[0]).toEqual({ name: 'Lisbon and Sintra', currency: 'GBP' });
    expect(state.patches[1]).toEqual({ name: 'Lisbon', currency: 'EUR' });
    await waitFor(() => expect(mounts.filter((m) => m === 'lisbon').length).toBe(3));
  });
});

describe('L5: the notice goes away on its own while a trip is being made', () => {
  it('after eight seconds, though the screen looks again every three', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const making = TRIP('rome', 'Rome', '2027-03-01', '2027-03-04', 'soon', {
      has_plan: false, kind: 'idea', setup: { state: 'running', step: 'places', error: null, done: 3, total: 10, by_app: true },
    });
    state.list = fresh({ current: 'lisbon', trips: [LISBON, making, MEXICO] });
    shell(`/?trip=${MX}`);
    fireEvent.click(await screen.findByRole('button', { name: 'Make this the current trip' }));
    expect(await screen.findByText('Mexico City is now the current trip')).toBeTruthy();
    // The screen looks again every three seconds (a trip is being made): each look must not restart the notice's clock.
    for (let i = 0; i < 4; i += 1) await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
    expect(screen.queryByText('Mexico City is now the current trip')).toBeNull();
  });
});

describe('L8: an older answer never replaces a newer one', () => {
  it('keeps the list the later request brought, even when the earlier one arrives after it', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const running = TRIP('rome', 'Rome', '2027-03-01', '2027-03-04', 'soon', {
      has_plan: false, kind: 'idea', setup: { state: 'running', step: 'places', error: null, done: 3, total: 10, by_app: true },
    });
    const finished = { ...running, has_plan: true, kind: 'planned', setup: { ...DONE } };
    state.list = fresh({ current: 'lisbon', trips: [LISBON, running, MEXICO] });
    shell();
    await screen.findByText('The trip screen for lisbon');
    expect(await screen.findByText(/Making Places/)).toBeTruthy();
    // The next look is slow, the one after it quick: the slow one's answer, stale, lands last.
    let release;
    const slow = new Promise((resolve) => { release = resolve; });
    let n = 0;
    state.listGate = (reply) => {
      n += 1;
      if (n === 1) return slow.then(() => reply(fresh({ current: 'lisbon', trips: [LISBON, running, MEXICO] })));
      return Promise.resolve(reply(fresh({ current: 'lisbon', trips: [LISBON, finished, MEXICO] })));
    };
    await act(async () => { await vi.advanceTimersByTimeAsync(3100); });     // the slow look goes out
    await act(async () => { await vi.advanceTimersByTimeAsync(3100); });     // the quick one goes out and lands
    expect(await screen.findByRole('link', { name: /Rome/ })).toBeTruthy();
    await act(async () => { release(); await vi.advanceTimersByTimeAsync(10); });
    expect(screen.getByRole('link', { name: /Rome/ })).toBeTruthy();
    expect(screen.queryByText(/Making Places/)).toBeNull();
  });
});

describe('L6: focus when the trigger is gone', () => {
  it('goes to the page’s heading after the trip that was changed is trashed, not to the body', async () => {
    state.list = fresh({ current: 'lisbon', trips: [LISBON, MEXICO] });
    shell('/?trip=lisbon');
    await screen.findByText('The trip screen for lisbon');
    press('Edit trip');
    fireEvent.click(await screen.findByRole('button', { name: 'Move this trip to the trash' }));
    fireEvent.click(screen.getByRole('button', { name: 'Yes, move it to the trash' }));
    const heading = await screen.findByRole('heading', { name: 'No trip planned' });
    await waitFor(() => expect(document.activeElement).toBe(heading));
  });

  it('still goes to the heading when the list comes back slowly, as on a phone', async () => {
    // focusHeading was a setTimeout(0): it fired before the reload answered, on the screen that was going (second
    // review, Nov 20). The reload is held here until well after that.
    state.list = fresh({ current: 'lisbon', trips: [LISBON, MEXICO] });
    shell('/?trip=lisbon');
    await screen.findByText('The trip screen for lisbon');
    let release;
    press('Edit trip');
    fireEvent.click(await screen.findByRole('button', { name: 'Move this trip to the trash' }));
    state.listGate = (reply) => new Promise((resolve) => { release = () => resolve(reply(state.list)); });
    fireEvent.click(screen.getByRole('button', { name: 'Yes, move it to the trash' }));
    await waitFor(() => expect(release).toBeTypeOf('function'));
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 50)); });
    await act(async () => { release(); });
    const heading = await screen.findByRole('heading', { name: 'No trip planned' });
    await waitFor(() => expect(document.activeElement).toBe(heading));
  });
});

describe('L4: what a trip keeps on this phone is its own', () => {
  const store = () => {
    const data = new Map();
    return { getItem: (k) => data.get(k) ?? null, setItem: (k, v) => data.set(k, v), keys: () => [...data.keys()] };
  };
  afterEach(() => setActiveTrip(null));

  it('keeps Mexico City’s keys as they were, and gives another trip its own', () => {
    expect(tripKey('trip.bring.v1', { id: MX, isDefault: true })).toBe('trip.bring.v1');
    expect(tripKey('trip.bring.v1', { id: 'paris', isDefault: false })).toBe('trip.bring.v1:paris');
  });

  it('does not show Mexico City’s Bring ticks, Explore filter or saved maps on a Paris trip', () => {
    const storage = store();
    setActiveTrip(MX, true);
    writeBring({ 'stop-1': ['passport'] }, storage);
    writeExplore({ type: 'Restaurants', q: '' }, storage);
    storage.setItem(tripKey('trip.offline.maps.v1'), 'yes');
    expect(offlineStatus(Date.now(), storage).maps).toBe(true);
    setActiveTrip('paris', false);
    expect(readBring(storage)).toEqual({});
    expect(readExplore(storage)).not.toMatchObject({ type: 'Restaurants' });
    expect(offlineStatus(Date.now(), storage).maps).toBe(false);
    setActiveTrip(MX, true);
    expect(readBring(storage)).toEqual({ 'stop-1': ['passport'] });
  });
});


describe('review2 L3: a refused Undo is said, and the notice stays', () => {
  it('shows what the server said and keeps Undo, instead of closing as if it had worked', async () => {
    state.list = fresh({ current: 'lisbon', trips: [LISBON, MEXICO] });
    state.refuseAfter = 1;                                    // the save is accepted; the Undo is refused
    state.patchRefusal = 'That trip is still being set up.';
    const unhandled = vi.fn();
    process.on('unhandledRejection', unhandled);
    shell('/?trip=lisbon');
    await screen.findByText('The trip screen for lisbon');
    press('Edit trip');
    fireEvent.change(await screen.findByLabelText('Currency'), { target: { value: 'GBP' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Undo' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('That trip is still being set up.');
    expect(screen.getByRole('button', { name: 'Undo' })).not.toBeDisabled();       // still there to try again
    await new Promise((r) => setTimeout(r, 20));
    process.off('unhandledRejection', unhandled);
    expect(unhandled).not.toHaveBeenCalled();
  });
});

describe('review2 L9: what a change of dates did is said', () => {
  const change = async () => {
    state.list = fresh({ current: 'lisbon', trips: [LISBON, MEXICO] });
    shell('/?trip=lisbon');
    await screen.findByText('The trip screen for lisbon');
    press('Edit trip');
    fireEvent.change(await screen.findByLabelText('Name'), { target: { value: 'Lisbon and Sintra' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
  };

  it('names the rows that went to the trash and the ones kept, with why', async () => {
    state.patchAnswer = { ok: true, days: { added: 0, removed: 2, kept: [{ day: '2026-12-02', title: "Arrive - dinner at Ana's", reason: 'you renamed it' }] } };
    await change();
    const said = await screen.findByText(/Lisbon and Sintra was changed/);
    expect(said.textContent).toContain('2 empty day rows went to Notion');
    expect(said.textContent).toContain("kept Arrive - dinner at Ana's (you renamed it)");
  });

  it('says nothing more when no day row was touched', async () => {
    state.patchAnswer = { ok: true, days: { added: 1, removed: 0, kept: [] } };
    await change();
    expect((await screen.findByText(/Lisbon and Sintra was changed/)).textContent).toBe('Lisbon and Sintra was changed');
  });
});

describe('review2 L9: what a Trash took is said', () => {
  it('lists the databases the server moved to the trash', async () => {
    state.list = fresh({ current: 'lisbon', trips: [LISBON, MEXICO] });
    state.trashAnswer = { ok: true, what: ['Itinerary', 'Places', "the trip's page"] };
    shell('/?trip=lisbon');
    await screen.findByText('The trip screen for lisbon');
    press('Edit trip');
    press('Move this trip to the trash');
    fireEvent.click(await screen.findByRole('button', { name: 'Yes, move it to the trash' }));
    expect((await screen.findByText(/Lisbon was moved to Notion's trash/)).textContent).toContain('Itinerary, Places');
  });
});
