/**
 * Split a purchase (roadmap X6): lines by $ or %, what's left until they add
 * up, "50/50 with the partner" and equal shares, Save with an Undo, a split
 * purchase's lines in place of its category, and Split on its row.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import Activity from './Activity.jsx';
import TransactionSheet from './TransactionSheet.jsx';
import { equalShares, leftWords, toLines } from './SplitEditor.jsx';
import { setPartnerName, txMeta } from './lib.js';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), put: vi.fn(), del: vi.fn() } };
});

const CATS = [{ id: 'eating_out', name: 'Eating out', kind: 'spend' }, { id: 'groceries', name: 'Groceries', kind: 'spend' },
  { id: 'shopping', name: 'Shopping', kind: 'spend' }];
const TX = {
  id: 't1', date: '2026-11-02', amount: 120, name: 'TARGET', merchant_name: 'Target', kind: 'spend',
  category: 'shopping', category_name: 'Shopping', category_source: 'you', category_reason: 'You chose it',
  guess: 0, account_name: 'Amex', account_mask: '1004', private: false, pending: 0, note: '', shared: 0,
  looked_at: '2026-11-02T10:00:00Z', merchant_key: 'target', split: 0,
};
const LINES = [{ line: 1, amount: 70, category: 'shopping', category_name: 'Shopping', note: '', shared: false },
  { line: 2, amount: 50, category: 'groceries', category_name: 'Groceries', note: 'milk and eggs', shared: true }];

let lines;
afterEach(() => setPartnerName());
beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  setPartnerName('Sam');
  lines = [];
  money.get.mockImplementation((path) => Promise.resolve(
    path === '/categories' ? { items: CATS } : path === '/labels' ? { items: [] }
      : path.endsWith('/split') ? { lines, split: lines.length > 0 }
        : path.endsWith('/rule') ? { rule: null } : path.endsWith('/repeats') ? { stream: null } : {}));
});

const sheet = (tx = TX, onChanged = () => {}) => render(
  <MemoryRouter><TransactionSheet tx={tx} onClose={() => {}} onChanged={onChanged} /></MemoryRouter>);
const amountOf = (n) => screen.getAllByLabelText(/^Amount|^Percent/)[n];

describe('the arithmetic', () => {
  it('equal shares give the last line what rounding leaves', () => {
    expect(equalShares(10000, 3)).toEqual([3333, 3333, 3334]);
  });

  it('dollars must add up to the cent; percents to 100, turned into dollars that add up exactly', () => {
    const rows = [{ category: 'a', value: '70' }, { category: 'b', value: '50' }];
    expect(toLines(rows, { mode: 'dollars', total: 120, withNotes: false })).toEqual([
      { amount: 70, category: 'a', shared: false }, { amount: 50, category: 'b', shared: false }]);
    expect(toLines([{ value: '70' }, { value: '40' }], { mode: 'dollars', total: 120 })).toBeNull();
    expect(toLines([{ value: '120' }], { mode: 'dollars', total: 120 })).toBeNull();
    const thirds = toLines([{ value: '33.33' }, { value: '33.33' }, { value: '33.34' }], { mode: 'percent', total: 100 });
    expect(thirds.map((x) => x.amount)).toEqual([33.33, 33.33, 33.34]);
    expect(toLines([{ value: '60' }, { value: '30' }], { mode: 'percent', total: 100 })).toBeNull();
  });

  it('says what is left, or over, in dollars either way', () => {
    expect(leftWords([{ value: '70' }, { value: '40' }], { mode: 'dollars', total: 120 }).text).toBe('$10.00 left');
    expect(leftWords([{ value: '70' }, { value: '60' }], { mode: 'dollars', total: 120 }).text).toBe('$10.00 over');
    expect(leftWords([{ value: '70' }, { value: '50' }], { mode: 'dollars', total: 120 })).toEqual({ done: true, text: 'Adds up to $120.00' });
    expect(leftWords([{ value: '50' }, { value: '25' }], { mode: 'percent', total: 200 }).text).toBe('25% left ($50.00)');
    expect(leftWords([{ value: '120' }, { value: '' }], { mode: 'dollars', total: 120 })).toEqual({ done: false, text: 'Line 2 needs an amount' });
  });
});

describe('splitting from the purchase sheet', () => {
  it('draws no stray 0 on a purchase that is not split', async () => {
    sheet();
    fireEvent.click(await screen.findByRole('button', { name: 'Split, No' }));
    const editor = await screen.findByRole('group', { name: 'Split this purchase' });
    await within(editor).findByText('By $');
    expect([...editor.childNodes].filter((n) => n.nodeType === Node.TEXT_NODE)).toEqual([]);
  });

  it('starts as two halves, says what is left as the lines change, and saves only when they add up', async () => {
    money.put.mockResolvedValue({ lines: LINES, split: true, undo: 31, transaction: { ...TX, split: 1 } });
    money.post.mockResolvedValue({ lines: [], split: false, transaction: TX, restored: 1 });
    const onChanged = vi.fn();
    sheet(TX, onChanged);
    fireEvent.click(await screen.findByRole('button', { name: 'Split, No' }));
    expect(amountOf(0).value).toBe('60.00');
    expect(amountOf(1).value).toBe('60.00');
    expect(screen.getByRole('status', { name: '' }).textContent).toBe('Adds up to $120.00');
    fireEvent.change(amountOf(0), { target: { value: '70' } });
    expect(screen.getByText('$10.00 over')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Save the split' }).disabled).toBe(true);
    fireEvent.change(amountOf(1), { target: { value: '50' } });
    fireEvent.change(screen.getByLabelText('Line 2'), { target: { value: 'groceries' } });
    fireEvent.change(screen.getByLabelText('Note for line 2'), { target: { value: 'milk and eggs' } });
    expect(screen.getByText('Adds up to $120.00')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Save the split' }));
    await waitFor(() => expect(money.put).toHaveBeenCalledWith('/transactions/t1/split', { lines: [
      { amount: 70, category: 'shopping', shared: false, note: '' },
      { amount: 50, category: 'groceries', shared: false, note: 'milk and eggs' }] }));
    expect(onChanged).toHaveBeenCalledWith({ ...TX, split: 1 });
    expect(await screen.findByText('Split into 2: Shopping, Groceries')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Save the split' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/t1/split/undo', { undo: 31 }));
    expect(onChanged).toHaveBeenLastCalledWith(TX);
  });

  it('by percent, and 50/50 with Sam marks her half shared', async () => {
    money.put.mockResolvedValue({ lines: LINES, split: true, undo: 32, transaction: { ...TX, split: 1 } });
    sheet();
    fireEvent.click(await screen.findByRole('button', { name: 'Split, No' }));
    fireEvent.click(screen.getByRole('button', { name: 'By %' }));
    expect(amountOf(0).value).toBe('50');
    fireEvent.change(amountOf(0), { target: { value: '75' } });
    expect(screen.getByText('25% over ($30.00)')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '50/50 with Sam' }));
    expect([amountOf(0).value, amountOf(1).value]).toEqual(['50', '50']);
    const shared = screen.getAllByRole('checkbox', { name: 'Shared with Sam' });
    expect(shared.map((c) => c.checked)).toEqual([false, true]);
    expect(screen.getByLabelText('Note for line 2').value).toBe('Sam’s half');
    fireEvent.click(screen.getByRole('button', { name: 'Save the split' }));
    await waitFor(() => expect(money.put).toHaveBeenCalledWith('/transactions/t1/split', { lines: [
      { amount: 60, category: 'shopping', shared: false, note: '' },
      { amount: 60, category: 'shopping', shared: true, note: 'Sam’s half' }] }));
  });

  it('equal shares across the lines there are', async () => {
    sheet();
    fireEvent.click(await screen.findByRole('button', { name: 'Split, No' }));
    fireEvent.click(screen.getByRole('button', { name: 'Add a line' }));
    expect(screen.getByText('Line 3 needs an amount')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Equal shares' }));
    expect([0, 1, 2].map((i) => amountOf(i).value)).toEqual(['40.00', '40.00', '40.00']);
    fireEvent.click(screen.getByRole('button', { name: 'Remove line 3' }));
    expect(screen.queryByRole('button', { name: /Remove line/ })).toBeNull();
  });
});

describe('a split purchase', () => {
  it('shows its lines in place of the category and the shared switch, and can be one purchase again', async () => {
    lines = LINES;
    money.put.mockResolvedValue({ lines: [], split: false, undo: 33, transaction: TX });
    sheet({ ...TX, split: 1 });
    fireEvent.click(await screen.findByRole('button', { name: 'Split, 2 parts' }));
    const group = await screen.findByRole('group', { name: 'Split' });
    expect(await within(group).findByText('Groceries')).toBeTruthy();
    expect(within(group).getByText('milk and eggs · Shared with Sam')).toBeTruthy();
    expect(screen.queryByLabelText('Category')).toBeNull();
    expect(screen.queryByRole('switch', { name: 'Shared with Sam' })).toBeNull();
    fireEvent.click(within(group).getByRole('button', { name: 'Change the split' }));
    expect(amountOf(0).value).toBe('70.00');
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    fireEvent.click(screen.getByRole('button', { name: 'Make it one purchase' }));
    await waitFor(() => expect(money.put).toHaveBeenCalledWith('/transactions/t1/split', { lines: [] }));
    expect(await screen.findByText('One purchase again, in Shopping')).toBeTruthy();
    // Done, the row closes.
    expect(screen.queryByRole('group', { name: 'Split' })).toBeNull();
  });

  it('a private one is split without notes, which the server never sends', async () => {
    lines = LINES.map((x) => ({ ...x, note: null }));
    money.put.mockResolvedValue({ lines, split: true, undo: 34, transaction: { ...TX, private: true, split: 1 } });
    sheet({ ...TX, private: true, private_label: 'Christmas present', name: 'Christmas present', merchant_name: null, split: 1 });
    fireEvent.click(await screen.findByRole('button', { name: 'Split, 2 parts' }));
    const group = await screen.findByRole('group', { name: 'Split' });
    fireEvent.click(await within(group).findByRole('button', { name: 'Change the split' }));
    expect(screen.queryByLabelText(/Note for line/)).toBeNull();
    // A saved split saves again only once something changed (Nov 8).
    expect(screen.getByRole('button', { name: 'Save the split' }).disabled).toBe(true);
    fireEvent.change(amountOf(0), { target: { value: '70' } });
    expect(screen.getByRole('button', { name: 'Split, 2 parts, Unsaved' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Save the split' }));
    await waitFor(() => expect(money.put).toHaveBeenCalledWith('/transactions/t1/split', { lines: [
      { amount: 70, category: 'shopping', shared: false }, { amount: 50, category: 'groceries', shared: true }] }));
  });

  it('says Split on its row', async () => {
    expect(txMeta({ ...TX, split: 1 })).toBe('Split · Amex ••1004');
    money.get.mockImplementation((path) => Promise.resolve(
      path === '/activity' ? { items: [{ ...TX, split: 1 }], next: null, sort: 'newest', summary: { count: 1, spent: 120, income: 0, net: -120, unreviewed: 0 } }
        : path === '/review' ? { need_you: [], need_count: 0, sorted: [], sorted_count: 0, auto: null }
          : path === '/overview' ? { accounts: [] } : path === '/categories' ? { items: CATS } : {}));
    render(<MemoryRouter><Activity /></MemoryRouter>);
    const row = await screen.findByRole('button', { name: /Target/ });
    expect(row.textContent).toContain('Split · Amex');
  });
});
