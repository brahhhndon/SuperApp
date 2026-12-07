/**
 * Rules, version 2 (roadmap X8): conditions and a flag on a rule in
 * Settings, a search over a long list, and a preview with a tick on each
 * purchase a rule would move, before anything moves (in Settings and from a
 * purchase's sheet).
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

const CATS = [{ id: 'eating_out', name: 'Eating out', kind: 'spend' }, { id: 'groceries', name: 'Groceries', kind: 'spend' },
  { id: 'shopping', name: 'Shopping', kind: 'spend' }];
const ACCOUNTS = [{ id: 'amex', name: 'Amex', mask: '1004', role: 'card', owner: 'me', hidden: 0, institution_name: 'Amex' }];
const PICK = (id, over = {}) => ({ id, date: '2026-10-0' + id.slice(-1), name: 'WHOLE FOODS', merchant_name: `Whole Foods ${id}`,
  amount: 40, category: 'eating_out', category_name: 'Eating out', account_name: 'Amex', account_mask: '1004', private: false, ...over });
const SHOP = (n) => ({ id: n, label: `Shop ${n}`, category: 'groceries', category_name: 'Groceries', private: 0,
  flag: 0, amount_min: null, amount_max: null, account_id: null });

let rules;
let preview;
beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  rules = {
    items: [{ ...SHOP(9), label: 'Whole Foods', amount_min: 50, amount_max: 200, account_id: 'amex', flag: 1 }],
    names: [{ id: 3, pattern: 'AMZN', category: 'shopping', category_name: 'Shopping', flag: 0, amount_min: null,
      amount_max: null, account_id: null }],
  };
  preview = { items: [PICK('p1'), PICK('p2'), PICK('p3', { private: true, name: 'A present', merchant_name: null })], would_change: 3 };
  const SET = () => ({
    '/settings': { cushion: '500', payday: 'auto', face_id: 'off' },
    '/overview': { accounts: ACCOUNTS },
    '/status': { plaid: { ready: true }, vault: { ready: true }, logins: [] },
    '/categories': { items: CATS },
    '/heads-up': { items: [] },
    '/private-shops': { locked: true, count: 0, items: [] },
    '/rules': rules,
    '/labels': { items: [] },
  });
  money.get.mockImplementation((path) => Promise.resolve(SET()[path]
    || (path.endsWith('/rule') ? { rule: null } : path.endsWith('/repeats') ? { stream: null } : {})));
  money.post.mockImplementation((path) => Promise.resolve(path.endsWith('/preview') ? preview : { ok: true, changed: 2, id: 9 }));
  money.patch.mockResolvedValue({ ok: true, changed: 2 });
  money.del.mockResolvedValue({ ok: true });
});

async function settings() {
  const Settings = (await import('./Settings.jsx')).default;
  render(<MemoryRouter><Settings /></MemoryRouter>);
  return (await screen.findByRole('heading', { name: /^Shop rules/ })).closest('section');
}

describe('a rule’s conditions in Settings', () => {
  it('says what narrows each rule', async () => {
    const card = await settings();
    expect(within(card).getByText('$50.00 to $200.00 · On Amex ••1004 · Flagged to look over')).toBeTruthy();
  });

  it('changes them through a preview, and only the ticked purchases move', async () => {
    const card = await settings();
    fireEvent.click(within(card).getByRole('button', { name: 'Conditions for Whole Foods' }));
    const form = within(card).getByRole('form', { name: 'Conditions for Whole Foods' });
    fireEvent.change(within(form).getByLabelText('Only from ($)'), { target: { value: '$25' } });
    fireEvent.change(within(form).getByLabelText('Up to ($)'), { target: { value: '' } });
    fireEvent.click(within(form).getByRole('switch', { name: 'Flag for review' }));
    fireEvent.click(within(form).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/rules/preview',
      { rule_id: 9, amount_min: '25', amount_max: null, account_id: 'amex', flag: false }));
    const picks = await within(card).findByRole('group', { name: /3 purchases you didn’t sort by hand would move to Groceries/ });
    expect(within(picks).getByText('A present')).toBeTruthy();
    expect(money.patch).not.toHaveBeenCalled();
    fireEvent.click(within(picks).getByRole('checkbox', { name: /Whole Foods p2/ }));
    fireEvent.click(within(picks).getByRole('button', { name: 'Save and move 2' }));
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/rules/9',
      { amount_min: '25', amount_max: null, account_id: 'amex', flag: false, only: ['p1', 'p3'] }));
  });

  it('every one ticked sends no list; Save, move none sends an empty one', async () => {
    const card = await settings();
    fireEvent.change(within(card).getByLabelText('Category for Whole Foods'), { target: { value: 'eating_out' } });
    const picks = await within(card).findByRole('group', { name: /would move to Eating out/ });
    fireEvent.click(within(picks).getByRole('button', { name: 'Save and move all 3' }));
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/rules/9', { category: 'eating_out' }));
    fireEvent.change(within(card).getByLabelText('Category for Names containing “AMZN”'), { target: { value: 'eating_out' } });
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/name-rules/preview', { rule_id: 3, category: 'eating_out' }));
    fireEvent.click(await within(card).findByRole('button', { name: 'Save, move none' }));
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/name-rules/3', { category: 'eating_out', only: [] }));
  });

  it('nothing to move saves at once', async () => {
    preview = { items: [], would_change: 0 };
    const card = await settings();
    fireEvent.change(within(card).getByLabelText('Category for Whole Foods'), { target: { value: 'shopping' } });
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/rules/9', { category: 'shopping' }));
  });

  it('a long list can be searched, on this device', async () => {
    rules = { items: [1, 2, 3, 4, 5].map(SHOP).concat({ ...SHOP(6), label: 'Trader Joe’s', category: 'eating_out', category_name: 'Eating out' }),
      names: [] };
    const card = await settings();
    const find = within(card).getByRole('searchbox', { name: 'Find a rule' });
    fireEvent.change(find, { target: { value: 'trader' } });
    expect(within(card).getByText('1 of 6')).toBeTruthy();
    expect(within(card).getByText('Trader Joe’s')).toBeTruthy();
    expect(within(card).queryByText('Shop 1')).toBeNull();
    fireEvent.change(find, { target: { value: 'eating out' } });
    expect(within(card).getByText('Trader Joe’s')).toBeTruthy();
    expect(money.post).not.toHaveBeenCalledWith(expect.anything(), expect.objectContaining({ q: expect.anything() }));
  });
});

describe('a rule from a purchase', () => {
  const TX = { id: 't1', date: '2026-11-02', amount: 30, name: 'WHOLE FOODS', merchant_name: 'Whole Foods', kind: 'spend',
    category: 'groceries', category_name: 'Groceries', category_source: 'plaid', category_reason: 'Your bank calls it Groceries',
    guess: 0, account_name: 'Amex', account_mask: '1004', private: false, pending: 0, note: '', shared: 0, looked_at: null,
    merchant_key: 'wf' };

  it('lists the purchases already here first, and makes the rule with the ticked ones and this one', async () => {
    preview = { items: [PICK('t1'), PICK('p1'), PICK('p2')], would_change: 3 };
    render(<MemoryRouter><TransactionSheet tx={TX} onClose={() => {}} onChanged={() => {}} /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Category, Groceries' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Always use Groceries for Whole Foods' }));
    const picks = await screen.findByRole('group', { name: /2 purchases you didn’t sort by hand would move to Groceries/ });
    expect(within(picks).queryByRole('checkbox', { name: /Whole Foods t1/ })).toBeNull();
    expect(money.post).not.toHaveBeenCalledWith('/rules', expect.anything());
    fireEvent.click(within(picks).getByRole('checkbox', { name: /Whole Foods p1/ }));
    fireEvent.click(within(picks).getByRole('button', { name: 'Save and move 1' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/rules',
      { transaction_id: 't1', category: 'groceries', only: ['p2', 't1'] }));
  });

  it('Cancel makes no rule', async () => {
    render(<MemoryRouter><TransactionSheet tx={TX} onClose={() => {}} onChanged={() => {}} /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Category, Groceries' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Always use Groceries for Whole Foods' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('group', { name: /would move/ })).toBeNull();
    expect(money.post).not.toHaveBeenCalledWith('/rules', expect.anything());
  });
});
