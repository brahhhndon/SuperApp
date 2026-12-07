/**
 * A private purchase's category is not the partner's to read (2026-11-11): it is in NO category's
 * total or list for her (the server leaves it out of both), so nothing says one was "left out"; her
 * screen never reads "no category" as "not sorted".
 */
import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import Activity from './Activity.jsx';
import { CategorySheet } from './SpendingCharts.jsx';
import TransactionSheet from './TransactionSheet.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const NOTE = 'Private purchases count in the total but are not listed.';
const CATS = [{ id: 'gifts', name: 'Gifts', kind: 'spend', parent: null, children: [] }];
const ROW = { id: 'a1', date: '2026-10-05', amount: 40, category: 'gifts', category_name: 'Gifts', private: false, pending: false, name: 'Etsy' };

beforeEach(() => { vi.clearAllMocks(); resetFolds(); });
afterEach(cleanup);

describe('a category’s purchases, for her', () => {
  const sheet = async (extra) => {
    money.get.mockImplementation((path) => Promise.resolve(
      path === '/categories' ? { items: CATS }
        : path === '/spending/category' ? { id: 'gifts', name: 'Gifts', month: '2026-10', average: null, history: [{ month: '2026-10', spent: 226 }], types: [], shops: [] }
          : path === '/spending/category/purchases' ? { items: [ROW], count: 1, spent: 226, ...extra } : {}));
    render(<MemoryRouter><CategorySheet category={{ id: 'gifts', name: 'Gifts' }} month="2026-10" onClose={() => {}} /></MemoryRouter>);
    await screen.findByText('Etsy');
  };

  it('says nothing about private purchases: the total and the list already leave them out', async () => {
    await sheet({});
    expect(screen.queryByText(NOTE)).toBeNull();
    expect(screen.queryByText(/not listed|left out/i)).toBeNull();
  });
});

describe('Activity filtered to a category, for her', () => {
  const list = async (summary) => {
    money.get.mockImplementation((path) => Promise.resolve(
      path === '/activity' ? { items: [{ ...ROW, kind: 'spend' }], next: null, sort: 'newest', summary }
        : path === '/review' ? { need_you: [], sorted: [] } : path === '/overview' ? { accounts: [] }
          : path === '/categories' ? { items: CATS } : {}));
    render(<MemoryRouter initialEntries={['/money?category=gifts']}><Activity /></MemoryRouter>);
    await screen.findByText('1 purchase');
  };

  it('says nothing about private purchases under the total: the list and the total agree', async () => {
    await list({ count: 1, spent: 40, income: 0, net: -40, unreviewed: 0 });
    expect(screen.queryByText(NOTE)).toBeNull();
    expect(screen.queryByText(/not listed|left out/i)).toBeNull();
  });
});

describe('a private purchase’s sheet, for her', () => {
  const HIDDEN = {
    id: 't2', date: '2026-10-21', amount: 186, name: 'A private purchase', private: true, private_label: 'A private purchase',
    kind: 'spend', category: null, category_name: null, category_hidden: true, guess: 0, account_name: 'Card', account_mask: '1004',
    pending: 0, note: null, shared: 0,
  };

  it('reads its category as Private, not Not sorted, and offers no way to change it', async () => {
    money.get.mockImplementation((path) => Promise.resolve(path === '/categories' ? { items: CATS } : {}));
    money.post.mockResolvedValue({});
    render(<MemoryRouter><TransactionSheet tx={HIDDEN} onClose={() => {}} onChanged={() => {}} /></MemoryRouter>);
    await waitFor(() => expect(screen.getByText('Category')).toBeTruthy());
    const row = screen.getByText('Category').closest('li');
    expect(within(row).getByText('Private')).toBeTruthy();
    expect(screen.queryByText('Not sorted')).toBeNull();
    expect(screen.queryByRole('combobox', { name: 'Category' })).toBeNull();
  });
});
