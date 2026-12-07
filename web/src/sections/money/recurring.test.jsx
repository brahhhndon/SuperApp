/**
 * Recurring: marking something "Not a subscription" from anywhere, undoing
 * it, and putting it back later (2026-11-06).
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetArrangements } from '../../shared/arrange.js';
import { resetFolds } from '../../shared/folds.js';
import Recurring from './Recurring.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const stream = (over) => ({
  id: 1, name: 'Greenpoint Wine & Liquor', kind: 'subscription', status: 'established', answer: '',
  cadence: 'semimonthly', last_amount: 72.93, average: 72.93, variable: 0, next_date: '2099-01-15',
  last_date: '2098-12-31', count: 3, account_name: 'Sapphire', previous_amount: null, ...over,
});

// "Marked not recurring" and "Ended or cancelled" start hidden (owner,
// 2026-11-06); this shows one through Arrange, as he would.
async function show(name) {
  fireEvent.click(await screen.findByRole('button', { name: /^Arrange/ }));
  fireEvent.click(await screen.findByRole('switch', { name: `Show ${name}` }));
  fireEvent.click(screen.getByRole('button', { name: 'Done' }));
  const card = await screen.findByRole('region', { name: new RegExp(`^${name}`) });
  const toggle = within(card).getByRole('button', { name: new RegExp(`^${name}`) });
  if (toggle.getAttribute('aria-expanded') === 'false') fireEvent.click(toggle);
  return card;
}

let items;
beforeEach(() => {
  vi.clearAllMocks();
  resetArrangements();
  resetFolds();
  items = [stream(), stream({ id: 2, name: 'Peloton', last_amount: 49.99, average: 49.99 }),
    stream({ id: 3, name: 'Met Foodmarkets', answer: 'not_one', status: 'early' })];
  money.get.mockImplementation((path) => Promise.resolve(path === '/recurring'
    ? { items, subscriptions_monthly: 0, subscriptions_count: 0, bills_monthly: 0 }
    : { month: null, findings: [] }));
  money.patch.mockImplementation((path, body) => {
    const id = Number(path.split('/').pop());
    items = items.map((s) => (s.id === id ? { ...s, answer: body.answer } : s));
    return Promise.resolve({ ok: true });
  });
});

describe('Recurring', () => {
  it('marks an established one as not a subscription, and Undo puts it back', async () => {
    render(<Recurring />);
    const row = (await screen.findByText('Greenpoint Wine & Liquor')).closest('li');
    fireEvent.click(within(row).getByRole('button', { name: 'Not a subscription' }));
    expect(await screen.findByText('Greenpoint Wine & Liquor: not a subscription')).toBeTruthy();
    expect(money.patch).toHaveBeenCalledWith('/recurring/1', { answer: 'not_one' });
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.patch).toHaveBeenLastCalledWith('/recurring/1', { answer: '' }));
    await waitFor(() => expect(within(screen.getByRole('region', { name: /^Next up/ })).getByText('Greenpoint Wine & Liquor')).toBeTruthy());
  });

  it('lists what you said isn’t one, and puts it back', async () => {
    render(<Recurring />);
    const marked = await show('Marked not recurring');
    expect(within(marked).getByText('Met Foodmarkets')).toBeTruthy();
    fireEvent.click(within(marked).getByRole('button', { name: 'Put back' }));
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/recurring/3', { answer: '' }));
  });

  it('a bill says Not recurring', async () => {
    items = [stream({ name: 'City Power', kind: 'bill' })];
    render(<Recurring />);
    const row = (await screen.findByText('City Power')).closest('li');
    expect(within(row).queryByRole('button', { name: 'Not a subscription' })).toBeNull();
    fireEvent.click(within(row).getByRole('button', { name: 'Not recurring' }));
    expect(await screen.findByText('City Power: not recurring')).toBeTruthy();
  });

  it('leads with bills and subscriptions both, not subscriptions alone', async () => {
    money.get.mockImplementation((path) => Promise.resolve(path === '/recurring'
      ? { items, subscriptions_monthly: 30.65, subscriptions_count: 2, bills_monthly: 2488.2 }
      : { month: null, findings: [] }));
    render(<Recurring />);
    expect(await screen.findByText('Bills $2,488 · Subscriptions $31 a month')).toBeTruthy();
    expect(screen.getByText(/about \$2,519 a month in all/)).toBeTruthy();
  });

  it('without bills, says subscriptions alone', async () => {
    render(<Recurring />);
    expect(await screen.findByText('Subscriptions $0 a month')).toBeTruthy();
  });

  it('says a charge that is late was expected, not that it is coming', async () => {
    items = [stream({ next_date: '2020-10-31' })];
    render(<Recurring />);
    expect((await screen.findByText(/expected .*, not seen yet/)).textContent).toContain('twice a month');
  });

  it('two streams from one shop are two rows, told apart by amount and rhythm', async () => {
    items = [stream({ id: 4, name: 'Amazon', cadence: 'monthly', last_amount: 14.99, average: 14.99 }),
      stream({ id: 5, name: 'Amazon', cadence: 'yearly', last_amount: 139, average: 139 }),
      stream({ id: 6, name: 'Con Edison', kind: 'bill', cadence: 'monthly', variable: 1, average: 104.09 })];
    render(<Recurring />);
    const next = within(await screen.findByRole('region', { name: /^Next up/ }));
    expect(next.getByText('Amazon · $14.99 monthly')).toBeTruthy();
    expect(next.getByText('Amazon · $139.00 yearly')).toBeTruthy();
    expect(next.getByText('Con Edison')).toBeTruthy();
    const row = next.getByText('Amazon · $139.00 yearly').closest('li');
    fireEvent.click(within(row).getByRole('button', { name: 'Not a subscription' }));
    expect(await screen.findByText('Amazon · $139.00 yearly: not a subscription')).toBeTruthy();
    expect(money.patch).toHaveBeenCalledWith('/recurring/5', { answer: 'not_one' });
  });
});



describe('Repeating Zelle payments', () => {
  const BILLS = [
    { id: 'bills', name: 'Bills', kind: 'bills', parent: null, hidden: 0 },
    { id: 'rent', name: 'Rent', kind: 'bills', parent: 'bills', hidden: 0 },
    { id: 'utilities', name: 'Utilities', kind: 'bills', parent: 'bills', hidden: 0 },
  ];
  const p2pStream = (over) => ({
    id: 9, payee: 'Jordan Lee', app: 'Zelle', cadence: 'monthly', amount: 2000, variable: false,
    next_date: '2099-01-01', last_date: '2098-12-01', count: 5, account_name: 'Chase checking', account_mask: '4821',
    account_owner: 'me', answer: '', suggested: 'rent', ...over,
  });
  let p2p;
  const UNDO = { stream_id: 9, stream: {}, transactions: [], rule: null };

  beforeEach(() => {
    p2p = [p2pStream()];
    money.get.mockImplementation((path) => Promise.resolve(path === '/recurring'
      ? { items, p2p, bill_categories: BILLS, subscriptions_monthly: 0, subscriptions_count: 0, bills_monthly: 0 }
      : { month: null, findings: [] }));
    money.post.mockImplementation((path) => {
      if (path === '/recurring/9/bill') {
        p2p = [];
        items = [...items, stream({ id: 9, name: 'Jordan Lee', kind: 'bill', source: 'you', answer: 'yes',
          last_amount: 2000, average: 2000, cadence: 'monthly' })];
        return Promise.resolve({ ok: true, undo: UNDO });
      }
      if (path === '/recurring/9/bill/undo') {
        p2p = [p2pStream()];
        items = items.filter((s) => s.id !== 9);
      }
      return Promise.resolve({ ok: true });
    });
    money.patch.mockImplementation((path, body) => {
      const id = Number(path.split('/').pop());
      p2p = p2p.map((p) => (p.id === id ? { ...p, answer: body.answer } : p));
      items = items.map((s) => (s.id === id ? { ...s, answer: body.answer } : s));
      return Promise.resolve({ ok: true });
    });
  });

  it('sits above Next up, one row a payee, worded for the app, with rent chosen for rent', async () => {
    render(<Recurring />);
    const card = await screen.findByRole('region', { name: /^Repeating Zelle payments/ });
    const next = screen.getByRole('region', { name: /^Next up/ });
    expect(card.compareDocumentPosition(next) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(card).getByText('Jordan Lee · $2,000 every month by Zelle')).toBeTruthy();
    expect(within(card).getByText(/Chase checking ••4821 · seen 5 times/)).toBeTruthy();
    expect(within(card).getByLabelText('Category for Jordan Lee').value).toBe('rent');
  });

  it('names Venmo and Cash App, and a small one defaults to Bills', async () => {
    p2p = [p2pStream({ id: 10, payee: 'Jordan Lee', app: 'Cash App', amount: 120.5, suggested: 'bills' }),
      p2pStream({ id: 11, payee: 'Sam Ortiz', app: 'Venmo', amount: 60, cadence: 'weekly', suggested: 'bills' })];
    render(<Recurring />);
    const card = await screen.findByRole('region', { name: /^Repeating Cash App and Venmo payments/ });
    expect(within(card).getByText('Jordan Lee · $120.50 every month by Cash App')).toBeTruthy();
    expect(within(card).getByText('Sam Ortiz · $60 every week by Venmo')).toBeTruthy();
    expect(within(card).getByLabelText('Category for Jordan Lee').value).toBe('bills');
  });

  it('counts it as a bill in the category chosen, and Undo puts it back', async () => {
    render(<Recurring />);
    const card = await screen.findByRole('region', { name: /^Repeating Zelle payments/ });
    fireEvent.change(within(card).getByLabelText('Category for Jordan Lee'), { target: { value: 'utilities' } });
    fireEvent.click(within(card).getByRole('button', { name: 'Count it as a bill' }));
    expect(await screen.findByText('Jordan Lee: counted as a bill (Bills › Utilities)')).toBeTruthy();
    expect(money.post).toHaveBeenCalledWith('/recurring/9/bill', { category: 'utilities' });
    await waitFor(() => expect(screen.queryByRole('region', { name: /^Repeating Zelle payments/ })).toBeNull());
    expect(within(screen.getByRole('region', { name: /^Next up/ })).getByText('Jordan Lee')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenLastCalledWith('/recurring/9/bill/undo', UNDO));
    expect(await screen.findByRole('region', { name: /^Repeating Zelle payments/ })).toBeTruthy();
  });

  it('Not a bill makes the notice go, can be undone, and can be put back later', async () => {
    render(<Recurring />);
    const card = await screen.findByRole('region', { name: /^Repeating Zelle payments/ });
    fireEvent.click(within(card).getByRole('button', { name: 'Not a bill' }));
    expect(await screen.findByText('Jordan Lee: not a bill')).toBeTruthy();
    expect(money.patch).toHaveBeenCalledWith('/recurring/9', { answer: 'not_one' });
    await waitFor(() => expect(screen.queryByRole('region', { name: /^Repeating Zelle payments/ })).toBeNull());
    const marked = await show('Marked not recurring');
    expect(within(marked).getByText('Jordan Lee · $2,000 every month by Zelle')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.patch).toHaveBeenLastCalledWith('/recurring/9', { answer: '' }));
    expect(await screen.findByRole('region', { name: /^Repeating Zelle payments/ })).toBeTruthy();
  });

  it('is not there when nothing repeats by app', async () => {
    p2p = [];
    render(<Recurring />);
    await screen.findByRole('region', { name: /^Next up/ });
    expect(screen.queryByText(/Repeating .* payments/)).toBeNull();
  });
});

describe('What’s past', () => {
  beforeEach(() => {
    items = [stream(),
      stream({ id: 3, name: 'Met Foodmarkets', answer: 'not_one', status: 'early' }),
      stream({ id: 4, name: 'Moddiy', status: 'ended', last_date: '2025-01-12', last_amount: 24.99 }),
      stream({ id: 5, name: 'Peloton', answer: 'cancelled' })];
  });

  it('is out of the way at first, and Arrange says two cards are hidden', async () => {
    render(<Recurring />);
    await screen.findByRole('region', { name: /^Next up/ });
    expect(screen.queryByText(/Marked not recurring/)).toBeNull();
    expect(screen.queryByText(/Ended or cancelled/)).toBeNull();
    expect(screen.queryByText('Moddiy')).toBeNull();
    expect(screen.getByRole('button', { name: 'Arrange · 2 hidden' })).toBeTruthy();
  });

  it('comes back from Arrange folded to its title and count, and opens', async () => {
    render(<Recurring />);
    fireEvent.click(await screen.findByRole('button', { name: 'Arrange · 2 hidden' }));
    fireEvent.click(await screen.findByRole('switch', { name: 'Show Ended or cancelled' }));
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    const card = await screen.findByRole('region', { name: /^Ended or cancelled/ });
    const toggle = within(card).getByRole('button', { name: 'Ended or cancelled 2' });
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    expect(within(card).queryByText('Moddiy')).toBeNull();
    fireEvent.click(toggle);
    expect(within(card).getByText('Moddiy')).toBeTruthy();
    expect(within(card).getByText('You cancelled it; still watched')).toBeTruthy();
    fireEvent.click(toggle);
    expect(within(card).queryByText('Moddiy')).toBeNull();
    expect(screen.getByRole('button', { name: 'Arrange · 1 hidden' })).toBeTruthy();
    expect(JSON.parse(localStorage.getItem('superapp.arrange.v1'))['money:recurring'].hidden).toEqual(['notones']);
  });
});

describe('a recurring payment, opened', () => {
  // Roadmap N14 (Nov 7): a row's name opens every charge it took and its prices.
  it('shows its charges newest first, each price it has had, and what it cost in all', async () => {
    const detail = { stream: { ...stream({ id: 2, name: 'Peloton', last_amount: 49.99, average: 49.99 }), merchant_key: 'm:peloton' },
      charges: [{ id: 'c3', date: '2026-10-05', amount: 49.99, pending: false }, { id: 'c2', date: '2026-09-05', amount: 44, pending: false }],
      prices: [{ date: '2026-09-05', amount: 44 }, { date: '2026-10-05', amount: 49.99 }], total: 93.99 };
    money.get.mockImplementation((path) => Promise.resolve(path === '/recurring'
      ? { items, subscriptions_monthly: 0, subscriptions_count: 0, bills_monthly: 0 }
      : path === '/recurring/2' ? detail : { month: null, findings: [] }));
    render(<MemoryRouter><Recurring /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Peloton' }));
    const sheet = await screen.findByRole('dialog', { name: 'Peloton' });
    expect(await within(sheet).findByText('$93.99')).toBeTruthy();
    expect(within(within(sheet).getByRole('list', { name: 'Peloton’s charges' })).getAllByRole('listitem')
      .map((li) => li.textContent)).toEqual(['Mon Oct 5$49.99', 'Sat Sep 5$44.00']);
    expect(within(sheet).getByRole('list', { name: 'Peloton’s prices' })).toBeTruthy();
    expect(within(sheet).getByRole('link', { name: 'See them in Activity' }).getAttribute('href')).toContain('shop=m%3Apeloton');
  });
});

describe('a recurring payment, changed from its sheet', () => {
  // Roadmap N14 (Nov 7): how often, subscription or bill, range and window, with Undo.
  it('saves the change, shows it, and Undo puts it back', async () => {
    const base = { ...stream({ id: 2, name: 'Peloton', last_amount: 49.99, average: 49.99, amount_min: null, amount_max: null, day_window: null }),
      merchant_key: 'm:peloton' };
    const detail = (over) => ({ stream: { ...base, ...over }, windows: { monthly: 5, yearly: 15, weekly: 2, biweekly: 3, semimonthly: 3 },
      charges: [{ id: 'c3', date: '2026-10-05', amount: 49.99, pending: false }], prices: [{ date: '2026-10-05', amount: 49.99 }], total: 49.99 });
    money.get.mockImplementation((path) => Promise.resolve(path === '/recurring'
      ? { items, subscriptions_monthly: 0, subscriptions_count: 0, bills_monthly: 0 }
      : path === '/recurring/2' ? detail() : { month: null, findings: [] }));
    money.post.mockImplementation((path) => Promise.resolve(path.endsWith('/edit')
      ? { ok: true, undo: { stream_id: 2, tx_id: 'c3', created: false, before: {} }, detail: detail({ kind: 'bill', amount_min: 40, amount_max: 60, day_window: 4 }) }
      : { ok: true, detail: detail() }));
    render(<MemoryRouter><Recurring /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Peloton' }));
    const sheet = await screen.findByRole('dialog', { name: 'Peloton' });
    fireEvent.click(await within(sheet).findByRole('button', { name: 'Change it' }));
    const form = within(sheet).getByRole('group', { name: 'Change Peloton' });
    // Prefilled from the payment: its rhythm and that rhythm's usual window.
    expect(within(form).getByLabelText('How often').value).toBe('semimonthly');
    expect(within(form).getByLabelText('Within how many days of its date').value).toBe('3');
    fireEvent.click(within(form).getByRole('button', { name: 'Bill' }));
    fireEvent.change(within(form).getByLabelText('Amount from ($)'), { target: { value: '40' } });
    fireEvent.change(within(form).getByLabelText('Amount to ($)'), { target: { value: '60' } });
    fireEvent.change(within(form).getByLabelText('Within how many days of its date'), { target: { value: '4' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/recurring/2/edit',
      { cadence: 'semimonthly', kind: 'bill', amount_min: 40, amount_max: 60, day_window: 4 }));
    expect(await within(sheet).findByText(/^Changed: .*, a bill/)).toBeTruthy();
    fireEvent.click(within(sheet).getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenLastCalledWith('/recurring/2/edit/undo',
      { stream_id: 2, tx_id: 'c3', created: false, before: {} }));
  });

  // Review, Nov 7: Save sent the shown ±5% every time, which failed for rent
  // in parts, was refused for a utility and narrowed a subscription's band.
  it('sends no range or window you left alone, and the stream’s own range as it is', async () => {
    const base = { ...stream({ id: 2, name: 'Rent', kind: 'bill', last_amount: 2500, average: 2500, together: 1, parts: 2,
      amount_min: null, amount_max: null, day_window: null }), merchant_key: 'n:jordan lee' };
    let own = {};
    const detail = () => ({ stream: { ...base, ...own }, windows: { monthly: 5, semimonthly: 3 },
      charges: [{ id: 'a', date: '2026-11-01', amount: 1400, pending: false }, { id: 'b', date: '2026-11-01', amount: 1100, pending: false }],
      // Two prices on one day (before the parts were counted as one) must not share a key.
      prices: [{ date: '2026-11-01', amount: 1400 }, { date: '2026-11-01', amount: 1100 }], total: 2500 });
    money.get.mockImplementation((path) => Promise.resolve(path === '/recurring'
      ? { items: [base], subscriptions_monthly: 0, subscriptions_count: 0, bills_monthly: 0 }
      : path === '/recurring/2' ? detail() : { month: null, findings: [] }));
    // The saved stream comes back with a range of its own.
    money.post.mockImplementation(() => {
      own = { amount_min: 3600, amount_max: 3700, day_window: 4 };
      return Promise.resolve({ ok: true, undo: { stream_id: 2 }, detail: detail() });
    });
    const errors = vi.spyOn(console, 'error').mockImplementation(() => {});
    render(<MemoryRouter><Recurring /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Rent' }));
    const sheet = await screen.findByRole('dialog', { name: 'Rent' });
    fireEvent.click(await within(sheet).findByRole('button', { name: 'Change it' }));
    let form = within(sheet).getByRole('group', { name: 'Change Rent' });
    fireEvent.click(within(form).getByRole('button', { name: 'Subscription' }));
    fireEvent.click(within(form).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/recurring/2/edit', { cadence: 'semimonthly', kind: 'subscription' }));
    expect(errors.mock.calls.some((c) => String(c[0]).includes('same key'))).toBe(false);
    errors.mockRestore();
    // A range of its own is prefilled and sent back as it is.
    money.post.mockClear();
    fireEvent.click(await within(sheet).findByRole('button', { name: 'Change it' }));
    form = within(sheet).getByRole('group', { name: 'Change Rent' });
    expect(within(form).getByLabelText('Amount from ($)').value).toBe('3600.00');
    fireEvent.click(within(form).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/recurring/2/edit',
      { cadence: 'semimonthly', kind: 'bill', amount_min: 3600, amount_max: 3700, day_window: 4 }));
  });

  it('I cancelled it, from the sheet, is Recurring’s own answer with its Undo', async () => {
    money.get.mockImplementation((path) => Promise.resolve(path === '/recurring'
      ? { items, subscriptions_monthly: 0, subscriptions_count: 0, bills_monthly: 0 }
      : path === '/recurring/2' ? { stream: stream({ id: 2, name: 'Peloton' }), windows: {}, charges: [], prices: [], total: 0 }
        : { month: null, findings: [] }));
    render(<MemoryRouter><Recurring /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Peloton' }));
    const sheet = await screen.findByRole('dialog', { name: 'Peloton' });
    fireEvent.click(await within(sheet).findByRole('button', { name: 'I cancelled it' }));
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/recurring/2', { answer: 'cancelled' }));
    expect(await screen.findByText('Peloton: watching for another charge')).toBeTruthy();
  });
});

describe('coming in', () => {
  // Roadmap N17 (Nov 7): paychecks, listed at last.
  it('lists what comes in, soonest first, with about how much a month', async () => {
    money.get.mockImplementation((path) => Promise.resolve(path === '/recurring'
      ? { items, subscriptions_monthly: 0, subscriptions_count: 0, bills_monthly: 0,
        income: [{ id: 7, name: 'Acme Payroll', cadence: 'biweekly', amount: 3450, monthly: 7475, variable: false,
          next_date: '2099-01-09', account_name: 'Coastal', account_mask: '4821', account_owner: 'me' }] }
      : { month: null, findings: [] }));
    render(<MemoryRouter><Recurring /></MemoryRouter>);
    const card = await screen.findByRole('region', { name: /^Coming in/ });
    expect(within(card).getByText('Acme Payroll')).toBeTruthy();
    expect(within(card).getByText('+$3,450.00')).toBeTruthy();
    expect(within(card).getByText('About $7,475 a month')).toBeTruthy();
  });
});

describe('the bills calendar', () => {
  // Roadmap N18 (Nov 7): each day's bills, with what happened to them, in words.
  it('marks each day and lists a tapped day’s bills with their state', async () => {
    const CAL = { month: '2026-11', first_weekday: 6, length: 30, items: [
      { date: '2026-11-01', kind: 'subscription', id: 1, name: 'Netflix', amount: 15.99, expected: 15.49, state: 'different' },
      { date: '2026-11-03', kind: 'subscription', id: 2, name: 'Spotify', amount: 11.99, expected: 11.99, state: 'late' },
      { date: '2026-11-13', kind: 'income', id: 7, name: 'Acme Payroll', amount: 3450, expected: 3450, state: 'upcoming' }] };
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date(2026, 10, 7, 12));
    money.get.mockImplementation((path) => Promise.resolve(path === '/recurring'
      ? { items, subscriptions_monthly: 0, subscriptions_count: 0, bills_monthly: 0 }
      : path === '/recurring/calendar' ? CAL : { month: null, findings: [] }));
    render(<MemoryRouter><Recurring /></MemoryRouter>);
    const card = await screen.findByRole('region', { name: /^Calendar/ });
    // The card draws before its month arrives.
    const third = await within(card).findByRole('button', { name: 'Tue Nov 3: Spotify late' }, { timeout: 5000 });
    expect(third.className).toContain('is-late');
    fireEvent.click(within(card).getByRole('button', { name: /^Sun Nov 1: Netflix paid a different amount/ }));
    expect(within(card).getByText(/Subscription · Paid a different amount \(usually \$15\.49\)/)).toBeTruthy();
    fireEvent.click(within(card).getByRole('button', { name: 'The month after' }));
    await waitFor(() => expect(money.get).toHaveBeenCalledWith('/recurring/calendar', { params: { month: '2026-12' } }));
    // Fake Date to the end: "today" is read on every render, and real time from here on matched the
    // calendar's month only by luck (review Nov 20). toFake: ['Date'] leaves findBy's timers real.
    vi.useRealTimers();
  });
});
