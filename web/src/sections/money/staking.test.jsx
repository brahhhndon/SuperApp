/**
 * Staking and rewards (roadmap X13): Coinbase's rewards per coin, year and
 * month, folded in the Investments sheet, with the 1099-DA line.
 */
import { fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import Staking from './Staking.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const LEDGER = {
  today: '2026-11-07', usd: 1234.5, value_now: 1500.25, without_price: 1, unpriced: 0, count: 14, since: '2024-03-08',
  coins: [
    { code: 'ETH', name: 'Ethereum', also: ['ETH2'], kinds: ['Staking'], units: 0.5, usd: 1200, count: 10,
      first: '2024-03-08', last: '2026-11-03', price: 3000, value_now: 1500, held: 16.4, yield: 0.0172 },
    { code: 'USDC', name: 'USD Coin', also: [], kinds: ['Interest'], units: 0.25, usd: 0.25, count: 3,
      first: '2024-05-01', last: '2025-12-18', price: 1, value_now: 0.25, held: 8, yield: null },
    { code: 'VARA', name: 'Vara', also: [], kinds: ['Earn'], units: 23.5, usd: 34.25, count: 1,
      first: '2024-06-01', last: '2024-06-01', price: null, value_now: null, held: 0, yield: null },
  ],
  years: [
    { key: '2026', usd: 400, count: 5, coins: [{ code: 'ETH', units: 0.15, usd: 400 }] },
    { key: '2024', usd: 834.5, count: 9, coins: [{ code: 'ETH', units: 0.35, usd: 800 }, { code: 'VARA', units: 23.5, usd: 34.25 }] },
  ],
  months: [
    { key: '2026-11', usd: 100, count: 1, coins: [{ code: 'ETH', units: 0.04, usd: 100 }] },
    { key: '2026-10', usd: 300, count: 4, coins: [{ code: 'ETH', units: 0.11, usd: 300 }] },
    { key: '2024-06', usd: 834.5, count: 9, coins: [{ code: 'ETH', units: 0.35, usd: 800 }, { code: 'VARA', units: 23.5, usd: 34.25 }] },
  ],
};

describe('Staking and rewards', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    money.get.mockImplementation((path) => Promise.resolve(path === '/staking' ? LEDGER : null));
  });

  it('draws nothing when there are no rewards', async () => {
    money.get.mockImplementation(() => Promise.resolve({ ...LEDGER, coins: [] }));
    const { container } = render(<Staking />);
    await Promise.resolve();
    expect(container.textContent).toBe('');
  });

  it('starts folded to what was received and what it is worth now', async () => {
    render(<Staking />);
    const toggle = await screen.findByRole('button', { name: /Staking and rewards/ });
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    expect(screen.getByText('$1,235 received since 2024, worth $1,500 now')).toBeTruthy();
  });

  it('opens to each coin, then a year by coin and by month, with the 1099-DA line', async () => {
    render(<Staking />);
    fireEvent.click(await screen.findByRole('button', { name: /Staking and rewards/ }));
    const coins = screen.getByRole('list', { name: 'Rewards by coin' });
    const rows = within(coins).getAllByRole('listitem');
    expect(rows[0].textContent).toContain('ETH · with ETH2');
    expect(rows[0].textContent).toContain('Staking · 0.5 ETH · 10 rewards · about 1.7% a year on the 16.4 ETH held');
    expect(rows[0].textContent).toContain('$1,200.00 then');
    expect(rows[0].textContent).toContain('$1,500.00 now');
    expect(rows[2].textContent).toContain('No price now');

    // The newest year is chosen first; its coins, then its months, newest first.
    const years = screen.getByRole('group', { name: 'Year' });
    expect(within(years).getByRole('button', { name: '2026' }).getAttribute('aria-pressed')).toBe('true');
    expect(within(screen.getByRole('list', { name: '2026 by month, newest first' })).getAllByRole('listitem')
      .map((li) => li.textContent.match(/^[A-Z][a-z]+ \d{4}/)[0])).toEqual(['November 2026', 'October 2026']);

    fireEvent.click(within(years).getByRole('button', { name: '2024' }));
    expect(screen.getByText(/2024: \$834\.50 received, 9 rewards/)).toBeTruthy();
    const byCoin = within(screen.getByRole('list', { name: '2024 by coin' })).getAllByRole('listitem');
    expect(byCoin[1].textContent).toContain('23.5 VARA');

    expect(screen.getByText(/Form 1099-DA doesn’t report staking rewards/)).toBeTruthy();
    expect(screen.getByText(/1 coin has no price now/)).toBeTruthy();
    expect(screen.getByText(/Not tax advice/)).toBeTruthy();
  });

  it('says when Coinbase sends a type it does not list, even with nothing counted', async () => {
    money.get.mockImplementation(() => Promise.resolve({
      ...LEDGER, coins: [], rewards_moved: true,
      unknown_types: [{ type: 'staking_rewards', count: 3, counted: true }, { type: 'mystery_credit', count: 1, counted: false }],
    }));
    render(<Staking />);
    const note = await screen.findByRole('note');
    expect(note.textContent).toMatch(/may have renamed them/);
    expect(note.textContent).toMatch(/Counted here by their names, which Coinbase doesn’t list: “staking_rewards” \(3\)/);
    expect(note.textContent).toMatch(/Not counted, types Coinbase doesn’t list: “mystery_credit” \(1\)/);
  });

  it('shows the note above the closed fold when there are rewards too', async () => {
    money.get.mockImplementation(() => Promise.resolve({ ...LEDGER, unknown_types: [{ type: 'mystery_credit', count: 2, counted: false }] }));
    render(<Staking />);
    expect((await screen.findByRole('note')).textContent).toMatch(/mystery_credit/);
    expect(screen.getByRole('button', { name: /Staking and rewards/ }).getAttribute('aria-expanded')).toBe('false');
  });
});
