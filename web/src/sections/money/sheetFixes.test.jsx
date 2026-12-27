/**
 * The purchase sheet's saves and Undos (review, Nov 15 2026): a save that
 * answers after the sheet closed never opens it again; a category change's
 * Undo puts the purchase back as it was, not "You chose it"; Looks right on a
 * guess already looked over really confirms it; a failed Undo or note save
 * says so and keeps what is left to do.
 */
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import Activity from './Activity.jsx';
import TransactionSheet from './TransactionSheet.jsx';
import { setPartnerName } from './lib.js';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), put: vi.fn(), del: vi.fn() } };
});
vi.mock('./faceid.js', async (real) => {
  const actual = await real();
  return { ...actual, useFaceId: () => ({ ready: null, check: vi.fn() }) };
});

const CATS = [{ id: 'groceries', name: 'Groceries', kind: 'spend' }, { id: 'eating_out', name: 'Eating out', kind: 'spend' }];
const TX = (over = {}) => ({
  id: 't1', date: '2026-11-02', amount: 64, name: 'WHOLE FOODS #10', merchant_name: 'Whole Foods', merchant_key: 'wf',
  kind: 'spend', category: 'groceries', category_name: 'Groceries', category_source: 'claude', category_reason: 'Claude’s guess',
  guess: 1, account_name: 'Amex', account_mask: '1004', private: false, pending: 0, note: '', shared: 0,
  looked_at: null, split: 0, ...over,
});

let fresh;
beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  setPartnerName('Sam');
  fresh = TX();
  money.get.mockImplementation((path) => Promise.resolve(
    path === '/categories' ? { items: CATS } : path === '/labels' ? { items: [] }
      : path === '/activity' ? { items: [TX()], next: null, sort: 'newest', summary: { count: 1, spent: 64, income: 0 } }
        : path === '/review' ? { need_you: [], need_count: 0, sorted: [], sorted_count: 0, auto: null }
          : path === '/overview' ? { accounts: [] }
            : path === '/transactions/t1' ? fresh
              : path.endsWith('/tags') ? { tags: [], items: [], suggested: [] }
                : path.endsWith('/rule') ? { rule: null } : path.endsWith('/repeats') ? { stream: null, others: [] } : {}));
});

const sheet = (tx = TX(), props = {}) => render(
  <MemoryRouter><TransactionSheet tx={tx} onClose={() => {}} onChanged={() => {}} {...props} /></MemoryRouter>);

describe('a save that answers after the sheet closed', () => {
  it('updates the row and leaves the sheet closed', async () => {
    let answer;
    money.patch.mockImplementation(() => new Promise((ok) => { answer = ok; }));
    render(<MemoryRouter><Activity /></MemoryRouter>);
    const rows = (await screen.findAllByRole('button', { name: /Whole Foods/ })).filter((b) => b.matches('.money-tx'));
    fireEvent.click(rows[rows.length - 1]);
    fireEvent.click(await screen.findByRole('button', { name: 'Your note, Add' }));
    fireEvent.change(screen.getByLabelText('Your note'), { target: { value: 'Gift' } });
    fireEvent.click(screen.getByRole('button', { name: 'Close purchase' }));
    // Open until the note is saved, then gone for good.
    expect(screen.getByLabelText('Your note')).toBeTruthy();
    await act(async () => { answer({ transaction: TX({ note: 'Gift' }) }); });
    await new Promise((ok) => { setTimeout(ok, 20); });
    expect(screen.queryByRole('button', { name: 'Close purchase' })).toBeNull();
  });
});

describe('a note that could not be saved on the way out (review, Dec 24 2026)', () => {
  it('keeps the sheet and the words, says why, and closes only when told to', async () => {
    const onClose = vi.fn();
    money.patch.mockRejectedValue(new Error('No connection'));
    sheet(TX(), { onClose });
    fireEvent.click(await screen.findByRole('button', { name: 'Your note, Add' }));
    fireEvent.change(screen.getByLabelText('Your note'), { target: { value: 'Gift' } });
    fireEvent.click(screen.getByRole('button', { name: 'Close purchase' }));
    expect(await screen.findByText(/The note could not be saved\./)).toBeTruthy();
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByLabelText('Your note').value).toBe('Gift');
    fireEvent.click(screen.getByRole('button', { name: /^Discard/ }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });
});

describe('Undo of a category change', () => {
  it('puts it back through the server’s undo, a guess still a guess, never a PATCH back', async () => {
    const onChanged = vi.fn();
    money.patch.mockResolvedValue({ transaction: TX({ category: 'eating_out', category_name: 'Eating out', guess: 0, category_source: 'you' }),
      offer_rule: null, undo: 41 });
    money.post.mockResolvedValue({ restored: 1, kind: 'category' });
    sheet(TX(), { onChanged });
    fireEvent.click(await screen.findByRole('button', { name: /^Category, / }));
    const select = await screen.findByLabelText('Category');
    await waitFor(() => expect(within(select).getByRole('option', { name: 'Eating out' })).toBeTruthy());
    fireEvent.change(select, { target: { value: 'eating_out' } });
    expect(await screen.findByText('Moved to Eating out')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch/undo', { undo: 41 }));
    expect(await screen.findByText('Undone')).toBeTruthy();
    expect(money.patch).toHaveBeenCalledTimes(1);
    expect(onChanged).toHaveBeenLastCalledWith(fresh);
  });
});

describe('Looks right', () => {
  it('on a guess already looked over, confirms it with an Undo that puts the guess back', async () => {
    const onChanged = vi.fn();
    money.post.mockImplementation((path) => Promise.resolve(path === '/transactions/batch'
      ? { changed: 1, kept_split: 0, undo: 9 } : { restored: 1 }));
    sheet(TX({ looked_at: '2026-11-03' }), { onChanged });
    const row = await screen.findByRole('button', { name: /^Category, / });
    if (row.getAttribute('aria-expanded') !== 'true') fireEvent.click(row);
    fireEvent.click(await screen.findByRole('button', { name: 'Looks right' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch',
      { action: 'category', ids: ['t1'], category: 'groceries' }));
    expect(money.post).not.toHaveBeenCalledWith('/review/accept', expect.anything());
    expect(await screen.findByText('Kept in Groceries')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch/undo', { undo: 9 }));
  });

  it('when Accept changed nothing, does not say it did', async () => {
    money.post.mockImplementation((path) => Promise.resolve(path === '/review/accept'
      ? { accepted: 0, guessed: [] } : { changed: 1, undo: 3 }));
    sheet(TX());
    fireEvent.click(await screen.findByRole('button', { name: 'Looks right' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch',
      { action: 'category', ids: ['t1'], category: 'groceries' }));
    expect(await screen.findByText('Kept in Groceries')).toBeTruthy();
    expect(screen.queryByText('Looked over, in Groceries')).toBeNull();
  });
});

describe('a failed Undo', () => {
  it('says why and keeps the Undo, never “Undone”', async () => {
    money.patch.mockResolvedValueOnce({ transaction: TX({ shared: 1 }) }).mockRejectedValueOnce(new Error('Offline'));
    sheet(TX({ looked_at: '2026-11-03', guess: 0 }));
    fireEvent.click(await screen.findByRole('switch', { name: 'Shared with Sam' }));
    expect(await screen.findByText('Shared with Sam', { selector: '[role="status"] *, [role="status"]' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    expect(await screen.findByText('Offline')).toBeTruthy();
    expect(screen.queryByText('Undone')).toBeNull();
    expect(screen.getByRole('button', { name: 'Undo' })).toBeTruthy();
  });
});

describe('a note', () => {
  it('that failed to save stays Unsaved and saves on the next try', async () => {
    money.patch.mockRejectedValueOnce(new Error('Offline')).mockResolvedValue({ transaction: TX({ note: 'Gift' }) });
    sheet(TX({ looked_at: '2026-11-03', guess: 0 }));
    fireEvent.click(await screen.findByRole('button', { name: 'Your note, Add' }));
    const field = screen.getByLabelText('Your note');
    fireEvent.change(field, { target: { value: 'Gift' } });
    fireEvent.blur(field);
    expect(await screen.findByText('Offline')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Your note, Gift, Unsaved' })).toBeTruthy();
    fireEvent.blur(field);
    await waitFor(() => expect(money.patch).toHaveBeenCalledTimes(2));
    expect(await screen.findByText('Note saved')).toBeTruthy();
  });

  it('undone puts the field back too', async () => {
    money.patch.mockImplementation((path, body) => Promise.resolve({ transaction: TX(body) }));
    sheet(TX({ looked_at: '2026-11-03', guess: 0, note: 'Old' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Your note, Old' }));
    const field = screen.getByLabelText('Your note');
    fireEvent.change(field, { target: { value: 'New' } });
    fireEvent.blur(field);
    expect(await screen.findByText('Note saved')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.patch).toHaveBeenLastCalledWith('/transactions/t1', { note: 'Old' }));
    await waitFor(() => expect(screen.getByLabelText('Your note').value).toBe('Old'));
    expect(screen.queryByRole('button', { name: /Unsaved/ })).toBeNull();
  });
});

describe('private, every purchase there', () => {
  it('says which half failed when the shop could not go on the list', async () => {
    money.post.mockImplementation((path) => (path === '/private-shops'
      ? Promise.reject(new Error('Offline'))
      : Promise.resolve(TX({ private: true, private_label: 'A present', looked_at: '2026-11-03', guess: 0 }))));
    sheet(TX({ looked_at: '2026-11-03', guess: 0 }));
    fireEvent.click(await screen.findByRole('button', { name: 'Private, Off' }));
    fireEvent.change(screen.getByLabelText('Shows as'), { target: { value: 'A present' } });
    fireEvent.click(screen.getByRole('checkbox', { name: 'Every purchase there, from now on' }));
    fireEvent.click(screen.getByRole('button', { name: 'Keep private' }));
    expect(await screen.findByText(/This purchase is private, but its shop isn’t on the private list/)).toBeTruthy();
    expect(screen.queryByText('Could not make it private.')).toBeNull();
  });
});
