/**
 * A shop's category for every purchase there (2026-11-06): from any
 * purchase, and listed in Settings to change or remove.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import TransactionSheet from './TransactionSheet.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const CATS = [{ id: 'eating_out', name: 'Eating out' }, { id: 'groceries', name: 'Groceries' }];
const TX = {
  id: 't1', date: '2026-11-02', amount: 64, name: 'WHOLE FOODS', merchant_name: 'Whole Foods', kind: 'spend',
  category: 'groceries', category_name: 'Groceries', category_source: 'you', category_reason: 'You chose it',
  guess: 0, account_name: 'Amex', account_mask: '1004', private: false, pending: 0, note: '', shared: 0,
};

let rule;
beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  rule = null;
  money.get.mockImplementation((path) => Promise.resolve(
    path === '/categories' ? { items: CATS } : path === '/labels' ? { items: [] }
      : path.endsWith('/rule') ? { rule } : {}));
});

const sheet = (tx = TX) => render(<MemoryRouter><TransactionSheet tx={tx} onClose={() => {}} onChanged={() => {}} /></MemoryRouter>);
// The rule lives in the Category row, which opens in place (2026-11-08).
const openCategory = async () => fireEvent.click(await screen.findByRole('button', { name: /^Category, / }));

describe('on a purchase', () => {
  it('makes a rule for its shop in one tap', async () => {
    money.post.mockResolvedValue({ ok: true, changed: 3, id: 9 });
    sheet();
    await openCategory();
    fireEvent.click(await screen.findByRole('button', { name: 'Always use Groceries for Whole Foods' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/rules', { transaction_id: 't1', category: 'groceries' }));
    // Said once: the status says what moved, the row's line what the rule does.
    expect(await screen.findByText('Rule saved, and 2 earlier purchases moved')).toBeTruthy();
    expect(screen.getAllByText(/Every purchase from Whole Foods goes to Groceries/)).toHaveLength(1);
  });

  it('shows the rule it has, offers to change it to this category, and stops it', async () => {
    rule = { id: 9, category: 'eating_out', category_name: 'Eating out' };
    money.del.mockResolvedValue({ ok: true });
    sheet();
    await openCategory();
    expect(await screen.findByText('Every purchase from Whole Foods goes to Eating out')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Use Groceries for all of them' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Stop' }));
    await waitFor(() => expect(money.del).toHaveBeenCalledWith('/rules/9'));
    expect(await screen.findByRole('button', { name: 'Always use Groceries for Whole Foods' })).toBeTruthy();
  });

  it('never names a private purchase’s shop', async () => {
    sheet({ ...TX, private: true, private_label: 'A present', name: 'A present', merchant_name: null });
    await openCategory();
    expect(await screen.findByRole('button', { name: 'Always use Groceries for this shop' })).toBeTruthy();
    expect(screen.queryByText(/Whole Foods/)).toBeNull();
  });
});

describe('in Settings', () => {
  const SET = {
    '/settings': { cushion: '500', payday: 'auto', face_id: 'off' },
    '/overview': { accounts: [] },
    '/status': { plaid: { ready: true }, vault: { ready: true }, logins: [] },
    '/categories': { items: CATS },
    '/heads-up': { items: [] },
    '/private-shops': { locked: true, count: 0, items: [] },
    '/rules': { items: [{ id: 9, label: 'Whole Foods', category: 'groceries', category_name: 'Groceries', private: 0 },
      { id: 10, label: 'A present', category: 'eating_out', category_name: 'Eating out', private: 1 }] },
  };

  it('lists each rule to change or remove, a private one by its label', async () => {
    money.get.mockImplementation((path) => Promise.resolve(SET[path]));
    money.patch.mockResolvedValue({ ok: true, changed: 1 });
    money.del.mockResolvedValue({ ok: true });
    const Settings = (await import('./Settings.jsx')).default;
    render(<MemoryRouter><Settings /></MemoryRouter>);
    const list = (await screen.findByRole('heading', { name: /^Shop rules/ })).closest('section');
    expect(within(list).getByText('Whole Foods')).toBeTruthy();
    expect(within(list).getByText('A present')).toBeTruthy();
    expect(within(list).getByText('Private')).toBeTruthy();
    fireEvent.change(within(list).getByLabelText('Category for Whole Foods'), { target: { value: 'eating_out' } });
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/rules/9', { category: 'eating_out' }));
    const stop = within(list).getByRole('button', { name: 'Stop Whole Foods' });
    await waitFor(() => expect(stop.disabled).toBe(false));
    fireEvent.click(stop);
    await waitFor(() => expect(money.del).toHaveBeenCalledWith('/rules/9'));
  });
});
