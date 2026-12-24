/**
 * The Restaurants list (2026-11-04): the places waiting on Measure on Resy
 * are marked and can be shown alone, and the form keeps a place's meals.
 */
import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import AdminScreen from './AdminScreen.jsx';
import api from '../api.js';

vi.mock('../api.js', () => ({
  default: {
    restaurants: vi.fn(), updateRestaurant: vi.fn(), deleteRestaurant: vi.fn(), settings: vi.fn(), availableCalendars: vi.fn(),
    saveSettings: vi.fn(), previewWindow: vi.fn(), measureWindow: vi.fn(),
    measureAll: vi.fn(), measureAllProgress: vi.fn(),
  },
}));

const place = (over) => ({
  id: 1, name: 'X', neighborhood: 'East Village', borough: 'Manhattan', cuisine: 'Japanese', price_tier: '$',
  platform: 'resy', platform_name: 'Resy', drop_type: 'rolling', days_out: 14, drop_hour: 9, drop_minute: 0,
  drop_label: '9:00am', open_days: null, meals: null, daytime_only: false, needs_measure: false,
  booking_url: 'https://resy.com/cities/new-york-ny/venues/x', starred: false, closed: false,
  cuisine_families: ['Japanese'], ...over,
});

const ROWS = [
  place({ id: 1, name: 'Bong', needs_measure: true, measurable: true }),
  place({ id: 2, name: 'Ramen by Ra', drop_type: 'monthly_1', meals: ['breakfast', 'lunch'], daytime_only: true }),
  place({ id: 3, name: 'Torrisi', needs_measure: true, measurable: true, drop_hour: 22 }),
];

function show() {
  render(<MemoryRouter><AdminScreen say={vi.fn()} onClose={vi.fn()} /></MemoryRouter>);
}

beforeEach(() => {
  window.history.replaceState(null, '', '#admin');
  vi.clearAllMocks();
  api.restaurants.mockResolvedValue(ROWS);
  api.settings.mockResolvedValue({});
  api.availableCalendars.mockResolvedValue([]);
  api.previewWindow.mockResolvedValue({ ok: true, message: '', entries: [] });
  api.measureAllProgress.mockResolvedValue({ running: false, done: 0, total: 0, results: [] });
  api.updateRestaurant.mockImplementation(async (id, patch) => ({ ...ROWS.find((r) => r.id === id), ...patch }));
});

describe('places to measure', () => {
  it('each is marked, and the button shows only them', async () => {
    show();
    const button = await screen.findByRole('button', { name: 'To measure (2)' });
    expect(screen.getAllByText('Measure', { selector: '.dn-todo-tag' })).toHaveLength(2);
    await userEvent.click(button);
    // Its own view, with its own heading and a way back; the search and its
    // filters, which don't apply, are out of the way (2026-11-06).
    expect(screen.getByRole('heading', { name: 'Measure on Resy' })).toBeInTheDocument();
    expect(screen.queryByRole('searchbox', { name: 'Search restaurants' })).toBeNull();
    expect(screen.queryByText('Cuisine')).toBeNull();
    expect(screen.queryByText('Ramen by Ra')).toBeNull();
    expect(screen.getByText('2 to measure')).toBeInTheDocument();
    expect(window.location.hash).toBe('#admin?measure=1');
    // The list to measure offers measuring it all in one press.
    expect(await screen.findByRole('button', { name: 'Measure all (2)' })).toBeEnabled();
    // A chore, not a search: nothing to save (seen in the demo copy, 2026-11-04).
    expect(screen.queryByRole('button', { name: /Save this search/ })).toBeNull();
    // The tag is its own word to a screen reader, not "BongMeasure".
    expect(screen.getByRole('heading', { name: 'Bong Measure' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: '‹ Back to all restaurants' }));
    expect(screen.getByRole('searchbox', { name: 'Search restaurants' })).toBeInTheDocument();
    expect(screen.getByText('Ramen by Ra')).toBeInTheDocument();
  });
});

describe('every place measured', () => {
  it('the list still offers re-measuring every Resy place, and when it reads best', async () => {
    api.restaurants.mockResolvedValue(ROWS.map((r) => ({ ...r, needs_measure: false })));
    show();
    await userEvent.click(await screen.findByRole('button', { name: 'Measure on Resy' }));
    expect(screen.getByText(/All 2 rolling Resy places are measured/)).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: 'Re-measure every Resy place (2)' })).toBeEnabled();
    expect(screen.queryByRole('button', { name: /^Measure all/ })).toBeNull();
    // The day's last release on file among them is Torrisi's 10:00pm.
    expect(screen.getByText(/Most reliable late in the evening, after 10:00pm/)).toBeInTheDocument();
    // A last release earlier in the day isn't named: "after noon" isn't late.
    cleanup();
    api.restaurants.mockResolvedValue(ROWS.map((r) => ({ ...r, needs_measure: false, drop_hour: 12 })));
    show();
    expect(await screen.findByText(/^Most reliable late in the evening: by then/)).toBeInTheDocument();
    // An empty measure list is every place measured, not "nothing saved yet".
    expect(screen.queryByRole('link', { name: 'Look in Discoveries' })).toBeNull();
  });
});

async function openRow(name) {
  const row = (await screen.findByText(name)).closest('.dn-card');
  await userEvent.click(within(row).getByRole('button', { expanded: false }));
  return row;
}

describe('deleting a place (2026-12-24)', () => {
  it('asks first, saying what goes with it, and Keep it deletes nothing', async () => {
    show();
    const row = await openRow('Torrisi');
    await userEvent.click(within(row).getByRole('button', { name: /^Delete/ }));
    const sheet = await screen.findByRole('dialog', { name: 'Delete Torrisi?' });
    expect(sheet).toHaveTextContent('drop alarms, which come off the calendar');
    expect(sheet).toHaveTextContent("goes to Notion's trash");
    expect(sheet).toHaveTextContent('There is no Undo here');
    expect(api.deleteRestaurant).not.toHaveBeenCalled();
    await userEvent.click(within(sheet).getByRole('button', { name: 'Keep it' }));
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Delete Torrisi?' })).toBeNull());
    expect(api.deleteRestaurant).not.toHaveBeenCalled();
  });

  it('deletes once when confirmed', async () => {
    api.deleteRestaurant.mockResolvedValue(null);
    show();
    const row = await openRow('Torrisi');
    await userEvent.click(within(row).getByRole('button', { name: /^Delete/ }));
    const sheet = await screen.findByRole('dialog', { name: 'Delete Torrisi?' });
    await userEvent.click(within(sheet).getByRole('button', { name: 'Delete Torrisi' }));
    await waitFor(() => expect(api.deleteRestaurant).toHaveBeenCalledTimes(1));
    expect(api.deleteRestaurant).toHaveBeenCalledWith(3);
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Delete Torrisi?' })).toBeNull());
  });
});

describe('saving an edit (2026-12-24)', () => {
  it('sends only what was changed, so a place with no days out can be saved', async () => {
    api.restaurants.mockResolvedValue([place({ id: 9, name: 'Unsaid', days_out: null, drop_hour: null, tip: 'Old tip' })]);
    show();
    const row = await openRow('Unsaid');
    expect(row).toHaveTextContent('release time not known');
    await userEvent.type(within(row).getByDisplayValue('East Village'), ' South');
    await userEvent.click(within(row).getByRole('button', { name: /^Save/ }));
    await waitFor(() => expect(api.updateRestaurant).toHaveBeenCalledWith(9, { neighborhood: 'East Village South' }));
  });

  it('with nothing changed sends nothing', async () => {
    show();
    const row = await openRow('Torrisi');
    await userEvent.click(within(row).getByRole('button', { name: /^Save/ }));
    await waitFor(() => expect(within(screen.getByText('Torrisi').closest('.dn-card')).getByRole('button', { expanded: false })).toBeInTheDocument());
    expect(api.updateRestaurant).not.toHaveBeenCalled();
  });
});

describe('meals in the form', () => {
  it('a daytime place says so in the list, and the form saves meals in the order of the day', async () => {
    show();
    const row = (await screen.findByText('Ramen by Ra')).closest('.dn-card');
    expect(within(row).getByText(/daytime only/)).toBeInTheDocument();
    await userEvent.click(within(row).getByRole('button', { expanded: false }));
    expect(within(row).getByRole('button', { name: 'Lunch' })).toHaveAttribute('aria-pressed', 'true');
    expect(within(row).getByText('daytime only: no dinner')).toBeInTheDocument();
    await userEvent.click(within(row).getByRole('button', { name: 'Dinner' }));
    await userEvent.click(within(row).getByRole('button', { name: 'Brunch' }));
    expect(within(row).getByText('as ticked')).toBeInTheDocument();
    await userEvent.click(within(row).getByRole('button', { name: /^Save/ }));
    await waitFor(() => expect(api.updateRestaurant).toHaveBeenCalled());
    expect(api.updateRestaurant.mock.calls[0][1].meals).toEqual(['breakfast', 'brunch', 'lunch', 'dinner']);
  });

  it('untick every meal and it is "not checked" again', async () => {
    show();
    const row = (await screen.findByText('Ramen by Ra')).closest('.dn-card');
    await userEvent.click(within(row).getByRole('button', { expanded: false }));
    await userEvent.click(within(row).getByRole('button', { name: 'Breakfast' }));
    await userEvent.click(within(row).getByRole('button', { name: 'Lunch' }));
    expect(within(row).getByText('not checked, so dinner')).toBeInTheDocument();
  });
});

describe('the filters in the address (review, 2026-11-20)', () => {
  it('keep React Router\'s entry state, so Back still knows where it came from', async () => {
    window.history.replaceState({ usr: null, key: 'k1', idx: 2 }, '', '#admin');
    show();
    const cuisine = await screen.findByRole('group', { name: 'Cuisine' });
    await userEvent.click(within(cuisine).getByRole('button', { name: /^Japanese/ }));
    expect(window.location.hash).toMatch(/cuisine=Japanese/);
    expect(window.history.state).toEqual({ usr: null, key: 'k1', idx: 2 });
  });

  it('build on a followed link, not on the filters from before it', async () => {
    api.restaurants.mockResolvedValue([...ROWS, place({ id: 4, name: 'Thai Diner', cuisine: 'Thai', cuisine_families: ['Thai'] })]);
    show();
    const cuisine = await screen.findByRole('group', { name: 'Cuisine' });
    await userEvent.click(within(cuisine).getByRole('button', { name: /^Japanese/ }));
    expect(window.location.hash).toMatch(/cuisine=Japanese/);
    // A link to another search arrives while the screen is open.
    window.history.pushState(window.history.state, '', '#admin?cuisine=Thai');
    window.dispatchEvent(new HashChangeEvent('hashchange'));
    await waitFor(() => expect(within(cuisine).getByRole('button', { name: /^Thai/ })).toHaveAttribute('aria-pressed', 'true'));
    const occasion = screen.getByRole('group', { name: 'Occasion' });
    await userEvent.click(within(occasion).getByRole('button', { name: /^Casual/ }));
    expect(window.location.hash).toMatch(/cuisine=Thai/);
    expect(window.location.hash).toMatch(/occasion=casual/);
    expect(within(cuisine).getByRole('button', { name: /^Thai/ })).toHaveAttribute('aria-pressed', 'true');
  });
});
