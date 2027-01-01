/**
 * Left to spend this month (roadmap X9): the number, its per-day figure, and
 * the sheet that says the sum in words and lists each line.
 */
import { fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import LeftToSpend from './LeftToSpend.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const LEFT = (over = {}) => ({
  today: '2026-11-08', month: '2026-11', last_day: '2026-11-30', days_left: 23, ready: true,
  income: { received: 3450, expected: [{ date: '2026-11-20', name: 'Acme Payroll', amount: 3450, variable: false, private: false }],
    expected_total: 3450, total: 6900 },
  bills: [
    { date: '2026-11-09', name: 'Rent Co', amount: 2400, kind: 'bill', variable: false, private: false },
    { date: null, name: 'Private', amount: 30, count: 1, kind: null, variable: false, private: true },
  ],
  bills_total: 2430, spent: 456.99, spent_budgeted: 250, spent_flexible: 206.99,
  budgets: [{ id: 'groceries', name: 'Groceries', available: 400, spent: 250, coming: 0, kept: 150 }],
  kept: 150, left: 3863.01, partner_left_out: true,
  ...over,
});

const answer = (body) => money.get.mockImplementation((path) => Promise.resolve(path === '/left-to-spend' ? body : {}));

beforeEach(() => { vi.clearAllMocks(); });

describe('Left to spend', () => {
  it('shows what is left for the month, and no amount per day: that is Safe to spend’s', async () => {
    answer(LEFT());
    render(<LeftToSpend />);
    const card = await screen.findByRole('region', { name: 'Left to spend this month' }, { timeout: 5000 });
    expect(within(card).getByText('$3,863')).toBeTruthy();
    expect(within(card).getByText('Through Mon Nov 30')).toBeTruthy();
    expect(card.textContent).not.toMatch(/a day/);
    expect(card.textContent).toContain('budgets keep $150');
  });

  it('opens the sum in words, each line, and what is left out', async () => {
    answer(LEFT());
    render(<LeftToSpend />);
    fireEvent.click(await screen.findByRole('button', { name: 'How it’s worked out' }, { timeout: 5000 }));
    const sheet = await screen.findByRole('dialog', {}, { timeout: 5000 });
    expect(sheet.textContent).toContain('less the bills still to come, less what you’ve spent so far');
    expect(sheet.textContent).not.toMatch(/a day/);
    expect(sheet.textContent).toContain('Acme Payroll');
    expect(sheet.textContent).toContain('Rent Co');
    // A private shop's bills: one line, how many, never a date (review, Nov 8).
    expect(sheet.textContent).toContain('Private · 1 still to come, not named');
    expect(sheet.textContent).not.toContain('Invalid');
    expect(sheet.textContent).toContain('Kept for Groceries');
    expect(sheet.textContent).toContain('$400 budget, $250 spent');
    expect(sheet.textContent).toContain('Partner’s own accounts are left out');
    expect(sheet.textContent).toContain('A budget counts both people’s spending in its category');
  });

  it('says it went over in words, not by color alone', async () => {
    answer(LEFT({ left: -120.4 }));
    render(<LeftToSpend />);
    expect(await screen.findByText(/Over by \$120 for the month/, {}, { timeout: 5000 })).toBeTruthy();
    expect(screen.getByText('−$120')).toBeTruthy();
  });

  it('asks for a paycheck before it gives a number', async () => {
    answer(LEFT({ ready: false, left: -456.99 }));
    render(<LeftToSpend />);
    expect(await screen.findByText(/This needs a paycheck/, {}, { timeout: 5000 })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'How it’s worked out' })).toBeNull();
  });

  it('draws nothing when the sum is not there', async () => {
    money.get.mockRejectedValue(new Error('offline'));
    const { container } = render(<LeftToSpend />);
    await Promise.resolve();
    expect(container.textContent).toBe('');
  });
});
