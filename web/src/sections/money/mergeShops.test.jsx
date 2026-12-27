/**
 * Merged shops and the bank's own words (roadmap X5): "Merge with…" from a
 * shop's sheet or a purchase's, finding the other shop by words sent in the
 * body, choosing whose name stays, with Undo; Settings' list with Unmerge;
 * and Activity's per-device "Show the bank's text", never for a private
 * purchase.
 */
import { useState } from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import Activity from './Activity.jsx';
import MergedShops from './MergedShops.jsx';
import TransactionSheet from './TransactionSheet.jsx';
import { TopShops } from './SpendingCharts.jsx';
import { txBankText } from './lib.js';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const UNDO = [{ merchant_key: 'e:bbc', into_key: null, name: '' }];
const history = Array.from({ length: 12 }, (_, i) => ({ month: `2026-${String(i + 1).padStart(2, '0')}`, spent: 0 }));
const SHOP = (over = {}) => ({ key: 'e:bb', name: 'Blue Bottle', bank_name: null, name_id: null, month: '2026-11',
  total: 20, count: 3, first: '2026-09-04', rule: null, purchases: [], history, merged: [], ...over });

beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  try { localStorage.clear(); } catch { /* none */ }
});

describe('Merge with… on a shop’s sheet', () => {
  let shop;
  beforeEach(() => {
    shop = SHOP();
    money.get.mockImplementation((path) => Promise.resolve(path === '/spending/shops' ? { items: [
      { name: 'Blue Bottle', spent: 13, count: 2, private: false, key: 'e:bb' },
    ] } : path === '/shops/e%3Abb' ? shop : null));
    money.post.mockImplementation((path, body) => {
      if (path === '/shops/find') {
        return Promise.resolve({ items: body.q === 'zzz' ? [] : [{ key: 'e:bbc', name: 'Blue Bottle Coffee Inc', count: 2 }] });
      }
      if (path === '/shop-merges') {
        shop = SHOP({ count: 5, merged: [{ key: 'e:bbc', name: 'Blue Bottle Coffee Inc' }] });
        return Promise.resolve({ ok: true, into: 'e:bb', name: 'Blue Bottle', undo: UNDO });
      }
      if (path === '/shop-merges/undo' || path === '/shop-merges/unmerge') {
        shop = SHOP();
        return Promise.resolve({ ok: true, undo: [{ merchant_key: 'e:bbc', into_key: 'e:bb', name: 'Blue Bottle' }] });
      }
      return Promise.resolve({});
    });
  });

  it('finds the other shop by words in the body, keeps this name, lists it merged, and Undo parts them', async () => {
    render(<MemoryRouter><TopShops month="2026-11" /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: /^Blue Bottle: \$13/ }));
    const sheet = await screen.findByRole('dialog', { name: 'Blue Bottle' });
    fireEvent.click(await within(sheet).findByRole('button', { name: 'Merge with…' }));
    const box = within(sheet).getByLabelText('Find the other shop');
    fireEvent.change(box, { target: { value: 'zzz' } });
    expect(await within(sheet).findByText('No other shop matches.')).toBeTruthy();
    expect(money.post).toHaveBeenCalledWith('/shops/find', { q: 'zzz', not: 'e:bb' });
    // Never in an address.
    expect(money.get.mock.calls.some(([p]) => String(p).includes('zzz'))).toBe(false);
    fireEvent.change(box, { target: { value: 'blue' } });
    fireEvent.click(await within(sheet).findByRole('button', { name: /Blue Bottle Coffee Inc/ }));
    fireEvent.click(within(sheet).getByRole('button', { name: 'Keep “Blue Bottle”' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/shop-merges', { merchant_key: 'e:bbc', into: 'e:bb' }));
    expect(await within(sheet).findByText('“Blue Bottle Coffee Inc” and “Blue Bottle” are one shop now, “Blue Bottle”')).toBeTruthy();
    const merged = await within(sheet).findByRole('list', { name: 'Shops merged into this one' });
    expect(within(merged).getByText('Blue Bottle Coffee Inc')).toBeTruthy();
    fireEvent.click(within(sheet).getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/shop-merges/undo', { before: UNDO }));
    await waitFor(() => expect(within(sheet).queryByRole('list', { name: 'Shops merged into this one' })).toBeNull());
  });

  it('keeping the other’s name merges this one into it', async () => {
    render(<MemoryRouter><TopShops month="2026-11" /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: /^Blue Bottle: \$13/ }));
    const sheet = await screen.findByRole('dialog', { name: 'Blue Bottle' });
    fireEvent.click(await within(sheet).findByRole('button', { name: 'Merge with…' }));
    fireEvent.click(await within(sheet).findByRole('button', { name: /Blue Bottle Coffee Inc/ }));
    fireEvent.click(within(sheet).getByRole('button', { name: 'Keep “Blue Bottle Coffee Inc”' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/shop-merges', { merchant_key: 'e:bb', into: 'e:bbc' }));
  });

  it('merged away, the sheet of the shop it became still says so and has the Undo (review, Dec 24 2026)', async () => {
    money.get.mockImplementation((path) => Promise.resolve(path === '/spending/shops' ? { items: [
      { name: 'Blue Bottle', spent: 13, count: 2, private: false, key: 'e:bb' },
    ] } : path === '/shops/e%3Abbc' ? SHOP({ key: 'e:bbc', name: 'Blue Bottle Coffee Inc' }) : path === '/shops/e%3Abb' ? shop : null));
    const find = money.post.getMockImplementation();
    money.post.mockImplementation((path, body) => (path === '/shop-merges'
      ? Promise.resolve({ ok: true, into: 'e:bbc', name: 'Blue Bottle Coffee Inc', undo: UNDO }) : find(path, body)));
    render(<MemoryRouter><TopShops month="2026-11" /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: /^Blue Bottle: \$13/ }));
    const first = await screen.findByRole('dialog', { name: 'Blue Bottle' });
    fireEvent.click(await within(first).findByRole('button', { name: 'Merge with…' }));
    fireEvent.click(await within(first).findByRole('button', { name: /Blue Bottle Coffee Inc/ }));
    fireEvent.click(within(first).getByRole('button', { name: 'Keep “Blue Bottle Coffee Inc”' }));
    const became = await screen.findByRole('dialog', { name: 'Blue Bottle Coffee Inc' });
    expect(await within(became).findByText(/are one shop now/)).toBeTruthy();
    fireEvent.click(within(became).getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/shop-merges/undo', { before: UNDO }));
    expect(await screen.findByRole('dialog', { name: 'Blue Bottle' })).toBeTruthy();
  });

  it('a merged one is unmerged from the sheet, with Undo', async () => {
    shop = SHOP({ merged: [{ key: 'e:bbc', name: 'Blue Bottle Coffee Inc' }] });
    render(<MemoryRouter><TopShops month="2026-11" /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: /^Blue Bottle: \$13/ }));
    const sheet = await screen.findByRole('dialog', { name: 'Blue Bottle' });
    fireEvent.click(await within(sheet).findByRole('button', { name: 'Unmerge Blue Bottle Coffee Inc' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/shop-merges/unmerge', { merchant_key: 'e:bbc' }));
    expect(await within(sheet).findByText('Blue Bottle Coffee Inc is its own shop again')).toBeTruthy();
  });
});

describe('Merge with… on a purchase', () => {
  const TX = { id: 't1', date: '2026-10-28', amount: 7, name: 'BLUE BOTTLE COFFEE INC', merchant_name: 'Blue Bottle Coffee Inc',
    merchant_key: 'e:bbc', shown_name: 'Blue Bottle Coffee Inc', shop_rename: null, own_name: '', kind: 'spend',
    category: 'eating_out', category_name: 'Eating out', category_source: 'you', guess: 0, account_name: 'Amex',
    private: false, pending: 0, note: '', shared: 0, looked_at: '2026-10-29' };
  function Sheet({ tx: first, onMerged }) {
    const [tx, setTx] = useState(first);
    return <MemoryRouter><TransactionSheet tx={tx} onClose={() => {}} onChanged={setTx} onRenamed={setTx} onMerged={onMerged} /></MemoryRouter>;
  }
  beforeEach(() => {
    money.get.mockImplementation((path) => Promise.resolve(
      path === '/categories' ? { items: [] } : path === '/labels' ? { items: [] } : path.endsWith('/rule') ? { rule: null }
        : path.endsWith('/repeats') ? { stream: null, others: [] }
          : path === '/transactions/t1' ? { ...TX, shown_name: 'Blue Bottle', shop_rename: 'Blue Bottle' } : {}));
    money.post.mockImplementation((path) => Promise.resolve(path === '/shops/find'
      ? { items: [{ key: 'e:bb', name: 'Blue Bottle', count: 3 }] }
      : { ok: true, into: 'e:bb', name: 'Blue Bottle', undo: UNDO }));
  });

  it('merges its shop into another and reads its new name; never offered on a private one', async () => {
    const onMerged = vi.fn();
    const { unmount } = render(<Sheet tx={TX} onMerged={onMerged} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Merge with…' }));
    fireEvent.click(await screen.findByRole('button', { name: /^Blue Bottle/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Keep “Blue Bottle”' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/shop-merges', { merchant_key: 'e:bbc', into: 'e:bb' }));
    expect(await screen.findByRole('dialog', { name: 'Blue Bottle' })).toBeTruthy();
    expect(onMerged).toHaveBeenCalled();
    unmount();
    render(<Sheet tx={{ ...TX, private: true, shown_name: 'A gift', merchant_name: null, merchant_key: null }} />);
    await screen.findByRole('dialog');
    expect(screen.queryByRole('button', { name: 'Merge with…' })).toBeNull();
  });
});

describe('Settings › Merged shops', () => {
  it('lists each with what it counts as, and Unmerge has an Undo; a private one is only counted', async () => {
    money.get.mockResolvedValue({ items: [{ key: 'e:bbc', into: 'e:bb', bank_name: 'Blue Bottle Coffee Inc',
      name: 'Blue Bottle', count: 2 }], hidden: 1 });
    money.post.mockResolvedValue({ ok: true, undo: [{ merchant_key: 'e:bbc', into_key: 'e:bb', name: 'Blue Bottle' }] });
    render(<MergedShops />);
    const card = await screen.findByRole('region', { name: /^Merged shops/ });
    const toggle = within(card).getByRole('button', { name: /^Merged shops/ });
    if (toggle.getAttribute('aria-expanded') === 'false') fireEvent.click(toggle);
    expect(await within(card).findByText('Counts as Blue Bottle · 2 purchases')).toBeTruthy();
    expect(within(card).getByText('1 more involves a shop kept private.')).toBeTruthy();
    fireEvent.click(within(card).getByRole('button', { name: 'Unmerge Blue Bottle Coffee Inc' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/shop-merges/unmerge', { merchant_key: 'e:bbc' }));
    fireEvent.click(await within(card).findByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenLastCalledWith('/shop-merges/undo',
      { before: [{ merchant_key: 'e:bbc', into_key: 'e:bb', name: 'Blue Bottle' }] }));
  });
});

describe('Show the bank’s text', () => {
  const ROW = (over) => ({ id: 'a', date: '2026-11-02', amount: 7, name: 'SQ *BLUE BOTTLE', merchant_name: 'Blue Bottle',
    shown_name: 'Blue Bottle', kind: 'spend', category: 'eating_out', category_name: 'Eating out', category_source: 'you',
    guess: 0, account_name: 'Amex', private: false, pending: 0, looked_at: '2026-11-03', merchant_key: 'e:bb', ...over });
  const ITEMS = [
    ROW({ original_description: 'SQ *BLUE BOTTLE 0423 NEW YORK NY' }),
    ROW({ id: 'b', name: 'TST* JOES PIZZA', merchant_name: 'Joe’s Pizza', shown_name: 'Joe’s', merchant_key: 'e:joe' }),
    ROW({ id: 'c', name: 'A gift', shown_name: 'A gift', merchant_name: null, merchant_key: null, private: true,
      original_description: null }),
  ];
  beforeEach(() => {
    money.get.mockImplementation((path) => Promise.resolve(
      path === '/activity' ? { items: ITEMS, next: null, sort: 'newest', summary: { count: 3, spent: 21, income: 0, net: -21, unreviewed: 0 } }
        : path === '/review' ? { need_you: [], need_count: 0, sorted: [], sorted_count: 0, auto: null }
          : path === '/overview' ? { accounts: [] } : path === '/categories' ? { items: [] } : {}));
  });

  it('shows what the bank wrote, else its line, never for a private one, and stays on for this device', async () => {
    const { unmount } = render(<MemoryRouter><Activity /></MemoryRouter>);
    expect(await screen.findByRole('button', { name: /^Joe’s/ })).toBeTruthy();
    const toggle = screen.getByRole('switch', { name: 'Show the bank’s text' });
    expect(toggle.checked).toBe(false);
    fireEvent.click(toggle);
    expect(screen.getByRole('button', { name: /^SQ \*BLUE BOTTLE 0423 NEW YORK NY/ })).toBeTruthy();
    expect(screen.getByRole('button', { name: /^TST\* JOES PIZZA/ })).toBeTruthy();
    expect(screen.getByRole('button', { name: /^A gift/ })).toBeTruthy();
    unmount();
    render(<MemoryRouter><Activity /></MemoryRouter>);
    expect(await screen.findByRole('button', { name: /^TST\* JOES PIZZA/ })).toBeTruthy();
    expect(screen.getByRole('switch', { name: 'Show the bank’s text' }).checked).toBe(true);
  });

  it('a private purchase keeps its label even if its bank text reached the screen', () => {
    expect(txBankText({ private: true, shown_name: 'A gift', name: 'A gift', original_description: 'CATBIRD NYC' })).toBe('A gift');
    expect(txBankText({ private: false, shown_name: 'Joe’s', name: 'TST* JOES' })).toBe('TST* JOES');
  });
});
