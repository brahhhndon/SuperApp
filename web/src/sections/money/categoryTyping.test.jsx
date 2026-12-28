/**
 * Typing on an opened purchase's category menu (usability review, Dec 27 2026):
 * letters find a category, and only Enter or Save saves it.
 */
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { useState } from 'react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import TransactionSheet from './TransactionSheet.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), put: vi.fn(), del: vi.fn() } };
});
vi.mock('./faceid.js', async (real) => {
  const actual = await real();
  return { ...actual, useFaceId: () => ({ ready: null, check: vi.fn() }) };
});

const CATS = [['gifts', 'Gifts'], ['groceries', 'Groceries'], ['gym', 'Gym']].map(([id, name]) => ({ id, name, kind: 'spend' }));
const START = {
  id: 't1', date: '2026-11-02', amount: 64, name: 'CORNER SHOP', merchant_name: 'Corner Shop', merchant_key: 'cs', kind: 'spend',
  category: 'gym', category_name: 'Gym', guess: 0, private: false, pending: 0, note: '', shared: 0, looked_at: '2026-11-03', split: 0,
};
const onClose = vi.fn();

function Held() {
  const [tx, setTx] = useState(START);
  return <MemoryRouter><TransactionSheet tx={tx} onClose={onClose} onChanged={setTx} focus="category" /></MemoryRouter>;
}

beforeEach(() => {
  vi.restoreAllMocks();
  vi.clearAllMocks();
  money.get.mockImplementation((path) => Promise.resolve(
    path === '/categories' ? { items: CATS } : path === '/labels' ? { items: [] }
      : path.endsWith('/tags') ? { tags: [], items: [], suggested: [] }
        : path.endsWith('/rule') ? { rule: null } : path.endsWith('/repeats') ? { stream: null, others: [] } : {}));
  money.patch.mockImplementation((path, body) => Promise.resolve({ transaction: { ...START, ...body, category_name: '' }, offer_rule: null }));
});

const open = async () => {
  render(<Held />);
  const select = await screen.findByLabelText('Category');
  await waitFor(() => expect(within(select).getByRole('option', { name: 'Groceries' })).toBeTruthy());
  select.focus();
  return select;
};
// As a Mac's closed menu answers a letter: the key, then the value it moved to.
const letter = (select, key, value) => {
  fireEvent.keyDown(select, { key });
  fireEvent.change(select, { target: { value } });
};

describe('letters typed on the category menu', () => {
  it('save nothing until Enter, then save once and keep the keyboard there', async () => {
    const select = await open();
    letter(select, 'g', 'gifts');
    letter(select, 'r', 'groceries');
    expect(select.value).toBe('groceries');
    expect(money.patch).not.toHaveBeenCalled();
    fireEvent.keyDown(select, { key: 'Enter' });
    expect(select.disabled).toBe(false);
    await screen.findByText('Moved to Groceries');
    expect(money.patch).toHaveBeenCalledTimes(1);
    expect(money.patch).toHaveBeenCalledWith('/transactions/t1', { category: 'groceries' });
    expect(document.activeElement).toBe(select);
    expect(screen.queryByText(/Not saved yet/)).toBeNull();
  });

  it('save with the button too', async () => {
    const select = await open();
    letter(select, 'g', 'gifts');
    const button = screen.getByRole('button', { name: 'Save as Gifts' });
    button.focus();
    fireEvent.click(button);
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/transactions/t1', { category: 'gifts' }));
    await screen.findByText('Moved to Gifts');
    await waitFor(() => expect(button.isConnected).toBe(false));
    // The button is gone: the keyboard is on the menu, not lost.
    expect(document.activeElement).toBe(select);
  });

  it('a space inside a name is one of them, not the menu opening', async () => {
    const select = await open();
    letter(select, 'g', 'gifts');
    letter(select, ' ', 'groceries');
    expect(money.patch).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Save as Groceries' })).toBeTruthy();
  });

  it('go on Escape, and the sheet stays', async () => {
    const select = await open();
    letter(select, 'g', 'gifts');
    fireEvent.keyDown(select, { key: 'Escape' });
    expect(select.value).toBe('gym');
    expect(screen.queryByRole('button', { name: /^Discard/ })).toBeNull();
    expect(onClose).not.toHaveBeenCalled();
    expect(money.patch).not.toHaveBeenCalled();
  });

  it('ask before they are dropped by closing', async () => {
    const select = await open();
    letter(select, 'g', 'gifts');
    fireEvent.click(screen.getByRole('button', { name: 'Close purchase' }));
    expect(await screen.findByText('The new category isn’t saved.')).toBeTruthy();
    expect(onClose).not.toHaveBeenCalled();
  });

  it('stay when the save fails', async () => {
    money.patch.mockRejectedValue(new Error('No connection'));
    const select = await open();
    letter(select, 'g', 'gifts');
    await act(async () => { fireEvent.keyDown(select, { key: 'Enter' }); });
    expect(await screen.findByText(/No connection/)).toBeTruthy();
    expect(select.value).toBe('gifts');
  });
});

describe('a choice made while another is saving', () => {
  let answers;
  beforeEach(() => {
    answers = [];
    money.patch.mockImplementation((path, body) => new Promise((ok) => {
      answers.push(() => ok({ transaction: { ...START, ...body, category_name: '' }, offer_rule: null }));
    }));
  });
  const choose = (select, value) => { fireEvent.pointerDown(select); fireEvent.change(select, { target: { value } }); };

  it('stays on screen and is saved next, the latest only', async () => {
    const select = await open();
    choose(select, 'gifts');
    choose(select, 'groceries');
    choose(select, '');
    expect(select.value).toBe('');
    expect(money.patch).toHaveBeenCalledTimes(1);
    await act(async () => { answers[0](); });
    await waitFor(() => expect(money.patch).toHaveBeenCalledTimes(2));
    expect(money.patch).toHaveBeenLastCalledWith('/transactions/t1', { category: null });
    expect(select.value).toBe('');
    await act(async () => { answers[1](); });
    expect(await screen.findByText('Moved to Not sorted')).toBeTruthy();
    expect(money.patch).toHaveBeenCalledTimes(2);
    expect(select.value).toBe('');
  });

  it('letters typed meanwhile are held, not dropped by the first answer', async () => {
    const select = await open();
    choose(select, 'gifts');
    letter(select, 'g', 'groceries');
    await act(async () => { answers[0](); });
    await screen.findByText('Moved to Gifts');
    expect(select.value).toBe('groceries');
    expect(screen.getByRole('button', { name: 'Save as Groceries' })).toBeTruthy();
    expect(money.patch).toHaveBeenCalledTimes(1);
  });
});

describe('a choice in the open menu', () => {
  it.each([['a tap', (s) => fireEvent.pointerDown(s)], ['Space', (s) => fireEvent.keyDown(s, { key: ' ' })]])(
    'by %s saves at once, even after letters', async (_, openMenu) => {
      const select = await open();
      letter(select, 'g', 'gifts');
      const later = Date.now() + 2000;
      vi.spyOn(Date, 'now').mockReturnValue(later);
      openMenu(select);
      fireEvent.change(select, { target: { value: 'groceries' } });
      await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/transactions/t1', { category: 'groceries' }));
      expect(money.patch).toHaveBeenCalledTimes(1);
      await screen.findByText('Moved to Groceries');
    });
});
