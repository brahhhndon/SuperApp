/**
 * Money's long lists fold (2026-11-07: "This is a huge section to
 * scroll through. Why can't I collapse it?"): each with its count, one line
 * while folded, and as you left it the next time on this device (Fold.jsx).
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetArrangements } from '../../shared/arrange.js';
import { resetFolds } from '../../shared/folds.js';
import Recurring from './Recurring.jsx';
import Settings from './Settings.jsx';
import SubscriptionCheck from './SubscriptionCheck.jsx';
import Trips from './Trips.jsx';
import Yearly from './Yearly.jsx';
import { TopShops } from './SpendingCharts.jsx';
import { namesWords } from './lib.js';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const remembered = () => JSON.parse(localStorage.getItem('superapp.folded.v1') || '{}');
const toggle = (name) => screen.getByRole('button', { name });
const expanded = (name) => toggle(name).getAttribute('aria-expanded') === 'true';

/* Recurring and Settings show a wait after 200ms and keep it 400ms once
   shown (Pending.jsx). Under a full parallel run the wait can come in just
   after the cards drew (pre-push, Nov 7), so these find the button as it is
   now: tap until the fold is saved, and read the state once it is back. */
async function fold(name, id, folded = true) {
  await waitFor(() => {
    if (remembered()[id] !== folded) fireEvent.click(screen.getByRole('button', { name }));
    expect(remembered()[id]).toBe(folded);
  }, { timeout: 5000 });
}
const isOpen = async (name) => (await screen.findByRole('button', { name }, { timeout: 5000 }))
  .getAttribute('aria-expanded') === 'true';

const stream = (over) => ({
  id: 1, name: 'Netflix', kind: 'subscription', status: 'established', answer: '', cadence: 'monthly',
  last_amount: 15.49, average: 15.49, variable: 0, next_date: '2099-01-15', last_date: '2098-12-15', count: 3,
  account_name: 'Sapphire', previous_amount: null, ...over,
});

beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  resetArrangements();
});

describe('Recurring', () => {
  beforeEach(() => {
    money.get.mockImplementation((path) => Promise.resolve(path === '/recurring' ? {
      items: [stream(), stream({ id: 2, name: 'Peloton', next_date: '2099-01-02' }),
        stream({ id: 3, name: 'Con Edison', kind: 'bill', next_date: '2099-02-01' }),
        stream({ id: 4, name: 'Spotify', status: 'early' })],
      subscriptions_monthly: 0, subscriptions_count: 0, bills_monthly: 0,
    } : {}));
  });

  it('Next up folds to its count and what comes first, and stays folded', async () => {
    const { unmount } = render(<Recurring />);
    expect(await isOpen('Next up 3')).toBe(true);
    expect(await screen.findByText('Con Edison', {}, { timeout: 5000 })).toBeTruthy();
    await fold('Next up 3', 'money:recurring-steady');
    // The soonest, not the first in the list.
    const next = await screen.findByRole('region', { name: /^Next up/ }, { timeout: 5000 });
    expect(await within(next).findByText(/^Next: Peloton, /, {}, { timeout: 5000 })).toBeTruthy();
    expect(within(next).queryByText('Con Edison')).toBeNull();
    unmount();

    render(<Recurring />);
    expect(await isOpen('Next up 3')).toBe(false);
  });

  it('a question starts open, with its count, and folds to who it asks about', async () => {
    render(<Recurring />);
    expect(await isOpen('New, maybe 1')).toBe(true);
    expect(await screen.findByRole('button', { name: 'Yes' }, { timeout: 5000 })).toBeTruthy();
    await fold('New, maybe 1', 'money:recurring-asking');
    const asking = await screen.findByRole('region', { name: /^New, maybe/ }, { timeout: 5000 });
    expect(await within(asking).findByText('Spotify: a subscription?', {}, { timeout: 5000 })).toBeTruthy();
    expect(within(asking).queryByRole('button', { name: 'Yes' })).toBeNull();
  });
});

describe('Recurring’s other cards', () => {
  it('the subscription check folds to what it found, keeping its month beside it', async () => {
    money.get.mockResolvedValue({ month: '2026-11', findings: [
      { title: 'Netflix and Hulu overlap', kind: 'overlap', why: 'Both stream TV.', monthly_saving: 8 },
      { title: 'Peloton rose', kind: 'price_rise', why: 'Was $44.' }] });
    render(<SubscriptionCheck />);
    await fold('Subscription check 2', 'money:recurring-check');
    await waitFor(() => {
      expect(screen.queryByText('Both stream TV.', { exact: false })).toBeNull();
      expect(screen.queryByRole('button', { name: 'Check again' })).toBeNull();
      expect(screen.getByText('Netflix and Hulu overlap and Peloton rose')).toBeTruthy();
      expect(screen.getByText('November 2026')).toBeTruthy();
    }, { timeout: 5000 });
  });

  it('once a year folds to what to put aside', async () => {
    money.get.mockResolvedValue({ items: [{ id: 1, name: 'Amazon Prime', amount: 139, monthly: 11.58, to_be_ready: 11.58,
      next_date: '2099-03-01' }], yearly_total: 139, monthly: 12, setting: 'on' });
    render(<Yearly />);
    fireEvent.click(await screen.findByRole('button', { name: 'Once a year 1' }));
    expect(screen.queryByText('Amazon Prime')).toBeNull();
    expect(screen.queryByRole('switch')).toBeNull();
    expect(screen.getByText('$12 a month to put aside, kept back from Safe to spend')).toBeTruthy();
    expect(screen.getByText('$139 a year')).toBeTruthy();
  });
});

describe('Spending', () => {
  it('trips fold to the latest, and Add a trip opens the card to its form', async () => {
    money.get.mockResolvedValue({ items: [
      { id: 1, name: 'Lisbon', start: '2026-06-01', end: '2026-06-08', source: 'you', during: 900, abroad: 0,
        booked_ahead: 0, booked_ahead_count: 0, total: 900, per_day: 112, categories: [] },
      { id: 2, name: 'Mexico City', start: '2026-10-29', end: '2026-11-03', source: 'trip', during: 1200, abroad: 900,
        booked_ahead: 640, booked_ahead_count: 1, total: 1840, per_day: 200, categories: [] }] });
    render(<MemoryRouter><Trips /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Trips 2' }));
    expect(screen.queryByText('Lisbon')).toBeNull();
    expect(screen.getByText('Latest: Mexico City, $1,840')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Add a trip' }));
    expect(expanded('Trips 2')).toBe(true);
    expect(screen.getByLabelText('First day')).toBeTruthy();
  });

  it('top shops fold to the biggest', async () => {
    money.get.mockResolvedValue({ items: [{ name: 'Corner Bistro', spent: 44, count: 1, private: false },
      { name: 'Private purchases', spent: 12, count: 1, private: true }] });
    render(<MemoryRouter><TopShops month="2026-11" /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Top shops 2' }));
    expect(screen.queryByRole('list')).toBeNull();
    expect(screen.getByText('Corner Bistro, $44, the most')).toBeTruthy();
  });
});

describe('Settings', () => {
  const SET = {
    '/settings': { cushion: '500', payday: 'auto', face_id: 'off', claude_joint: 'off' },
    '/overview': { accounts: [
      { id: 'a', name: 'Everyday', mask: '1', role: 'checking', owner: 'me', hidden: 0, institution_name: 'Chase' },
      { id: 'b', name: 'House', mask: '2', role: 'checking', owner: 'both', hidden: 0, institution_name: 'Ally' },
      { id: 'c', name: 'Sapphire', mask: '3', role: 'card', owner: 'me', hidden: 1, institution_name: 'Chase' }] },
    '/status': { plaid: { ready: true }, vault: { ready: true }, logins: [] },
    '/categories': { items: [
      { id: 'eating_out', name: 'Eating out', kind: 'spend', parent: null, target: 400 },
      { id: 'coffee', name: 'Coffee', kind: 'spend', parent: 'eating_out' },
      { id: 'groceries', name: 'Groceries', kind: 'spend', parent: null },
      { id: 'bills', name: 'Bills', kind: 'bills', parent: null },
      { id: 'rent', name: 'Rent', kind: 'bills', parent: 'bills', hidden: 1 }] },
    '/heads-up': { items: [] },
    '/private-shops': { locked: true, count: 2, items: [] },
    '/face-id': { devices: [] },
    '/rules': {
      items: [{ id: 9, label: 'Whole Foods', category: 'groceries', private: 0 },
        { id: 10, label: 'A present', category: 'eating_out', private: 1 }],
      names: [{ id: 1, pattern: 'AMZN', category: 'groceries' }],
    },
  };

  beforeEach(() => {
    money.get.mockImplementation((path) => Promise.resolve(SET[path] || {}));
  });

  it('each list has its count; Categories and the private shops start folded', async () => {
    render(<MemoryRouter><Settings /></MemoryRouter>);
    expect(await isOpen('Accounts 3')).toBe(true);
    expect(await isOpen('Shop rules 3')).toBe(true);
    expect(await isOpen('Targets 1')).toBe(true);
    expect(await isOpen('Categories 3')).toBe(false);
    expect(await screen.findByText('2 subcategories, 1 hidden', {}, { timeout: 5000 })).toBeTruthy();
    expect(screen.queryByRole('list', { name: 'Bills’s subcategories' })).toBeNull();
    // Private shops: how many, never a name, until opened and Face ID.
    expect(await isOpen('Always-private shops 2')).toBe(false);
    expect(await screen.findByText('2 shops are always private, named behind Face ID.', {}, { timeout: 5000 })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Show their names' })).toBeNull();
  });

  it('folded, each says what it holds, and stays folded next time', async () => {
    const { unmount } = render(<MemoryRouter><Settings /></MemoryRouter>);
    await fold('Accounts 3', 'money:settings-accounts');
    await fold('Shop rules 3', 'money:settings-rules');
    await fold('Targets 1', 'money:settings-targets');
    expect(await screen.findByText('2 checking, 1 card · 1 hidden', {}, { timeout: 5000 })).toBeTruthy();
    expect(screen.queryByRole('group', { name: 'Whose Everyday is' })).toBeNull();
    // Counts, not names: a private shop's rule isn't on the folded line.
    expect(screen.getByText('2 shops, 1 on bank names')).toBeTruthy();
    expect(screen.queryByText('A present')).toBeNull();
    expect(screen.getByText('Eating out $400')).toBeTruthy();
    expect(screen.queryByLabelText('Eating out')).toBeNull();
    await fold('Categories 3', 'money:settings-categories', false);
    expect(await screen.findByRole('list', { name: 'Bills’s subcategories' }, { timeout: 5000 })).toBeTruthy();
    expect(remembered()).toMatchObject({
      'money:settings-accounts': true, 'money:settings-rules': true, 'money:settings-targets': true,
      'money:settings-categories': false,
    });
    unmount();

    render(<MemoryRouter><Settings /></MemoryRouter>);
    expect(await isOpen('Accounts 3')).toBe(false);
    expect(await isOpen('Shop rules 3')).toBe(false);
    expect(await isOpen('Categories 3')).toBe(true);
  });
});

describe('the folded line', () => {
  it('names two, then says how many more', () => {
    expect(namesWords([])).toBe('');
    expect(namesWords(['Netflix'])).toBe('Netflix');
    expect(namesWords(['Netflix', 'Hulu'])).toBe('Netflix and Hulu');
    expect(namesWords(['Netflix', 'Hulu', 'Max', 'Peloton'])).toBe('Netflix, Hulu and 2 more');
  });
});

describe('connection health', () => {
  // Roadmap N20 (Nov 7): Schwab sat silent for days, sharing no accounts.
  it('says what each connection brings in, what it skipped, and when it is set up wrong', async () => {
    const logins = [
      { id: 1, institution_name: 'American Express', kind: 'bank', source: 'plaid', status: 'ok', synced_at: '2026-11-07T09:00:00Z',
        health: { accounts: { card: 1 }, count: 1, shares: ['purchases', 'card statements'], runs: {}, oldest_balance: null, warning: '',
          skipped: [{ part: 'statements', code: 'PRODUCTS_NOT_SUPPORTED', why: 'the bank doesn’t share it' }] } },
      { id: 5, institution_name: 'Charles Schwab', kind: 'bank', source: 'plaid', status: 'ok', synced_at: '2026-11-07T09:00:00Z',
        health: { accounts: {}, count: 0, shares: ['purchases', 'card statements'], runs: {}, skipped: [], oldest_balance: null,
          warning: 'Shares no accounts: a brokerage shares its accounts as investments' } }];
    money.get.mockImplementation((path) => Promise.resolve(path === '/status'
      ? { plaid: { ready: true }, vault: { ready: true }, logins } : {
        '/settings': { cushion: '500', payday: 'auto', face_id: 'off', claude_joint: 'off' }, '/overview': { accounts: [] },
        '/categories': { items: [] }, '/heads-up': { items: [] }, '/private-shops': { locked: true, count: 0, items: [] },
        '/face-id': { devices: [] }, '/rules': { items: [], names: [] } }[path] || {}));
    render(<MemoryRouter><Settings /></MemoryRouter>);
    expect(await screen.findByText(/^1 card · shares purchases and card statements/)).toBeTruthy();
    expect(screen.getByText('Skipped statements: the bank doesn’t share it')).toBeTruthy();
    expect(screen.getByRole('note').textContent).toMatch(/^Shares no accounts: a brokerage/);
  });
});
