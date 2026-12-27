/**
 * Acting on a shop and on a whole search (2026-11-09: "if I want to search
 * for everything from a vendor and create a rule or rename or tag"; "Let's
 * add the functionality [to un-private a shop]").
 *
 *   - Activity, searched: Select, "Select all N", and the bar acts on every
 *     purchase the list finds, the words in the body, never an address.
 *   - The shop's sheet: every shop-level action, each with Undo.
 *   - Stop keeping a shop private, Face ID first, with Undo.
 *   - Rules say what they do and how many they cover; Stop has Undo.
 *   - Face ID: one POST /face-id/begin for Settings, and which devices have it.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import Activity from './Activity.jsx';
import ShopSheet from './ShopSheet.jsx';
import RulesList from './RulesList.jsx';
import TransactionSheet from './TransactionSheet.jsx';
import { forgetUnlock, whereWords } from './faceid.js';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const CATS = [{ id: 'eating_out', name: 'Eating out', kind: 'spend' }, { id: 'coffee', name: 'Coffee', kind: 'spend' }];
const TX = (over = {}) => ({
  id: 't1', date: '2026-11-02', amount: 5, name: 'SQ *BLUE BOTTLE', merchant_name: 'Blue Bottle', shop_rename: null,
  kind: 'spend', category: 'coffee', category_name: 'Coffee', category_source: 'plaid', guess: 0,
  account_name: 'Amex', account_mask: '1004', private: false, pending: 0, note: '', shared: 0,
  looked_at: null, merchant_key: 'e:bb', ...over,
});

let post;
let get;
beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  forgetUnlock();
  post = {};
  get = {};
  money.get.mockImplementation((path) => Promise.resolve(
    typeof get[path] === 'function' ? get[path]() : get[path] ?? (path === '/categories' ? { items: CATS } : {})));
  money.post.mockImplementation((path, body) => Promise.resolve(
    typeof post[path] === 'function' ? post[path](body) : post[path] || {}));
  money.patch.mockResolvedValue({ ok: true });
  money.del.mockResolvedValue({ ok: true });
});

describe('Activity: everything a search finds', () => {
  const PAGE = {
    items: [TX(), TX({ id: 't2', amount: 6 }), TX({ id: 't3', amount: 7 })], next: 'more',
    sort: 'newest', summary: { count: 41, spent: 230, income: 0, net: -230, unreviewed: 41 },
  };
  const searched = async () => {
    post['/search'] = PAGE;
    post['/transactions/batch/preview'] = (body) => ({
      count: body.match ? 41 : body.ids.length, one_shop: true, open_shop: true, private: 0, recurring: 0, new: 41,
      shops: 1, tags: [{ id: 2, name: 'work', count: 3 }], rule: null,
    });
    get['/review'] = { need_you: [], need_count: 0, sorted: [], sorted_count: 0, auto: null };
    get['/overview'] = { accounts: [] };
    get['/tags'] = { items: [{ id: 2, name: 'work', count: 3 }], suggested: ['trip'] };
    render(<MemoryRouter><Activity /></MemoryRouter>);
    fireEvent.change(await screen.findByRole('searchbox', { name: 'Search purchases' }), { target: { value: 'blue bottle' } });
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/search', expect.objectContaining({ q: 'blue bottle' })));
    fireEvent.click(await screen.findByRole('button', { name: 'Select' }, { timeout: 5000 }));
    fireEvent.click(await screen.findByRole('button', { name: 'Select all 41' }));
    const bar = screen.getByRole('group', { name: 'The selected purchases' });
    await within(bar).findByText(/All 41 results · \$230/, {}, { timeout: 5000 });
    return bar;
  };

  it('Select all takes every one, its words in the body, and Tag has Undo', async () => {
    const bar = await searched();
    const match = { q: 'blue bottle', sort: 'newest' };
    expect(money.post).toHaveBeenCalledWith('/transactions/batch/preview', { match });
    // Every row shows picked.
    expect(screen.getAllByRole('button').filter((b) => b.matches('.money-tx.is-picked'))).toHaveLength(3);
    post['/transactions/batch'] = { tagged: 41, tag: { id: 2, name: 'work' }, undo: 31 };
    fireEvent.click(within(bar).getByRole('button', { name: 'Tag…' }));
    // The tags already on them come first, a tap away.
    fireEvent.click(await within(bar).findByRole('button', { name: 'work' }));
    expect(within(bar).getByRole('button', { name: 'work' }).getAttribute('aria-pressed')).toBe('true');
    fireEvent.click(within(bar).getByRole('button', { name: 'Tag all 41' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch', { action: 'tag', match, tag: 'work' }));
    expect(await screen.findByText('Tagged 41 purchases work')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /^Undo(:|$)/ }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch/undo', { undo: 31 }));
    // The words were never in an address.
    expect(money.get.mock.calls.some(([p, o]) => `${p}${JSON.stringify(o || {})}`.includes('blue'))).toBe(false);
  });

  it('marks all of them looked over, with Undo', async () => {
    const bar = await searched();
    post['/transactions/batch'] = { accepted: 41, ids: ['t1', 't2'], guessed: [] };
    fireEvent.click(await within(bar).findByRole('button', { name: 'Mark 41 looked over' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch',
      { action: 'looked', match: { q: 'blue bottle', sort: 'newest' } }));
    expect(await screen.findByText('41 looked over')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /^Undo(:|$)/ }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/review/unaccept', { ids: ['t1', 't2'], guessed: [] }));
  });

  it('renames the shop they share, with Undo', async () => {
    const bar = await searched();
    post['/transactions/batch'] = { renamed: 41, undo: { transaction_id: 't1', before: { own_name: '', shop_name: null } } };
    fireEvent.click(await within(bar).findByRole('button', { name: 'Rename the shop…' }));
    const box = within(bar).getByLabelText('Every purchase from it, past and future, shows as');
    expect(box.value).toBe('Blue Bottle');
    fireEvent.change(box, { target: { value: 'Blue Bottle Coffee' } });
    fireEvent.click(within(bar).getByRole('button', { name: 'Rename' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch',
      { action: 'rename', match: { q: 'blue bottle', sort: 'newest' }, name: 'Blue Bottle Coffee' }));
    fireEvent.click(await screen.findByRole('button', { name: /^Undo(:|$)/ }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/t1/name/undo', { own_name: '', shop_name: null }));
  });

  it('makes a rule on the search’s words, previewed, with Undo', async () => {
    const bar = await searched();
    post['/name-rules/preview'] = { matches: 41, would_change: 2, items: [TX({ id: 'p1' }), TX({ id: 'p2' })] };
    post['/name-rules'] = { ok: true, id: 5, changed: 2, undo: 44 };
    fireEvent.click(await within(bar).findByRole('button', { name: 'Names containing…' }));
    expect(within(bar).getByLabelText('Bank names containing').value).toBe('blue bottle');
    fireEvent.change(within(bar).getByLabelText('Go to'), { target: { value: 'eating_out' } });
    const picks = await within(bar).findByRole('group', { name: /2 purchases you didn’t sort by hand would move to Eating out/ },
      { timeout: 5000 });
    fireEvent.click(within(picks).getByRole('button', { name: 'Save and move all 2' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/name-rules', { pattern: 'blue bottle', category: 'eating_out' }));
    expect(await screen.findByText('Bank names containing “blue bottle” go to Eating out; 2 purchases moved')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /^Undo(:|$)/ }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch/undo', { undo: 44 }));
  });

  it('private: just these, or every purchase from the shop, Face ID first', async () => {
    const bar = await searched();
    fireEvent.click(within(bar).getByRole('button', { name: 'Make private…' }));
    const which = within(bar).getByRole('group', { name: 'Which' });
    fireEvent.click(within(which).getByRole('button', { name: 'Every purchase from Blue Bottle' }));
    expect(within(which).getByRole('button', { name: 'Every purchase from Blue Bottle' }).getAttribute('aria-pressed')).toBe('true');
    expect(within(bar).getByRole('button', { name: 'Keep every purchase private' })).toBeTruthy();
  });

  it('Open shop opens its sheet', async () => {
    const bar = await searched();
    get['/shops/e%3Abb'] = SHOP();
    fireEvent.click(await within(bar).findByRole('button', { name: 'Open shop' }));
    expect(await screen.findByRole('dialog', { name: 'Blue Bottle' })).toBeTruthy();
  });

  it('names the shop by the purchase picked, not the list’s first (review, Nov 9)', async () => {
    post['/search'] = { ...PAGE, items: [TX(), TX({ id: 'c2', name: 'CATBIRD', merchant_name: 'Catbird', merchant_key: 'e:cat' })] };
    post['/transactions/batch/preview'] = { count: 1, one_shop: true, open_shop: true, private: 0, recurring: 0, new: 1, tags: [] };
    get['/review'] = { need_you: [], need_count: 0, sorted: [], sorted_count: 0, auto: null };
    render(<MemoryRouter><Activity /></MemoryRouter>);
    fireEvent.change(await screen.findByRole('searchbox', { name: 'Search purchases' }), { target: { value: 'b' } });
    fireEvent.click(await screen.findByRole('button', { name: 'Select' }, { timeout: 5000 }));
    fireEvent.click(screen.getByRole('button', { name: /^Catbird/ }));
    const bar = screen.getByRole('group', { name: 'The selected purchases' });
    fireEvent.click(await within(bar).findByRole('button', { name: 'Rename the shop…' }, { timeout: 5000 }));
    expect(within(bar).getByLabelText('Every purchase from it, past and future, shows as').value).toBe('Catbird');
  });

  it('when the server won’t count them, nothing can change them, and it says why (review, Nov 9)', async () => {
    const { ApiError } = await import('../../shared/api.js');
    post['/search'] = PAGE;
    get['/review'] = { need_you: [], need_count: 0, sorted: [], sorted_count: 0, auto: null };
    money.post.mockImplementation((path, body) => (path === '/transactions/batch/preview'
      ? Promise.reject(new ApiError('More than 5,000 match. Narrow the search first.', 400, {}))
      : Promise.resolve(typeof post[path] === 'function' ? post[path](body) : post[path] || {})));
    render(<MemoryRouter><Activity /></MemoryRouter>);
    fireEvent.change(await screen.findByRole('searchbox', { name: 'Search purchases' }), { target: { value: 'b' } });
    fireEvent.click(await screen.findByRole('button', { name: 'Select' }, { timeout: 5000 }));
    fireEvent.click(await screen.findByRole('button', { name: 'Select all 41' }));
    const bar = screen.getByRole('group', { name: 'The selected purchases' });
    expect((await within(bar).findByRole('alert', {}, { timeout: 5000 })).textContent)
      .toBe('More than 5,000 match. Narrow the search first. Nothing here changes them until then.');
    for (const name of ['Tag…', 'Make private…']) expect(within(bar).getByRole('button', { name }).disabled).toBe(true);
    expect(within(bar).getByRole('combobox', { name: 'Move the selected to a category' }).disabled).toBe(true);
  });

  it('a few picked by hand go by their ids', async () => {
    post['/search'] = PAGE;
    post['/transactions/batch/preview'] = { count: 2, one_shop: true, open_shop: true, private: 0, recurring: 0, new: 2, tags: [] };
    get['/review'] = { need_you: [], need_count: 0, sorted: [], sorted_count: 0, auto: null };
    render(<MemoryRouter><Activity /></MemoryRouter>);
    fireEvent.change(await screen.findByRole('searchbox', { name: 'Search purchases' }), { target: { value: 'blue' } });
    fireEvent.click(await screen.findByRole('button', { name: 'Select' }, { timeout: 5000 }));
    const rows = screen.getAllByRole('button').filter((b) => b.matches('.money-tx'));
    fireEvent.click(rows[0]);
    fireEvent.click(rows[2]);
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch/preview', { ids: ['t1', 't3'] }));
    expect(rows[0].getAttribute('aria-pressed')).toBe('true');
    expect(await screen.findByText(/2 selected · \$12/)).toBeTruthy();
  });
});

const SHOP = (over = {}) => ({
  key: 'e:bb', name: 'Blue Bottle', bank_name: null, name_id: null, merged: [], month: '2026-11', total: 120, count: 12,
  first: '2026-01-04', new: 3,
  history: Array.from({ length: 12 }, (_, i) => ({ month: `2026-${String(i + 1).padStart(2, '0')}`, spent: 10 })),
  rule: null, tags: [{ id: 2, name: 'work', count: 4 }],
  streams: [{ id: 7, name: 'Blue Bottle', cadence: 'monthly', kind: 'subscription', answer: '', status: 'established',
    average: 18, last_amount: 18, variable: 0, next_date: '2026-12-01', source: 'found', together: 0 }],
  purchases: [{ id: 'p1', date: '2026-11-02', amount: 5, category_name: 'Coffee', account_name: 'Amex' }],
  ...over,
});

describe('the shop’s sheet', () => {
  const open = (shop = SHOP()) => {
    get['/shops/e%3Abb'] = () => shop;
    render(<MemoryRouter><ShopSheet shop={{ key: 'e:bb', name: 'Blue Bottle' }} month="2026-11" onClose={() => {}} /></MemoryRouter>);
    return screen.findByRole('dialog', { name: 'Blue Bottle' });
  };

  it('every shop-level action in one list', async () => {
    const sheet = await open();
    for (const name of ['Name, Blue Bottle', 'Category rule, None', 'Tags, work', 'Mark all 3 looked over', 'Private, Off',
      'Merge with…', 'Every month, $18.00, A subscription']) {
      expect(await within(sheet).findByRole('button', { name })).toBeTruthy();
    }
  });

  it('makes its rule through a preview, with Undo', async () => {
    const sheet = await open();
    post['/rules/preview'] = { would_change: 2, items: [TX({ id: 'p1' }), TX({ id: 'p2' })] };
    post['/rules'] = { ok: true, changed: 2, id: 9, undo: 51 };
    fireEvent.click(await within(sheet).findByRole('button', { name: 'Category rule, None' }));
    fireEvent.change(await within(sheet).findByLabelText('Always use'), { target: { value: 'eating_out' } });
    expect(within(sheet).getByRole('button', { name: 'Category rule, None, Unsaved' })).toBeTruthy();
    fireEvent.click(within(sheet).getByRole('button', { name: 'Make the rule' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/rules/preview', { transaction_id: 'p1', category: 'eating_out' }));
    const picks = await within(sheet).findByRole('group', { name: /2 purchases you didn’t sort by hand would move/ });
    fireEvent.click(within(picks).getByRole('button', { name: 'Save and move all 2' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/rules', { transaction_id: 'p1', category: 'eating_out' }));
    expect(await within(sheet).findByText('Every purchase from Blue Bottle goes to Eating out; 2 purchases moved')).toBeTruthy();
    fireEvent.click(within(sheet).getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch/undo', { undo: 51 }));
  });

  it('stops its rule, with Undo', async () => {
    money.del.mockResolvedValue({ ok: true, undo: 52 });
    const sheet = await open(SHOP({ rule: { id: 9, category: 'coffee', category_name: 'Coffee', covers: 11, flag: 0 } }));
    fireEvent.click(await within(sheet).findByRole('button', { name: 'Category rule, Coffee' }));
    expect(within(sheet).getByText(/11 purchases sorted by it now/)).toBeTruthy();
    fireEvent.click(within(sheet).getByRole('button', { name: 'Stop the rule' }));
    await waitFor(() => expect(money.del).toHaveBeenCalledWith('/rules/9'));
    fireEvent.click(await within(sheet).findByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch/undo', { undo: 52 }));
  });

  it('tags every purchase from it and each new one, or takes one off all (Nov 9)', async () => {
    const sheet = await open();
    post['/shops/tag'] = { tagged: 12, tag: { name: 'trip' }, future: true, undo: 60 };
    post['/transactions/batch'] = { untagged: 4, tag: { name: 'work' }, undo: 61 };
    fireEvent.click(await within(sheet).findByRole('button', { name: 'Tags, work' }));
    const later = within(sheet).getByRole('switch', { name: 'Also tag future purchases from this shop' });
    expect(later.checked).toBe(true);
    expect(within(sheet).getByText(/and each new one from it as it arrives/)).toBeTruthy();
    fireEvent.change(within(sheet).getByLabelText('Add a tag to all 12'), { target: { value: 'trip' } });
    fireEvent.click(within(sheet).getByRole('button', { name: 'Tag all 12' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/shops/tag', { shop: 'e:bb', tag: 'trip', future: true }));
    expect(await within(sheet).findByText('Tagged 12 purchases “trip”, and each new one from it')).toBeTruthy();
    fireEvent.click(within(sheet).getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch/undo', { undo: 60 }));
    // Now only, when turned off.
    fireEvent.click(within(sheet).getByRole('button', { name: 'Tags, work' }));
    fireEvent.click(within(sheet).getByRole('switch', { name: 'Also tag future purchases from this shop' }));
    expect(within(sheet).getByText(/Later ones from it aren’t tagged/)).toBeTruthy();
    fireEvent.change(within(sheet).getByLabelText('Add a tag to all 12'), { target: { value: 'trip' } });
    fireEvent.click(within(sheet).getByRole('button', { name: 'Tag all 12' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/shops/tag', { shop: 'e:bb', tag: 'trip', future: false }));
    await within(sheet).findByText('Tagged 12 purchases “trip”');
    fireEvent.click(within(sheet).getByRole('button', { name: 'Tags, work' }));
    fireEvent.click(within(sheet).getByRole('button', { name: 'Take work off all 4' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch',
      { action: 'untag', match: { shop: 'e:bb' }, tag: 'work' }));
  });

  it('closing with a name typed asks first', async () => {
    const onClose = vi.fn();
    get['/shops/e%3Abb'] = SHOP();
    render(<MemoryRouter><ShopSheet shop={{ key: 'e:bb', name: 'Blue Bottle' }} month="2026-11" onClose={onClose} /></MemoryRouter>);
    const sheet = await screen.findByRole('dialog', { name: 'Blue Bottle' });
    fireEvent.click(await within(sheet).findByRole('button', { name: 'Name, Blue Bottle' }));
    fireEvent.change(within(sheet).getByLabelText('Name'), { target: { value: 'Blue Bottle Coffee' } });
    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    expect(await screen.findByRole('alertdialog', { name: 'Discard changes?' })).toBeTruthy();
    expect(onClose).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Discard' }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });

  it('a recurring payment is called not recurring here, with Undo', async () => {
    const sheet = await open();
    fireEvent.click(await within(sheet).findByRole('button', { name: 'Every month, $18.00, A subscription' }));
    fireEvent.click(within(sheet).getByRole('button', { name: 'Not recurring' }));
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/recurring/7', { answer: 'not_one' }));
    fireEvent.click(await within(sheet).findByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/recurring/7', { answer: '' }));
  });
});

describe('a sheet switched to another shop (second review Nov 20, L1)', () => {
  it('is not held by a tap still waiting on the first shop', async () => {
    get['/shops/e%3Abb'] = SHOP();
    get['/shops/e%3Ass'] = SHOP({ name: 'Sweetgreen' });
    post['/transactions/batch'] = () => new Promise(() => {});   // the first shop's tap never settles
    const at = (shop) => (
      <MemoryRouter><ShopSheet shop={shop} month="2026-11" onClose={() => {}} onSwitch={() => {}} /></MemoryRouter>);
    const { rerender } = render(at({ key: 'e:bb', name: 'Blue Bottle' }));
    const first = await screen.findByRole('dialog', { name: 'Blue Bottle' });
    fireEvent.click(await within(first).findByRole('button', { name: 'Mark all 3 looked over' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch', expect.objectContaining({ action: 'looked' })));
    rerender(at({ key: 'e:ss', name: 'Sweetgreen' }));
    const next = await screen.findByRole('dialog', { name: 'Sweetgreen' });
    fireEvent.click(await within(next).findByRole('button', { name: 'Private, Off' }));
    const keep = await within(next).findByRole('button', { name: 'Keep every purchase private' });
    expect(keep.disabled).toBe(false);
  });
});

describe('tags a shop puts on new purchases (Nov 9)', () => {
  it('are listed on its sheet, each with Stop and Undo', async () => {
    money.del.mockResolvedValue({ ok: true, undo: 65 });
    get['/shops/e%3Abb'] = SHOP({ auto_tags: [{ id: 3, name: 'work' }] });
    render(<MemoryRouter><ShopSheet shop={{ key: 'e:bb', name: 'Blue Bottle' }} month="2026-11" onClose={() => {}} /></MemoryRouter>);
    const sheet = await screen.findByRole('dialog', { name: 'Blue Bottle' });
    fireEvent.click(await within(sheet).findByRole('button', { name: 'Tags, work' }));
    const list = within(sheet).getByRole('list', { name: 'Tagged as they arrive' });
    fireEvent.click(within(list).getByRole('button', { name: 'Stop tagging new purchases work' }));
    await waitFor(() => expect(money.del).toHaveBeenCalledWith('/shop-tags/3'));
    expect(await within(sheet).findByText('New purchases from it aren’t tagged “work” any more')).toBeTruthy();
    fireEvent.click(within(sheet).getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch/undo', { undo: 65 }));
  });

  it('are listed in Your changes with Stop and Undo', async () => {
    const YourChanges = (await import('./YourChanges.jsx')).default;
    const { setFolded } = await import('../../shared/folds.js');
    setFolded('money:changes-notes', false);
    money.del.mockResolvedValue({ ok: true, undo: 66 });
    get['/changes'] = { locked: true, count: 1, groups: [{ id: 'notes', title: 'Splits, notes, tags and work', count: 1, parts: [
      { id: 'shop_tags', title: 'Tagged as they arrive', count: 1, hidden: 1, items: [
        { type: 'shop_tag', id: 3, title: 'Blue Bottle', tag: 'work', sub: 'Tags each new purchase “work”' }] }] }] };
    render(<MemoryRouter><YourChanges /></MemoryRouter>);
    expect(await screen.findByText('Tags each new purchase “work”')).toBeTruthy();
    expect(screen.getByText('1 more is at a shop kept private.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Stop tagging new purchases from Blue Bottle “work”' }));
    await waitFor(() => expect(money.del).toHaveBeenCalledWith('/shop-tags/3'));
    fireEvent.click(await screen.findByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch/undo', { undo: 66 }));
  });
});

describe('stop keeping a shop private', () => {
  it('from a purchase private because of its shop: Face ID first, then Undo', async () => {
    const check = { get: vi.fn().mockResolvedValue({ id: 'AQID', rawId: new Uint8Array([1]).buffer, type: 'public-key',
      response: { clientDataJSON: new Uint8Array([1]).buffer, authenticatorData: new Uint8Array([1]).buffer,
        signature: new Uint8Array([1]).buffer, userHandle: null }, getClientExtensionResults: () => ({}) }) };
    vi.stubGlobal('PublicKeyCredential', function PublicKeyCredential() {});
    Object.defineProperty(window, 'isSecureContext', { value: true, configurable: true });
    Object.defineProperty(navigator, 'credentials', { value: check, configurable: true });
    const ready = { mode: 'unlock', options: { challenge: 'AAEC', rpId: 'money.example', allowCredentials: [] },
      devices: [{ name: 'Mac', created_at: '2026-11-03T12:00:00Z', backed_up: 0 }] };
    post['/face-id/begin'] = ready;
    post['/face-id/unlock'] = { token: 'tok', seconds: 300 };
    post['/private-shops/stop'] = { ok: true, made_ordinary: 3, still_private: 1, undo: 70 };
    const tx = TX({ private: true, private_label: 'Gifts', name: 'Gifts', merchant_name: null, merchant_key: null,
      private_source: 'shop' });
    get['/transactions/t1'] = { ...tx, private: false };
    get['/transactions/t1/shop-private'] = { kept: true };
    const onChanged = vi.fn();
    render(<MemoryRouter><TransactionSheet tx={tx} onClose={() => {}} onChanged={onChanged} /></MemoryRouter>);
    // Where Face ID is set up, before the tap.
    expect(await screen.findByText(/Face ID for Money is set up on: Mac \(since .+ Nov 3\)/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Stop keeping the shop private…' }));
    expect(screen.getByRole('switch', { name: 'Also show its purchases private only because of the shop' }).checked).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Stop keeping it private' }));
    expect(check.get).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/private-shops/stop',
      { transaction_id: 't1', ordinary: true }, { headers: { 'X-Money-Unlock': 'tok' } }));
    expect(await screen.findByText('The shop isn’t kept private any more; 3 purchases show their shop again')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch/undo', { undo: 70 }));
    vi.unstubAllGlobals();
  });

  it('is offered only while the server says the shop is kept private (review, Nov 9)', async () => {
    get['/transactions/t1/shop-private'] = { kept: false };
    const tx = TX({ private: true, private_label: 'Gifts', name: 'Gifts', merchant_key: null, private_source: 'shop' });
    render(<MemoryRouter><TransactionSheet tx={tx} onClose={() => {}} onChanged={() => {}} /></MemoryRouter>);
    await waitFor(() => expect(money.get).toHaveBeenCalledWith('/transactions/t1/shop-private', { keep: false }));
    await screen.findByRole('button', { name: 'Make it ordinary' });
    await new Promise((r) => { setTimeout(r, 20); });
    expect(screen.queryByRole('button', { name: 'Stop keeping the shop private…' })).toBeNull();
  });

  it('is not offered for one made private on its own', async () => {
    const tx = TX({ private: true, private_label: 'Gifts', name: 'Gifts', merchant_key: null, private_source: 'you' });
    render(<MemoryRouter><TransactionSheet tx={tx} onClose={() => {}} onChanged={() => {}} /></MemoryRouter>);
    expect(await screen.findByRole('button', { name: 'Make it ordinary' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Stop keeping the shop private…' })).toBeNull();
  });
});

describe('rules say what they do', () => {
  it('in words, with how many they cover, and Stop has Undo', async () => {
    money.del.mockResolvedValue({ ok: true, undo: 80 });
    const onChanged = vi.fn();
    render(<RulesList categories={CATS} accounts={[]} onChanged={onChanged}
      rules={[{ id: 9, label: 'Blue Bottle', category: 'coffee', category_name: 'Coffee', covers: 23, private: 0 }]}
      nameRules={[{ id: 3, pattern: 'AMZN', category: 'eating_out', category_name: 'Eating out', covers: 4 }]} />);
    expect(screen.getByText('Every purchase from it goes to Coffee as it arrives · 23 sorted by it')).toBeTruthy();
    expect(screen.getByText('Each one goes to Eating out as it arrives · 4 sorted by it')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Stop Blue Bottle' }));
    await waitFor(() => expect(money.del).toHaveBeenCalledWith('/rules/9'));
    expect(await screen.findByText('Blue Bottle is sorted purchase by purchase again')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch/undo', { undo: 80 }));
  });

  it('applies to earlier purchases through a preview, or says there is nothing to move', async () => {
    post['/rules/preview'] = { would_change: 0, items: [] };
    render(<RulesList categories={CATS} accounts={[]} onChanged={() => {}}
      rules={[{ id: 9, label: 'Blue Bottle', category: 'coffee', category_name: 'Coffee', covers: 23, private: 0 }]}
      nameRules={[]} />);
    fireEvent.click(screen.getByRole('button', { name: 'Apply Blue Bottle to earlier purchases' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/rules/preview', { rule_id: 9, category: 'coffee' }));
    expect(await screen.findByText('Blue Bottle: nothing earlier to move')).toBeTruthy();
    expect(money.patch).not.toHaveBeenCalled();
  });

  // Review Nov 15: a preview that failed read as "nothing earlier to move".
  it('a failed preview says it could not check, not that there is nothing', async () => {
    money.post.mockImplementation((path) => (path === '/rules/preview' ? Promise.reject(new Error('Offline')) : Promise.resolve({})));
    render(<RulesList categories={CATS} accounts={[]} onChanged={() => {}}
      rules={[{ id: 9, label: 'Blue Bottle', category: 'coffee', category_name: 'Coffee', covers: 23, private: 0 }]}
      nameRules={[]} />);
    fireEvent.click(screen.getByRole('button', { name: 'Apply Blue Bottle to earlier purchases' }));
    expect(await screen.findByText('Could not check the earlier purchases. Try again.')).toBeTruthy();
    expect(screen.queryByText('Blue Bottle: nothing earlier to move')).toBeNull();
    expect(money.patch).not.toHaveBeenCalled();
  });
});

describe('a rule his partner changed says so', () => {
  it('“By Jordan” on hers, nothing on his', async () => {
    const lib = await import('./lib.js');
    lib.setPartnerName('Jordan');
    render(<RulesList categories={CATS} accounts={[]} onChanged={() => {}}
      rules={[{ id: 9, label: 'Blue Bottle', category: 'coffee', category_name: 'Coffee', covers: 2, private: 0, by: 'partner' },
        { id: 10, label: 'Uniqlo', category: 'coffee', category_name: 'Coffee', covers: 1, private: 0, by: 'me' }]}
      nameRules={[]} />);
    expect(screen.getAllByText('By Jordan')).toHaveLength(1);
  });
});

describe('Face ID says where it is set up', () => {
  it('in words, by device and day', () => {
    expect(whereWords({ mode: 'unlock', devices: [{ name: 'Mac', created_at: '2026-11-03T12:00:00Z' },
      { name: 'iPhone', created_at: '2026-11-04T12:00:00Z' }] }))
      .toMatch(/^Face ID for Money is set up on: Mac \(since .+ Nov 3\), iPhone \(since .+ Nov 4\)\. On another device/);
    expect(whereWords({ mode: 'setup', devices: [] })).toBe('');
    expect(whereWords(null)).toBe('');
  });
});
