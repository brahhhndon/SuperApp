/**
 * Approving Claude's guesses (roadmap X3): a swipe right on a Need you row
 * approves its guess (a swipe left still offers Looked over), and Need you
 * can be gone through one card at a time: Approve, Change, Skip, with Undo.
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

const CATS = [{ id: 'eating_out', name: 'Eating out', kind: 'spend' }, { id: 'shopping', name: 'Shopping', kind: 'spend' }];
const TX = (over = {}) => ({
  id: 't1', date: '2026-11-02', amount: 30, name: 'Shop', merchant_name: 'Shop', kind: 'spend',
  category: 'eating_out', category_name: 'Eating out', category_source: 'claude', category_reason: 'Claude’s guess',
  guess: 1, account_name: 'Amex', account_mask: '1004', private: false, pending: 0, note: '', shared: 0,
  looked_at: null, merchant_key: 'shop', ...over,
});
const PAGE = { items: [], next: null, sort: 'newest', summary: { count: 0, spent: 0, income: 0, net: 0, unreviewed: 3 } };

let review;
beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  review = {
    need_you: [
      TX({ id: 'a', merchant_name: 'Joe Coffee', name: 'Joe Coffee' }),
      TX({ id: 'b', merchant_name: 'Uniqlo', name: 'Uniqlo', category: 'shopping', category_name: 'Shopping', amount: 84 }),
      TX({ id: 'c', merchant_name: 'Mystery', name: 'Mystery', category: null, category_name: null }),
    ],
    need_count: 3, need_next: null, sorted: [], sorted_count: 0, auto: null,
  };
  money.get.mockImplementation((path) => Promise.resolve(
    path === '/activity' ? PAGE : path === '/review' ? review : path === '/labels' ? { items: [] }
      : path === '/overview' ? { accounts: [] } : path === '/categories' ? { items: CATS }
        : path.endsWith('/rule') ? { rule: null } : path.endsWith('/repeats') ? { stream: null } : {}));
  money.post.mockImplementation((path, body) => Promise.resolve(
    path === '/review/accept' ? { accepted: body.ids.length, guessed: body.ids } : { restored: 1 }));
});

const open = () => render(<MemoryRouter><Activity /></MemoryRouter>);

function swipe(el, from, to) {
  fireEvent.pointerDown(el, { clientX: from, clientY: 10 });
  fireEvent.pointerUp(el, { clientX: to, clientY: 12 });
}

describe('swipe right to approve', () => {
  it('approves the guess on a Need you row, says so, and Undo makes it a guess again', async () => {
    open();
    const row = (await screen.findByRole('button', { name: /^Joe Coffee/ })).closest('.swipe-row');
    swipe(row, 100, 260);
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/review/accept', { ids: ['a'] }));
    expect(await screen.findByText('Approved: Joe Coffee, Eating out')).toBeTruthy();
    // It stays where it is, no longer a guess.
    expect(screen.getByRole('button', { name: /^Joe Coffee/ }).textContent).not.toMatch(/Claude's guess/);
    fireEvent.click(screen.getByRole('button', { name: /^Undo(:|$)/ }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/review/unaccept', { ids: ['a'], guessed: ['a'] }));
  });

  it('a swipe left still offers Looked over, and approves nothing', async () => {
    open();
    const row = (await screen.findByRole('button', { name: /^Joe Coffee/ })).closest('.swipe-row');
    swipe(row, 260, 100);
    expect(within(row).getByRole('button', { name: 'Looked over' })).toBeTruthy();
    expect(money.post).not.toHaveBeenCalledWith('/review/accept', expect.anything());
  });

  it('a guess with no category has nothing to approve', async () => {
    open();
    const row = (await screen.findByRole('button', { name: /^Mystery/ })).closest('.swipe-row');
    swipe(row, 100, 260);
    expect(money.post).not.toHaveBeenCalledWith('/review/accept', expect.anything());
  });
});

describe('one at a time', () => {
  async function cards() {
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'One at a time' }));
    return screen.getByRole('group', { name: 'One at a time' });
  }

  it('shows the newest guess with what Claude guessed, and Approve goes to the next', async () => {
    const card = await cards();
    expect(within(card).getByText('Joe Coffee')).toBeTruthy();
    expect(within(card).getByText('Eating out')).toBeTruthy();
    expect(within(card).getByText('3 to go')).toBeTruthy();
    fireEvent.click(within(card).getByRole('button', { name: 'Approve' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/review/accept', { ids: ['a'] }));
    expect(await within(card).findByText('Uniqlo')).toBeTruthy();
    expect(within(card).getByText('2 to go')).toBeTruthy();
  });

  it('Skip leaves it for later; a swipe left skips and a swipe right approves', async () => {
    const card = await cards();
    fireEvent.click(within(card).getByRole('button', { name: 'Skip' }));
    expect(within(card).getByText('Uniqlo')).toBeTruthy();
    swipe(card.querySelector('.money-onecard-body'), 100, 260);
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/review/accept', { ids: ['b'] }));
    expect(await within(card).findByText('Mystery')).toBeTruthy();
    // No guess to approve: Approve waits for a category.
    expect(within(card).getByRole('button', { name: 'Approve' }).disabled).toBe(true);
    swipe(card.querySelector('.money-onecard-body'), 260, 100);
    expect(within(card).getByText('Nothing left to look over here.')).toBeTruthy();
    expect(money.post).not.toHaveBeenCalledWith('/review/accept', { ids: ['c'] });
  });

  it('Approve this shop approves it and the shop\u2019s other ones, says so, and Undo puts the rule away too', async () => {
    money.post.mockImplementation((path) => Promise.resolve(path === '/review/accept'
      ? { accepted: 1, guessed: ['a'], ids: ['a', 'x1', 'x2'], rules: [7], shops: 1, earlier: 2 } : { restored: 3 }));
    const card = await cards();
    fireEvent.click(within(card).getByRole('button', { name: 'Approve this shop' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/review/accept', { ids: ['a'], shops: true }));
    expect(await screen.findByText(/Approved: Joe Coffee, Eating out · 2 earlier from the same shop · that shop sorts itself from now on/))
      .toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /^Undo(:|$)/ }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/review/unaccept',
      { ids: ['a', 'x1', 'x2'], guessed: ['a'], rules: [7] }));
  });

  it('a plain Approve still approves just the one', async () => {
    const card = await cards();
    fireEvent.click(within(card).getByRole('button', { name: 'Approve' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/review/accept', { ids: ['a'] }));
    expect(money.post).not.toHaveBeenCalledWith('/review/accept', expect.objectContaining({ shops: true }));
  });

  it('Change opens the purchase at its category', async () => {
    const card = await cards();
    fireEvent.click(within(card).getByRole('button', { name: 'Change' }));
    // The select is drawn before its value is set (the late-effects run, Nov 20): waited for.
    const select = await screen.findByLabelText('Category');
    await waitFor(() => expect(select.value).toBe('eating_out'));
    expect(screen.getByRole('heading', { name: /Joe Coffee/ })).toBeTruthy();
  });

  it('Undo brings the card back first', async () => {
    const card = await cards();
    fireEvent.click(within(card).getByRole('button', { name: 'Approve' }));
    expect(await within(card).findByText('Uniqlo')).toBeTruthy();
    // The server has it as a guess again once Undo reads To look over.
    fireEvent.click(screen.getByRole('button', { name: /^Undo(:|$)/ }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/review/unaccept', { ids: ['a'], guessed: ['a'] }));
    expect(await within(screen.getByRole('group', { name: 'One at a time' })).findByText('Joe Coffee')).toBeTruthy();
  });

  it('Show the list goes back to the rows', async () => {
    await cards();
    fireEvent.click(screen.getByRole('button', { name: 'Show the list' }));
    expect(screen.queryByRole('group', { name: 'One at a time' })).toBeNull();
    expect(screen.getByRole('button', { name: /^Uniqlo/ })).toBeTruthy();
  });
});
