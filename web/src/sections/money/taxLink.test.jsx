/**
 * Ways to the tax year (usability review, Dec 27 2026): it sat only inside the
 * Investments sheet, which couldn't be opened with five or fewer holdings.
 */
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetArrangements } from '../../shared/arrange.js';
import { resetFolds } from '../../shared/folds.js';
import { setViewer } from '../../shared/viewer.js';
import Overview from './Overview.jsx';
import { TaxLink } from './TaxYear.jsx';
import { filingYear, yearOf } from './periods.js';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const HER = { person: 'partner', known: true, ownerName: 'Robin', sections: ['today', 'money'] };
const HIM = { person: 'owner', known: true, ownerName: 'Robin', sections: ['today', 'money', 'career'] };
const none = { count: 0, unknown: 0, proceeds: 0, gain: null };
const TAXES = (year) => ({
  year, years: [2027, 2026], since: null, note: 'Not tax advice.', short: none, long: none, unknown_term: none, all: none,
  wash_sales: 0, sales: [], income: { interest: 12, total: 12, unpriced: 0, banks: [{ name: 'Fabrikam', interest: 12 }] },
});
const HOLDING = { security_id: 's1', account_id: 'b1', account_name: 'Brokerage', institution: 'Northwind', ticker: 'AAA', name: 'Triple A',
  type: 'equity', quantity: 1, value: 10, cost_basis: 8, gain: 2, gain_pct: 0.25, share: 1 };
let today;
beforeEach(() => {
  vi.clearAllMocks();
  resetArrangements();
  resetFolds();
  money.get.mockImplementation((path, options) => Promise.resolve(
    path === '/taxes' ? TAXES(options?.params?.year || 2026)
      : path === '/holdings' ? { day: today, items: [HOLDING], count: 1, value: 10, gain: 2, without_cost: 0,
        accounts: [{ id: 'b1', name: 'Brokerage', institution: 'Northwind', value: 10, count: 1, gain: 2, without_cost: 0 }] }
        : path === '/overview' ? {
          today, coming: [], new: 0, settings: {}, month: { total: 0, usual: null, categories: [] }, pace: null, accounts: [],
          net_worth: { total: 0, history: [] }, safe: { connected: false, payday: { date: today } },
        } : path === '/cards' ? { items: [] } : null));
});
afterEach(() => { cleanup(); setViewer(HIM); });

const overview = async (day) => {
  today = day;
  render(<MemoryRouter><Overview status={{ logins: [] }} /></MemoryRouter>);
  return (await screen.findByRole('heading', { name: 'Investments' })).closest('section');
};

describe('Overview', () => {
  it('has a row for the year being filed, which opens it with nothing folded', async () => {
    await overview('2027-01-20');
    fireEvent.click(screen.getByRole('button', { name: /Tax year 2026/ }));
    const sheet = await screen.findByRole('dialog', { name: 'Taxes' });
    expect(await within(sheet).findByRole('heading', { name: 'Tax year 2026' })).toBeTruthy();
    expect(within(sheet).getByText(/Estimates: check your 1099-B/)).toBeTruthy();
    expect(within(sheet).getByText('$12.00 from Fabrikam')).toBeTruthy();
    fireEvent.click(within(sheet).getByRole('button', { name: '2027' }));
    expect(await within(sheet).findByRole('heading', { name: 'Tax year 2027' })).toBeTruthy();
  });

  it('has none after April 15', async () => {
    await overview('2027-04-16');
    expect(screen.queryByRole('button', { name: /Tax year/ })).toBeNull();
  });

  it('opens the Investments sheet, and the tax year in it, with one holding', async () => {
    const card = await overview('2027-06-01');
    fireEvent.click(within(card).getByRole('button', { name: 'Gains, allocation and tax year' }));
    const sheet = await screen.findByRole('dialog', { name: 'Investments' });
    expect(await within(sheet).findByRole('button', { name: /Tax year 2026/ })).toBeTruthy();
  });

  it('offers the partner no tax year', async () => {
    setViewer(HER);
    const card = await overview('2027-01-20');
    expect(screen.queryByRole('button', { name: /[Tt]ax year/ })).toBeNull();
    expect(within(card).getByRole('button', { name: 'Gains and allocation' })).toBeTruthy();
    expect(money.get).not.toHaveBeenCalledWith('/taxes', expect.anything());
  });
});

it('says why when the year can’t be read', async () => {
  money.get.mockRejectedValue(new Error('No connection'));
  render(<TaxLink year={2026} />);
  fireEvent.click(screen.getByRole('button', { name: /Tax year 2026/ }));
  await waitFor(() => expect(screen.getByRole('alert').textContent).toBe('No connection'));
  money.get.mockResolvedValue(TAXES(2026));
  fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
  expect(await screen.findByRole('heading', { name: 'Tax year 2026' })).toBeTruthy();
});

it('keeps the year on screen, and its buttons, when another can’t be read', async () => {
  render(<TaxLink year={2026} />);
  fireEvent.click(screen.getByRole('button', { name: /Tax year 2026/ }));
  await screen.findByRole('heading', { name: 'Tax year 2026' });
  money.get.mockRejectedValueOnce(new Error('No connection'));
  fireEvent.click(screen.getByRole('button', { name: '2027' }));
  expect((await screen.findByRole('alert')).textContent).toBe('No connection');
  expect(screen.getByRole('heading', { name: 'Tax year 2026' })).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: '2027' }));
  expect(await screen.findByRole('heading', { name: 'Tax year 2027' })).toBeTruthy();
  expect(screen.queryByRole('alert')).toBeNull();
});

it.each([
  ['2026-01..2026-12', '2027-01', 2026],
  ['2027-01..2027-03', '2027-03', 2027],     // the year so far, in March
  ['2026-01..2026-03', '2027-03', null],     // a quarter
  ['2026-02..2027-01', '2027-01', null],     // the last twelve months
  ['2026-10', '2026-12', null],
  ['2027-01', '2027-01', null],
])('Spending on %s in %s is the year %s', (period, now, year) => {
  expect(yearOf(period, now)).toBe(year);
});

it('the year being filed runs to April 15', () => {
  expect(['2027-01-01', '2027-04-15', '2027-04-16', '2027-12-31'].map(filingYear)).toEqual([2026, 2026, null, null]);
});
