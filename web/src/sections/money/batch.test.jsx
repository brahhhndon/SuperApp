/**
 * Backlog relief and batch actions (2026-11-07: 237 need him and
 * 2,745 are new; roadmap N9 and N10): the nightly accept's switch and its
 * Undo, Need you read past its first page, and what Select can do with the
 * picks: a category with Undo, a rule previewed before it's made, and
 * private only after Face ID.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import Activity from './Activity.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const faceCheck = vi.fn();
// The check the hook hands out on each render, and whether it was asked to
// keep options fetched: a real hook's check changes as its options do.
const face = { check: null, active: [] };
vi.mock('./faceid.js', async (real) => {
  const actual = await real();
  return { ...actual, useFaceId: (active) => { face.active.push(Boolean(active)); return { ready: null, check: face.check || faceCheck }; } };
});

const CATS = [{ id: 'eating_out', name: 'Eating out', kind: 'spend' }, { id: 'shopping', name: 'Shopping', kind: 'spend' }];
const TX = (over = {}) => ({
  id: 't1', date: '2026-11-02', amount: 30, name: 'Shop', merchant_name: 'Shop', kind: 'spend',
  category: 'eating_out', category_name: 'Eating out', category_source: 'claude', category_reason: 'Claude’s guess',
  guess: 1, account_name: 'Amex', account_mask: '1004', private: false, pending: 0, note: '', shared: 0,
  looked_at: null, merchant_key: 'shop', ...over,
});
const PAGE = { items: [], next: null, sort: 'newest', summary: { count: 0, spent: 0, income: 0, net: 0, unreviewed: 2745 } };
const many = (from, n) => Array.from({ length: n }, (_, i) => TX({
  id: `n${from + i}`, name: `Shop ${from + i}`, merchant_name: `Shop ${from + i}`, merchant_key: `k${from + i}`, amount: 10,
}));

let review;
let post;
beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  face.check = null;
  face.active = [];
  review = { need_you: many(0, 3), need_count: 3, need_next: null, sorted: [], sorted_count: 0, auto: null };
  post = {};
  money.get.mockImplementation((path) => Promise.resolve(
    path === '/activity' ? PAGE : path === '/review' ? review
      : path === '/overview' ? { accounts: [] } : path === '/categories' ? { items: CATS } : {}));
  money.post.mockImplementation((path, body) => Promise.resolve(
    typeof post[path] === 'function' ? post[path](body) : post[path] || {}));
});

const open = () => render(<MemoryRouter><Activity /></MemoryRouter>);
const rowsShown = () => screen.getAllByRole('button').filter((b) => b.matches('.money-tx'));

async function pickTwo(names = [/Shop 0\b/, /Shop 1\b/]) {
  open();
  fireEvent.click(await screen.findByRole('button', { name: 'Select' }));
  for (const name of names) fireEvent.click(screen.getByRole('button', { name }));
  return screen.getByRole('group', { name: 'The selected purchases' });
}

describe('the nightly accept', () => {
  it('says how many it took last night, and Undo puts them back', async () => {
    review = { ...review, auto: { id: 12, count: 14, made_at: new Date().toISOString() } };
    post['/review/auto/undo'] = { restored: 14, kind: 'auto_accept' };
    open();
    expect(await screen.findByText('14 accepted on their own last night')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/review/auto/undo', { id: 12 }));
    expect(await screen.findByText('Undone: 14 need you again')).toBeTruthy();
  });

  it('is a switch in Settings, on when it was never set, and turns off', async () => {
    const SET = {
      '/settings': { cushion: '500', payday: 'auto', face_id: 'off' },
      '/overview': { accounts: [] },
      '/status': { plaid: { ready: true }, vault: { ready: true }, logins: [] },
      '/categories': { items: CATS },
      '/heads-up': { items: [] },
      '/private-shops': { locked: true, count: 0, items: [] },
      '/rules': { items: [], names: [] },
    };
    money.get.mockImplementation((path) => Promise.resolve(SET[path]));
    money.patch.mockResolvedValue({ ...SET['/settings'], auto_accept: 'off' });
    const Settings = (await import('./Settings.jsx')).default;
    render(<MemoryRouter><Settings /></MemoryRouter>);
    const toggle = await screen.findByRole('switch', { name: 'Accept Claude’s sorting after 14 days' });
    expect(toggle.checked).toBe(true);
    fireEvent.click(toggle);
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/settings', { auto_accept: 'off' }));
  });
});

describe('Need you past its first page', () => {
  it('counts every one, and reads the next page as the waves reach it', async () => {
    review = { ...review, need_you: many(0, 30), need_count: 237, need_next: '2026-06-01n29' };
    money.get.mockImplementation((path) => Promise.resolve(
      path === '/activity' ? PAGE : path === '/review' ? review
        : path === '/review/need' ? { items: many(30, 30), next: '2026-05-01n59', count: 237 }
          : path === '/overview' ? { accounts: [] } : path === '/categories' ? { items: CATS } : {}));
    open();
    expect(await screen.findByText('Need you · 237')).toBeTruthy();
    expect(rowsShown()).toHaveLength(25);
    fireEvent.click(screen.getByRole('button', { name: 'Show 25 more of 237' }));
    await waitFor(() => expect(money.get).toHaveBeenCalledWith('/review/need', { params: { before: '2026-06-01n29' } }));
    await waitFor(() => expect(rowsShown()).toHaveLength(50));
    expect(screen.getByRole('button', { name: /^Shop 49\b/ })).toBeTruthy();
  });
});

describe('Need you after a reload', () => {
  // Review, Nov 7: a change reads To look over again (its first page only)
  // while the wave stays where it was; with fewer needing you than the wave,
  // "Show more" went away and the rest past the first page were out of reach.
  it('offers more whenever fewer are drawn than need you, and reads them', async () => {
    let need = { items: many(30, 30), next: null, count: 60 };
    money.get.mockImplementation((path) => Promise.resolve(
      path === '/activity' ? PAGE : path === '/review' ? review
        : path === '/review/need' ? need
          : path === '/overview' ? { accounts: [] } : path === '/categories' ? { items: CATS } : {}));
    review = { ...review, need_you: many(0, 30), need_count: 60, need_next: 'p1' };
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'Show 25 more of 60' }));
    await waitFor(() => expect(rowsShown()).toHaveLength(50));
    fireEvent.click(screen.getByRole('button', { name: 'Show 10 more of 60' }));
    await waitFor(() => expect(rowsShown()).toHaveLength(60));
    expect(screen.queryByRole('button', { name: /more of 60/ })).toBeNull();
    // Five looked over elsewhere: the reload brings the first page back.
    review = { ...review, need_you: many(5, 30), need_count: 55, need_next: 'p1' };
    need = { items: many(35, 25), next: null, count: 55 };
    post['/review/accept-all'] = { accepted: 5, ids: [] };
    fireEvent.click(screen.getByRole('button', { name: 'Mark all looked over' }));
    await waitFor(() => expect(rowsShown()).toHaveLength(30));
    fireEvent.click(await screen.findByRole('button', { name: 'Show 25 more of 55' }));
    await waitFor(() => expect(rowsShown()).toHaveLength(55));
    expect(screen.getByRole('button', { name: /^Shop 59\b/ })).toBeTruthy();
  });
});

describe('what Select does with the picks', () => {
  it('moves them all to a category in one request, and Undo puts them back', async () => {
    post['/transactions/batch'] = { changed: 2, undo: 9 };
    post['/transactions/batch/undo'] = { restored: 2, kind: 'category' };
    const bar = await pickTwo();
    const move = within(bar).getByLabelText('Move the selected to a category');
    fireEvent.change(move, { target: { value: 'shopping' } });
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch',
      { action: 'category', ids: ['n0', 'n1'], category: 'shopping' }));
    expect(await screen.findByText('2 moved to Shopping')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /^Undo(:|$)/ }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch/undo', { undo: 9 }));
  });

  it('offers a rule only when they share a shop, and says what it would move before it is made', async () => {
    const at = (shop) => ({ name: shop.toUpperCase(), merchant_name: shop });
    review = { ...review, need_you: [TX({ id: 'a', ...at('Blue Bottle') }), TX({ id: 'b', ...at('Blue Bottle'), amount: 6 }),
      TX({ id: 'c', ...at('Catbird'), merchant_key: 'cat' })], need_count: 3 };
    post['/transactions/batch/preview'] = (body) => (body.ids.includes('c') ? { count: 2, one_shop: false, recurring: 0 }
      : { count: 2, one_shop: true, recurring: 0, rule: body.category ? { would_change: 4, would_change_total: 22 } : null });
    post['/transactions/batch'] = { ok: true, changed: 4, id: 3 };
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'Select' }));
    const [first, second] = screen.getAllByRole('button', { name: /Blue Bottle/ });
    fireEvent.click(first);
    fireEvent.click(screen.getByRole('button', { name: /Catbird/ }));
    const bar = screen.getByRole('group', { name: 'The selected purchases' });
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch/preview', { ids: ['a', 'c'] }));
    expect(within(bar).queryByRole('button', { name: 'Make a rule…' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /Catbird/ }));
    fireEvent.click(second);
    fireEvent.click(await within(bar).findByRole('button', { name: 'Make a rule…' }, { timeout: 5000 }));
    fireEvent.change(within(bar).getByLabelText('Every purchase from Blue Bottle goes to'), { target: { value: 'shopping' } });
    expect(await within(bar).findByText('4 purchases you didn’t sort by hand would move to Shopping.')).toBeTruthy();
    expect(money.post).not.toHaveBeenCalledWith('/transactions/batch', expect.anything());
    fireEvent.click(within(bar).getByRole('button', { name: 'Make the rule' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch',
      { action: 'rule', ids: ['a', 'b'], category: 'shopping' }));
    expect(await screen.findByText('Every purchase from Blue Bottle goes to Shopping; 4 purchases moved')).toBeTruthy();
  });

  it('offers Not recurring only when one is a recurring charge', async () => {
    post['/transactions/batch/preview'] = { count: 2, one_shop: false, recurring: 1 };
    post['/transactions/batch'] = { streams: 1, undo: 5 };
    const bar = await pickTwo();
    fireEvent.click(await within(bar).findByRole('button', { name: 'Not recurring' }, { timeout: 5000 }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch', { action: 'not_recurring', ids: ['n0', 'n1'] }));
    expect(await screen.findByText('Not recurring: it leaves Recurring and the forecast')).toBeTruthy();
  });

  it('marks the picks as work expenses and Undo takes them back; picking them again offers the reverse', async () => {
    post['/work/flag'] = { changed: 2, skipped: 0, unknown: 0, undo: 61 };
    post['/work/undo'] = { restored: 2 };
    const bar = await pickTwo();
    fireEvent.click(within(bar).getByRole('button', { name: 'Work expense' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/work/flag', { ids: ['n0', 'n1'], on: true }));
    expect(await screen.findByText('2 purchases marked as work expenses')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /^Undo(:|$)/ }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/work/undo', { undo: 61 }));
  });

  it('leaves the work button to the owner', async () => {
    const viewer = await import('../../shared/viewer.js');
    viewer.setViewer({ person: 'partner', known: true, ownerName: 'Robin', sections: ['today', 'money'] });
    try {
      const bar = await pickTwo();
      expect(within(bar).queryByRole('button', { name: 'Work expense' })).toBeNull();
    } finally {
      viewer.setViewer({ person: 'owner', known: true, ownerName: 'Robin', sections: ['today', 'money', 'career'] });
    }
  });

  it('makes them private only after Face ID, and never names them', async () => {
    const headers = { 'X-Money-Unlock': 'tok' };
    faceCheck.mockResolvedValue(headers);
    post['/transactions/batch'] = { made_private: 2, undo: 7 };
    const bar = await pickTwo();
    fireEvent.click(within(bar).getByRole('button', { name: 'Make private…' }));
    fireEvent.change(within(bar).getByLabelText('Show them as'), { target: { value: 'Gifts' } });
    fireEvent.click(within(bar).getByRole('button', { name: 'Keep 2 private' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch',
      { action: 'private', ids: ['n0', 'n1'], label: 'Gifts' }, { headers }));
    expect(faceCheck.mock.invocationCallOrder[0]).toBeLessThan(
      money.post.mock.invocationCallOrder[money.post.mock.calls.findIndex(([p]) => p === '/transactions/batch')]);
    expect(await screen.findByText('2 private: only “Gifts” shows')).toBeTruthy();
  });

  // Review, Nov 7: Undo closed over the check "Keep private" used, whose
  // options were spent, so once the unlock ran out it failed every time.
  it('Undo of private asks Face ID with the latest options, and says what went wrong', async () => {
    const headers = { 'X-Money-Unlock': 'tok' };
    faceCheck.mockResolvedValue(headers);
    post['/transactions/batch'] = { made_private: 2, undo: 7 };
    const bar = await pickTwo();
    fireEvent.click(within(bar).getByRole('button', { name: 'Make private…' }));
    fireEvent.click(within(bar).getByRole('button', { name: 'Keep 2 private' }));
    expect(await screen.findByText('2 private: only “A private purchase” shows')).toBeTruthy();
    const later = vi.fn().mockRejectedValueOnce(Object.assign(new Error('no'), { name: 'NotAllowedError' }))
      .mockResolvedValueOnce({ 'X-Money-Unlock': 'tok2' });
    face.check = later;
    face.active = [];
    fireEvent.click(screen.getByRole('button', { name: /Shop 2\b/ }));   // any redraw hands the bar the new check
    // Options stay fetched while Undo is offered, though the panel closed
    // (the purchase sheet, closed, asks with false).
    await waitFor(() => expect(face.active).toContain(true));
    fireEvent.click(screen.getByRole('button', { name: /^Undo(:|$)/ }));
    expect((await screen.findByText('Face ID didn’t finish. Tap again to try once more.'))).toBeTruthy();
    expect(later).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole('button', { name: /^Undo(:|$)/ }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch/undo', { undo: 7 },
      { headers: { 'X-Money-Unlock': 'tok2' } }));
    expect(faceCheck).toHaveBeenCalledTimes(1);
  });

  it('a failed Face ID makes nothing private, and says so', async () => {
    faceCheck.mockRejectedValue(Object.assign(new Error('no'), { name: 'NotAllowedError' }));
    const bar = await pickTwo();
    fireEvent.click(within(bar).getByRole('button', { name: 'Make private…' }));
    fireEvent.click(within(bar).getByRole('button', { name: 'Keep 2 private' }));
    expect(await within(bar).findByRole('alert')).toBeTruthy();
    expect(within(bar).getByRole('alert').textContent).toBe('Face ID didn’t finish. Tap again to try once more.');
    expect(money.post).not.toHaveBeenCalledWith('/transactions/batch', expect.anything(), expect.anything());
  });
});
