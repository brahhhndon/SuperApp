/**
 * Making a trip, changing it, and adding to its empty days (the owner, 2026-11-11): a place and two dates,
 * honest progress while the server builds the trip's Notion page, a step that stopped retried or trashed,
 * the owner's alone, and a stop or a place added to a day straight to Notion, with Undo.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { getActiveTrip, setActiveTrip, trip as api } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import { setViewer } from '../../shared/viewer.js';
import AddToDay from './AddToDay.jsx';
import { EditContext } from './editing.js';
import TripShell from './Trips.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, trip: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});
vi.mock('./App.jsx', async () => {
  const { getActiveTrip: active } = await import('../../shared/api.js');
  const { Notice } = await vi.importActual('./App.jsx');
  return { default: () => <p>The trip screen for {active()?.id || 'no trip'}</p>, Notice };
});

const MX = '86ed4247-bf7f-4050-a691-ba494af2616c';
const TRIP = (id, name, start, end, state, extra = {}) => ({
  id, name, start, end, state, days_until: null, kind: 'planned', has_plan: true, gone: false, pinned: false, setup: null,
  settings: null, url: `https://www.notion.so/${id}`, source: 'notion', synced: true, default: id === MX, ...extra,
});
const MEXICO = TRIP(MX, 'Mexico City', '2026-10-23', '2026-11-02', 'past');
const PARIS = { name: 'Paris', label: 'Paris, Île-de-France, France', region: 'Île-de-France', country: 'France', country_code: 'FR',
  lat: 48.85341, lon: 2.3488, timezone: 'Europe/Paris', currency: 'EUR' };
const NOWHERE = { name: 'Zzyzx', label: 'Zzyzx, Nowhere', region: null, country: 'Nowhere', country_code: 'ZZ',
  lat: 1, lon: 2, timezone: 'Etc/UTC', currency: null };
const HOTEL = { name: 'Hotel Lumière', label: 'Hotel Lumière, Paris, France', region: null, country: 'France', country_code: 'FR',
  lat: 48.86, lon: 2.34, timezone: 'Europe/Paris', currency: 'EUR' };
const MAKING = (extra = {}) => ({ state: 'running', step: 'places', error: null, done: 3, total: 10, by_app: true, ...extra });

let list;
let results;
/** What POST answers: the place search from `results`, anything else from `fn`. */
const postWith = (fn) => api.post.mockImplementation((path, body) => (
  path === '/trips/geocode' ? Promise.resolve({ results }) : fn(path, body)));
const answer = (over) => { list = { today: '2026-11-11', current: null, pinned: false, trips: [MEXICO], ...over }; };

beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  setViewer({ person: 'owner' });
  answer();
  results = [PARIS];
  api.get.mockImplementation((path) => Promise.resolve(path === '/trips' ? list : {}));
  postWith(() => Promise.resolve({}));
  api.patch.mockResolvedValue({});
  api.del.mockResolvedValue({});
});
afterEach(() => { setActiveTrip(null); setViewer({ person: 'owner' }); });

const shell = (entry = '/') => render(<MemoryRouter initialEntries={[entry]}><TripShell /></MemoryRouter>);
const type = (label, value) => fireEvent.change(screen.getByLabelText(label), { target: { value } });

/** The New trip sheet, open, with Paris found and picked. */
async function pickParis() {
  shell();
  fireEvent.click(await screen.findByRole('button', { name: 'New trip' }));
  const where = await screen.findByRole('combobox', { name: 'Where' });
  fireEvent.change(where, { target: { value: 'Paris' } });
  fireEvent.click(await screen.findByRole('option', { name: /Paris, Île-de-France, France/ }));
}

describe('the entry points', () => {
  it('offers New trip on the empty main view, to the owner', async () => {
    shell();
    await screen.findByText('No trip planned');
    expect(screen.getAllByRole('button', { name: 'New trip' }).length).toBeGreaterThan(0);
    expect(screen.getByText(/Make one here, or add a trip to Travel Plans in Notion/)).toBeTruthy();
  });

  it('offers the partner New trip, but Edit trip only on a trip she made, and no pinning', async () => {
    setViewer({ person: 'partner' });
    const theirs = TRIP('lisbon', 'Lisbon', '2026-12-02', '2026-12-04', 'soon', { days_until: 21, can_edit: false });
    answer({ current: 'lisbon', trips: [theirs, MEXICO] });
    shell();
    await screen.findByText('The trip screen for lisbon');
    expect(screen.getByRole('button', { name: 'New trip' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Edit trip' })).toBeNull();
    // Nor anything else the server refuses her (review M3: pin, retry, trash; tripReview.test.jsx covers each).
    expect(screen.queryByRole('button', { name: 'Make this the current trip' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Choose by date again' })).toBeNull();
  });

  it('offers the partner Edit trip on a trip she made', async () => {
    setViewer({ person: 'partner' });
    const hers = TRIP('kyoto', 'Kyoto', '2026-12-02', '2026-12-04', 'soon', { days_until: 21, can_edit: true, created_by: 'partner', settings: { timezone: 'Asia/Tokyo', currency: 'JPY', home: null } });
    answer({ current: 'kyoto', trips: [hers, MEXICO] });
    shell();
    await screen.findByText('The trip screen for kyoto');
    expect(screen.getByRole('button', { name: 'Edit trip' })).toBeTruthy();
  });

  it('offers the owner a private switch, off to start with, and sends it when it is on', async () => {
    await pickParis();
    const box = screen.getByLabelText(/Plan this privately/);
    expect(box.checked).toBe(false);
    fireEvent.click(box);
    type('Language (optional)', 'French');
    type('First day', '2026-12-01');
    fireEvent.click(screen.getByRole('button', { name: 'Create the trip' }));
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/trips', expect.objectContaining({ private: true, language: 'French', country: 'FR' })));
  });

  it('does not send private unless the switch was turned on', async () => {
    await pickParis();
    type('First day', '2026-12-01');
    fireEvent.click(screen.getByRole('button', { name: 'Create the trip' }));
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/trips', expect.not.objectContaining({ private: true })));
  });

  it('gives the partner no private switch', async () => {
    setViewer({ person: 'partner' });
    await pickParis();
    expect(screen.queryByLabelText(/Plan this privately/)).toBeNull();
    expect(screen.getByLabelText('Language (optional)')).toBeTruthy();
  });

  it('offers Edit trip on a trip that is not Mexico City, and never on Mexico City', async () => {
    answer({ current: 'lisbon', trips: [TRIP('lisbon', 'Lisbon', '2026-12-02', '2026-12-04', 'soon', { days_until: 21, settings: { timezone: 'Europe/Lisbon', currency: 'EUR', home: null } }), MEXICO] });
    shell();
    await screen.findByText('The trip screen for lisbon');
    expect(screen.getByRole('button', { name: 'Edit trip' })).toBeTruthy();
    cleanupRoute();
    answer({ current: null, trips: [MEXICO] });
    shell(`/?trip=${MX}`);
    await screen.findByText('A past trip.', { exact: false });
    expect(screen.queryByRole('button', { name: 'Edit trip' })).toBeNull();
  });
});

function cleanupRoute() { document.body.innerHTML = ''; }

describe('finding a place', () => {
  it('asks the server, after a pause, for a line of two letters or more, and lists what it finds', async () => {
    shell();
    fireEvent.click(await screen.findByRole('button', { name: 'New trip' }));
    const where = await screen.findByRole('combobox', { name: 'Where' });
    fireEvent.change(where, { target: { value: 'P' } });
    await new Promise((r) => setTimeout(r, 450));
    expect(api.post).not.toHaveBeenCalledWith('/trips/geocode', expect.anything());
    fireEvent.change(where, { target: { value: 'Paris' } });
    expect(await screen.findByRole('option', { name: /Paris, Île-de-France, France/ })).toBeTruthy();
    expect(api.post).toHaveBeenCalledWith('/trips/geocode', { q: 'Paris' });
  });

  it('says when nothing is found and when the search could not be reached', async () => {
    results = [];
    shell();
    fireEvent.click(await screen.findByRole('button', { name: 'New trip' }));
    fireEvent.change(await screen.findByRole('combobox', { name: 'Where' }), { target: { value: 'Qqqq' } });
    expect(await screen.findByText(/No place found/)).toBeTruthy();
    api.post.mockImplementation((path) => (path === '/trips/geocode' ? Promise.reject(new Error('down')) : Promise.resolve({})));
    fireEvent.change(screen.getByRole('combobox', { name: 'Where' }), { target: { value: 'Rome' } });
    expect(await screen.findByText(/could not be reached/)).toBeTruthy();
  });
});

describe('making a trip', () => {
  it('fills the name, time zone and currency from the place, and needs two dates before Create', async () => {
    await pickParis();
    expect(screen.getByLabelText('Name').value).toBe('Paris');
    expect(screen.getByLabelText('Time zone').value).toBe('Europe/Paris');
    expect(screen.getByLabelText('Currency').value).toBe('EUR');
    const create = screen.getByRole('button', { name: 'Create the trip' });
    expect(create.disabled).toBe(true);
    expect(screen.getByText(/Still needed: two dates/)).toBeTruthy();
    type('First day', '2026-12-01');
    expect(screen.getByLabelText('Last day').value).toBe('2026-12-01');
    expect(create.disabled).toBe(false);
    type('Last day', '2026-11-20');
    expect(screen.getByText('The last day comes before the first.')).toBeTruthy();
    expect(create.disabled).toBe(true);
  });

  it('asks for a currency by hand when the country’s is not known, and says so', async () => {
    results = [NOWHERE];
    shell();
    fireEvent.click(await screen.findByRole('button', { name: 'New trip' }));
    fireEvent.change(await screen.findByRole('combobox', { name: 'Where' }), { target: { value: 'Zzyzx' } });
    fireEvent.click(await screen.findByRole('option', { name: /Zzyzx, Nowhere/ }));
    type('First day', '2026-12-01');
    expect(screen.getByText(/currency of Nowhere is not known here/)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Create the trip' }).disabled).toBe(true);
    type('Currency', 'zzz');
    expect(screen.getByLabelText('Currency').value).toBe('ZZZ');
    expect(screen.getByRole('button', { name: 'Create the trip' }).disabled).toBe(false);
  });

  it('sends the whole request, with the place’s pin, and shows the steps while it is made, then opens the trip', async () => {
    postWith((path) => Promise.resolve(path === '/trips' ? { id: 'paris', created: true, setup: MAKING({ step: 'row', done: 1 }) } : {}));
    await pickParis();
    type('First day', '2026-12-01');
    type('Last day', '2026-12-04');
    fireEvent.click(screen.getByRole('button', { name: 'Create the trip' }));
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/trips', expect.objectContaining({
      name: 'Paris', start: '2026-12-01', end: '2026-12-04', timezone: 'Europe/Paris', currency: 'EUR', where: 'Paris, Île-de-France, France',
      home: { lat: 48.85341, lon: 2.3488, label: 'Paris', address: null }, request_id: expect.any(String),
    })));
    // Steps, from the server's own record of them.
    expect(await screen.findByText(/Making the trip page… \(2 of 10\)/)).toBeTruthy();
    expect(screen.getByRole('progressbar', { name: 'Setting up the trip' })).toBeTruthy();
    expect(screen.getByText(/You can close this/)).toBeTruthy();
    // Then the list says it is done: the trip opens and the screen says what the rule decided.
    answer({ current: 'paris', trips: [TRIP('paris', 'Paris', '2026-12-01', '2026-12-04', 'soon', { days_until: 20, setup: { state: 'done', step: 'finish', error: null, done: 10, total: 10, by_app: true } }), MEXICO] });
    expect(await screen.findByText('The trip screen for paris', {}, { timeout: 6000 })).toBeTruthy();
    expect(screen.getByText('Paris is ready, and is now the current trip')).toBeTruthy();
  }, 15000);

  it('says it is not the current trip when another is on, and when the new one will become it', async () => {
    postWith((path) => Promise.resolve(path === '/trips' ? { id: 'paris', created: true, setup: MAKING() } : {}));
    answer({ current: 'lisbon', trips: [TRIP('lisbon', 'Lisbon', '2026-11-20', '2026-11-30', 'now'), MEXICO] });
    await pickParis();
    type('First day', '2026-12-01');
    fireEvent.click(screen.getByRole('button', { name: 'Create the trip' }));
    await screen.findByText(/Making Places/);
    answer({ current: 'lisbon', trips: [TRIP('lisbon', 'Lisbon', '2026-11-20', '2026-11-30', 'now'),
      TRIP('paris', 'Paris', '2026-12-01', '2026-12-01', 'soon', { days_until: 20, setup: null }), MEXICO] });
    expect(await screen.findByText(/Paris is ready. It becomes the current trip when it starts/, {}, { timeout: 6000 })).toBeTruthy();
  }, 15000);

  it('says what is wrong in the server’s words and keeps the form', async () => {
    postWith(() => Promise.reject(new Error('Give the trip’s time zone, like Europe/Paris.')));
    await pickParis();
    type('First day', '2026-12-01');
    fireEvent.click(screen.getByRole('button', { name: 'Create the trip' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Give the trip’s time zone');
    expect(screen.getByLabelText('Name').value).toBe('Paris');
  });

  it('uses the stay as the home base when one is chosen', async () => {
    postWith((path) => Promise.resolve(path === '/trips' ? { id: 'paris', created: true, setup: MAKING() } : {}));
    await pickParis();
    results = [HOTEL];
    fireEvent.change(screen.getByRole('combobox', { name: /Where you're staying/ }), { target: { value: 'Hotel Lumi' } });
    fireEvent.click(await screen.findByRole('option', { name: /Hotel Lumière/ }));
    type('First day', '2026-12-01');
    fireEvent.click(screen.getByRole('button', { name: 'Create the trip' }));
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/trips', expect.objectContaining({
      home: { lat: 48.86, lon: 2.34, label: 'Hotel Lumière', address: 'Hotel Lumière, Paris, France' } })));
  });

  it('a step that stopped says why, and Try again picks it up, or the trip goes to the trash', async () => {
    postWith((path) => {
      if (path === '/trips') return Promise.resolve({ id: 'paris', created: true, setup: MAKING({ state: 'failed', error: 'Notion said no.' }) });
      if (path === '/trips/paris/setup') return Promise.resolve({ id: 'paris', setup: MAKING({ step: 'itinerary', done: 4 }) });
      return Promise.resolve({});
    });
    await pickParis();
    type('First day', '2026-12-01');
    fireEvent.click(screen.getByRole('button', { name: 'Create the trip' }));
    expect(await screen.findByText('Notion said no.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/trips/paris/setup'));
    expect(await screen.findByText(/Making the Itinerary… \(5 of 10\)/)).toBeTruthy();
  });

  it('puts what the app made in the trash from a failed setup', async () => {
    postWith((path) => Promise.resolve(path === '/trips'
      ? { id: 'paris', created: true, setup: MAKING({ state: 'failed', error: 'Notion said no.' }) } : {}));
    await pickParis();
    type('First day', '2026-12-01');
    fireEvent.click(screen.getByRole('button', { name: 'Create the trip' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Move to the trash' }));
    expect(api.post).not.toHaveBeenCalledWith('/trips/paris/trash');          // the first tap only asks (review M2)
    fireEvent.click(screen.getByRole('button', { name: 'Yes, move it to the trash' }));
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/trips/paris/trash'));
    expect(await screen.findByText("Paris was moved to Notion's trash")).toBeTruthy();
  });

  it('says what the server refused, and not that it was trashed, when the trash is refused', async () => {
    postWith((path) => (path === '/trips'
      ? Promise.resolve({ id: 'paris', created: true, setup: MAKING({ state: 'failed', error: 'Notion said no.' }) })
      : Promise.reject(new Error('That trip is still being set up; try again in a minute.'))));
    await pickParis();
    type('First day', '2026-12-01');
    fireEvent.click(screen.getByRole('button', { name: 'Create the trip' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Move to the trash' }));
    fireEvent.click(screen.getByRole('button', { name: 'Yes, move it to the trash' }));
    expect(await screen.findByText(/still being set up/)).toBeTruthy();
    expect(screen.queryByText(/was moved to Notion's trash/)).toBeNull();
  });
});

describe('the place search (review L2 and L7)', () => {
  it('drops the pick when the line is retyped, so Create does not send Paris’s pin under Lyon', async () => {
    await pickParis();
    type('First day', '2026-12-01');
    expect(screen.getByRole('button', { name: 'Create the trip' }).disabled).toBe(false);
    fireEvent.change(screen.getByRole('combobox', { name: 'Where' }), { target: { value: 'Lyon' } });
    expect(screen.getByRole('button', { name: 'Create the trip' }).disabled).toBe(true);
    expect(screen.queryByText(/Map pin:/)).toBeNull();
  });

  it('finds the stay as a hotel or an address near the city, says who found it and which one was picked', async () => {
    // Fix-first #19 (review 2026-11-13): the stay went to the city search, which knows no hotel or street.
    const GOOGLE_HOTEL = { ...HOTEL, label: 'Hotel Lumière, 4 Rue Saint-Florentin, Paris, France', address: '4 Rue Saint-Florentin, Paris, France',
      source: 'google', street_only: false };
    const STREET = { ...HOTEL, name: 'Rue Saint-Florentin', label: 'Rue Saint-Florentin, Paris, France', address: 'Rue Saint-Florentin, Paris, France',
      source: 'google', street_only: true };
    api.post.mockImplementation((path, body) => (path === '/trips/geocode'
      ? Promise.resolve(body.kind === 'stay' ? { results: [GOOGLE_HOTEL, STREET], source: 'google' } : { results })
      : Promise.resolve({})));
    await pickParis();
    fireEvent.change(screen.getByRole('combobox', { name: /Where you're staying/ }), { target: { value: 'Hotel Lumi' } });
    const option = await screen.findByRole('option', { name: /Hotel Lumière, 4 Rue/ });
    expect(api.post).toHaveBeenCalledWith('/trips/geocode', { q: 'Hotel Lumi', kind: 'stay', near: expect.objectContaining({ lat: 48.85341, lon: 2.3488 }) });
    expect(within(screen.getByRole('listbox')).getAllByRole('option')).toHaveLength(2);                 // a few to choose among
    expect(screen.getByText(/The street, not the door/)).toBeTruthy();
    expect(screen.getByText('Google Maps').getAttribute('translate')).toBe('no');
    fireEvent.click(option);
    expect(screen.getByText(/Picked: Hotel Lumière, 4 Rue Saint-Florentin, Paris, France · Google Maps/)).toBeTruthy();
    expect(screen.getByText(/Home base: 48\.860/)).toBeTruthy();
  });

  it('says plainly when the stay is not found near the city', async () => {
    api.post.mockImplementation((path, body) => (path === '/trips/geocode'
      ? Promise.resolve(body.kind === 'stay' ? { results: [], source: 'osm' } : { results })
      : Promise.resolve({})));
    await pickParis();
    fireEvent.change(screen.getByRole('combobox', { name: /Where you're staying/ }), { target: { value: 'Hotel Nowhere' } });
    expect(await screen.findByText(/Nothing found near Paris: try the street and number/)).toBeTruthy();
  });

  it('lets the stay be cleared, and the pin goes back to the city', async () => {
    await pickParis();
    type('First day', '2026-12-01');
    results = [HOTEL];
    const stay = screen.getByRole('combobox', { name: /Where you're staying/ });
    fireEvent.change(stay, { target: { value: 'Hotel Lumi' } });
    fireEvent.click(await screen.findByRole('option', { name: /Hotel Lumière/ }));
    expect(screen.getByText(/Home base: 48\.860/)).toBeTruthy();
    fireEvent.change(stay, { target: { value: '' } });
    expect(screen.getByText(/Map pin: 48\.853/)).toBeTruthy();
  });

  it('is a combobox as the pattern says: the list is named only while there is one, arrows move, Enter picks, Escape closes', async () => {
    results = [PARIS, { ...PARIS, label: 'Paris, Texas, United States', name: 'Paris', timezone: 'America/Chicago', currency: 'USD', lat: 33.66, lon: -95.55 }];
    shell();
    fireEvent.click(await screen.findByRole('button', { name: 'New trip' }));
    const where = await screen.findByRole('combobox', { name: 'Where' });
    expect(where.getAttribute('aria-controls')).toBeNull();
    fireEvent.change(where, { target: { value: 'Paris' } });
    await screen.findByRole('option', { name: /Paris, Texas/ });
    expect(where.getAttribute('aria-expanded')).toBe('true');
    expect(where.getAttribute('aria-controls')).toBe(screen.getByRole('listbox').id);
    expect(screen.queryAllByRole('button').some((b) => /Paris, Texas/.test(b.textContent))).toBe(false);      // no button inside an option
    fireEvent.keyDown(where, { key: 'ArrowDown' });
    fireEvent.keyDown(where, { key: 'ArrowDown' });
    expect(where.getAttribute('aria-activedescendant')).toBe(screen.getByRole('option', { name: /Paris, Texas/ }).id);
    expect(screen.getByRole('option', { name: /Paris, Texas/ }).getAttribute('aria-selected')).toBe('true');
    fireEvent.keyDown(where, { key: 'Escape' });
    expect(screen.queryByRole('listbox')).toBeNull();
    expect(where.getAttribute('aria-controls')).toBeNull();
    fireEvent.change(where, { target: { value: 'Paris, T' } });
    await screen.findByRole('option', { name: /Paris, Texas/ });
    fireEvent.keyDown(where, { key: 'ArrowDown' });
    fireEvent.keyDown(where, { key: 'ArrowDown' });
    fireEvent.keyDown(where, { key: 'Enter' });
    expect(where.value).toBe('Paris, Texas, United States');
    expect(screen.getByLabelText('Time zone').value).toBe('America/Chicago');
  });
});

describe('trips being made, in the list', () => {
  it('shows a trip setting up with its step, not a link, and looks again until it is done', async () => {
    answer({ current: null, trips: [TRIP('paris', 'Paris', '2026-12-01', '2026-12-04', 'soon', { has_plan: false, kind: 'idea', setup: MAKING() }), MEXICO] });
    shell();
    expect(await screen.findByText(/Making Places… \(4 of 10\)/)).toBeTruthy();
    expect(screen.queryByRole('link', { name: /Paris/ })).toBeNull();
  });

  it('retries a stopped setup from the list', async () => {
    answer({ current: null, trips: [TRIP('paris', 'Paris', '2026-12-01', '2026-12-04', 'soon', { has_plan: false, kind: 'idea', setup: MAKING({ state: 'failed', error: 'Interrupted.' }) }), MEXICO] });
    shell();
    fireEvent.click(await screen.findByRole('button', { name: 'Try again' }));
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/trips/paris/setup'));
  });

  it('offers Set up planning for a trip someone made in Notion with no plan, and says what is missing', async () => {
    answer({ current: null, trips: [TRIP('rome', 'Rome', '2026-12-10', '2026-12-14', 'soon', { has_plan: false, kind: 'idea' }), MEXICO] });
    api.post.mockRejectedValue(new Error('Give the trip’s currency as a three-letter code like EUR.'));
    shell('/?trip=rome');
    fireEvent.click(await screen.findByRole('button', { name: 'Set up planning' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('currency');
  });
});

describe('changing a trip', () => {
  const LISBON = TRIP('lisbon', 'Lisbon', '2026-12-02', '2026-12-04', 'soon', {
    days_until: 21, setup: { state: 'done', step: 'finish', error: null, done: 10, total: 10, by_app: true },
    settings: { where: 'Lisbon, Portugal', timezone: 'Europe/Lisbon', currency: 'EUR', home: { lat: 38.7, lon: -9.1, label: 'Baixa' } } });

  async function open(settings = {}) {
    answer({ current: 'lisbon', trips: [{ ...LISBON, settings: { ...LISBON.settings, ...settings } }, MEXICO] });
    shell();
    fireEvent.click(await screen.findByRole('button', { name: 'Edit trip' }));
    return screen.findByRole('form', { name: 'Change Lisbon' });
  }

  it('shows what the trip says now, and Save waits for a change', async () => {
    const form = await open();
    expect(within(form).getByLabelText('Name').value).toBe('Lisbon');
    expect(within(form).getByLabelText('Time zone').value).toBe('Europe/Lisbon');
    expect(within(form).getByLabelText('First day').value).toBe('2026-12-02');
    expect(within(form).getByRole('button', { name: 'Save' }).disabled).toBe(true);
  });

  it('sends only what changed', async () => {
    const form = await open();
    fireEvent.change(within(form).getByLabelText('Name'), { target: { value: 'Lisbon and Sintra' } });
    fireEvent.change(within(form).getByLabelText('Last day'), { target: { value: '2026-12-06' } });
    expect(screen.getByText(/New dates get a row in Trip days/)).toBeTruthy();
    fireEvent.click(within(form).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(api.patch).toHaveBeenCalledWith('/trips/lisbon', { name: 'Lisbon and Sintra', end: '2026-12-06' }));
    expect(await screen.findByText('Lisbon and Sintra was changed')).toBeTruthy();   // by its new name (review M4)
  });

  it('can be saved again: each opening starts from the trip as it is now, not from the last save', async () => {
    api.patch.mockImplementation((_path, sent) => {
      list = { ...list, trips: list.trips.map((t) => (t.id === 'lisbon' ? { ...t, ...sent } : t)) };
      return Promise.resolve({});
    });
    const rename = async (from, to) => {
      const form = await screen.findByRole('form', { name: `Change ${from}` });
      fireEvent.change(within(form).getByLabelText('Name'), { target: { value: to } });
      fireEvent.click(within(form).getByRole('button', { name: 'Save' }));
      await screen.findByText(`${to} was changed`);
    };
    await open();
    await rename('Lisbon', 'Lisbon and Sintra');
    fireEvent.click(screen.getByRole('button', { name: 'Edit trip' }));
    await rename('Lisbon and Sintra', 'Lisbon and Porto');
    expect(api.patch).toHaveBeenLastCalledWith('/trips/lisbon', { name: 'Lisbon and Porto' });

    // Undone, the form says what the trip says, so Save has nothing to send.
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Undo' })).toBeNull());
    fireEvent.click(screen.getByRole('button', { name: 'Edit trip' }));
    const form = await screen.findByRole('form', { name: 'Change Lisbon and Sintra' });
    expect(within(form).getByLabelText('Name').value).toBe('Lisbon and Sintra');
    expect(within(form).getByRole('button', { name: 'Save' }).disabled).toBe(true);
  });

  it('puts Temperatures back to Automatic and Language back to blank, and Undo writes them again', async () => {
    const form = await open({ language: 'Portuguese', units: 'imperial' });
    fireEvent.change(within(form).getByLabelText('Temperatures'), { target: { value: '' } });
    fireEvent.change(within(form).getByLabelText('Language'), { target: { value: ' ' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(api.patch).toHaveBeenLastCalledWith('/trips/lisbon', { language: '', units: '' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(api.patch).toHaveBeenLastCalledWith('/trips/lisbon', { language: 'Portuguese', units: 'imperial' }));
  });

  it('Undo of a first Language and Temperatures leaves them blank again', async () => {
    const form = await open();
    fireEvent.change(within(form).getByLabelText('Temperatures'), { target: { value: 'metric' } });
    fireEvent.change(within(form).getByLabelText('Language'), { target: { value: 'Portuguese' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(api.patch).toHaveBeenLastCalledWith('/trips/lisbon', { language: '', units: '' }));
  });

  it('says what the server refused', async () => {
    const form = await open();
    api.patch.mockRejectedValue(new Error('“Mars/Olympus” is not a time zone name.'));
    fireEvent.change(within(form).getByLabelText('Time zone'), { target: { value: 'Mars/Olympus' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('not a time zone');
  });

  it('asks once more before the trash, and only for a trip the app made', async () => {
    const form = await open();
    fireEvent.click(within(form).getByRole('button', { name: 'Move this trip to the trash' }));
    expect(screen.getByText(/can be restored/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'No, keep it' }));
    expect(api.post).not.toHaveBeenCalledWith('/trips/lisbon/trash');
    // Trashed, the list no longer has it: the screen must leave it (review H1: it stayed on the trashed trip).
    postWith((path) => { if (path === '/trips/lisbon/trash') answer({ current: null, trips: [MEXICO] }); return Promise.resolve({}); });
    fireEvent.click(within(form).getByRole('button', { name: 'Move this trip to the trash' }));
    fireEvent.click(screen.getByRole('button', { name: 'Yes, move it to the trash' }));
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/trips/lisbon/trash'));
    expect(await screen.findByText('No trip planned')).toBeTruthy();
    expect(screen.queryByText('The trip screen for lisbon')).toBeNull();
    expect(getActiveTrip()).toBeNull();
  });

  it('offers no trash for a trip that was found in Notion', async () => {
    answer({ current: 'lisbon', trips: [{ ...LISBON, setup: null }, MEXICO] });
    shell();
    fireEvent.click(await screen.findByRole('button', { name: 'Edit trip' }));
    const form = await screen.findByRole('form', { name: 'Change Lisbon' });
    expect(within(form).queryByRole('button', { name: /trash/ })).toBeNull();
  });
});

describe('adding to a day', () => {
  const act = vi.fn(async (send) => send());
  const show = (empty = true) => render(
    <EditContext.Provider value={{ act, tripDays: ['2026-12-02'] }}><AddToDay day="2026-12-02" empty={empty} /></EditContext.Provider>,
  );
  beforeEach(() => { act.mockClear(); });

  it('says an empty day is empty, calmly, and leads with the two buttons', () => {
    show();
    expect(screen.getByText('Nothing is planned for this day yet.')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Add a stop' }).className).toContain('btn-primary');
    expect(screen.getByRole('button', { name: 'Add a place' })).toBeTruthy();
  });

  it('says nothing about emptiness on a day that has stops', () => {
    show(false);
    expect(screen.queryByText(/Nothing is planned/)).toBeNull();
    expect(screen.getByRole('button', { name: 'Add a stop' }).className).not.toContain('btn-primary');
  });

  it('adds a stop of its own with a kind and a time, and Undo takes it back', async () => {
    api.post.mockResolvedValue({ id: 'stop-1' });
    show();
    fireEvent.click(screen.getByRole('button', { name: 'Add a stop' }));
    const form = screen.getByRole('form', { name: /Add a stop to/ });
    fireEvent.change(within(form).getByLabelText('Stop'), { target: { value: 'Louvre' } });
    fireEvent.change(within(form).getByLabelText('Kind'), { target: { value: 'See' } });
    fireEvent.change(within(form).getByLabelText('Time (optional)'), { target: { value: '10:30' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Add the stop' }));
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/stops', { day: '2026-12-02', name: 'Louvre', kind: 'See', clock: '10:30', notes: null }));
    expect(act.mock.calls[0][1]).toMatch(/Added Louvre to /);
    await act.mock.calls[0][2]({ id: 'stop-1' });
    expect(api.del).toHaveBeenCalledWith('/stops/stop-1');
  });

  it('adds a place to the research with a type and an address, and Undo takes it back', async () => {
    api.post.mockResolvedValue({ id: 'place-1' });
    show();
    fireEvent.click(screen.getByRole('button', { name: 'Add a place' }));
    const form = screen.getByRole('form', { name: 'Add a place' });
    fireEvent.change(within(form).getByLabelText('Place'), { target: { value: 'Le Comptoir' } });
    fireEvent.change(within(form).getByLabelText('Type'), { target: { value: 'Restaurants' } });
    fireEvent.change(within(form).getByLabelText('Address (optional)'), { target: { value: '9 Carrefour de l’Odéon' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Add the place' }));
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/places', { name: 'Le Comptoir', kind: 'Restaurants', address: '9 Carrefour de l’Odéon', notes: null }));
    await act.mock.calls[0][2]({ id: 'place-1' });
    expect(api.del).toHaveBeenCalledWith('/places/place-1');
  });

  it('needs a name, and says what the server refused', async () => {
    show();
    fireEvent.click(screen.getByRole('button', { name: 'Add a stop' }));
    const form = screen.getByRole('form', { name: /Add a stop to/ });
    fireEvent.click(within(form).getByRole('button', { name: 'Add the stop' }));
    expect(screen.getByRole('alert')).toHaveTextContent('Give it a name.');
    expect(api.post).not.toHaveBeenCalled();
    api.post.mockRejectedValue(new Error('a time is HH:MM, like 19:30'));
    fireEvent.change(within(form).getByLabelText('Stop'), { target: { value: 'Dinner' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Add the stop' }));
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('HH:MM'));
  });
});
