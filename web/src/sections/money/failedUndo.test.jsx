/**
 * A failed Undo, review Nov 20 2026 (M5): in a shop's sheet and in Recurring it says why and
 * keeps its Undo to try again; and a failed action in Recurring says so in place instead of
 * swapping the whole tab for an error page.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetArrangements } from '../../shared/arrange.js';
import { resetFolds } from '../../shared/folds.js';
import Recurring from './Recurring.jsx';
import ShopSheet from './ShopSheet.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const stream = (over) => ({
  id: 1, name: 'Greenpoint Wine & Liquor', kind: 'subscription', status: 'established', answer: '',
  cadence: 'semimonthly', last_amount: 72.93, average: 72.93, variable: 0, next_date: '2099-01-15',
  last_date: '2098-12-31', count: 3, account_name: 'Sapphire', previous_amount: null, ...over,
});

beforeEach(() => {
  vi.clearAllMocks();
  resetArrangements();
  resetFolds();
});

describe('Recurring', () => {
  beforeEach(() => {
    money.get.mockImplementation((path) => Promise.resolve(path === '/recurring'
      ? { items: [stream()], subscriptions_monthly: 0, subscriptions_count: 0, bills_monthly: 0 }
      : { month: null, findings: [] }));
  });

  it('keeps the Undo when it fails, and says why without hiding the cards', async () => {
    money.patch.mockResolvedValueOnce({ ok: true }).mockRejectedValueOnce(new Error('Offline'))
      .mockResolvedValue({ ok: true });
    render(<Recurring />);
    const row = (await screen.findByText('Greenpoint Wine & Liquor')).closest('li');
    fireEvent.click(within(row).getByRole('button', { name: 'Not a subscription' }));
    const said = await screen.findByText('Greenpoint Wine & Liquor: not a subscription');
    fireEvent.click(within(said).getByRole('button', { name: 'Undo' }));
    expect(await screen.findByText('Offline')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull();
    expect(screen.getByText('Greenpoint Wine & Liquor')).toBeTruthy();
    // Tried again, it works.
    fireEvent.click(within(screen.getByText('Greenpoint Wine & Liquor: not a subscription')).getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.patch).toHaveBeenLastCalledWith('/recurring/1', { answer: '' }));
    await waitFor(() => expect(screen.queryByText('Greenpoint Wine & Liquor: not a subscription')).toBeNull());
  });

  it('a failed answer says so in place', async () => {
    money.patch.mockRejectedValue(new Error('Could not reach the server'));
    render(<Recurring />);
    const row = (await screen.findByText('Greenpoint Wine & Liquor')).closest('li');
    fireEvent.click(within(row).getByRole('button', { name: 'Not a subscription' }));
    expect(await screen.findByText('Could not reach the server')).toBeTruthy();
    expect(screen.getByText('Greenpoint Wine & Liquor')).toBeTruthy();
  });

  it('a failed first read still offers Try again', async () => {
    money.get.mockRejectedValue(new Error('Offline'));
    render(<Recurring />);
    expect(await screen.findByRole('button', { name: 'Try again' })).toBeTruthy();
  });
});

describe('a shop’s sheet', () => {
  const SHOP = {
    key: 'e:bb', name: 'Blue Bottle', bank_name: null, name_id: null, merged: [], month: '2026-11', total: 120, count: 12,
    first: '2026-01-04', new: 0, rule: null, tags: [],
    history: Array.from({ length: 12 }, (_, i) => ({ month: `2026-${String(i + 1).padStart(2, '0')}`, spent: 10 })),
    streams: [{ id: 7, name: 'Blue Bottle', cadence: 'monthly', kind: 'subscription', answer: '', status: 'established',
      average: 18, last_amount: 18, variable: 0, next_date: '2026-12-01', source: 'found', together: 0 }],
    purchases: [{ id: 'p1', date: '2026-11-02', amount: 5, category_name: 'Coffee', account_name: 'Amex' }],
  };

  it('keeps the Undo when it fails', async () => {
    money.get.mockImplementation((path) => Promise.resolve(path === '/shops/e%3Abb' ? SHOP : { items: [] }));
    money.patch.mockResolvedValueOnce({ ok: true }).mockRejectedValueOnce(new Error('Offline'));
    render(<MemoryRouter><ShopSheet shop={{ key: 'e:bb', name: 'Blue Bottle' }} month="2026-11" onClose={() => {}} /></MemoryRouter>);
    const sheet = await screen.findByRole('dialog', { name: 'Blue Bottle' });
    fireEvent.click(await within(sheet).findByRole('button', { name: 'Every month, $18.00, A subscription' }));
    fireEvent.click(within(sheet).getByRole('button', { name: 'Not recurring' }));
    fireEvent.click(await within(sheet).findByRole('button', { name: 'Undo' }));
    expect(await within(sheet).findByText('Offline')).toBeTruthy();
    expect(within(sheet).getByRole('button', { name: 'Undo' })).toBeTruthy();
  });
});
