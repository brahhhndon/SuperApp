/**
 * Goals and money set aside (roadmap X10): progress, a month needed and
 * on-track words; add, note an amount and remove, each with Undo.
 */
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import Goals, { goalWords } from './Goals.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const JAPAN = {
  id: 1, name: 'Japan', target: 3000, due: '2027-05-08', account: null, has: 300, to_go: 2700, progress: 0.1,
  monthly: 544.12, months_left: 5, behind_by: 197.24, ahead_by: null, state: 'behind',
  amounts: [{ id: 7, day: '2026-11-20', amount: 300 }],
};
const HOUSE = {
  id: 2, name: 'House', target: 20000, due: null, account: { id: 'hysa', name: 'High yield', mask: '0042', owner: 'me' },
  has: 4000, to_go: 16000, progress: 0.2, monthly: null, state: 'no_date', amounts: [],
};
const ACCOUNTS = [{ id: 'hysa', name: 'High yield', mask: '0042', owner: 'me', balance: 4000, goal_id: 2 },
  { id: 'both', name: 'Joint savings', mask: '0099', owner: 'both', balance: 1500, goal_id: null }];

let list;
beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  list = { items: [JAPAN, HOUSE], accounts: ACCOUNTS };
  money.get.mockImplementation(() => Promise.resolve(list));
});

describe('goalWords', () => {
  it('says where a goal stands in words', () => {
    expect(goalWords(JAPAN)).toBe('Behind by $197 · $544 a month gets there by Sat May 8, 2027');
    expect(goalWords({ ...JAPAN, state: 'on_track' })).toBe('On track · $544 a month gets there by Sat May 8, 2027');
    expect(goalWords({ ...JAPAN, state: 'past', due: '2026-11-01' })).toBe('Its date, Sun Nov 1, 2026, has passed · $2,700 to go');
    expect(goalWords(HOUSE)).toBe('$16,000 to go · no date set');
    expect(goalWords({ ...HOUSE, state: 'reached' })).toBe('Reached');
  });
});

describe('Goals', () => {
  it('lists each goal with its progress and words, and folds to how many are on track', async () => {
    render(<Goals />);
    const card = await screen.findByRole('region', { name: /Goals/ }, { timeout: 5000 });
    const japan = within(card).getByRole('button', { name: /^Japan: \$300 of \$3,000, Behind by \$197/ });
    expect(japan.textContent).toContain('$300 of $3,000 · 10%');
    expect(within(card).getByRole('img', { name: '$4,000 of $20,000, 20%' })).toBeTruthy();
    fireEvent.click(within(card).getByRole('button', { name: /^Goals/, expanded: true }));
    expect(await within(card).findByText('0 of 1 with a date on track')).toBeTruthy();
  });

  it('adds a goal, with Undo', async () => {
    money.post.mockResolvedValue({ ...JAPAN, id: 3, name: 'Couch' });
    money.del.mockResolvedValue({ ok: true });
    render(<Goals />);
    fireEvent.click(await screen.findByRole('button', { name: 'Add a goal' }, { timeout: 5000 }));
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Couch' } });
    fireEvent.change(screen.getByLabelText('Target'), { target: { value: '$1,200' } });
    fireEvent.change(screen.getByLabelText('Already set aside (optional)'), { target: { value: '100' } });
    // An account another goal is funded by can't be picked twice.
    expect(within(screen.getByLabelText('Funded by')).getByRole('option', { name: /High yield/ }).disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Add' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/goals',
      { name: 'Couch', target: 1200, due: null, account_id: null, saved: 100 }));
    fireEvent.click(await screen.findByRole('button', { name: 'Undo' }, { timeout: 5000 }));
    await waitFor(() => expect(money.del).toHaveBeenCalledWith('/goals/3'));
  });

  it('notes an amount put aside from the goal’s sheet, with Undo', async () => {
    money.post.mockResolvedValue({ goal: JAPAN, amount_id: 9 });
    money.del.mockResolvedValue(JAPAN);
    render(<Goals />);
    fireEvent.click(await screen.findByRole('button', { name: /^Japan:/ }, { timeout: 5000 }));
    const sheet = await screen.findByRole('dialog', {}, { timeout: 5000 });
    fireEvent.change(within(sheet).getByLabelText('An amount'), { target: { value: '50' } });
    fireEvent.click(within(sheet).getByRole('button', { name: 'Put aside' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/goals/1/amounts', { amount: 50 }));
    fireEvent.click(await screen.findByRole('button', { name: 'Undo' }, { timeout: 5000 }));
    await waitFor(() => expect(money.del).toHaveBeenCalledWith('/goals/1/amounts/9'));
  });

  it('a goal funded by an account reads its balance, and offers no amounts to note', async () => {
    render(<Goals />);
    fireEvent.click(await screen.findByRole('button', { name: /^House:/ }, { timeout: 5000 }));
    const sheet = await screen.findByRole('dialog', {}, { timeout: 5000 });
    expect(sheet.textContent).toContain('Funded by High yield ••0042: its balance');
    expect(sheet.textContent).toContain('Read only.');
    expect(within(sheet).queryByLabelText('An amount')).toBeNull();
  });

  it('Put aside sends once for a double tap, and a noted amount can be removed, with Undo (review, Dec 24 2026)', async () => {
    let answer;
    money.post.mockImplementationOnce(() => new Promise((ok) => { answer = ok; }));
    money.del.mockResolvedValue(JAPAN);
    render(<Goals />);
    fireEvent.click(await screen.findByRole('button', { name: /^Japan:/ }, { timeout: 5000 }));
    const sheet = await screen.findByRole('dialog', {}, { timeout: 5000 });
    fireEvent.change(within(sheet).getByLabelText('An amount'), { target: { value: '50' } });
    const put = within(sheet).getByRole('button', { name: 'Put aside' });
    fireEvent.click(put);
    fireEvent.click(put);
    expect(money.post).toHaveBeenCalledTimes(1);
    await act(async () => { answer({ goal: JAPAN, amount_id: 9 }); });
    money.post.mockResolvedValue({ goal: JAPAN, amount_id: 10 });
    fireEvent.click(await within(sheet).findByRole('button', { name: /^Remove the amount put aside on .*\$300/ }));
    await waitFor(() => expect(money.del).toHaveBeenCalledWith('/goals/1/amounts/7'));
    // The Put aside message has an Undo too, and stays until this one replaces it.
    await screen.findByText(/^Removed .*\$300.* from Japan/);
    fireEvent.click(await screen.findByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenLastCalledWith('/goals/1/amounts', { amount: 300, day: '2026-11-20' }));
  });

  it('a goal whose account is hidden now says so, and a name-only edit sends the account back as it was', async () => {
    const hidden = { ...HOUSE, account: null, unlinked: { id: 'hysa', why: 'hidden' }, has: 0, progress: 0 };
    list = { items: [JAPAN, hidden], accounts: [ACCOUNTS[1]] };
    money.patch.mockResolvedValue({ goal: { ...hidden, name: 'A house' }, undo: {} });
    render(<Goals />);
    fireEvent.click(await screen.findByRole('button', { name: /^House:/ }, { timeout: 5000 }));
    const sheet = await screen.findByRole('dialog', {}, { timeout: 5000 });
    expect(sheet.textContent).toContain('Its account is hidden now, so its balance doesn’t count toward this goal.');
    expect(within(sheet).queryByLabelText('An amount')).toBeNull();
    fireEvent.click(within(sheet).getByRole('button', { name: 'Edit' }));
    fireEvent.change(within(sheet).getByLabelText('Name'), { target: { value: 'A house' } });
    fireEvent.click(within(sheet).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/goals/2',
      { name: 'A house', target: 20000, due: null, account_id: 'hysa' }));
  });

  it('says what a goal is when there are none', async () => {
    list = { items: [], accounts: [] };
    render(<Goals />);
    expect(await screen.findByText(/Nothing here moves money/, {}, { timeout: 5000 })).toBeTruthy();
  });
});
