/**
 * Tax lots and a tax year (roadmap N21, L3; TaxYear.jsx): a holding's lots
 * with their term and where they came from, and one year's sales, income and
 * a Form 8949-style CSV, every figure an estimate.
 */
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import { setViewer } from '../../shared/viewer.js';
import TaxYear, { TaxLots } from './TaxYear.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const HER = { person: 'partner', known: true, ownerName: 'Robin', sections: ['today', 'money'] };
const HIM = { person: 'owner', known: true, ownerName: 'Robin', sections: ['today', 'money', 'career'] };
const SEC = { ticker: 'AAPL', name: 'Apple', type: 'equity' };
const SOURCES = {
  broker: 'From the brokerage', assumed: 'Assumed: first in, first out from the activity kept',
  aggregate: 'The brokerage gave only a total cost', none: 'No cost from the brokerage',
};
const LOTS = {
  sources: SOURCES, note: 'Estimates for your own records, not tax advice.',
  positions: [
    { account_id: 'rh-1', account_name: 'Individual', source: 'assumed', gap: '', lots: [
      { acquired: '2026-01-15', quantity: 5, cost_basis: 1000, value: 850, gain: -150, term: 'short',
        long_term_on: '2027-01-16', days_to_long: 63, assumed: true },
      { acquired: '2024-03-20', quantity: 1, cost_basis: 100, value: 170, gain: 70, term: 'long',
        long_term_on: '2025-03-21', days_to_long: 0, assumed: true },
    ] },
    { account_id: 'sw-1', account_name: 'Brokerage', source: 'aggregate', gap: 'Only a total cost: no dates, so no term.',
      lots: [{ acquired: null, quantity: 4, cost_basis: 1200, value: 2000, gain: 800, term: null, days_to_long: null }] },
  ],
};
const sum = (over) => ({ count: 0, known: 0, unknown: 0, proceeds: 0, cost_basis: null, gain: null, ...over });
const YEAR = {
  year: 2026, years: [2026, 2025], since: '2024-11-14', note: 'Estimates for your own records, not tax advice.',
  short: sum({ count: 1, known: 1, proceeds: 750, cost_basis: 1000, gain: -250 }),
  long: sum({ count: 1, known: 1, proceeds: 1500, cost_basis: 1000, gain: 500 }),
  unknown_term: sum(), all: sum({ count: 2, known: 2, proceeds: 2250, gain: 250 }),
  wash_sales: 1, crypto_sales: 0,
  sales: [
    { id: 'a3:short', description: '5 sh. AAPL', date_acquired: '2026-01-15', date_sold: '2026-03-01', term: 'short',
      proceeds: 750, cost_basis: 1000, gain: -250, method: 'fifo', account_name: 'Individual',
      wash_sale: [{ date: '2026-03-20', quantity: 5, account_name: 'Individual' }] },
    { id: 'a3:long', description: '10 sh. AAPL', date_acquired: '2025-01-02', date_sold: '2026-03-01', term: 'long',
      proceeds: 1500, cost_basis: 1000, gain: 500, method: 'fifo', account_name: 'Individual', wash_sale: [] },
  ],
  income: { dividends: 12.5, qualified: 3, interest: 4.25, cap_gain_short: 0, cap_gain_long: 0, staking: 30,
    crypto_interest: 1.5, rewards: 0, unpriced: 0, total: 51.25 },
};

let clicked;
beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  localStorage.clear();
  clicked = [];
  money.get.mockImplementation((path) => Promise.resolve(
    path === '/taxes' ? YEAR : path === '/taxes/8949' ? { filename: 'money-8949-estimate-2026.csv', csv: 'Part\r\n', count: 2 } : null));
  globalThis.URL.createObjectURL = vi.fn(() => 'blob:x');
  globalThis.URL.revokeObjectURL = vi.fn();
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function click() { clicked.push(this.download); });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); setViewer(HIM); });

describe('what a tax year leaves out or may have in the wrong year (review, Dec 24)', () => {
  it('says so, and says nothing when there is nothing', async () => {
    const [short] = YEAR.sales;
    money.get.mockResolvedValue({ ...YEAR, left_out: { sales: 1, income: 2 }, next_january: 1,
      sales: [{ ...short, maybe_year_before: true }] });
    render(<TaxYear />);
    fireEvent.click(await screen.findByRole('button', { name: /Tax year 2026/ }));
    expect(screen.getByText('Left out: 1 sale and 2 income entries in retirement or other tax-advantaged accounts.')).toBeTruthy();
    expect(screen.getByText(/1 sale posted in the first days of January 2027/)).toBeTruthy();
    expect(screen.getByText(/If you sold it in December, it belongs to the year before/)).toBeTruthy();
    cleanup();
    money.get.mockResolvedValue({ ...YEAR, left_out: { sales: 0, income: 0 }, next_january: 0 });
    render(<TaxYear />);
    await screen.findByRole('button', { name: /Tax year 2026/ });
    expect(screen.queryByText(/Left out|first days of January|sold it in December/)).toBeNull();
  });
});

describe('tax lots', () => {
  it('lists each lot with its term, days until long-term, and where it came from', () => {
    render(<TaxLots lots={LOTS} security={SEC} />);
    fireEvent.click(screen.getByRole('button', { name: /Tax lots/ }));
    const mine = screen.getByRole('list', { name: 'AAPL lots in Individual, oldest first' });
    const rows = within(mine).getAllByRole('listitem');
    expect(rows[0].textContent).toContain('Bought Thu Jan 15, 2026 · Short-term, long-term in 63 days (Sat Jan 16, 2027)');
    expect(rows[0].textContent).toContain('$1,000.00 cost');
    expect(rows[0].textContent).toContain('Down $150.00');
    expect(rows[1].textContent).toContain('Long-term');
    expect(screen.getByText(/Assumed: first in, first out from the activity kept/)).toBeTruthy();
    expect(screen.getByText(/The brokerage gave only a total cost\. Only a total cost: no dates, so no term\./)).toBeTruthy();
    expect(screen.getByText(/Term unknown/)).toBeTruthy();
  });

  it('says shares moved in from another account have no known date bought (review, Nov 15)', () => {
    const moved = { sources: SOURCES, note: '', positions: [{ account_id: 'rh-1', account_name: 'Individual', source: 'assumed',
      gap: '5 moved in from another account: the date first bought is unknown, so no term.',
      lots: [{ acquired: null, moved_in: '2026-06-01', quantity: 5, cost_basis: null, value: 850, gain: null, term: null,
        days_to_long: null, assumed: true }] }] };
    render(<TaxLots lots={moved} security={SEC} />);
    fireEvent.click(screen.getByRole('button', { name: /Tax lots/ }));
    expect(screen.getByText(/Moved in Mon Jun 1, 2026, date bought unknown/)).toBeTruthy();
    expect(screen.getByText(/the date first bought is unknown, so no term/)).toBeTruthy();
  });

  it('draws nothing without lots', () => {
    const { container } = render(<TaxLots lots={{ positions: [] }} security={SEC} />);
    expect(container.textContent).toBe('');
  });
});

describe('tax year', () => {
  it('shows the year by term, the wash-sale warning, income, and the estimate note', async () => {
    render(<TaxYear />);
    const toggle = await screen.findByRole('button', { name: /Tax year 2026/ });
    fireEvent.click(toggle);
    expect(screen.getByText(/Estimates: check your 1099-B\./)).toBeTruthy();
    const sales = screen.getByRole('list', { name: 'Sales in 2026, newest first' });
    expect(within(sales).getByText(/Possible wash sale: bought again Fri Mar 20, 2026, within 30 days/)).toBeTruthy();
    expect(screen.getByText(/1 loss has a buy of the same security within 30 days/)).toBeTruthy();
    expect(screen.getByText('Coinbase staking rewards')).toBeTruthy();
    expect(screen.getByText('Dividends, marked qualified')).toBeTruthy();
    expect(screen.queryByText('Coinbase one-off rewards')).toBeNull();      // nothing that year
  });

  it('names each bank’s interest, to match its 1099-INT, and what brokerages paid', async () => {
    money.get.mockResolvedValue({ ...YEAR, income: { ...YEAR.income, interest: 419.25, total: 466.25,
      banks: [{ name: 'Coastal', interest: 412 }, { name: 'Harbor', interest: 3 }] } });
    render(<TaxYear />);
    fireEvent.click(await screen.findByRole('button', { name: /Tax year 2026/ }));
    expect(screen.getByText('Interest').nextSibling.textContent)
      .toBe('$419.25$412.00 from Coastal$3.00 from Harbor$4.25 from brokerages');
  });

  it('asks for another year and saves the CSV', async () => {
    render(<TaxYear />);
    fireEvent.click(await screen.findByRole('button', { name: /Tax year 2026/ }));
    fireEvent.click(screen.getByRole('button', { name: '2025' }));
    await waitFor(() => expect(money.get).toHaveBeenCalledWith('/taxes', { params: { year: 2025 } }));
    fireEvent.click(screen.getByRole('button', { name: 'Download Form 8949-style table (CSV)' }));
    expect(await screen.findByText('Saved 2 rows as money-8949-estimate-2026.csv')).toBeTruthy();
    expect(clicked).toEqual(['money-8949-estimate-2026.csv']);
  });

  it('is not asked for on the partner’s screen', async () => {
    setViewer(HER);
    const { container } = render(<TaxYear />);
    await Promise.resolve();
    expect(container.textContent).toBe('');
    expect(money.get).not.toHaveBeenCalled();
  });
});
