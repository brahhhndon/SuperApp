/**
 * Activity's taps that wait on the server, review Nov 20 2026: Mark all looked over, Accept and
 * the Undos take one tap at a time and say so (M1, L6), an answer that changed nothing keeps
 * the Undo there is (M1), and "Show 25 more" under Need you reads its page once, never onto a
 * list read again meanwhile (M3).
 */
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, useNavigate } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import Activity from './Activity.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});
vi.mock('./faceid.js', async (real) => {
  const actual = await real();
  return { ...actual, useFaceId: () => ({ ready: null, check: vi.fn() }) };
});

const CATS = [{ id: 'eating_out', name: 'Eating out', kind: 'spend' }];
const TX = (over = {}) => ({
  id: 't1', date: '2026-11-02', amount: 10, name: 'Shop', merchant_name: 'Shop', kind: 'spend',
  category: 'eating_out', category_name: 'Eating out', category_source: 'claude', category_reason: 'Claude’s guess',
  guess: 1, account_name: 'Amex', account_mask: '1004', private: false, pending: 0, note: '', shared: 0,
  looked_at: null, ...over,
});
const many = (from, n) => Array.from({ length: n }, (_, i) => TX({
  id: `n${from + i}`, name: `Shop ${from + i}`, merchant_name: `Shop ${from + i}`, merchant_key: `k${from + i}`,
}));
const PAGE = { items: [], next: null, sort: 'newest', summary: { count: 0, spent: 0, income: 0, net: 0, unreviewed: 2748 } };

let review;
let need;
beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  review = { need_you: [], need_count: 0, need_next: null, sorted: [], sorted_count: 0, auto: null };
  need = () => Promise.resolve({ items: [], next: null });
  money.get.mockImplementation((path) => (path === '/review/need' ? need() : Promise.resolve(
    path === '/activity' ? PAGE : path === '/review' ? review
      : path === '/overview' ? { accounts: [] } : path === '/categories' ? { items: CATS } : {})));
});

const open = () => render(<MemoryRouter><Activity /></MemoryRouter>);
const later = () => { let ok; const p = new Promise((r) => { ok = r; }); return [p, ok]; };
const calls = (path) => money.post.mock.calls.filter(([p]) => p === path);

describe('Mark all looked over', () => {
  it('takes one tap at a time, saying Saving…, and keeps the real Undo', async () => {
    const [first, answer] = later();
    money.post.mockImplementation((path) => (path === '/review/accept-all' ? first : Promise.resolve({ restored: 2 })));
    open();
    const button = await screen.findByRole('button', { name: 'Mark all looked over' });
    fireEvent.click(button);
    fireEvent.click(button);
    expect(await screen.findByRole('button', { name: 'Saving…' })).toBeTruthy();
    expect(calls('/review/accept-all')).toHaveLength(1);
    await act(async () => { answer({ accepted: 2748, ids: ['t1', 't2'] }); });
    expect(await screen.findByText('2,748 looked over')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /^Undo(:|$)/ }));
    await waitFor(() => expect(calls('/review/unaccept')).toEqual([['/review/unaccept', { ids: ['t1', 't2'], guessed: [] }]]));
  });

  it('that changed nothing keeps the Undo already there', async () => {
    let n = 0;
    money.post.mockImplementation((path) => Promise.resolve(path === '/review/accept-all'
      ? (n++ ? { accepted: 0, ids: [] } : { accepted: 2748, ids: ['t1', 't2'] }) : { restored: 2 }));
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'Mark all looked over' }));
    expect(await screen.findByText('2,748 looked over')).toBeTruthy();
    fireEvent.click(await screen.findByRole('button', { name: 'Mark all looked over' }));
    await waitFor(() => expect(calls('/review/accept-all')).toHaveLength(2));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Mark all looked over' }).disabled).toBe(false));
    expect(screen.getByText('2,748 looked over')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /^Undo(:|$)/ }));
    await waitFor(() => expect(calls('/review/unaccept')).toEqual([['/review/unaccept', { ids: ['t1', 't2'], guessed: [] }]]));
  });
});

describe('Accept on picked guesses', () => {
  it('sends once for a double tap, so Undo still knows which were guesses', async () => {
    review = { ...review, need_you: many(0, 3), need_count: 3 };
    const [first, answer] = later();
    money.post.mockImplementation((path) => (path === '/review/accept' ? first : Promise.resolve({ restored: 2 })));
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'Select' }));
    fireEvent.click(screen.getByRole('button', { name: /Shop 0\b/ }));
    fireEvent.click(screen.getByRole('button', { name: /Shop 1\b/ }));
    const bar = screen.getByRole('group', { name: 'The selected purchases' });
    const accept = within(bar).getByRole('button', { name: 'Accept 2' });
    fireEvent.click(accept);
    fireEvent.click(accept);
    expect(await within(bar).findByRole('button', { name: 'Saving…' })).toBeTruthy();
    expect(calls('/review/accept')).toHaveLength(1);
    await act(async () => { answer({ accepted: 2, guessed: ['n0', 'n1'] }); });
    fireEvent.click(await screen.findByRole('button', { name: /^Undo(:|$)/ }));
    await waitFor(() => expect(calls('/review/unaccept')).toEqual([
      ['/review/unaccept', { ids: ['n0', 'n1'], guessed: ['n0', 'n1'] }]]));
  });
});

describe('Mark all looked over, with new filters whose list could not be read (review, Dec 24 2026)', () => {
  it('marks what the list on screen is the answer to', async () => {
    // One category on screen, then its filter taken off: the button counts that category still.
    function Clear() { const go = useNavigate(); return <button type="button" onClick={() => go('/money')}>Take it off</button>; }
    money.post.mockResolvedValue({ accepted: 3, ids: ['t1'] });
    render(<MemoryRouter initialEntries={['/money?category=eating_out']}><Clear /><Activity /></MemoryRouter>);
    await waitFor(() => expect(money.get.mock.calls.some(([p]) => p === '/activity')).toBe(true));
    await act(async () => {});
    const reads = money.get.getMockImplementation();
    money.get.mockImplementation((path, ...rest) => (path === '/activity' ? Promise.reject(new Error('No connection')) : reads(path, ...rest)));
    fireEvent.click(screen.getByRole('button', { name: 'Take it off' }));
    await screen.findByText('No connection');
    fireEvent.click(await screen.findByRole('button', { name: 'Mark all looked over' }));
    await waitFor(() => expect(calls('/review/accept-all')).toHaveLength(1));
    expect(calls('/review/accept-all')[0][1].category).toBe('eating_out');
  });
});

describe('Approve on One at a time', () => {
  it('sends once for a double tap and says Saving…', async () => {
    review = { ...review, need_you: many(0, 3), need_count: 3 };
    const [first, answer] = later();
    money.post.mockImplementation((path) => (path === '/review/accept' ? first : Promise.resolve({})));
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'One at a time' }));
    const approve = screen.getByRole('button', { name: 'Approve' });
    fireEvent.click(approve);
    fireEvent.click(approve);
    expect(await screen.findByRole('button', { name: 'Saving…' })).toBeTruthy();
    expect(calls('/review/accept')).toHaveLength(1);
    await act(async () => { answer({ accepted: 1, guessed: ['n0'] }); });
  });
});

describe('Undo', () => {
  it('says Undoing… and sends once for a double tap', async () => {
    const [back, done] = later();
    money.post.mockImplementation((path) => (path === '/review/unaccept' ? back
      : Promise.resolve({ accepted: 2748, ids: ['t1'] })));
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'Mark all looked over' }));
    const undo = await screen.findByRole('button', { name: /^Undo(:|$)/ });
    fireEvent.click(undo);
    fireEvent.click(undo);
    expect(await screen.findByRole('button', { name: 'Undoing…' })).toBeTruthy();
    expect(calls('/review/unaccept')).toHaveLength(1);
    await act(async () => { done({ restored: 1 }); });
    expect(await screen.findByText('Undone')).toBeTruthy();
  });

  it('of the night’s accept sends once for a double tap', async () => {
    review = { ...review, auto: { id: 12, count: 14, made_at: new Date().toISOString() } };
    const [back, done] = later();
    money.post.mockImplementation((path) => (path === '/review/auto/undo' ? back : Promise.resolve({})));
    open();
    const undo = await screen.findByRole('button', { name: 'Undo' });
    fireEvent.click(undo);
    fireEvent.click(undo);
    expect(await screen.findByRole('button', { name: 'Undoing…' })).toBeTruthy();
    expect(calls('/review/auto/undo')).toHaveLength(1);
    await act(async () => { done({ restored: 14 }); });
  });
});

describe('Show 25 more under Need you', () => {
  const rowsShown = () => screen.getAllByRole('button').filter((b) => b.matches('.money-tx'));

  it('reads the page once for a double tap, and says it is reading', async () => {
    review = { ...review, need_you: many(0, 30), need_count: 60, need_next: 'p1' };
    const [page, answer] = later();
    need = () => page;
    open();
    const more = await screen.findByRole('button', { name: 'Show 25 more of 60' });
    fireEvent.click(more);
    fireEvent.click(more);
    expect(await screen.findByRole('button', { name: 'Reading…' })).toBeTruthy();
    expect(money.get.mock.calls.filter(([p]) => p === '/review/need')).toHaveLength(1);
    await act(async () => { answer({ items: many(30, 30), next: null }); });
    await waitFor(() => expect(rowsShown()).toHaveLength(50));
    expect(new Set(rowsShown().map((b) => b.dataset.tx)).size).toBe(50);
  });

  it('drops a page that answers after To look over was read again', async () => {
    review = { ...review, need_you: many(0, 30), need_count: 60, need_next: 'p1' };
    const [page, answer] = later();
    need = () => page;
    money.post.mockResolvedValue({ accepted: 5, ids: ['x'] });
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'Show 25 more of 60' }));
    // An Accept answers first: the list is read again, its first page fresh.
    review = { ...review, need_you: many(5, 30), need_count: 55, need_next: 'p2' };
    fireEvent.click(screen.getByRole('button', { name: 'Mark all looked over' }));
    await waitFor(() => expect(screen.queryByRole('button', { name: /Shop 0\b/ })).toBeNull());
    // The old cursor's page lands: it overlaps the fresh one and isn't added.
    await act(async () => { answer({ items: many(30, 30), next: null }); });
    const ids = rowsShown().map((b) => b.dataset.tx);
    expect(new Set(ids).size).toBe(ids.length);
    expect(ids).not.toContain('n0');
  });
});
