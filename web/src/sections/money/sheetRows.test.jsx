/**
 * The purchase sheet as an inset grouped list (2026-11-08: "a bit
 * complicated with all of the buttons and values … Let's make this very
 * intuitive"): short groups of one-line rows, each its label and value, one
 * open at a time, nothing editable-looking until tapped.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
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

const CATS = [{ id: 'groceries', name: 'Groceries', kind: 'spend' }];
const TX = (over = {}) => ({
  id: 't1', date: '2026-11-02', amount: 64, name: 'WHOLE FOODS #10', merchant_name: 'Whole Foods', merchant_key: 'wf',
  kind: 'spend', category: 'groceries', category_name: 'Groceries', category_source: 'you', category_reason: 'You chose it',
  guess: 0, account_name: 'Amex', account_mask: '1004', private: false, pending: 0, note: '', shared: 0,
  looked_at: '2026-11-03', split: 0, ...over,
});

beforeEach(() => {
  vi.clearAllMocks();
  setPartnerName('Sam');
  money.get.mockImplementation((path) => Promise.resolve(
    path === '/categories' ? { items: CATS } : path === '/labels' ? { items: [] }
      : path.endsWith('/tags') ? { tags: [], items: [], suggested: [] }
        : path.endsWith('/rule') ? { rule: null } : path.endsWith('/repeats') ? { stream: null, others: [] } : {}));
  money.patch.mockImplementation((path, body) => Promise.resolve({ transaction: TX(body) }));
});

const sheet = (tx = TX(), props = {}) => render(
  <MemoryRouter><TransactionSheet tx={tx} onClose={() => {}} onChanged={() => {}} {...props} /></MemoryRouter>);
const group = (name) => screen.getByRole('region', { name });

describe('the groups and their rows', () => {
  it('says each thing as a label and its value, in four groups', async () => {
    sheet();
    await screen.findByRole('button', { name: 'Tags, Add' });
    expect(screen.getByText('Mon Nov 2 · Amex ••1004')).toBeTruthy();
    const names = (g) => within(group(g)).getAllByRole('listitem').map((li) => (
      within(li).queryByRole('button')?.getAttribute('aria-label') || within(li).queryByRole('switch')?.closest('label').textContent
      || li.textContent));
    expect(names('About it')).toEqual(['Name, Whole Foods', 'Category, Groceries', 'What it is, Spending']);
    expect(names('Your call')).toEqual(['Looked over', 'Repeats, No', 'Split, No', 'Work expense', 'Shared with Sam', 'Private, Off']);
    expect(names('Notes and tags')).toEqual(['Your note, Add', 'Tags, Add']);
    expect(names('More')).toEqual(['Merge with…', 'Bank’s text WHOLE FOODS #10']);
    // Nothing to type into until a row is opened; looked over, so no primary action.
    expect(screen.queryByRole('textbox')).toBeNull();
    expect(screen.queryByRole('combobox')).toBeNull();
    expect(document.querySelector('.btn-primary')).toBeNull();
  });

  it('opens one row at a time, in place', async () => {
    sheet();
    const category = await screen.findByRole('button', { name: 'Category, Groceries' });
    fireEvent.click(category);
    expect(category.getAttribute('aria-expanded')).toBe('true');
    expect(screen.getByLabelText('Category')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'What it is, Spending' }));
    expect(category.getAttribute('aria-expanded')).toBe('false');
    expect(screen.queryByLabelText('Category')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'What it is, Spending' }));
    expect(screen.queryByRole('group', { name: 'What it is' })).toBeNull();
  });

  it('What it is: a list of its kinds, the one it is pressed; a pick saves and closes', async () => {
    sheet();
    fireEvent.click(await screen.findByRole('button', { name: 'What it is, Spending' }));
    const kinds = screen.getByRole('group', { name: 'What it is' });
    expect(within(kinds).getByRole('button', { name: 'Spending' }).getAttribute('aria-pressed')).toBe('true');
    fireEvent.click(within(kinds).getByRole('button', { name: 'Income' }));
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/transactions/t1', { kind: 'income' }));
    expect(await screen.findByText('Changed to Income')).toBeTruthy();
    expect(screen.queryByRole('group', { name: 'What it is' })).toBeNull();
  });

  it('a note saves when its row closes, once', async () => {
    sheet();
    fireEvent.click(await screen.findByRole('button', { name: 'Your note, Add' }));
    const box = screen.getByLabelText('Your note');
    await waitFor(() => expect(document.activeElement).toBe(box));
    fireEvent.change(box, { target: { value: 'Party food\nfor Saturday' } });
    fireEvent.blur(box);
    fireEvent.click(screen.getByRole('button', { name: 'Your note, Party food' }));
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/transactions/t1', { note: 'Party food\nfor Saturday' }));
    expect(money.patch).toHaveBeenCalledTimes(1);
    expect(screen.queryByLabelText('Your note')).toBeNull();
  });

  it('a private purchase opens at its Private row and never names its shop', async () => {
    sheet(TX({ private: true, private_label: 'A present', name: 'A present', merchant_name: null, merchant_key: null }));
    const row = await screen.findByRole('button', { name: 'Private, On' });
    expect(row.getAttribute('aria-expanded')).toBe('true');
    expect(screen.getByRole('button', { name: 'Show the shop' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /^Name, / })).toBeNull();
    expect(screen.queryByText(/Bank’s text|Merge with|Whole Foods/)).toBeNull();
  });

  it('a row’s menu opens the sheet with that row open', async () => {
    sheet(TX(), { focus: 'category' });
    const select = await screen.findByLabelText('Category');
    await waitFor(() => expect(document.activeElement).toBe(select));
    expect(screen.getByRole('button', { name: 'Category, Groceries' }).getAttribute('aria-expanded')).toBe('true');
  });
});

// Nov 8: "make it clear when a button is selected without being saved. Often I
// click a button and there's no visual recognition that anything has changed."
describe('what is chosen, unsaved and waiting', () => {
  it('a choice says it is pressed; Save waits for a change, and the row says Unsaved', async () => {
    sheet();
    fireEvent.click(await screen.findByRole('button', { name: 'Name, Whole Foods' }));
    const which = screen.getByRole('group', { name: 'Rename which' });
    expect(within(which).getAllByRole('button').map((b) => [b.textContent, b.getAttribute('aria-pressed')]))
      .toEqual([['Just this one', 'false'], ['Every purchase from Whole Foods', 'true']]);
    const save = screen.getByRole('button', { name: 'Save' });
    expect(save.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'WF' } });
    expect(save.disabled).toBe(false);
    expect(screen.getByRole('button', { name: 'Name, Whole Foods, Unsaved' })).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Whole Foods' } });
    expect(save.disabled).toBe(true);
    expect(screen.getByRole('button', { name: 'Name, Whole Foods' })).toBeTruthy();
  });

  it('leaving a row with an unsaved change asks first: Keep editing keeps it, Discard drops it', async () => {
    sheet();
    fireEvent.click(await screen.findByRole('button', { name: 'Name, Whole Foods' }));
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'WF' } });
    fireEvent.click(screen.getByRole('button', { name: 'Category, Groceries' }));
    const ask = screen.getByRole('alertdialog', { name: 'Discard changes?' });
    expect(ask.textContent).toContain('The new name isn’t saved.');
    const keep = within(ask).getByRole('button', { name: 'Keep editing' });
    await waitFor(() => expect(document.activeElement).toBe(keep));
    fireEvent.click(keep);
    expect(screen.queryByRole('alertdialog')).toBeNull();
    expect(screen.getByLabelText('Name').value).toBe('WF');
    fireEvent.click(screen.getByRole('button', { name: 'Category, Groceries' }));
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Discard' }));
    expect(screen.queryByLabelText('Name')).toBeNull();
    expect(screen.getByRole('button', { name: 'Category, Groceries' }).getAttribute('aria-expanded')).toBe('true');
    expect(money.post).not.toHaveBeenCalled();
  });

  it('closing the sheet with an unsaved change asks; Discard closes it', async () => {
    const onClose = vi.fn();
    sheet(TX(), { onClose });
    fireEvent.click(await screen.findByRole('button', { name: 'Private, Off' }));
    const keep = screen.getByRole('button', { name: 'Keep private' });
    expect(keep.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText('Shows as'), { target: { value: 'A present' } });
    expect(keep.disabled).toBe(false);
    fireEvent.click(screen.getByRole('button', { name: 'Close purchase' }));
    expect(await screen.findByRole('alertdialog', { name: 'Discard changes?' })).toBeTruthy();
    expect(onClose).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Discard' }));
    expect(onClose).toHaveBeenCalled();
  });

  it('a note typed saves on close, without asking', async () => {
    const onClose = vi.fn();
    sheet(TX(), { onClose });
    fireEvent.click(await screen.findByRole('button', { name: 'Your note, Add' }));
    fireEvent.change(screen.getByLabelText('Your note'), { target: { value: 'Gift' } });
    expect(screen.getByRole('button', { name: 'Your note, Gift, Unsaved' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Close purchase' }));
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/transactions/t1', { note: 'Gift' }));
    expect(screen.queryByRole('alertdialog')).toBeNull();
    expect(onClose).toHaveBeenCalled();
  });

  it('a tap that waits on the server says so at once, then the status says it is done', async () => {
    let answer;
    money.post.mockImplementation(() => new Promise((ok) => { answer = ok; }));
    sheet();
    fireEvent.click(await screen.findByRole('button', { name: 'Name, Whole Foods' }));
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'WF' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    const waiting = screen.getByRole('button', { name: 'Saving…' });
    expect(waiting.disabled).toBe(true);
    expect(waiting.getAttribute('aria-busy')).toBe('true');
    answer({ transaction: TX({ shown_name: 'WF', shop_rename: 'WF' }), undo: {} });
    expect(await screen.findByText('Every purchase from this shop is now “WF”')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Saving…' })).toBeNull();
  });
});
