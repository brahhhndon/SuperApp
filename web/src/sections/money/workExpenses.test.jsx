/**
 * Work expenses (2026-11-12): flagging from Select and from a purchase's sheet, the
 * trips tile (status, owed, suggestions that mark nothing until ticked), the stacked
 * "Spending and work" bars and their table, the per-person include switch, and what
 * she sees: the numbers, with every control left off.
 */
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const PARTNER = { person: 'partner', known: true, ownerName: 'Robin', sections: ['today', 'money'] };
const OWNER = { person: 'owner', known: true, ownerName: 'Robin', sections: ['today', 'money', 'career'] };

const TRIP = (over = {}) => ({ id: 3, name: 'Chicago offsite', start: '2026-10-12', end: '2026-10-15', city: 'Chicago', status: 'open',
  reimbursed_amount: null, total: 840, count: 4, owed: 840, ...over });
const SUMMARY = (over = {}) => ({ trips: [TRIP()], unattached: { total: 60, count: 1 }, total: 900, owed: 900, rules: [], ...over });
const MONTHS = (work = true) => ['2026-08', '2026-09', '2026-10'].map((month, i) => ({
  month, personal: 1000 + i, work: work && i === 2 ? 840 : 0,
  segments: work && i === 2 ? [{ trip: 3, name: 'Chicago offsite', start: '2026-10-12', end: '2026-10-15', amount: 840, count: 4 }] : [] }));

let answers;
async function load(person = OWNER) {
  vi.resetModules();
  const viewer = await import('../../shared/viewer.js');
  viewer.setViewer(person);
  const api = await import('../../shared/api.js');
  const folds = await import('../../shared/folds.js');
  folds.resetFolds?.();
  api.money.get.mockImplementation((path) => Promise.resolve(answers[path] ?? {}));
  api.money.post.mockImplementation((path, body) => Promise.resolve(typeof answers[path] === 'function' ? answers[path](body) : answers[path] || {}));
  return { money: api.money, mod: await import('./WorkExpenses.jsx'), filters: await import('./activityFilters.js') };
}

beforeEach(() => {
  localStorage.clear();
  answers = { '/work': SUMMARY(), '/work/chart': { months: MONTHS() } };
});
afterEach(() => { cleanup(); localStorage.clear(); vi.restoreAllMocks(); });

const tile = async (props = {}) => {
  const ctx = await load(props.person);
  const { WorkExpenses } = ctx.mod;
  render(<MemoryRouter><WorkExpenses include={false} setInclude={vi.fn()} onChanged={vi.fn()} {...props.props} /></MemoryRouter>);
  await screen.findByText('Chicago offsite');
  return ctx;
};

describe('the Work expenses tile', () => {
  it('says what each trip cost, where it stands and what is still owed', async () => {
    await tile();
    expect(screen.getByText('Not submitted')).toBeTruthy();
    expect(screen.getByText(/\$840 owed to you/)).toBeTruthy();
    expect(screen.getByText('Not on a trip')).toBeTruthy();
    expect(screen.getByLabelText('Work expenses in all').textContent).toMatch(/\$900/);
  });

  it('marks a trip submitted and Undo puts it back', async () => {
    answers['/work/trips/3/status'] = { trip: TRIP({ status: 'submitted' }), undo: 41 };
    const { money } = await tile();
    fireEvent.click(screen.getByRole('button', { name: 'Mark submitted' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/work/trips/3/status', { status: 'submitted' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/work/undo', { undo: 41 }));
    expect(await screen.findByText('Undone')).toBeTruthy();
  });

  it('marks it reimbursed with what came back, asked first', async () => {
    answers['/work/trips/3/status'] = { trip: TRIP({ status: 'reimbursed' }), undo: 42 };
    const { money } = await tile();
    fireEvent.click(screen.getByRole('button', { name: 'Mark reimbursed' }));
    const amount = screen.getByLabelText('Amount that came back');
    expect(amount.value).toBe('840');
    fireEvent.change(amount, { target: { value: '800' } });
    fireEvent.click(screen.getAllByRole('button', { name: 'Mark reimbursed' }).at(-1));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/work/trips/3/status', { status: 'reimbursed', amount: '800' }));
  });

  it('suggests purchases with why, marks nothing until ticked, and flags only the ticked onto the trip', async () => {
    answers['/work/trips/3/suggest'] = { trip: TRIP(), more: false, items: [
      { id: 'a', date: '2026-10-12', amount: 412, name: 'United', kind: 'airline', score: 4, why: ['airline'], flagged: false, on_trip: null },
      { id: 'b', date: '2026-10-13', amount: 38, name: 'Deep Dish Pizza', kind: 'restaurant', score: 3, why: ['restaurant', 'names Chicago'], flagged: false, on_trip: null },
    ] };
    answers['/work/flag'] = { changed: 1, undo: 43 };
    const { money } = await tile();
    fireEvent.click(screen.getByRole('button', { name: 'Find purchases' }));
    expect(await screen.findByText(/restaurant, names Chicago/)).toBeTruthy();
    expect(money.post).not.toHaveBeenCalledWith('/work/flag', expect.anything());
    const mark = screen.getByRole('button', { name: /^Mark\s+as work expenses$/ });
    expect(mark.disabled).toBe(true);
    fireEvent.click(screen.getByRole('checkbox', { name: /United/ }));
    fireEvent.click(screen.getByRole('button', { name: /^Mark 1 as work expenses$/ }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/work/flag', { ids: ['a'], on: true, trip_id: 3 }));
    expect(await screen.findByText('1 purchase marked as work expenses on Chicago offsite')).toBeTruthy();
  });

  it('says which trip a suggested purchase is on now, before a tick moves it here (review, Dec 24 2026)', async () => {
    answers['/work'] = SUMMARY({ trips: [TRIP(), TRIP({ id: 4, name: 'Denver', count: 1, total: 412, owed: 412 })] });
    answers['/work/trips/3/suggest'] = { trip: TRIP(), more: false, items: [
      { id: 'a', date: '2026-10-12', amount: 412, name: 'United', kind: 'airline', score: 4, why: ['airline'], flagged: true, on_trip: 4 },
    ] };
    await tile();
    fireEvent.click(screen.getAllByRole('button', { name: 'Find purchases' })[0]);
    expect(await screen.findByText('On Denver now; ticking it moves it here')).toBeTruthy();
    expect(screen.getByRole('checkbox', { name: /United.*On Denver now/ })).toBeTruthy();
  });

  it('adds a trip the calendar suggested only when asked, with where it came from', async () => {
    answers['/work/calendar/suggest'] = { source: 'calendar', items: [
      { name: 'Denver', start: '2026-11-03', end: '2026-11-05', city: 'Denver', event_ids: ['e1', 'e2'], why: ['flight', 'stay'], confidence: 'likely' }] };
    answers['/work/trips'] = { id: 9 };
    const { money } = await tile();
    fireEvent.click(screen.getByRole('button', { name: 'Find trips in my calendar' }));
    expect(await screen.findByText(/Nothing is added until you add it/)).toBeTruthy();
    expect(money.post).not.toHaveBeenCalledWith('/work/trips', expect.anything());
    fireEvent.click(screen.getByRole('button', { name: 'Add trip' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/work/trips',
      { name: 'Denver', start: '2026-11-03', end: '2026-11-05', city: 'Denver', event_ids: ['e1', 'e2'], source: 'calendar' }));
  });

  it('says so when the calendar cannot be read', async () => {
    const { money } = await tile();
    money.post.mockRejectedValueOnce(new Error('Google Calendar is not connected.'));
    fireEvent.click(screen.getByRole('button', { name: 'Find trips in my calendar' }));
    expect(await screen.findByText('Google Calendar is not connected.')).toBeTruthy();
  });

  it('is read-only for her: the numbers, no controls', async () => {
    await tile({ person: PARTNER });
    expect(screen.getByText(/\$840 owed to you/)).toBeTruthy();
    for (const name of ['Mark submitted', 'Mark reimbursed', 'Find purchases', 'Add a work trip', 'Find trips in my calendar']) {
      expect(screen.queryByRole('button', { name })).toBeNull();
    }
  });

  it('is not drawn for her while nothing is marked', async () => {
    answers['/work'] = SUMMARY({ trips: [], unattached: { total: 0, count: 0 }, total: 0, owed: 0 });
    const ctx = await load(PARTNER);
    const { container } = render(<MemoryRouter><ctx.mod.WorkExpenses include={false} setInclude={vi.fn()} /></MemoryRouter>);
    await waitFor(() => expect(ctx.money.get).toHaveBeenCalledWith('/work'));
    expect(container.textContent).toBe('');
  });

  it('turns the include switch on and off', async () => {
    const setInclude = vi.fn();
    await tile({ props: { setInclude } });
    fireEvent.click(screen.getByRole('switch', { name: 'Include work expenses in Spending' }));
    expect(setInclude).toHaveBeenCalledWith(true);
  });
});

describe('the include switch', () => {
  it('is off until switched on, kept per person, and adds work=include to a read', async () => {
    const { mod } = await load();
    expect(mod.workParams(false)).toEqual({});
    expect(mod.workParams(true)).toEqual({ work: 'include' });
    const { renderHook, act } = await import('@testing-library/react');
    const first = renderHook(() => mod.useIncludeWork());
    expect(first.result.current[0]).toBe(false);
    act(() => first.result.current[1](true));
    expect(first.result.current[0]).toBe(true);
    first.unmount();
    expect(renderHook(() => mod.useIncludeWork()).result.current[0]).toBe(true);
  });
});

describe('Spending and work', () => {
  const chart = async (person) => {
    const ctx = await load(person);
    render(<MemoryRouter><ctx.mod.SpendingAndWork /></MemoryRouter>);
    return ctx;
  };

  it('keys every segment by its trip’s name and says each month in words', async () => {
    await chart();
    const key = await screen.findByRole('list', { name: 'Key' });
    expect(within(key).getByText('Chicago offsite')).toBeTruthy();
    expect(within(key).getByText('Spending')).toBeTruthy();
    const bar = screen.getByRole('link', { name: /October 2026: \$1,002 spending, \$840 work expenses \(Chicago offsite \$840\)/ });
    expect(bar.getAttribute('href')).toContain('show=work');
  });

  it('is the same numbers as a table', async () => {
    await chart();
    fireEvent.click(await screen.findByRole('switch', { name: 'Show as a table' }));
    const row = screen.getByRole('row', { name: /October 2026/ });
    expect(row.textContent).toContain('$1,002');
    expect(row.textContent).toContain('Chicago offsite $840');
  });

  it('is not drawn while nothing is marked, and says so when it could not load', async () => {
    answers['/work/chart'] = { months: MONTHS(false) };
    const ctx = await load();
    const { container, unmount } = render(<MemoryRouter><ctx.mod.SpendingAndWork /></MemoryRouter>);
    await waitFor(() => expect(ctx.money.get).toHaveBeenCalled());
    expect(container.textContent).toBe('');
    unmount();
    ctx.money.get.mockRejectedValue(new Error('down'));
    render(<MemoryRouter><ctx.mod.SpendingAndWork /></MemoryRouter>);
    expect(await screen.findByText(/Couldn’t load this just now/)).toBeTruthy();
  });

  it('she reads it too', async () => {
    await chart(PARTNER);
    expect(await screen.findByRole('list', { name: 'Key' })).toBeTruthy();
  });
});

describe('Activity’s work filters', () => {
  it('asks the server for only the work expenses, or one trip’s', async () => {
    const { filters } = await load();
    expect(filters.request({ ...filters.EMPTY, show: 'work' })).toMatchObject({ work: 'only' });
    expect(filters.request({ ...filters.EMPTY, show: 'work', worktrip: '3' })).toMatchObject({ work: 'only', work_trip: '3' });
    expect(filters.fromSearch(filters.workTripLink(3))).toMatchObject({ show: 'work', worktrip: '3' });
    expect(filters.fromSearch('?worktrip=abc').worktrip).toBe('');
    expect(filters.described({ ...filters.EMPTY, worktrip: '3' }, { trips: [{ id: 3, name: 'Chicago offsite' }] }).map((c) => c.label)).toContain('On Chicago offsite');
  });
});

describe('Always work', () => {
  it('stops a shop by its key in the body, never in the address (review, Nov 15)', async () => {
    answers['/work'] = SUMMARY({ rules: [{ merchant_key: 'n:joe coffee', label: 'Joe Coffee' }] });
    const { money } = await tile();
    money.del.mockResolvedValue({ ok: true });
    fireEvent.click(screen.getByRole('button', { name: 'Stop' }));
    await waitFor(() => expect(money.del).toHaveBeenCalled());
    const [path, options] = money.del.mock.calls[0];
    expect(path).toBe('/work/rules');
    expect(options).toEqual({ body: { merchant_key: 'n:joe coffee' } });
  });
});
