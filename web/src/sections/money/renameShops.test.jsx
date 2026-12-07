/**
 * Renamed shops (roadmap X5; 2026-11-07: "I'd like the option to
 * overwrite the name of a vendor (and save for future purchases)"): Rename
 * on a purchase, for every purchase from the shop or this one only, with
 * Undo; the bank's text beside it; never on a private purchase; and
 * Settings' list with Edit and Remove, each with Undo.
 */
import { useState } from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import TransactionSheet from './TransactionSheet.jsx';
import RenamedShops from './RenamedShops.jsx';
import { isRenamed, txName, txShop, withShopName } from './lib.js';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const BANK = 'TRADER JOE S #552 QPS';
const TX = {
  id: 't1', date: '2026-10-28', amount: 42, name: BANK, merchant_name: BANK, merchant_key: 'e:tj552',
  shown_name: BANK, shop_rename: null, own_name: '', kind: 'spend', category: 'groceries',
  category_name: 'Groceries', category_source: 'you', category_reason: '', guess: 0, account_name: 'Amex',
  account_mask: '1004', private: false, pending: 0, note: '', shared: 0, looked_at: '2026-10-29',
};
const SHOP = { ...TX, shown_name: 'Trader Joe’s', shop_rename: 'Trader Joe’s' };
const ONE = { ...TX, shown_name: 'Party food', own_name: 'Party food' };
const UNDO = { own_name: '', shop_name: null };

let renamed;
function Sheet({ tx: first }) {
  const [tx, setTx] = useState(first);
  return (
    <MemoryRouter>
      <TransactionSheet tx={tx} onClose={() => {}} onChanged={setTx}
        onRenamed={(t) => { renamed(t); setTx(t); }} />
    </MemoryRouter>
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  renamed = vi.fn();
  money.get.mockImplementation((path) => Promise.resolve(
    path === '/categories' ? { items: [{ id: 'groceries', name: 'Groceries', kind: 'spend' }] }
      : path === '/labels' ? { items: [] } : path.endsWith('/rule') ? { rule: null }
        : path.endsWith('/repeats') ? { stream: null, others: [] } : {}));
});

// The Name row (2026-11-08): the name it shows by, and it opens in place.
const openName = async () => fireEvent.click(await screen.findByRole('button', { name: /^Name, / }));

describe('Rename on a purchase', () => {
  it('names every purchase from the shop by default, says so, and Undo puts back what was there', async () => {
    money.post.mockImplementation((path) => Promise.resolve(path.endsWith('/undo')
      ? { transaction: TX } : { transaction: SHOP, undo: UNDO }));
    render(<Sheet tx={TX} />);
    await openName();
    const box = screen.getByLabelText('Name');
    expect(box.value).toBe(BANK);
    const which = screen.getByRole('group', { name: 'Rename which' });
    expect(within(which).getByRole('button', { name: `Every purchase from ${BANK}` }).getAttribute('aria-pressed')).toBe('true');
    expect(within(which).getByRole('button', { name: 'Just this one' }).getAttribute('aria-pressed')).toBe('false');
    expect(screen.getByText(/Past and future ones/)).toBeTruthy();
    fireEvent.change(box, { target: { value: 'Trader Joe’s' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/t1/name',
      { name: 'Trader Joe’s', scope: 'shop' }));
    expect(renamed).toHaveBeenCalledWith(SHOP);
    expect(await screen.findByText('Every purchase from this shop is now “Trader Joe’s”')).toBeTruthy();
    // Saved, the row closes and shows the new name; the bank's text stays under More.
    expect(screen.getByRole('button', { name: 'Name, Trader Joe’s' })).toBeTruthy();
    expect(screen.queryByLabelText('Name')).toBeNull();
    expect(screen.getByText('Bank’s text').closest('li').textContent).toBe(`Bank’s text ${BANK}`);
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenLastCalledWith('/transactions/t1/name/undo', UNDO));
    expect(renamed).toHaveBeenLastCalledWith(TX);
    expect(await screen.findByText('Undone')).toBeTruthy();
    expect(screen.getByRole('button', { name: `Name, ${BANK}` })).toBeTruthy();
  });

  it('can rename this purchase only', async () => {
    money.post.mockResolvedValue({ transaction: ONE, undo: UNDO });
    render(<Sheet tx={TX} />);
    await openName();
    fireEvent.click(screen.getByRole('button', { name: 'Just this one' }));
    expect(screen.getByText('The shop keeps its name.')).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Party food' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/t1/name',
      { name: 'Party food', scope: 'this' }));
    expect(await screen.findByText('This purchase is now “Party food”')).toBeTruthy();
    await openName();
    expect(screen.getByText(/Now renamed for this purchase only\./)).toBeTruthy();
  });

  it('takes the name back where it came from, and Cancel changes nothing', async () => {
    money.post.mockResolvedValue({ transaction: TX, undo: { own_name: 'Party food', shop_name: null } });
    render(<Sheet tx={ONE} />);
    await openName();
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(money.post).not.toHaveBeenCalled();
    expect(screen.queryByLabelText('Name')).toBeNull();
    await openName();
    fireEvent.click(screen.getByRole('button', { name: 'Use the bank’s name' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/t1/name', { name: '', scope: 'this' }));
    expect(await screen.findByText('Back to the bank’s name')).toBeTruthy();
  });

  it('a purchase with no shop is renamed by itself; a private one not at all', async () => {
    const { unmount } = render(<Sheet tx={{ ...TX, merchant_key: '' }} />);
    await openName();
    expect(screen.queryByRole('group', { name: 'Rename which' })).toBeNull();
    expect(screen.getByText('The shop keeps its name.')).toBeTruthy();
    unmount();
    render(<Sheet tx={{ ...TX, private: true, name: 'Surprise', shown_name: 'Surprise', merchant_name: null }} />);
    await screen.findByText('Category');
    expect(screen.queryByRole('button', { name: /^Name, / })).toBeNull();
    expect(screen.queryByText(/Bank’s text/)).toBeNull();
  });
});

describe('names in lists', () => {
  it('a row shows by its name, its shop by the shop’s', () => {
    expect(txName(SHOP)).toBe('Trader Joe’s');
    expect(txName({ ...ONE, shop_rename: 'Trader Joe’s' })).toBe('Party food');
    expect(txShop({ ...ONE, shop_rename: 'Trader Joe’s' })).toBe('Trader Joe’s');
    expect(isRenamed(TX)).toBe(false);
    expect(isRenamed({ ...SHOP, private: true })).toBe(false);
  });

  it('a shop’s new name reaches its other rows, not a private one or another shop’s', () => {
    const list = [
      TX, { ...TX, id: 't2' }, { ...TX, id: 't3', own_name: 'Wine', shown_name: 'Wine' },
      { ...TX, id: 't4', private: true, name: 'Gift', shown_name: 'Gift' },
      { ...TX, id: 't5', merchant_key: 'e:other', shown_name: 'Blue Bottle' },
    ];
    const after = withShopName(list, { ...SHOP });
    expect(after.map(txName)).toEqual(['Trader Joe’s', 'Trader Joe’s', 'Wine', 'Gift', 'Blue Bottle']);
    expect(withShopName(after, TX).map(txName)).toEqual([BANK, BANK, 'Wine', 'Gift', 'Blue Bottle']);
  });
});

describe('Settings: Renamed shops', () => {
  const ITEM = { id: 3, merchant_key: 'e:tj552', name: 'Trader Joe’s', bank_name: BANK, count: 4 };
  let listed;
  beforeEach(() => {
    listed = { items: [ITEM], hidden: 1 };
    money.get.mockImplementation(() => Promise.resolve(listed));
  });
  const open = async () => {
    fireEvent.click(await screen.findByRole('button', { name: /Renamed shops/ }));
    return screen.findByRole('list', { name: 'Renamed shops' });
  };

  it('folds to how many, lists each beside the bank’s text, and counts a private one without naming it', async () => {
    render(<RenamedShops />);
    expect(await screen.findByText('1 shop with a name of yours')).toBeTruthy();
    const list = await open();
    expect(within(list).getByText('Trader Joe’s')).toBeTruthy();
    expect(within(list).getByText(`Bank’s text: ${BANK} · 4 purchases`)).toBeTruthy();
    expect(screen.getByText('1 more is at a shop kept private.')).toBeTruthy();
  });

  it('edits with Undo', async () => {
    money.patch.mockResolvedValue({ ok: true, undo: { merchant_key: 'e:tj552', name: 'Trader Joe’s' } });
    money.post.mockResolvedValue({ ok: true, id: 3 });
    const onChanged = vi.fn();
    render(<RenamedShops onChanged={onChanged} />);
    await open();
    fireEvent.click(screen.getByRole('button', { name: 'Edit Trader Joe’s' }));
    const box = screen.getByLabelText(`Name for ${BANK}`);
    fireEvent.change(box, { target: { value: '  ' } });
    expect(screen.getByRole('button', { name: 'Save' }).disabled).toBe(true);
    fireEvent.change(box, { target: { value: 'TJ’s' } });
    listed = { items: [{ ...ITEM, name: 'TJ’s' }], hidden: 0 };
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/shop-names/3', { name: 'TJ’s' }));
    expect(await screen.findByText('Renamed to “TJ’s”')).toBeTruthy();
    expect(await screen.findByText('TJ’s')).toBeTruthy();
    expect(onChanged).toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/shop-names',
      { merchant_key: 'e:tj552', name: 'Trader Joe’s' }));
    expect(await screen.findByText('Undone')).toBeTruthy();
  });

  it('removes with Undo, and says so when there are none', async () => {
    money.del.mockResolvedValue({ ok: true, undo: { merchant_key: 'e:tj552', name: 'Trader Joe’s' } });
    money.post.mockResolvedValue({ ok: true, id: 4 });
    render(<RenamedShops />);
    await open();
    listed = { items: [], hidden: 0 };
    fireEvent.click(screen.getByRole('button', { name: 'Remove Trader Joe’s' }));
    await waitFor(() => expect(money.del).toHaveBeenCalledWith('/shop-names/3'));
    expect(await screen.findByText(`${BANK} shows by the bank’s name again`)).toBeTruthy();
    expect(await screen.findByText('None yet.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/shop-names',
      { merchant_key: 'e:tj552', name: 'Trader Joe’s' }));
  });
});
