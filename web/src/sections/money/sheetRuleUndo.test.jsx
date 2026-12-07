/**
 * The purchase sheet, review Nov 20 2026: its own rule actions (Always use, Names containing,
 * Stop) keep the Undo the server sends (M2); "Mark looked over" waits on its save (L1); and a
 * tap waiting on the server leaves the sheet's other controls disabled, not live and deaf (L5);
 * and the phone's Back on an unsaved change, kept editing, still has its entry (L2).
 */
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import TransactionSheet from './TransactionSheet.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), put: vi.fn(), del: vi.fn() } };
});
vi.mock('./faceid.js', async (real) => {
  const actual = await real();
  return { ...actual, useFaceId: () => ({ ready: null, check: vi.fn() }) };
});

const CATS = [{ id: 'eating_out', name: 'Eating out' }, { id: 'groceries', name: 'Groceries' }];
const TX = (over = {}) => ({
  id: 't1', date: '2026-11-02', amount: 64, name: 'WHOLE FOODS', merchant_name: 'Whole Foods', merchant_key: 'wf',
  kind: 'spend', category: 'groceries', category_name: 'Groceries', category_source: 'you', category_reason: 'You chose it',
  guess: 0, account_name: 'Amex', account_mask: '1004', private: false, pending: 0, note: '', shared: 0,
  looked_at: '2026-11-03', split: 0, ...over,
});

let rule;
beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  rule = null;
  money.get.mockImplementation((path) => Promise.resolve(
    path === '/categories' ? { items: CATS } : path === '/labels' ? { items: [] }
      : path === '/transactions/t1' ? TX()
        : path.endsWith('/rule') ? { rule } : path.endsWith('/repeats') ? { stream: null, others: [] }
          : path.endsWith('/tags') ? { tags: [], items: [], suggested: [] } : {}));
});

const sheet = (tx = TX(), props = {}) => render(
  <MemoryRouter><TransactionSheet tx={tx} onClose={() => {}} onChanged={() => {}} {...props} /></MemoryRouter>);
const openCategory = async () => {
  const row = await screen.findByRole('button', { name: /^Category, / });
  if (row.getAttribute('aria-expanded') !== 'true') fireEvent.click(row);
};
const undoCalls = () => money.post.mock.calls.filter(([path]) => path === '/transactions/batch/undo');

describe('a rule made from the purchase sheet', () => {
  it('Always use offers the server’s Undo, which puts the rule and the moved purchases back', async () => {
    money.post.mockImplementation((path) => Promise.resolve(path === '/rules'
      ? { ok: true, changed: 38, id: 9, undo: 51 } : { restored: 37 }));
    sheet();
    await openCategory();
    fireEvent.click(await screen.findByRole('button', { name: 'Always use Groceries for Whole Foods' }));
    expect(await screen.findByText('Rule saved, and 37 earlier purchases moved')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(undoCalls()).toEqual([['/transactions/batch/undo', { undo: 51 }]]));
    expect(await screen.findByText('Undone')).toBeTruthy();
    // Read again: the rule is gone, so its offer is back.
    expect(await screen.findByRole('button', { name: 'Always use Groceries for Whole Foods' })).toBeTruthy();
  });

  it('Names containing offers the server’s Undo', async () => {
    money.patch.mockResolvedValue({ transaction: TX({ category: 'eating_out', category_name: 'Eating out' }),
      offer_rule: { would_change: 0 }, undo: 3 });
    money.post.mockImplementation((path) => Promise.resolve(
      path === '/name-rules/preview' ? { matches: 2, would_change: 0, items: [] }
        : path === '/name-rules' ? { ok: true, id: 4, changed: 2, undo: 77 } : { restored: 2 }));
    sheet();
    await openCategory();
    const select = await screen.findByLabelText('Category');
    await waitFor(() => expect(within(select).getByRole('option', { name: 'Eating out' })).toBeTruthy());
    fireEvent.change(select, { target: { value: 'eating_out' } });
    fireEvent.click(await screen.findByRole('button', { name: 'Names containing…' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Make the rule' }));
    expect(await screen.findByText(/Names containing “WHOLE FOODS” go to Eating out/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(undoCalls()).toEqual([['/transactions/batch/undo', { undo: 77 }]]));
  });

  it('Stop offers the server’s Undo, which brings the rule back', async () => {
    rule = { id: 9, category: 'eating_out', category_name: 'Eating out' };
    money.del.mockResolvedValue({ ok: true, undo: 12 });
    money.post.mockResolvedValue({ restored: 0 });
    sheet();
    await openCategory();
    fireEvent.click(await screen.findByRole('button', { name: 'Stop' }));
    expect(await screen.findByText('Whole Foods is sorted purchase by purchase again')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(undoCalls()).toEqual([['/transactions/batch/undo', { undo: 12 }]]));
    expect(await screen.findByText('Every purchase from Whole Foods goes to Eating out')).toBeTruthy();
  });
});

describe('Mark looked over', () => {
  it('says Saving… and takes no second tap until the save answers', async () => {
    let answer;
    money.patch.mockImplementation(() => new Promise((ok) => { answer = ok; }));
    sheet(TX({ looked_at: null }));
    const button = await screen.findByRole('button', { name: 'Mark looked over' });
    fireEvent.click(button);
    expect(await screen.findByRole('button', { name: 'Saving…' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Saving…' }).disabled).toBe(true);
    expect(screen.getByRole('switch', { name: 'Looked over' }).disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Saving…' }));
    expect(money.patch).toHaveBeenCalledTimes(1);
    await act(async () => { answer({ transaction: TX() }); });
  });
});

describe('a tap waiting on the server', () => {
  it('leaves the sheet’s other run-backed controls disabled, not live', async () => {
    let answer;
    money.post.mockImplementation((path) => (path === '/rules/preview' ? Promise.resolve({ items: [] })
      : new Promise((ok) => { answer = ok; })));
    sheet();
    await openCategory();
    fireEvent.click(await screen.findByRole('button', { name: 'Always use Groceries for Whole Foods' }));
    expect(await screen.findByRole('button', { name: 'Saving…' })).toBeTruthy();
    expect(screen.getByLabelText('Category').disabled).toBe(true);
    expect(screen.getByRole('switch', { name: 'Looked over' }).disabled).toBe(true);
    await act(async () => { answer({ ok: true, changed: 1, id: 9, undo: 1 }); });
    await waitFor(() => expect(screen.getByLabelText('Category').disabled).toBe(false));
  });
});

describe('the phone’s Back with an unsaved change', () => {
  const tick = () => new Promise((r) => { setTimeout(r, 20); });

  it('asks, and after Keep editing the next Back asks again instead of leaving', async () => {
    // A clean page entry to go back to (earlier tests' sheets leave theirs in jsdom's history).
    history.pushState({ page: 'money' }, '');
    const onClose = vi.fn();
    sheet(TX(), { onClose });
    fireEvent.click(await screen.findByRole('button', { name: 'Name, Whole Foods' }));
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'WF' } });
    await act(tick);
    await act(async () => { history.back(); await tick(); });
    fireEvent.click(within(await screen.findByRole('alertdialog', { name: 'Discard changes?' }))
      .getByRole('button', { name: 'Keep editing' }));
    expect(history.state?.sheet).toBeTruthy();
    await act(async () => { history.back(); await tick(); });
    expect(await screen.findByRole('alertdialog', { name: 'Discard changes?' })).toBeTruthy();
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByLabelText('Name').value).toBe('WF');
  });
});
