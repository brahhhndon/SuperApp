/**
 * Investments, version 2 (roadmap X12): allocation in words and dollars,
 * the day's change, the S&P 500 comparison (hidden without Finnhub's key),
 * gains and income, from GET /holdings/summary.
 */
import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import { resetArrangements } from '../../shared/arrange.js';
import Overview from './Overview.jsx';
import { Benchmark } from './Portfolio.jsx';
import { moveWords, sharePct } from './lib.js';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const OVERVIEW = {
  today: '2026-11-07', safe: { safe: 412, checking_total: 2100, per_day: 41, payday: { date: '2026-11-12' }, short: 0,
    low: { date: '2026-11-11', balance: 900 }, leaving_total: 1200, cushion: 488, leaving: [], checking: [], days: [] },
  coming: [], new: 0, settings: {}, month: { total: 0, usual: null, categories: [] }, pace: null,
  net_worth: { total: 0, history: [] }, accounts: [],
};
const row = (over) => ({ account_id: 'rh-1', account_name: 'Individual', institution: 'Robinhood', day: '2026-11-07',
  type: 'equity', cash: false, share: 0.1, cost_basis: 100, gain: 0, gain_pct: 0, ...over });
const HOLDINGS = {
  day: '2026-11-07', count: 6, value: 10000, cost_basis: 6900, value_with_cost: 9500, gain: 2600, gain_pct: 0.377,
  without_cost: 0, activity: [],
  items: [
    row({ security_id: 'coinbase:BTC', ticker: 'BTC', type: 'cryptocurrency', value: 5000, account_id: 'cb-1',
      account_name: 'Coinbase', institution: 'Coinbase' }),
    row({ security_id: 's-aapl', ticker: 'AAPL', value: 2000 }),
    row({ security_id: 'coinbase:USDC', ticker: 'USDC', type: 'cryptocurrency', value: 1500, account_id: 'cb-1',
      account_name: 'Coinbase', institution: 'Coinbase' }),
    row({ security_id: 's-voo', ticker: 'VOO', type: 'etf', value: 1000 }),
    row({ security_id: 's-cash', ticker: 'USD', type: 'cash', cash: true, value: 500, cost_basis: null, gain: null }),
    row({ security_id: 's-a', ticker: 'A', value: 0.01 }),
  ],
  accounts: [
    { id: 'cb-1', name: 'Coinbase', institution: 'Coinbase', value: 6500, count: 2, gain: 2000, without_cost: 0 },
    { id: 'rh-1', name: 'Individual', institution: 'Robinhood', value: 3500, count: 1, gain: 600, without_cost: 0 },
  ],
};
const POINTS = [
  { day: '2026-11-03', portfolio: 100, spy: 100 },
  { day: '2026-11-04', portfolio: 102, spy: 100.5 },
  { day: '2026-11-05', portfolio: 104, spy: 101 },
  { day: '2026-11-06', portfolio: 105, spy: 102 },
];
const SUMMARY = {
  day: '2026-11-07', quotes: true,
  allocation: {
    value: 10000,
    by_type: [
      { id: 'crypto', label: 'Crypto', value: 5000, share: 0.5, count: 1 },
      { id: 'stock', label: 'Stocks', value: 2000, share: 0.2, count: 1 },
      { id: 'cash', label: 'Cash', value: 2000, share: 0.2, count: 2 },
      { id: 'etf', label: 'ETFs', value: 1000, share: 0.1, count: 1 },
    ],
    by_account: [
      { id: 'cb-1', name: 'Coinbase', institution: 'Coinbase', value: 6500, share: 0.65 },
      { id: 'rh-1', name: 'Individual', institution: 'Robinhood', value: 3500, share: 0.35 },
    ],
    split: [
      { id: 'market', label: 'Stocks and funds', value: 3000, share: 0.3 },
      { id: 'crypto', label: 'Crypto', value: 5000, share: 0.5 },
      { id: 'cash', label: 'Cash', value: 2000, share: 0.2 },
    ],
    largest: { security_id: 'coinbase:BTC', ticker: 'BTC', name: 'Bitcoin', value: 5000, share: 0.5 },
  },
  day_change: {
    change: 240, pct: 0.0355, covered: 2, of: 3, quote_day: '2026-11-06', reading_since: '2026-11-06',
    items: [
      { security_id: 'coinbase:BTC', account_id: 'cb-1', ticker: 'BTC', name: 'Bitcoin', value: 5000, change: 200, pct: 0.0417, source: 'reading' },
      { security_id: 's-aapl', account_id: 'rh-1', ticker: 'AAPL', name: 'Apple', value: 2000, change: -40, pct: -0.0196, source: 'quote' },
    ],
  },
  unrealized: { gain: 2600, gain_pct: 0.377, cost_basis: 6900, value_with_cost: 9500, without_cost: 0 },
  realized: {
    since: '2025-03-01', year: 2026,
    this_year: { gain: 600, sales: 2, known: 1, unknown: 1, unknown_proceeds: 450 },
    all: { gain: 600, sales: 2, known: 1, unknown: 1, unknown_proceeds: 450 },
    sales: [
      { id: 'x2', date: '2026-04-01', ticker: 'AAPL', name: 'Apple', account_name: 'Individual', quantity: 4,
        proceeds: 1000, cost: 400, gain: 600, method: 'fifo' },
      { id: 'x1', date: '2026-01-10', ticker: 'MSFT', name: 'Microsoft', account_name: 'Individual', quantity: 3,
        proceeds: 450, cost: null, gain: null, method: null },
    ],
  },
  income: {
    months: Array.from({ length: 12 }, (_, i) => {
      const m = i === 0 ? '2025-12' : `2026-${String(i).padStart(2, '0')}`;
      const total = m === '2026-02' ? 12.6 : m === '2026-11' ? 5 : 0;
      return { month: m, dividends: m === '2026-02' ? 12.6 : 0, rewards: m === '2026-11' ? 5 : 0, total };
    }),
    dividends: 12.6, rewards: 5, total: 17.6, unpriced: 0,
  },
  benchmark: { symbol: 'SPY', name: 'S&P 500', since: '2026-11-03', ready: true, points: POINTS },
};

let summary = SUMMARY;
const answer = () => money.get.mockImplementation((path) => Promise.resolve(
  path === '/overview' ? OVERVIEW : path === '/cards' ? { items: [] } : path === '/holdings' ? HOLDINGS
    : path === '/holdings/summary' ? summary : {}));

beforeEach(() => { vi.clearAllMocks(); resetArrangements(); resetFolds(); summary = SUMMARY; answer(); });

async function allInvestments() {
  render(<MemoryRouter><Overview status={{ logins: [] }} /></MemoryRouter>);
  const card = (await screen.findByRole('heading', { name: 'Investments' })).closest('section');
  fireEvent.click(within(card).getByRole('button', { name: 'See all 6' }));
  return { card, sheet: document.querySelector('.sheet') };
}

describe('words for a move', () => {
  it('says up, down or no change with a sign', () => {
    expect(moveWords(240, 0.0355)).toBe('Up $240 (+3.6%)');
    expect(moveWords(-12, -0.004)).toBe('Down $12 (−0.4%)');
    expect(moveWords(0.2, 0)).toBe('No change');
    expect(sharePct(0.125)).toBe('12.5%');
  });
});

describe('the Investments card', () => {
  it('says the day change in words and signs', async () => {
    render(<MemoryRouter><Overview status={{ logins: [] }} /></MemoryRouter>);
    const card = (await screen.findByRole('heading', { name: 'Investments' })).closest('section');
    expect(money.get).toHaveBeenCalledWith('/holdings/summary');
    expect(card.querySelector('.money-day-change').textContent).toBe('Day change: Up $240 (+3.6%)');
  });

  it('stays as it was when the summary is not there', async () => {
    summary = null;
    answer();
    render(<MemoryRouter><Overview status={{ logins: [] }} /></MemoryRouter>);
    const card = (await screen.findByRole('heading', { name: 'Investments' })).closest('section');
    expect(card.querySelector('.money-day-change')).toBeNull();
    expect(within(card).getByText('$2,600 above what you paid')).toBeTruthy();
  });
});

describe('the Investments sheet', () => {
  it('shows allocation with words, dollars and shares, a stablecoin as cash', async () => {
    const { sheet } = await allInvestments();
    const byType = within(sheet).getByRole('list', { name: 'By type' });
    const rows = within(byType).getAllByRole('listitem').map((li) => li.textContent);
    expect(rows).toEqual(['Crypto$5,000 · 50%', 'Stocks$2,000 · 20%', 'Cash$2,000 · 20%', 'ETFs$1,000 · 10%']);
    const byAccount = within(sheet).getByRole('list', { name: 'By account' });
    expect(within(byAccount).getAllByRole('listitem')[0].textContent).toBe('Coinbase$6,500 · 65%');
    expect(within(sheet).getByText(/Stocks and funds \$3,000 \(30%\)/)).toBeTruthy();
    expect(within(sheet).getByText('Largest holding: BTC, 50% of everything.')).toBeTruthy();
    expect(within(sheet).getByText(/Stablecoins \(USDC, USDT, DAI\) count as cash/)).toBeTruthy();
  });

  it('draws the S&P 500 comparison with both lines named', async () => {
    const { sheet } = await allInvestments();
    const chart = within(sheet).getByRole('img', { name: /Your investments against the S&P 500 over 4 days/ });
    expect(chart.querySelector('.money-bench-ours')).toBeTruthy();
    expect(chart.querySelector('.money-bench-spy')).toBeTruthy();
    const key = sheet.querySelector('.money-legend').textContent;
    expect(key).toContain('You +5%');
    expect(key).toContain('S&P 500 (SPY) +2%');
    expect(within(sheet).getByText(/Ahead of the S&P 500 by 3 points/)).toBeTruthy();
  });

  it('hides the comparison without a Finnhub key', async () => {
    summary = { ...SUMMARY, benchmark: null, quotes: false };
    answer();
    const { sheet } = await allInvestments();
    expect(within(sheet).getByRole('list', { name: 'By type' })).toBeTruthy();
    expect(within(sheet).queryByRole('button', { name: /Against the S&P 500/ })).toBeNull();
    expect(within(sheet).queryByRole('img', { name: /S&P 500/ })).toBeNull();
  });

  it('says when the line has only just started', async () => {
    summary = { ...SUMMARY, benchmark: { ...SUMMARY.benchmark, ready: false, points: POINTS.slice(0, 1) } };
    answer();
    const { sheet } = await allInvestments();
    expect(within(sheet).getByText(/The S&P 500 line started Tue Nov 3/)).toBeTruthy();
  });

  it('opens gains with realized, unrealized and a sale whose cost is unknown', async () => {
    const { sheet } = await allInvestments();
    fireEvent.click(within(sheet).getByRole('button', { name: /^Gains/ }));
    const dd = (term) => within(sheet).getByText(term).closest('div').querySelector('dd').textContent;
    expect(dd('Realized in 2026')).toContain('Up $600');
    expect(dd('Realized in 2026')).toContain('1 of 2 sales with no known cost ($450 sold)');
    const sales = within(within(sheet).getByRole('list', { name: 'Sales, newest first' })).getAllByRole('listitem');
    expect(sales[0].textContent).toContain('Sold 4 AAPL');
    expect(sales[1].textContent).toContain('Cost unknown');
  });

  it('opens dividends and rewards by month with their values', async () => {
    const { sheet } = await allInvestments();
    fireEvent.click(within(sheet).getByRole('button', { name: /^Dividends and rewards/ }));
    const months = within(within(sheet).getByRole('list', { name: /by month, newest first/ })).getAllByRole('listitem');
    expect(months).toHaveLength(12);
    expect(months[0].textContent).toBe('Nov 2026$5.00');
    expect(months[9].textContent).toBe('Feb 2026$12.60');
    expect(months[1].textContent).toBe('Oct 2026None');
    expect(within(sheet).getByText(/\$12\.60 in dividends and \$5\.00 in Coinbase rewards/)).toBeTruthy();
    // What is counted here and what is the staking ledger's, as portfolio.py and staking.py split them.
    expect(within(sheet).getByText(/Coinbase rewards here are its one-off ones \(Learn and earn, referrals\)\. Staking rewards and USDC interest are in Staking and rewards/)).toBeTruthy();
  });

  it('lists each holding’s move, biggest first, in words', async () => {
    const { sheet } = await allInvestments();
    fireEvent.click(within(sheet).getByRole('button', { name: /^Day change/ }));
    const moves = within(within(sheet).getByRole('list', { name: /Day change by holding/ })).getAllByRole('listitem');
    expect(moves.map((m) => m.querySelector('.money-row-name').textContent)).toEqual(['BTC', 'AAPL']);
    expect(moves[1].textContent).toContain('Down $40 (−2%)');
    expect(within(sheet).getByText(/Stocks and funds: Fri Nov 6’s close/)).toBeTruthy();
  });
});

describe('the comparison on its own', () => {
  it('rebases both lines to 100 at a shorter range’s first day', () => {
    const long = Array.from({ length: 60 }, (_, i) => {
      const d = new Date(2026, 8, 8 + i);
      const day = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
      return { day, portfolio: 100 + i, spy: 100 + i / 2 };
    });
    render(<div className="section-money"><Benchmark benchmark={{ since: long[0].day, ready: true, points: long }} /></div>);
    fireEvent.click(screen.getByRole('button', { name: '1M' }));
    const key = document.querySelector('.money-legend').textContent;
    // From day 29 (129, 114.5) to day 59 (159, 129.5).
    expect(key).toContain(`You ${'+'}${(((159 / 129) - 1) * 100).toLocaleString('en-US', { maximumFractionDigits: 1 })}%`);
    expect(key).toContain(`+${(((129.5 / 114.5) - 1) * 100).toLocaleString('en-US', { maximumFractionDigits: 1 })}%`);
  });
});
