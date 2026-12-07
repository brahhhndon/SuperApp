/**
 * Tags (roadmap X7): on and off a purchase from its sheet with Undo, one tag
 * on a selection from Select, Activity filtered by a tag (its id in the
 * address, its name on the chip) and added up by tag, and Settings' list.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import Activity from './Activity.jsx';
import TagSettings from './TagSettings.jsx';
import TransactionSheet from './TransactionSheet.jsx';
import { described, fromSearch, request, toSearch } from './activityFilters.js';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), put: vi.fn(), del: vi.fn() } };
});
vi.mock('./faceid.js', async (real) => {
  const actual = await real();
  return { ...actual, useFaceId: () => ({ ready: null, check: vi.fn() }) };
});

const CATS = [{ id: 'eating_out', name: 'Eating out', kind: 'spend' }];
const TAGS = [{ id: 3, name: 'trip', count: 2 }, { id: 5, name: 'work', count: 1 }];
const TX = (over = {}) => ({
  id: 't1', date: '2026-11-02', amount: 30, name: 'Shop', merchant_name: 'Shop', kind: 'spend',
  category: 'eating_out', category_name: 'Eating out', category_source: 'claude', category_reason: 'Claude’s guess',
  guess: 1, account_name: 'Amex', account_mask: '1004', private: false, pending: 0, note: '', shared: 0,
  looked_at: null, merchant_key: 'shop', split: 0, ...over,
});
const PAGE = { items: [], next: null, sort: 'newest', summary: { count: 0, spent: 0, income: 0, net: 0, unreviewed: 0 } };

let onPurchase;
let review;
let page;
beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  onPurchase = { tags: [{ id: 3, name: 'trip' }], items: TAGS, suggested: ['reimbursable', 'gift'] };
  review = { need_you: [], need_count: 0, need_next: null, sorted: [], sorted_count: 0, auto: null };
  page = PAGE;
  money.get.mockImplementation((path) => Promise.resolve(
    path === '/categories' ? { items: CATS } : path === '/labels' ? { items: [] } : path === '/tags' ? { items: TAGS, suggested: ['gift'] }
      : path.endsWith('/tags') ? onPurchase : path === '/activity' ? page : path === '/review' ? review
        : path === '/overview' ? { accounts: [] } : path.endsWith('/rule') ? { rule: null } : {}));
});

describe('on a purchase', () => {
  it('adds one by typing or a tap, takes one off, and Undo puts back the set before', async () => {
    money.put.mockImplementation((path, body) => Promise.resolve({ ...onPurchase, tags: body.names.map((name, i) => ({ id: 10 + i, name })) }));
    render(<MemoryRouter><TransactionSheet tx={TX()} onClose={() => {}} onChanged={() => {}} /></MemoryRouter>);
    // One row, "Tags" and the ones it has, that opens in place (2026-11-08).
    fireEvent.click(await screen.findByRole('button', { name: 'Tags, trip' }));
    const group = await screen.findByRole('group', { name: 'Tags' });
    expect(within(group).getByRole('button', { name: 'Remove tag trip' })).toBeTruthy();
    // Offered: the tags already made it doesn't have, then the suggested ones.
    expect(within(group).getAllByRole('button', { name: /^\+ / }).map((b) => b.textContent)).toEqual(['+ work', '+ reimbursable', '+ gift']);
    fireEvent.change(within(group).getByLabelText('Add a tag'), { target: { value: '  tax  deductible ' } });
    fireEvent.click(within(group).getByRole('button', { name: 'Add' }));
    await waitFor(() => expect(money.put).toHaveBeenCalledWith('/transactions/t1/tags', { names: ['trip', 'tax deductible'] }));
    expect(await screen.findByText('Tagged tax deductible')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.put).toHaveBeenLastCalledWith('/transactions/t1/tags', { names: ['trip'] }));
    fireEvent.click(await within(group).findByRole('button', { name: 'Remove tag trip' }));
    await waitFor(() => expect(money.put).toHaveBeenLastCalledWith('/transactions/t1/tags', { names: [] }));
    fireEvent.click(await within(group).findByRole('button', { name: '+ work' }));
    await waitFor(() => expect(money.put).toHaveBeenLastCalledWith('/transactions/t1/tags', { names: ['work'] }));
  });

  it('a second tap before the first answer builds on the first, not on the screen (Nov 20)', async () => {
    // Each save sends the whole set. A tag taken off and another added before the first answer was
    // drawn sent the old set plus the new one, and put back the tag just taken off.
    const answers = [];
    money.put.mockImplementation((path, body) => new Promise((resolve) => {
      answers.push(() => resolve({ ...onPurchase, tags: body.names.map((name, i) => ({ id: 10 + i, name })) }));
    }));
    render(<MemoryRouter><TransactionSheet tx={TX()} onClose={() => {}} onChanged={() => {}} /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Tags, trip' }));
    const group = await screen.findByRole('group', { name: 'Tags' });
    fireEvent.click(within(group).getByRole('button', { name: 'Remove tag trip' }));
    fireEvent.click(within(group).getByRole('button', { name: '+ work' }));
    expect(money.put.mock.calls.map(([, body]) => body.names)).toEqual([[], ['work']]);
    // The older answer, arriving last, is not drawn over the newer one.
    answers[1]();
    await waitFor(() => expect(within(group).getByRole('button', { name: 'Remove tag work' })).toBeTruthy());
    answers[0]();
    await new Promise((r) => { setTimeout(r, 0); });
    expect(within(group).getByRole('button', { name: 'Remove tag work' })).toBeTruthy();
    expect(within(group).queryByRole('button', { name: 'Remove tag trip' })).toBeNull();
  });
});

describe('a selection', () => {
  it('Tag… puts one tag on every pick, with Undo', async () => {
    review = { ...review, need_you: [TX({ id: 'a', name: 'Shop A', merchant_name: 'Shop A' }), TX({ id: 'b', name: 'Shop B', merchant_name: 'Shop B' })], need_count: 2 };
    money.post.mockImplementation((path) => Promise.resolve(path === '/transactions/batch'
      ? { tagged: 2, tag: { id: 3, name: 'trip' }, undo: 41 } : path === '/transactions/batch/preview' ? { count: 2 } : {}));
    render(<MemoryRouter><Activity /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Select' }));
    fireEvent.click(screen.getByRole('button', { name: /Shop A/ }));
    fireEvent.click(screen.getByRole('button', { name: /Shop B/ }));
    const bar = screen.getByRole('group', { name: 'The selected purchases' });
    fireEvent.click(within(bar).getByRole('button', { name: 'Tag…' }));
    fireEvent.click(await within(bar).findByRole('button', { name: 'trip' }));
    fireEvent.click(within(bar).getByRole('button', { name: 'Tag all 2' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch', { action: 'tag', ids: ['a', 'b'], tag: 'trip' }));
    expect(await screen.findByText('Tagged 2 purchases trip')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /^Undo(:|$)/ }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch/undo', { undo: 41 }));
  });
});

describe('Activity by tag', () => {
  it('keeps the tag’s id in the address and names it on the chip', () => {
    const f = fromSearch('?tag=3&when=month');
    expect(f.tag).toBe('3');
    expect(fromSearch('?tag=trip').tag).toBe('');
    expect(toSearch(f)).toBe('?when=month&tag=3');
    expect(request(f, '', new Date(2026, 10, 7)).tag).toBe('3');
    expect(described(f, { tags: TAGS }).find((c) => c.key === 'tag').label).toBe('Tagged trip');
  });

  it('filters by a tag, says so on a chip, and adds the list up by tag', async () => {
    page = { ...PAGE, items: [TX({ looked_at: '2026-11-02T10:00:00Z' })], summary: { count: 1, spent: 30, income: 0, net: -30, unreviewed: 0,
      tags: [{ id: 3, name: 'trip', count: 1, spent: 30 }, { id: 5, name: 'work', count: 1, spent: 12.5 }] } };
    render(<MemoryRouter initialEntries={['/money?tag=3#activity']}><Activity /></MemoryRouter>);
    await waitFor(() => expect(money.get).toHaveBeenCalledWith('/activity', { params: expect.objectContaining({ tag: '3' }) }));
    expect(await screen.findByRole('button', { name: 'Remove Tagged trip' })).toBeTruthy();
    const totals = screen.getByRole('group', { name: 'By tag' });
    expect(within(totals).getAllByRole('button').map((b) => b.textContent)).toEqual(['trip · $30.00', 'work · $12.50']);
    fireEvent.click(within(totals).getByRole('button', { name: /^work/ }));
    await waitFor(() => expect(money.get).toHaveBeenCalledWith('/activity', { params: expect.objectContaining({ tag: '5' }) }));
  });
});

describe('Settings', () => {
  it('renames a tag where it stands and removes one, with Undo', async () => {
    money.patch.mockResolvedValue({ id: 3, name: 'travel', was: 'trip', merged: false });
    money.del.mockResolvedValue({ removed: 'work', purchases: 1, undo: 52 });
    money.post.mockResolvedValue({ restored: 1 });
    render(<TagSettings />);
    fireEvent.click(await screen.findByRole('button', { name: /Tags/ }));
    const field = screen.getByLabelText('Rename trip');
    fireEvent.change(field, { target: { value: 'travel' } });
    fireEvent.blur(field);
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/tags/3', { name: 'travel' }));
    expect(await screen.findByText('trip is now travel')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.patch).toHaveBeenLastCalledWith('/tags/3', { name: 'trip' }));
    fireEvent.click(screen.getByRole('button', { name: 'Remove work' }));
    expect(await screen.findByText('Removed work from 1 purchase')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch/undo', { undo: 52 }));
  });
});
