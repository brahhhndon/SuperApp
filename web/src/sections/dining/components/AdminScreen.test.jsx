/**
 * The Restaurants list (2026-11-04): the places waiting on Measure on Resy
 * are marked and can be shown alone, and the form keeps a place's meals.
 */
import { useState } from 'react';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const viewer = vi.hoisted(() => ({ partner: false }));
vi.mock('../../../shared/viewer.js', async (actual) => ({ ...(await actual()), isPartner: () => viewer.partner }));

import AdminScreen from './AdminScreen.jsx';
import { usePlanning } from '../planning.jsx';
import { adding as beingAdded, drafts } from '../drafts.js';
import api from '../api.js';

vi.mock('../api.js', () => ({
  default: {
    restaurants: vi.fn(), createRestaurant: vi.fn(), discovery: vi.fn(), approveDiscovery: vi.fn(), updateRestaurant: vi.fn(), deleteRestaurant: vi.fn(), settings: vi.fn(), availableCalendars: vi.fn(),
    saveSettings: vi.fn(), previewWindow: vi.fn(), measureWindow: vi.fn(),
    measureAll: vi.fn(), measureAllProgress: vi.fn(),
    restaurantNights: vi.fn(), plans: vi.fn(), plansNow: vi.fn(), plan: vi.fn(), checkNights: vi.fn(),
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

it('names no booking site for a place saved without one', async () => {
  api.restaurants.mockResolvedValue([place({ name: 'Bar', platform: null, platform_name: 'the platform', drop_type: 'none' })]);
  show();
  expect((await screen.findByText('guest list')).textContent).toBe('guest list');
});

// As App has it: one planning for the section, its question drawn beside the screen.
function Section({ say = () => {} }) {
  const [planned, setPlanned] = useState(0);
  const planning = usePlanning({ say: () => {}, onChanged: async () => setPlanned((n) => n + 1) });
  return (
    <>
      <AdminScreen say={say} planning={planning} planned={planned} onClose={() => {}} />
      {planning.ask}
    </>
  );
}
function show(props) {
  render(<MemoryRouter><Section {...props} /></MemoryRouter>);
}

// A form or a place still open takes its history entry out as it goes, a moment later: here, not in the next test.
afterEach(async () => {
  cleanup();
  const until = Date.now() + 500;
  while (window.history.state?.sheet && Date.now() < until) await new Promise((resolve) => { setTimeout(resolve, 10); });
});

beforeEach(() => {
  window.history.replaceState(null, '', '#admin');
  vi.clearAllMocks();
  drafts.clear();
  beingAdded.clear();
  viewer.partner = false;
  api.restaurants.mockResolvedValue(ROWS);
  api.restaurantNights.mockResolvedValue({ message: '', nights: [] });
  api.plans.mockResolvedValue([]);
  api.plansNow.mockImplementation(() => api.plans());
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
    expect(screen.getByRole('heading', { name: /^Bong Measure/ })).toBeInTheDocument();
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

async function openPlace(name) {
  const row = (await screen.findByText(name)).closest('.dn-card');
  await userEvent.click(within(row).getByRole('button', { expanded: false }));
  return row;
}

/** Its form, behind the card's Edit. */
async function openRow(name) {
  const row = await openPlace(name);
  await userEvent.click(within(row).getByRole('button', { name: 'Edit' }));
  return row;
}

describe('a place opened from the list (2026-12-28)', () => {
  it('a night confirmed without a time is booked too', async () => {
    api.plans.mockResolvedValue([{ id: 4, date: '2027-01-09', date_label: 'Sat Jan 9', restaurant_id: 3, display_name: 'Torrisi', status: 'confirmed', reservation_time: null }]);
    show();
    expect(await within(await openPlace('Torrisi')).findByText('✓ Booked for Sat Jan 9')).toBeInTheDocument();
  });

  const night = (date, date_label, over = {}) => ({ date, date_label, state: 'open', verdict_head: 'Open 3 days ago — good odds', verdict_cls: 'ok', already_planned: false, ...over });
  const NIGHTS = [
    night('2026-12-30', 'Wed Dec 30'), night('2027-01-01', 'Fri Jan 1'), night('2027-01-02', 'Sat Jan 2', { already_planned: true }),
    night('2027-01-03', 'Sun Jan 3'), night('2027-01-08', 'Fri Jan 8'), night('2027-01-09', 'Sat Jan 9'), night('2027-01-10', 'Sun Jan 10'),
  ];

  it('is the place, not its form, and offers its next free weekend nights', async () => {
    api.restaurantNights.mockResolvedValue({ message: '', nights: NIGHTS });
    api.plan.mockResolvedValue({ id: 1, date_label: 'Fri Jan 1' });
    show();
    const row = await openPlace('Torrisi');
    expect(within(row).queryByDisplayValue('East Village')).toBeNull();
    expect(within(row).getByRole('link', { name: /Resy/ })).toHaveAttribute('href', 'https://resy.com/cities/new-york-ny/venues/x');
    const plan = within(await within(row).findByRole('region', { name: 'Plan Torrisi' }));
    await plan.findByRole('button', { name: /Fri Jan 1/ });
    expect(plan.getAllByRole('button', { name: /^(Mon|Tue|Wed|Thu|Fri|Sat|Sun) / }).map((b) => b.querySelector('b').textContent))
      .toEqual(['Fri Jan 1', 'Sun Jan 3', 'Fri Jan 8', 'Sat Jan 9']);
    await userEvent.click(plan.getByRole('button', { name: /Fri Jan 1/ }));
    await waitFor(() => expect(api.plan).toHaveBeenCalledExactlyOnceWith({ date: '2027-01-01', restaurant_id: 3 }));
    // The nights are read again, so the one just planned leaves the row.
    await waitFor(() => expect(api.restaurantNights).toHaveBeenCalledTimes(2));
  });

  it('each row’s name is a heading VoiceOver can list: it holds the button, not the other way round', async () => {
    show();
    await screen.findByText('Torrisi');
    const names = screen.getAllByRole('heading', { level: 2 }).filter((h) => h.closest('.dn-card'));
    expect(names).toHaveLength(ROWS.length);
    for (const name of names) {
      expect(within(name).getByRole('button')).toHaveAttribute('aria-expanded', 'false');
      expect(name.closest('button')).toBeNull();
    }
  });

  it('its “Plan it for” is one level under the restaurant’s name', async () => {
    show();
    const card = await openPlace('Torrisi');
    expect(await within(card).findByRole('heading', { level: 3, name: 'Plan it for' })).toHaveClass('dn-planfor-title');
  });

  it('says a night already planned there, and asks before a booked night elsewhere goes', async () => {
    api.plans.mockResolvedValue([
      { id: 4, date: '2027-01-09', date_label: 'Sat Jan 9', restaurant_id: 3, display_name: 'Torrisi', status: 'confirmed', reservation_time: '20:00' },
      { id: 5, date: '2027-01-15', date_label: 'Fri Jan 15', restaurant_id: 1, display_name: 'Bong', status: 'confirmed', reservation_time: '19:30' },
    ]);
    show();
    const row = await openPlace('Torrisi');
    expect(await within(row).findByText(/Booked for Sat Jan 9/)).toBeInTheDocument();
    fireEvent.change(within(row).getByLabelText('Another night'), { target: { value: '2027-01-15' } });
    await userEvent.click(within(row).getByRole('button', { name: 'Plan' }));
    expect(await screen.findByRole('dialog', { name: 'Bong is booked for 7:30pm' })).toBeInTheDocument();
    expect(api.plan).not.toHaveBeenCalled();
  });

  describe('Check our nights (2027-01-01)', () => {
    const TORRISI = place({ id: 3, name: 'Torrisi', live_check: true });
    const says = (date, date_label, word, over = {}) => ({ date, date_label, says: word, block_type: null, ...over });
    const answer = (nights, over = {}) => ({
      asked: true, message: 'Resy has a table for 2 on 8 of your 20 free evenings through Mon Mar 1.',
      rest: '11 sold out, 1 without an answer', checked_label: 'Jan 1, 7:42pm', nights, ...over,
    });
    const EIGHT = ['04', '05', '06', '07', '11', '12', '13', '14'].map((d) => says(`2027-01-${d}`, `Jan ${Number(d)}`, 'table'));
    const nightsOf = (row) => [...row.querySelectorAll('.dn-planfor-night')].map((b) => `${b.querySelector('b').textContent}: ${b.querySelector('span').textContent}`);
    const open = async (rows = [TORRISI]) => {
      api.restaurants.mockResolvedValue(rows);
      api.restaurantNights.mockResolvedValue({ message: '', nights: NIGHTS });
      show();
      const row = await openPlace('Torrisi');
      await within(row).findByRole('button', { name: /Fri Jan 1/ });
      return row;
    };
    beforeEach(() => { api.checkNights.mockReset(); });

    it('is the owner’s only: the partner has the nights, and no button', async () => {
      viewer.partner = true;
      const row = await open();
      expect(nightsOf(row)).toHaveLength(4);
      expect(within(row).queryByRole('button', { name: /Check our nights/ })).toBeNull();
    });

    it('asks once a press, and the nights to plan become those with a table', async () => {
      let finish;
      api.checkNights.mockImplementation(() => new Promise((resolve) => { finish = resolve; }));
      api.plan.mockResolvedValue({ id: 1, date_label: 'Jan 4' });
      const row = await open();
      expect(api.checkNights).not.toHaveBeenCalled();
      await userEvent.click(within(row).getByRole('button', { name: 'Check our nights' }));
      expect(within(row).getByRole('button', { name: 'Asking Resy…' })).toBeDisabled();
      await act(async () => finish(answer([...EIGHT, says('2027-01-15', 'Fri Jan 15', 'sold_out')])));
      expect(api.checkNights).toHaveBeenCalledExactlyOnceWith(3);
      const status = await within(row).findByText(/a table for 2 on 8 of your 20/);
      expect(status).toHaveTextContent('11 sold out, 1 without an answer.');
      expect(within(row).getByText(/doesn’t give the time, so look before you book. Checked Jan 1, 7:42pm/)).toBeInTheDocument();
      expect(nightsOf(row)).toEqual(['4', '5', '6', '7', '11', '12'].map((d) => `Jan ${d}: Has a table`));
      await userEvent.click(within(row).getByRole('button', { name: 'Show all 8' }));
      expect(nightsOf(row)).toHaveLength(8);
      // The one planned leaves the row, without asking Resy again.
      api.plans.mockResolvedValue([{ id: 1, date: '2027-01-04', date_label: 'Jan 4', restaurant_id: 3, status: 'planned' }]);
      await userEvent.click(within(row).getByRole('button', { name: /Jan 4/ }));
      await waitFor(() => expect(nightsOf(row)).toHaveLength(7));
      expect(api.checkNights).toHaveBeenCalledTimes(1);
    });

    it('with no table, the offered nights say what Resy said, and an unclear one keeps its estimate', async () => {
      api.checkNights.mockResolvedValue(answer([
        says('2027-01-01', 'Fri Jan 1', 'sold_out'), says('2027-01-03', 'Sun Jan 3', 'closed'),
        says('2027-01-08', 'Fri Jan 8', 'not_yet'), says('2027-01-09', 'Sat Jan 9', 'unknown'),
      ], { message: 'Resy has no table for 2 on the 2 of your 4 free evenings it answered for.' }));
      const row = await open();
      await userEvent.click(within(row).getByRole('button', { name: 'Check our nights' }));
      await within(row).findByText(/no table for 2/);
      expect(nightsOf(row)).toEqual(['Fri Jan 1: Sold out', 'Sun Jan 3: Closed', 'Fri Jan 8: Not released yet', 'Sat Jan 9: Open 3 days ago — good odds']);
      expect(within(row).queryByText(/doesn’t give the time/)).toBeNull();
    });

    it('a failed check says so, takes the answer before it away, and is never “no table”', async () => {
      api.checkNights.mockResolvedValueOnce(answer(EIGHT)).mockRejectedValueOnce(new Error('Resy answered 500 — try again in a minute.'));
      const row = await open();
      await userEvent.click(within(row).getByRole('button', { name: 'Check our nights' }));
      await userEvent.click(await within(row).findByRole('button', { name: 'Check our nights again' }));
      expect(await within(row).findByRole('alert')).toHaveTextContent('Resy answered 500 — try again in a minute. This doesn’t mean there is no table.');
      expect(within(row).queryByText(/a table for 2/)).toBeNull();
      expect(nightsOf(row)[0]).toMatch(/^Fri Jan 1: Open/);
    });

    it.each([
      ['OpenTable', { booking_url: 'https://www.opentable.com/r/torrisi' }],
      ['a Resy search page, which can’t be checked', { live_check: false }],
    ])('is not offered for %s', async (_, over) => {
      api.restaurants.mockResolvedValue([{ ...TORRISI, ...over }]);
      show();
      const row = await openPlace('Torrisi');
      await within(row).findByRole('button', { name: /Star|Alarm/ });
      expect(within(row).queryByRole('button', { name: /Check our nights/ })).toBeNull();
    });
  });

  describe('has its own address and history entry', () => {
    const back = () => act(async () => {
      const gone = new Promise((resolve) => { window.addEventListener('popstate', resolve, { once: true }); });
      window.history.back();
      await gone;
    });
    const row = (name) => screen.getByText(name).closest('.dn-card');
    const head = (name) => within(row(name)).getAllByRole('button')[0];

    it.each([[false], [true]])('Back closes it, stays on the list, and gives its row the keyboard (partner: %s)', async (partner) => {
      viewer.partner = partner;
      window.history.replaceState(null, '', '#admin?cuisine=Japanese');
      show();
      await openPlace('Torrisi');
      expect(window.location.hash).toBe('#admin?cuisine=Japanese&open=3');
      await back();
      expect(window.location.hash).toBe('#admin?cuisine=Japanese');
      expect(head('Torrisi')).toHaveAttribute('aria-expanded', 'false');
      expect(head('Torrisi')).toHaveFocus();
    });

    it('a second place takes the same entry, and closing by a tap takes it back out', async () => {
      window.history.replaceState({ list: true }, '', '#admin');
      show();
      await openPlace('Torrisi');
      await openPlace('Bong');
      expect(window.location.hash).toBe('#admin?open=1');
      expect(head('Torrisi')).toHaveAttribute('aria-expanded', 'false');
      await userEvent.click(head('Bong'));
      await waitFor(() => expect(window.location.hash).toBe('#admin'));
      expect(window.history.state).toEqual({ list: true });
    });

    it('a filter changed while it is open stays when it closes', async () => {
      show();
      await openPlace('Torrisi');
      fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'Torr' } });
      expect(window.location.hash).toBe('#admin?q=Torr&open=3');
      await back();
      expect(window.location.hash).toBe('#admin?q=Torr');
      expect(screen.getByRole('searchbox')).toHaveValue('Torr');
    });

    it('Back from its form is back to the card, and the next Back to the list', async () => {
      show();
      await openRow('Torrisi');
      await back();
      expect(await within(row('Torrisi')).findByRole('button', { name: 'Edit' })).toBeInTheDocument();
      expect(window.location.hash).toBe('#admin?open=3');
      await back();
      expect(head('Torrisi')).toHaveAttribute('aria-expanded', 'false');
    });

    it('Back from the form adds no entry: iOS may skip one added without a tap', async () => {
      show();
      await openRow('Torrisi');
      await waitFor(() => expect(window.history.state.sheet).toBeTruthy());
      const push = vi.spyOn(window.history, 'pushState');
      await back();
      await within(row('Torrisi')).findByRole('button', { name: 'Edit' });
      expect(push).not.toHaveBeenCalled();
      push.mockRestore();
    });

    it('another place tapped with the form open is the place open, and Back is the list', async () => {
      window.history.replaceState({ list: true }, '', '#admin');
      show();
      await openRow('Torrisi');
      await openPlace('Bong');
      await waitFor(() => expect(window.location.hash).toBe('#admin?open=1'));
      await act(async () => { await new Promise((resolve) => { setTimeout(resolve, 60); }); });
      expect(head('Bong')).toHaveAttribute('aria-expanded', 'true');
      expect(window.history.state.sheet).toBeUndefined();
      await back();
      expect(window.location.hash).toBe('#admin');
      expect(window.history.state).toEqual({ list: true });
    });

    it('Back closes the question over it, and leaves it open', async () => {
      api.plans.mockResolvedValue([{ id: 5, date: '2027-01-15', date_label: 'Fri Jan 15', restaurant_id: 1, display_name: 'Bong', status: 'confirmed', reservation_time: '19:30' }]);
      show();
      const card = await openPlace('Torrisi');
      await within(card).findByRole('region', { name: 'Plan Torrisi' });
      fireEvent.change(within(card).getByLabelText('Another night'), { target: { value: '2027-01-15' } });
      await userEvent.click(within(card).getByRole('button', { name: 'Plan' }));
      await screen.findByRole('dialog', { name: 'Bong is booked for 7:30pm' });
      await waitFor(() => expect(window.history.state.sheet).toBeTruthy());
      await back();
      await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
      expect(head('Torrisi')).toHaveAttribute('aria-expanded', 'true');
      expect(api.plan).not.toHaveBeenCalled();
      await back();
      expect(head('Torrisi')).toHaveAttribute('aria-expanded', 'false');
    });

    it('a reload opens it again, and closing it leaves the list', async () => {
      window.history.replaceState(null, '', '#admin?open=3');
      show();
      await screen.findByText('Torrisi');
      expect(head('Torrisi')).toHaveAttribute('aria-expanded', 'true');
      await userEvent.click(head('Torrisi'));
      expect(window.location.hash).toBe('#admin');
      expect(head('Torrisi')).toHaveAttribute('aria-expanded', 'false');
    });

    it('one that is no longer on the list is dropped from the address', async () => {
      window.history.replaceState(null, '', '#admin?open=99');
      show();
      await screen.findByText('Torrisi');
      await waitFor(() => expect(window.location.hash).toBe('#admin'));
    });

    it('deleting it takes its entry out too', async () => {
      window.history.replaceState({ list: true }, '', '#admin');
      api.deleteRestaurant.mockResolvedValue(null);
      show();
      const open = await openRow('Torrisi');
      await userEvent.click(within(open).getByRole('button', { name: /^Delete/ }));
      const sheet = await screen.findByRole('dialog', { name: 'Delete Torrisi?' });
      await waitFor(() => expect(window.history.state.sheet).toBeTruthy());
      await userEvent.click(within(sheet).getByRole('button', { name: 'Delete Torrisi' }));
      await waitFor(() => expect(window.history.state).toEqual({ list: true }));
      expect(window.location.hash).toBe('#admin');
    });
  });

  it('opens for the partner too, with no Edit', async () => {
    viewer.partner = true;
    show();
    const row = await openPlace('Torrisi');
    expect(await within(row).findByRole('region', { name: 'Plan Torrisi' })).toBeInTheDocument();
    expect(within(row).queryByRole('button', { name: 'Edit' })).toBeNull();
  });

  it('in the To measure view a tap still opens the form', async () => {
    show();
    await userEvent.click(await screen.findByRole('button', { name: 'To measure (2)' }));
    const row = await openPlace('Torrisi');
    expect(within(row).getByDisplayValue('East Village')).toBeInTheDocument();
  });

  it('a star changes that row alone', async () => {
    show();
    const row = await openPlace('Torrisi');
    await userEvent.click(within(row).getByRole('button', { name: '☆ Alarm me' }));
    expect(api.updateRestaurant).toHaveBeenCalledExactlyOnceWith(3, { starred: true });
    expect(await within(row).findByRole('button', { name: '★ Alarm on' })).toBeInTheDocument();
  });
});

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
    // Back to the place itself.
    expect(await within(row).findByRole('button', { name: 'Edit' })).toBeInTheDocument();
    expect(api.updateRestaurant).not.toHaveBeenCalled();
  });
});

describe('what was typed and not saved (2026-12-28)', () => {
  const card = (name) => screen.getByText(name).closest('.dn-card');
  const nameBox = (within_) => within(within_).getByLabelText('Name');
  const back = () => act(async () => {
    const gone = new Promise((resolve) => { window.addEventListener('popstate', resolve, { once: true }); });
    window.history.back();
    await gone;
  });
  const leave = async () => {
    await waitFor(() => expect(window.history.state?.sheet).toBeTruthy());
    await back();
    await within(card('Torrisi')).findByRole('button', { name: 'Edit' });
  };
  const again = () => userEvent.click(within(card('Torrisi')).getByRole('button', { name: 'Edit' }));
  const typeAndLeave = async () => {
    show();
    const row = await openRow('Torrisi');
    await userEvent.type(nameBox(row), ' Bar');
    await leave();
    return row;
  };

  it('is there when Edit is opened again, says so, and only that is saved', async () => {
    const row = await typeAndLeave();
    await again();
    expect(nameBox(row)).toHaveValue('Torrisi Bar');
    expect(within(row).getByRole('status')).toHaveTextContent('What you typed before and didn’t save is filled in.');
    expect(within(row).getByRole('status')).not.toHaveTextContent('changed since');
    await userEvent.click(within(row).getByRole('button', { name: /^Save/ }));
    await waitFor(() => expect(api.updateRestaurant).toHaveBeenCalledExactlyOnceWith(3, { name: 'Torrisi Bar' }));
    await within(row).findByRole('button', { name: 'Edit' });
    await again();
    expect(nameBox(row)).toHaveValue('Torrisi');
    expect(within(row).queryByText(/filled in/)).toBeNull();
  });

  it('is only that restaurant’s', async () => {
    await typeAndLeave();
    const other = await openRow('Bong');
    expect(nameBox(other)).toHaveValue('Bong');
    expect(within(other).queryByText(/filled in/)).toBeNull();
  });

  it('can be discarded, and Cancel discards it too', async () => {
    const row = await typeAndLeave();
    await again();
    await userEvent.click(within(row).getByRole('button', { name: 'Discard it' }));
    expect(nameBox(row)).toHaveValue('Torrisi');
    expect(nameBox(row)).toHaveFocus();
    expect(within(row).queryByText(/filled in/)).toBeNull();
    await userEvent.type(nameBox(row), ' Two');
    await userEvent.click(within(row).getByRole('button', { name: 'Cancel' }));
    await within(row).findByRole('button', { name: 'Edit' });
    await again();
    expect(nameBox(row)).toHaveValue('Torrisi');
  });

  it.each([
    [{ tip: 'Sit at the bar' }, 'The restaurant has changed since.'],
    [{ name: 'Torrisi NYC' }, 'what you typed was changed since, so check before you save'],
  ])('a restaurant changed since (%o) says so, and its other changes stay', async (change, words) => {
    await typeAndLeave();
    cleanup();
    api.restaurants.mockResolvedValue(ROWS.map((r) => (r.id === 3 ? { ...r, ...change } : r)));
    window.history.replaceState(null, '', '#admin');
    show();
    const row = await openRow(change.name || 'Torrisi');
    expect(nameBox(row)).toHaveValue('Torrisi Bar');
    expect(within(row).getByRole('status')).toHaveTextContent(words);
    await userEvent.click(within(row).getByRole('button', { name: /^Save/ }));
    await waitFor(() => expect(api.updateRestaurant).toHaveBeenCalledExactlyOnceWith(3, { name: 'Torrisi Bar' }));
  });

  it('still says so after it was left a second time with more typed', async () => {
    await typeAndLeave();
    cleanup();
    api.restaurants.mockResolvedValue(ROWS.map((r) => (r.id === 3 ? { ...r, name: 'Torrisi NYC' } : r)));
    window.history.replaceState(null, '', '#admin');
    show();
    const row = await openRow('Torrisi NYC');
    await userEvent.type(nameBox(row), ' Two');
    await userEvent.type(within(row).getByLabelText('Tip'), 'Bar seats');
    await waitFor(() => expect(window.history.state?.sheet).toBeTruthy());
    await back();
    await userEvent.click(await within(row).findByRole('button', { name: 'Edit' }));
    expect(nameBox(row)).toHaveValue('Torrisi Bar Two');
    expect(within(row).getByLabelText('Tip')).toHaveValue('Bar seats');
    expect(within(row).getByRole('status')).toHaveTextContent('what you typed was changed since');
  });

  const slowly = (mock, answer) => {
    let finish;
    mock.mockImplementationOnce(() => new Promise((resolve) => { finish = () => resolve(answer); }));
    return () => act(async () => { finish(); });
  };

  it('typed while a save was still going, it outlives that save, whose own values are not news', async () => {
    const saved = { ...ROWS[2], name: 'Torrisi Bar' };
    const finish = slowly(api.updateRestaurant, saved);
    show();
    const row = await openRow('Torrisi');
    await userEvent.type(nameBox(row), ' Bar');
    await userEvent.click(within(row).getByRole('button', { name: /^Save/ }));
    await leave();
    await again();
    await userEvent.type(nameBox(row), ' Two');
    api.restaurants.mockResolvedValue([ROWS[0], ROWS[1], saved]);
    await finish();
    expect(nameBox(row)).toHaveValue('Torrisi Bar Two');
    await waitFor(() => expect(within(row).getByRole('button', { name: 'Save' })).toBeEnabled());
    await waitFor(() => expect(window.history.state?.sheet).toBeTruthy());
    await back();
    await userEvent.click(await within(row).findByRole('button', { name: 'Edit' }));
    expect(nameBox(row)).toHaveValue('Torrisi Bar Two');
    expect(within(row).getByRole('status')).not.toHaveTextContent('changed since');
  });

  it('reopened and left alone while a save was going, the save closes it', async () => {
    const finish = slowly(api.updateRestaurant, ROWS[2]);
    show();
    const row = await openRow('Torrisi');
    await userEvent.type(nameBox(row), ' Bar');
    await userEvent.click(within(row).getByRole('button', { name: /^Save/ }));
    await leave();
    await again();
    await finish();
    await within(row).findByRole('button', { name: 'Edit' });
    expect(drafts.size).toBe(0);
  });

  it('a save that finishes late leaves another restaurant’s form open', async () => {
    const finish = slowly(api.updateRestaurant, ROWS[2]);
    show();
    const row = await openRow('Torrisi');
    await userEvent.type(nameBox(row), ' Bar');
    await userEvent.click(within(row).getByRole('button', { name: /^Save/ }));
    await leave();
    const other = await openRow('Bong');
    await finish();
    expect(nameBox(other)).toHaveValue('Bong');
  });

  it('a new one starts with nothing guessed: no price, platform or release', async () => {
    api.createRestaurant.mockResolvedValue({ id: 9 });
    show();
    await screen.findByText('Torrisi');
    await userEvent.click(screen.getByRole('button', { name: '+ New restaurant' }));
    await userEvent.type(screen.getByLabelText('Name'), 'Fig & Ash');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(api.createRestaurant).toHaveBeenCalledTimes(1));
    expect(api.createRestaurant.mock.calls[0][0]).toMatchObject({
      name: 'Fig & Ash', price_tier: null, platform: null, drop_type: null, days_out: null, drop_hour: null });
  });

  describe('more typed while a new one is being added', () => {
    const FIRST = { ...ROWS[2], id: 9, name: 'First Place', tip: null };
    const add = async (name = 'First Place') => {
      await userEvent.click(screen.getByRole('button', { name: '+ New restaurant' }));
      await userEvent.type(screen.getByLabelText('Name'), name);
      await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    };
    const adding = async () => {
      const finish = slowly(api.createRestaurant, FIRST);
      show();
      await screen.findByText('Torrisi');
      await add();
      await userEvent.type(screen.getByLabelText('Tip'), 'Cash only');
      await waitFor(() => expect(drafts.get('new').typed.tip).toBe('Cash only'));
      return async () => {
        api.restaurants.mockResolvedValue([...ROWS, FIRST]);
        await finish();
      };
    };

    it('is in that restaurant’s own form when it has been added, and Save changes that one', async () => {
      const finish = await adding();
      await finish();
      const row = (await screen.findByText('First Place')).closest('.dn-card');
      await waitFor(() => expect(within(row).getByLabelText('Tip')).toHaveValue('Cash only'));
      expect(screen.getAllByLabelText('Name')).toHaveLength(1);      // the new form is closed
      expect(within(row).getByRole('status')).not.toHaveTextContent('changed since');
      await userEvent.click(within(row).getByRole('button', { name: 'Save' }));
      await waitFor(() => expect(api.updateRestaurant).toHaveBeenCalledExactlyOnceWith(9, { tip: 'Cash only' }));
      expect(api.createRestaurant).toHaveBeenCalledTimes(1);
      await waitFor(() => expect(drafts.size).toBe(0));
    });

    it('shows that form though a search hides the restaurant', async () => {
      window.history.replaceState(null, '', '#admin?q=Torrisi');
      const finish = await adding();
      await finish();
      const row = (await screen.findByText('First Place')).closest('.dn-card');
      await waitFor(() => expect(within(row).getByLabelText('Tip')).toHaveValue('Cash only'));
    });

    it('left meanwhile, it opens nothing, and the next new one is empty and is added', async () => {
      const finish = await adding();
      cleanup();
      const hash = window.location.hash;
      await finish();
      expect(window.location.hash).toBe(hash);
      await waitFor(() => expect(drafts.has('new')).toBe(false));
      expect(drafts.get(9).typed).toEqual({ tip: 'Cash only' });
      show();
      await screen.findByText('First Place');
      api.createRestaurant.mockResolvedValue({ id: 10 });
      await add('Second Place');
      await waitFor(() => expect(api.createRestaurant).toHaveBeenCalledTimes(2));
      expect(api.createRestaurant.mock.calls[1][0]).toMatchObject({ name: 'Second Place', tip: null });
      expect(api.updateRestaurant).not.toHaveBeenCalled();
    });

    it('back before it was added, another new one waits for it', async () => {
      const finish = await adding();
      cleanup();
      const say = vi.fn();
      show({ say });
      await screen.findByText('Torrisi');
      await userEvent.click(screen.getByRole('button', { name: '+ New restaurant' }));
      expect(screen.queryByLabelText('Name')).toBeNull();
      expect(say).toHaveBeenCalledWith(expect.stringContaining('still being added'), true);
      await finish();
      await userEvent.click(screen.getByRole('button', { name: '+ New restaurant' }));
      expect(screen.getByLabelText('Name')).toHaveValue('');
    });
  });

  it('“+ New restaurant” over a discovery’s form is an empty one, and saving it approves nothing', async () => {
    api.discovery.mockResolvedValue({ id: 42, name: 'Found Place' });
    api.createRestaurant.mockResolvedValue({ id: 9 });
    window.history.replaceState(null, '', '#admin?discovery=42');
    show();
    await waitFor(() => expect(screen.getByLabelText('Name')).toHaveValue('Found Place'));
    await userEvent.click(screen.getByRole('button', { name: '+ New restaurant' }));
    expect(screen.getByLabelText('Name')).toHaveValue('');
    await userEvent.type(screen.getByLabelText('Name'), 'Sal’s');
    await userEvent.click(screen.getByRole('button', { name: /^Save/ }));
    await waitFor(() => expect(screen.queryByLabelText('Name')).toBeNull());
    expect(api.approveDiscovery).not.toHaveBeenCalled();
  });

  it('a new restaurant’s is kept too, and a save that failed keeps it', async () => {
    api.createRestaurant.mockRejectedValue(new Error('No connection'));
    show();
    await screen.findByText('Torrisi');
    await userEvent.click(screen.getByRole('button', { name: '+ New restaurant' }));
    await userEvent.type(screen.getByLabelText('Name'), 'Sal’s');
    await userEvent.click(screen.getByRole('button', { name: /^(Add|Save|Create)/ }));
    await waitFor(() => expect(api.createRestaurant).toHaveBeenCalled());
    cleanup();
    show();
    await screen.findByText('Torrisi');
    await userEvent.click(screen.getByRole('button', { name: '+ New restaurant' }));
    expect(screen.getByLabelText('Name')).toHaveValue('Sal’s');
    expect(screen.getByText(/didn’t save is filled in/)).toBeInTheDocument();
  });

  it('nothing changed is nothing kept, and none of it is stored in the browser', async () => {
    const set = vi.spyOn(Storage.prototype, 'setItem');
    show();
    const row = await openRow('Torrisi');
    await userEvent.type(nameBox(row), 'x{Backspace}');
    await leave();
    expect(drafts.size).toBe(0);
    await again();
    await userEvent.type(nameBox(row), ' Bar');
    expect(drafts.size).toBe(1);
    expect(set.mock.calls.flat().join()).not.toContain('Torrisi Bar');
    set.mockRestore();
  });
});

describe('meals in the form', () => {
  it('a daytime place says so in the list, and the form saves meals in the order of the day', async () => {
    show();
    const row = (await screen.findByText('Ramen by Ra')).closest('.dn-card');
    expect(within(row).getByText(/daytime only/)).toBeInTheDocument();
    await openRow('Ramen by Ra');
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
    await openRow('Ramen by Ra');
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
