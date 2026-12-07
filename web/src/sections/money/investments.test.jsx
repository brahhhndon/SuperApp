/**
 * Investments (2026-11-06: "This only shows a partial view of the
 * investments I have in those accounts, where are the others? How do I dive
 * deeper into a stock?"): See all opens every holding by account, and a
 * holding opens its cost, gain and activity.
 */
import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import { resetArrangements } from '../../shared/arrange.js';
import Overview from './Overview.jsx';
import { gainWords, signedPct, unitPrice } from './lib.js';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const SAFE = {
  safe: 412, checking_total: 2100, per_day: 41, payday: { date: '2026-11-12' }, short: 0,
  low: { date: '2026-11-11', balance: 900 }, leaving_total: 1200, cushion: 488, leaving: [], checking: [], days: [],
};
const OVERVIEW = {
  today: '2026-11-06', safe: SAFE, coming: [], new: 0, settings: {},
  month: { total: 0, usual: null, categories: [] }, pace: null,
  net_worth: { total: 0, history: [] }, accounts: [],
};

const row = (over) => ({
  account_id: 'rh-1', account_name: 'Individual', institution: 'Robinhood', day: '2026-11-06',
  type: 'equity', cash: false, share: 0.1, ...over,
});
const ITEMS = [
  row({ security_id: 'coinbase:BTC', ticker: 'BTC', name: 'Bitcoin', type: 'cryptocurrency', quantity: 0.05, value: 5000,
    cost_basis: 3000, gain: 2000, gain_pct: 0.6667, account_id: 'cb-1', account_name: 'Coinbase', institution: 'Coinbase' }),
  row({ security_id: 's-aapl', ticker: 'AAPL', name: 'Apple', quantity: 10, value: 2000, cost_basis: 1500, gain: 500, gain_pct: 0.3333 }),
  row({ security_id: 's-msft', ticker: 'MSFT', name: 'Microsoft', quantity: 2, value: 800, cost_basis: 1000, gain: -200, gain_pct: -0.2 }),
  row({ security_id: 's-cash', ticker: 'USD', name: 'U S Dollar', type: 'cash', cash: true, quantity: 300, value: 300, cost_basis: null, gain: null }),
  row({ security_id: 'coinbase:DOGE', ticker: 'DOGE', name: 'Dogecoin', type: 'cryptocurrency', quantity: 1000, value: 100,
    cost_basis: null, gain: null, account_id: 'cb-1', account_name: 'Coinbase', institution: 'Coinbase' }),
  row({ security_id: 's-a', ticker: 'A', name: 'Agilent', quantity: 1, value: 51, cost_basis: 40, gain: 11, gain_pct: 0.275 }),
  row({ security_id: 's-b', ticker: 'B', name: 'Barnes', quantity: 1, value: 50, cost_basis: 40, gain: 10, gain_pct: 0.25 }),
];
const HOLDINGS = {
  day: '2026-11-06', items: ITEMS, count: 7, value: 8301, cost_basis: 5580, value_with_cost: 7901, gain: 2321,
  gain_pct: 0.416, without_cost: 1, activity: [],
  accounts: [
    { id: 'cb-1', name: 'Coinbase', institution: 'Coinbase', value: 5100, count: 2, gain: 2000, gain_pct: 0.6667, without_cost: 1 },
    { id: 'rh-1', name: 'Individual', institution: 'Robinhood', value: 3201, count: 5, gain: 321, gain_pct: 0.1244, without_cost: 0 },
  ],
};
const AAPL = {
  security: { id: 's-aapl', name: 'Apple', ticker: 'AAPL', type: 'equity' }, held: true, cash: false,
  day: '2026-11-06', quantity: 10, price: 200, price_as_of: '2026-11-06', value: 2000, cost_basis: 1500,
  complete_cost: true, avg_cost: 150, gain: 500, gain_pct: 0.3333, share: 0.2409,
  positions: [{ account_id: 'rh-1', account_name: 'Individual', institution: 'Robinhood', source: 'plaid', quantity: 10 }],
  activity: [
    { id: 't3', date: '2026-02-12', label: 'Dividend', quantity: null, price: null, amount: -2.6, account_name: 'Individual' },
    { id: 't2', date: '2025-10-01', label: 'Sold', quantity: -1, price: 210, amount: -210, account_name: 'Individual' },
    { id: 't1', date: '2025-01-28', label: 'Bought', quantity: 5, price: 150, amount: 750, account_name: 'Individual' },
  ],
  reach: [{ institution: 'Robinhood', since: '2024-11-06' }],
  history: [],
};
const DOGE = {
  security: { id: 'coinbase:DOGE', name: 'Dogecoin', ticker: 'DOGE', type: 'cryptocurrency' }, held: true, cash: false,
  day: '2026-11-06', quantity: 1000, price: 0.1, value: 100, cost_basis: null, complete_cost: false, avg_cost: null,
  gain: null, gain_pct: null, share: 0.012,
  positions: [{ account_id: 'cb-1', account_name: 'Coinbase', institution: 'Coinbase', source: 'coinbase', quantity: 1000 }],
  activity: [], reach: [], history: [],
};

const answer = () => money.get.mockImplementation((path) => Promise.resolve(
  path === '/overview' ? OVERVIEW : path === '/cards' ? { items: [] } : path === '/holdings' ? HOLDINGS
    : path === '/holdings/s-aapl' ? AAPL : path === `/holdings/${encodeURIComponent('coinbase:DOGE')}` ? DOGE : {}));

const sheet = () => document.querySelector('.sheet');

beforeEach(() => { vi.clearAllMocks(); resetArrangements(); resetFolds(); answer(); });

async function overview() {
  render(<MemoryRouter><Overview status={{ logins: [] }} /></MemoryRouter>);
  return (await screen.findByRole('heading', { name: 'Investments' })).closest('section');
}

describe('the Investments card', () => {
  it('shows the five largest, and a gain that leaves out cash and missing costs', async () => {
    const card = await overview();
    expect(within(card).getAllByRole('button', { name: /see what you paid/ })).toHaveLength(5);
    expect(within(card).getByText('$2,321 above what you paid')).toBeTruthy();
    expect(within(card).getByText(/leaving out 1 without a cost and cash/)).toBeTruthy();
    expect(within(card).getByText('Read-only: nothing here can buy or sell.')).toBeTruthy();
  });

  it('See all opens every holding, grouped by account with each total and gain', async () => {
    const card = await overview();
    fireEvent.click(within(card).getByRole('button', { name: 'See all 7' }));
    const all = sheet();
    expect(within(all).getAllByRole('button', { name: /see what you paid/ })).toHaveLength(7);
    const rh = within(all).getByRole('heading', { name: /Individual/ }).closest('section');
    expect(within(rh).getAllByRole('button', { name: /see what you paid/ })).toHaveLength(5);
    expect(within(rh).getByText('$3,201')).toBeTruthy();
    expect(within(rh).getByText('Up $321 (+12.4%)')).toBeTruthy();
    // Gains and losses in words and signs, not color alone.
    expect(within(rh).getByText('Down $200 (−20%)')).toBeTruthy();
    expect(within(rh).getByText('Cash')).toBeTruthy();
    const cb = within(all).getByRole('heading', { name: 'Coinbase' }).closest('section');
    expect(within(cb).getByText('Cost not shared by Coinbase')).toBeTruthy();
    expect(within(all).getByText('Read-only: nothing here can buy or sell.')).toBeTruthy();
  });
});

describe('one holding', () => {
  it('shows its cost, gain, share, account and activity newest first', async () => {
    const card = await overview();
    fireEvent.click(within(card).getByRole('button', { name: /^AAPL, \$2,000/ }));
    expect(money.get).toHaveBeenCalledWith('/holdings/s-aapl');
    const detail = sheet();
    await within(detail).findByText('What you paid');
    const sum = (term) => within(detail).getByText(term).closest('div').querySelector('dd').textContent;
    expect(sum('You hold')).toBe('10 shares');
    expect(sum('What you paid')).toBe('$1,500.00');
    expect(sum('Average cost a share')).toBe('$150.00');
    expect(sum('Up or down')).toBe('Up $500.00 (+33.3%)');
    expect(sum('Share of your investments')).toBe('24.1%');
    expect(sum('Held in')).toBe('Individual (Robinhood)');
    const activity = within(within(detail).getByRole('list', { name: /AAPL activity, newest first/ })).getAllByRole('listitem');
    expect(activity.map((li) => li.querySelector('.money-row-name').textContent)).toEqual([
      'Dividend', 'Sold 1 share at $210.00', 'Bought 5 shares at $150.00']);
    expect(within(activity[2]).getByText('Tue Jan 28, 2025')).toBeTruthy();
    expect(within(detail).getByText(/Robinhood shares only its last two years of activity, back to Wed Nov 6, 2024/)).toBeTruthy();
  });

  it('says a missing cost plainly instead of $0', async () => {
    const card = await overview();
    fireEvent.click(within(card).getByRole('button', { name: 'See all 7' }));
    fireEvent.click(within(sheet()).getByRole('button', { name: /^DOGE/ }));
    const detail = sheet();
    expect(await within(detail).findByText('Cost not shared by Coinbase, so there’s no gain to show.')).toBeTruthy();
    expect(within(detail).getByText('What you paid').closest('div').querySelector('dd').textContent).toBe('Cost not shared by Coinbase');
    expect(within(detail).queryByText('$0.00')).toBeNull();
    expect(within(detail).queryByText(/Average cost/)).toBeNull();
    // Opened from the list, so the list is one tap back.
    fireEvent.click(within(detail).getByRole('button', { name: 'All investments' }));
    expect(within(sheet()).getAllByRole('button', { name: /see what you paid/ })).toHaveLength(7);
  });
});

describe('the words', () => {
  it('signs gains and prices small coins', () => {
    expect(gainWords(500, 0.3333, { whole: true })).toBe('Up $500 (+33.3%)');
    expect(gainWords(-56.4, -0.045)).toBe('Down $56.40 (−4.5%)');
    expect(gainWords(null, null)).toBeNull();
    expect(signedPct(0)).toBe('+0%');
    expect(unitPrice(0.00001234)).toBe('$0.00001234');
    expect(unitPrice(150)).toBe('$150.00');
  });
});
