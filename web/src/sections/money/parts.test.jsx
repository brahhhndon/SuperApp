/**
 * Recurring's "Paid in parts" (2026-11-06): a share of the rent goes to a
 * person as two Venmo payments. A bill marked from one part is offered as the
 * whole, with Undo, and one counted whole says how many payments it takes.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import Recurring, { p2pLine, partsLine } from './Recurring.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const rent = (over) => ({
  id: 66, name: 'Jordan Lee', kind: 'bill', status: 'established', answer: 'yes', cadence: 'monthly',
  last_amount: 1100, average: 1100, variable: 0, next_date: '2099-01-01', last_date: '2098-12-01', count: 9,
  account_name: 'Personal Profile', previous_amount: null, together: 0, parts: 1, ...over,
});

let state;
beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  state = { items: [rent()], in_parts: [{ id: 66, name: 'Jordan Lee', cadence: 'monthly', kind: 'bill',
    parts: [1400, 1100], total: 2500 }] };
  money.get.mockImplementation((path) => Promise.resolve(path === '/recurring'
    ? { ...state, subscriptions_monthly: 0, subscriptions_count: 0, bills_monthly: state.items[0].average }
    : { month: null, findings: [] }));
  money.post.mockImplementation((path) => {
    if (path.endsWith('/together')) {
      state = { items: [rent({ together: 1, parts: 2, last_amount: 2500, average: 2500 })], in_parts: [] };
      return Promise.resolve({ ok: true, undo: { stream_id: 66, before: { together: 0 } } });
    }
    state = { items: [rent()], in_parts: [] };
    return Promise.resolve({ ok: true });
  });
});

describe('Paid in parts', () => {
  it('counts the parts as one payment, and Undo puts it back', async () => {
    render(<Recurring />);
    // A save, a re-read and a redraw: under a full parallel run that can take
    // past findBy's 1s (seen in pre-push, Nov 7).
    const card = await screen.findByRole('region', { name: /^Paid in parts/ }, { timeout: 5000 });
    expect(within(card).getByText('$1,400 + $1,100 go out together every month')).toBeTruthy();
    // The button as it is now, clicked until the save goes: under a full
    // parallel run the card can redraw between finding it and the tap, and a
    // tap on the old button does nothing (pre-push, Nov 7).
    await waitFor(() => {
      if (!money.post.mock.calls.length) {
        fireEvent.click(screen.getByRole('button', { name: 'Count as one $2,500 payment' }));
      }
      expect(money.post).toHaveBeenCalledWith('/recurring/66/together', {});
    }, { timeout: 5000 });
    expect(await screen.findByText('Jordan Lee: counted as one $2,500 payment', {}, { timeout: 5000 })).toBeTruthy();
    expect(money.post).toHaveBeenCalledWith('/recurring/66/together', {});
    const next = screen.getByRole('region', { name: /^Next up/ });
    expect(within(next).getByText(/in 2 payments/)).toBeTruthy();
    expect(within(next).getByText('$2,500.00')).toBeTruthy();
    expect(screen.queryByRole('region', { name: /^Paid in parts/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenLastCalledWith('/recurring/66/together/undo',
      { stream_id: 66, before: { together: 0 } }));
  }, 15000);

  it('words', () => {
    expect(partsLine({ parts: [1400, 1100], cadence: 'monthly' })).toBe('$1,400 + $1,100 go out together every month');
    expect(p2pLine({ payee: 'Venmo', app: 'Venmo', amount: 2500, cadence: 'monthly' })).toBe('Venmo · $2,500 every month');
    expect(p2pLine({ payee: 'Jordan Lee', app: 'Zelle', amount: 2000, cadence: 'monthly' }))
      .toBe('Jordan Lee · $2,000 every month by Zelle');
  });
});
