/**
 * Work half done on a sheet is never dropped in silence (web review, Dec 28 2026): coming back
 * online waits for it, a note whose save is still going holds the sheet open until the server
 * answers, and what one sheet said doesn't come back on a later one.
 */
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { useState } from 'react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import MoneyApp from './App.jsx';
import ShopSheet from './ShopSheet.jsx';
import TransactionSheet from './TransactionSheet.jsx';
import { useHeldReread } from './heldReread.js';
import { setPartnerName } from './lib.js';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), put: vi.fn(), del: vi.fn() } };
});

const TX = (over = {}) => ({
  id: 't1', date: '2026-11-02', amount: 64, name: 'WHOLE FOODS #10', merchant_name: 'Whole Foods', merchant_key: 'wf',
  kind: 'spend', category: 'groceries', category_name: 'Groceries', category_source: 'you', guess: 0,
  account_name: 'Amex', account_mask: '1004', private: false, pending: 0, note: '', shared: 0,
  looked_at: '2026-11-03T10:00:00Z', split: 0, ...over,
});
const history = Array.from({ length: 12 }, (_, i) => ({ month: `2026-${String(i + 1).padStart(2, '0')}`, spent: 0 }));
const SHOP = (key, name) => ({ key, name, bank_name: null, name_id: null, month: '2026-11', total: 20, count: 3,
  first: '2026-09-04', rule: null, purchases: [], history, merged: [] });

// Need you with one guess in it.
const withNeed = (get) => (path, ...rest) => (path === '/review'
  ? Promise.resolve({ need_you: [TX({ guess: 1, looked_at: null, category_source: 'claude' })], need_count: 1, sorted: [TX({ id: 't2', guess: 1, looked_at: null })], sorted_count: 1, auto: null })
  : get(path, ...rest));
const reads = (path) => money.get.mock.calls.filter(([p]) => p === path).length;

beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  setPartnerName('Sam');
  // A ticked row asks for its preview after 150ms, which a slow run reaches.
  money.post.mockResolvedValue(null);
  money.get.mockImplementation((path) => Promise.resolve(
    path === '/status' ? { connected: true, synced_at: '2026-11-06T14:00:00Z', partner_name: 'Sam',
      logins: [{ id: 1, institution_name: 'Fabrikam', status: 'ok' }] }
      : path === '/categories' ? { items: [{ id: 'groceries', name: 'Groceries', kind: 'spend' }] }
        : path === '/labels' ? { items: [] }
          : path === '/activity' ? { items: [TX()], next: null, sort: 'newest', summary: { count: 1, spent: 64, income: 0 } }
            : path === '/review' ? { need_you: [], need_count: 0, sorted: [], sorted_count: 0, auto: null }
              : path === '/overview' ? { accounts: [] }
                : path.startsWith('/shops/') ? SHOP(decodeURIComponent(path.slice(7)), `Shop ${decodeURIComponent(path.slice(7))}`)
                  : path.endsWith('/tags') ? { tags: [], items: [], suggested: [] }
                    : path.endsWith('/rule') ? { rule: null } : path.endsWith('/repeats') ? { stream: null, others: [] } : {}));
});

describe('back online with something half typed', () => {
  afterEach(() => { vi.useRealTimers(); });
  const back = () => act(async () => { globalThis.dispatchEvent(new Event('superapp:back')); });
  const openNote = async () => {
    render(<MemoryRouter initialEntries={['/money#activity']}><MoneyApp /></MemoryRouter>);
    const rows = (await screen.findAllByRole('button', { name: /Whole Foods/ })).filter((b) => b.matches('.money-tx'));
    fireEvent.click(rows[rows.length - 1]);
    fireEvent.click(await screen.findByRole('button', { name: 'Your note, Add' }));
    fireEvent.change(screen.getByLabelText('Your note'), { target: { value: 'half a note' } });
  };

  it('Activity reads again at once, and keeps the sheet and its words', async () => {
    await openNote();
    const before = reads('/activity');
    await back();
    expect(screen.getByLabelText('Your note').value).toBe('half a note');
    expect(reads('/activity')).toBe(before + 1);
    expect(reads('/status')).toBe(2);
  });

  it('keeps the rows ticked, and reads again once they are let go', async () => {
    money.get.mockImplementation(withNeed(money.get.getMockImplementation()));
    render(<MemoryRouter initialEntries={['/money#activity']}><MoneyApp /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Select' }));
    const row = () => screen.getAllByRole('button', { name: /Whole Foods/ }).find((b) => b.matches('.money-tx[aria-pressed]'));
    fireEvent.click(row());
    expect(row().getAttribute('aria-pressed')).toBe('true');
    const before = reads('/activity');
    await back();
    expect(row().getAttribute('aria-pressed')).toBe('true');
    expect(reads('/activity')).toBe(before);
    fireEvent.click(row());
    await waitFor(() => expect(reads('/activity')).toBe(before + 1));
  });

  it('keeps the Undo of what was just done', async () => {
    money.get.mockImplementation(withNeed(money.get.getMockImplementation()));
    money.post.mockResolvedValue({ accepted: 1, guessed: ['t1'], ids: ['t1'] });
    render(<MemoryRouter initialEntries={['/money#activity']}><MoneyApp /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Accept 1' }));
    await screen.findByRole('button', { name: /^Undo/ });
    await back();
    expect(screen.getByRole('button', { name: /^Undo/ })).toBeTruthy();
  });

  it('another tab waits for what is typed, then is read again', async () => {
    let version = 0;
    function Page() {
      const [n, setN] = useState(0);
      const { ask, onTyped } = useHeldReread(() => { version += 1; setN((v) => v + 1); });
      return (
        <div onChangeCapture={onTyped}>
          <button type="button" onClick={ask}>back</button>
          <input key={n} aria-label="Amount" defaultValue="" onChange={() => {}} />
          <input type="search" aria-label="Find" defaultValue="" onChange={() => {}} />
        </div>
      );
    }
    render(<Page />);
    vi.useFakeTimers();
    fireEvent.change(screen.getByLabelText('Find'), { target: { value: 'x' } });
    fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '12' } });
    fireEvent.click(screen.getByText('back'));
    act(() => { vi.advanceTimersByTime(5000); });
    expect(version).toBe(0);
    expect(screen.getByLabelText('Amount').value).toBe('12');
    fireEvent.change(screen.getByLabelText('Amount'), { target: { value: '' } });
    act(() => { vi.advanceTimersByTime(1500); });
    expect(version).toBe(1);
    act(() => { vi.advanceTimersByTime(5000); });
    expect(version).toBe(1);
  });
});

describe('a note whose save is still going when the sheet is left', () => {
  let fail;
  let save;
  beforeEach(() => {
    money.patch.mockImplementation(() => new Promise((ok, no) => { save = ok; fail = no; }));
  });
  const type = async (props) => {
    render(<MemoryRouter><TransactionSheet tx={TX()} onClose={() => {}} onChanged={() => {}} {...props} /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Your note, Add' }));
    const box = screen.getByLabelText('Your note');
    fireEvent.change(box, { target: { value: 'Gift' } });
    // A tap elsewhere takes the keyboard off the note first, which starts its save.
    fireEvent.blur(box);
  };

  it('Close waits for the answer, and a failure keeps the sheet and says so', async () => {
    const onClose = vi.fn();
    await type({ onClose });
    fireEvent.click(screen.getByRole('button', { name: 'Close purchase' }));
    expect(onClose).not.toHaveBeenCalled();
    expect(money.patch).toHaveBeenCalledTimes(1);
    await act(async () => { fail(new Error('No connection')); });
    expect(await screen.findByText(/The note could not be saved\./)).toBeTruthy();
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByLabelText('Your note').value).toBe('Gift');
  });

  it('Close goes once it is saved, sent once', async () => {
    const onClose = vi.fn();
    await type({ onClose });
    fireEvent.click(screen.getByRole('button', { name: 'Close purchase' }));
    await act(async () => { save({ transaction: TX({ note: 'Gift' }) }); });
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
    expect(money.patch).toHaveBeenCalledTimes(1);
  });

  it('Open shop waits too', async () => {
    const onOpenShop = vi.fn();
    await type({ onOpenShop });
    fireEvent.click(screen.getByRole('button', { name: /^Open shop/ }));
    expect(onOpenShop).not.toHaveBeenCalled();
    await act(async () => { fail(new Error('No connection')); });
    expect(await screen.findByText(/The note could not be saved\./)).toBeTruthy();
    expect(onOpenShop).not.toHaveBeenCalled();
  });

  it('words typed while the first save is going are saved after it', async () => {
    const onClose = vi.fn();
    await type({ onClose });
    fireEvent.change(screen.getByLabelText('Your note'), { target: { value: 'Gift for Sam' } });
    fireEvent.click(screen.getByRole('button', { name: 'Close purchase' }));
    await act(async () => { save({ transaction: TX({ note: 'Gift' }) }); });
    await waitFor(() => expect(money.patch).toHaveBeenLastCalledWith('/transactions/t1', { note: 'Gift for Sam' }));
    expect(onClose).not.toHaveBeenCalled();
    await act(async () => { save({ transaction: TX({ note: 'Gift for Sam' }) }); });
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });
});

describe('what a merge said', () => {
  function Shops() {
    const [shop, setShop] = useState({ key: 'a', name: 'Shop a' });
    return (
      <MemoryRouter>
        {['b', 'c'].map((k) => <button type="button" key={k} onClick={() => setShop({ key: k, name: `Shop ${k}` })}>see {k}</button>)}
        <ShopSheet shop={shop} month="2026-11" onClose={() => setShop(null)} onSwitch={setShop} />
      </MemoryRouter>
    );
  }
  const see = (key) => fireEvent.click(screen.getByText(`see ${key}`));
  const close = async (name) => {
    fireEvent.click(within(await screen.findByRole('dialog', { name })).getByRole('button', { name: /^Close/ }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  };
  beforeEach(async () => {
    money.post.mockImplementation((path) => Promise.resolve(path === '/shops/find' ? { items: [{ key: 'b', name: 'Shop b', count: 2 }] }
      : path === '/shop-merges' ? { ok: true, into: 'b', name: 'Shop b', other: 'Shop b', undo: [{ merchant_key: 'a' }] } : {}));
    render(<Shops />);
    const a = await screen.findByRole('dialog', { name: 'Shop a' });
    fireEvent.click(await within(a).findByRole('button', { name: 'Merge with…' }));
    fireEvent.change(within(a).getByLabelText('Find the other shop'), { target: { value: 'shop b' } });
    fireEvent.click(await within(a).findByRole('button', { name: /Shop b/ }));
    fireEvent.click(within(a).getByRole('button', { name: 'Keep “Shop b”' }));
    expect(await within(await screen.findByRole('dialog', { name: 'Shop b' })).findByText(/are one shop now/)).toBeTruthy();
  });

  it('is gone after the sheet closed and another shop was looked at', async () => {
    await close('Shop b');
    see('c');
    await close('Shop c');
    see('b');
    const again = await screen.findByRole('dialog', { name: 'Shop b' });
    await within(again).findByRole('button', { name: 'Merge with…' });
    expect(within(again).queryByText(/are one shop now/)).toBeNull();
    expect(within(again).queryByRole('button', { name: 'Undo' })).toBeNull();
  });

  it('is gone when the same shop is opened again', async () => {
    await close('Shop b');
    see('b');
    const again = await screen.findByRole('dialog', { name: 'Shop b' });
    await within(again).findByRole('button', { name: 'Merge with…' });
    expect(within(again).queryByText(/are one shop now/)).toBeNull();
  });
});
