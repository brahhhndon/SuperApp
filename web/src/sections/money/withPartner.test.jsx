/**
 * With the partner (roadmap N19, Nov 7): the rent share against what went, and
 * the shared purchases, halved when the owner turns that on.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import WithPartner from './WithPartner.jsx';
import { setPartnerName } from './lib.js';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

let split;
beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  split = false;
  money.get.mockImplementation(() => Promise.resolve({ month: '2026-11',
    owed: [{ id: 66, name: 'Jordan Lee', amount: 2500, paid: 1400, payments: 1, left: 1100, settled: false, next_date: '2026-12-01' }],
    shared: { total: 80, count: 1, split, half: split ? 40 : null } }));
  money.patch.mockImplementation((path, body) => { split = body.split_shared === 'on'; return Promise.resolve({}); });
});

afterEach(() => setPartnerName());

describe('With the partner', () => {
  it('says what’s left of the rent share, and halves the shared purchases when asked', async () => {
    render(<MemoryRouter><WithPartner month="2026-11" /></MemoryRouter>);
    const card = await screen.findByRole('region', { name: /^With Partner/ });
    expect(money.get).toHaveBeenCalledWith('/with-partner', { params: { month: '2026-11' } });
    expect(within(card).getByText(/\$1,400\.00 sent in 1 payment · \$1,100\.00 to go/)).toBeTruthy();
    expect(within(card).queryByText('Partner’s half')).toBeNull();
    fireEvent.click(within(card).getByRole('switch', { name: 'Split shared purchases 50/50' }));
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/settings', { split_shared: 'on' }));
    expect(await within(card).findByText('$40.00')).toBeTruthy();
    expect(within(card).getByRole('link', { name: 'See the shared purchases' }).getAttribute('href'))
      .toBe('/?from=2026-11-01&to=2026-11-30&show=shared#activity');
  });

  it('carries the partner’s name as set', async () => {
    setPartnerName('Sam');
    split = true;
    render(<MemoryRouter><WithPartner month="2026-11" /></MemoryRouter>);
    const card = await screen.findByRole('region', { name: /^With Sam/ });
    expect(within(card).getByText('Sam’s half')).toBeTruthy();
  });
});
