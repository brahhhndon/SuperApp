/**
 * The other menus that save as they change (review, Dec 28 2026): a rule's category, a card's
 * "Paid from" and what an account is. Letters typed on one, closed, wait for Enter (TypedSelect.jsx).
 */
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import PaidFrom from './PaidFrom.jsx';
import RulesList from './RulesList.jsx';
import Settings from './Settings.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const CATS = [['gifts', 'Gifts'], ['groceries', 'Groceries'], ['gym', 'Gym']].map(([id, name]) => ({ id, name, kind: 'spend' }));
const ACCOUNT = { id: 'a1', name: 'Everyday', mask: '0001', role: 'checking', current: 100, institution_name: 'Fabrikam', hidden: 0, owner: 'me' };
const SAVINGS = { ...ACCOUNT, id: 'a2', name: 'Rainy day', mask: '0002', role: 'savings' };
const SET = {
  '/settings': { cushion: '500', payday: 'auto', face_id: 'off' }, '/overview': { accounts: [ACCOUNT] },
  '/status': { plaid: { ready: true }, vault: { ready: true }, logins: [] }, '/categories': { items: CATS },
};

beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  money.get.mockImplementation((path) => Promise.resolve(SET[path] ?? { items: [] }));
  money.post.mockResolvedValue({ items: [] });
  money.patch.mockResolvedValue({});
});

const PLACES = [
  ['a rule', 'Category for Corner Shop', ['gifts', 'groceries'], 'Save as Groceries', '/rules/7', { category: 'groceries' }, () => {
    render(<RulesList rules={[{ id: 7, label: 'Corner Shop', category: 'gym' }]} nameRules={[]} categories={CATS} accounts={[]} />);
  }],
  ['Paid from', 'Paid from', ['a1', 'a2'], 'Save', '/accounts/c1', { paid_from: 'a2' }, () => {
    render(<PaidFrom card={{ id: 'c1', owner: 'me' }} accounts={[ACCOUNT, SAVINGS]} />);
    fireEvent.click(screen.getByRole('button', { name: /^Paid from/ }));
  }],
  ['what an account is', 'What Everyday is', ['card', 'savings'], 'Save as Savings', '/accounts/a1', { role: 'savings' }, () => {
    render(<MemoryRouter><Settings /></MemoryRouter>);
  }],
];
const letter = (select, key, value) => {
  fireEvent.keyDown(select, { key });
  fireEvent.change(select, { target: { value } });
};

describe.each(PLACES)('%s', (_, label, [first, last], button, path, body, show) => {
  const menu = async () => {
    await show();
    const select = await screen.findByLabelText(label);
    select.focus();
    return select;
  };

  it('saves nothing on a letter, then once on Enter, and keeps the keyboard', async () => {
    const select = await menu();
    letter(select, 'x', first);
    letter(select, 'y', last);
    await act(async () => {});
    expect(money.post).not.toHaveBeenCalled();
    expect(money.patch).not.toHaveBeenCalled();
    expect(select.value).toBe(last);
    fireEvent.keyDown(select, { key: 'Enter' });
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith(path, body));
    await waitFor(() => expect(screen.queryByText(/Not saved yet/)).toBeNull());
    expect(money.patch).toHaveBeenCalledTimes(1);
    expect(document.activeElement).toBe(select);
  });

  it('puts it back on Escape', async () => {
    const select = await menu();
    const was = select.value;
    letter(select, 'x', first);
    fireEvent.keyDown(select, { key: 'Escape' });
    expect(select.value).toBe(was);
    expect(screen.queryByText(/Not saved yet/)).toBeNull();
  });

  it('keeps what was typed when the save fails', async () => {
    money.patch.mockRejectedValue(new Error('No connection'));
    const select = await menu();
    letter(select, 'x', last);
    fireEvent.click(screen.getByRole('button', { name: button }));
    expect(await screen.findByText('No connection')).toBeTruthy();
    await waitFor(() => expect(select.value).toBe(last));
    expect(screen.getByRole('button', { name: button })).toBeTruthy();
  });

  it('a choice in the open menu saves at once', async () => {
    const select = await menu();
    fireEvent.pointerDown(select);
    fireEvent.change(select, { target: { value: last } });
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith(path, body));
  });
});

it('a bank that isn’t connected, found by typing, asks for its name and saves nothing', async () => {
  render(<PaidFrom card={{ id: 'c1', owner: 'me' }} accounts={[ACCOUNT]} />);
  fireEvent.click(screen.getByRole('button', { name: /^Paid from/ }));
  const select = screen.getByLabelText('Paid from');
  letter(select, 'a', '__other');
  expect(screen.queryByLabelText('Bank’s name')).toBeNull();
  fireEvent.keyDown(select, { key: 'Enter' });
  expect(await screen.findByLabelText('Bank’s name')).toBeTruthy();
  expect(money.patch).not.toHaveBeenCalled();
});
