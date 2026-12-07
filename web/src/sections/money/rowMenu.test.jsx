/**
 * Money's row menus (roadmap X2): purchases in Activity, recurring payments
 * in Recurring and shops in Top shops each open a menu of their own actions
 * on a hold, a right click or the context-menu key (shared/RowMenu.jsx).
 * Each item is an action the row or its sheet already has (P6), and a
 * private shop's row has no menu (P1).
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetArrangements } from '../../shared/arrange.js';
import { resetFolds } from '../../shared/folds.js';
import Activity from './Activity.jsx';
import Recurring from './Recurring.jsx';
import { TopShops } from './SpendingCharts.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});
vi.mock('./faceid.js', async (real) => {
  const actual = await real();
  return { ...actual, useFaceId: () => ({ ready: null, check: vi.fn() }) };
});

const CATS = [{ id: 'eating_out', name: 'Eating out', kind: 'spend' }, { id: 'bills', name: 'Bills', kind: 'bills' }];
const TX = (over = {}) => ({
  id: 't1', date: '2026-11-02', amount: 30, name: 'NETFLIX.COM', merchant_name: 'Netflix', shown_name: 'Netflix',
  kind: 'spend', category: 'eating_out', category_name: 'Eating out', category_source: 'you', category_reason: '',
  guess: 0, account_name: 'Amex', account_mask: '1004', private: false, pending: 0, note: '', shared: 0,
  looked_at: null, merchant_key: 'e:netflix', ...over,
});
const STREAM = { id: 9, cadence: 'monthly', kind: 'subscription', status: 'established', answer: null, next_date: '2026-12-02' };

let page;
let repeats;
beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  resetArrangements();
  page = [TX(), TX({ id: 't2', name: 'Surprise', shown_name: 'Surprise', merchant_name: null, merchant_key: null,
    private: true, private_label: 'Surprise', looked_at: '2026-11-03' })];
  repeats = { stream: null, others: [], suggested: 'monthly', windows: { monthly: 5 } };
  money.get.mockImplementation((path) => Promise.resolve(
    path === '/activity' ? { items: page, next: null, sort: 'newest', summary: { count: 2, spent: 60, income: 0, net: -60, unreviewed: 0 } }
      : path === '/review' ? { need_you: [], need_count: 0, sorted: [], sorted_count: 0, auto: null }
        : path === '/overview' ? { accounts: [] } : path === '/categories' ? { items: CATS }
          : path === '/labels' ? { items: [] } : path.endsWith('/rule') ? { rule: null }
            : path.endsWith('/repeats') ? repeats : {}));
  money.patch.mockImplementation((path, body) => Promise.resolve(
    path.startsWith('/transactions/') ? { transaction: { ...TX(), ...('looked' in body ? { looked_at: '2026-11-07' } : {}) } } : { ok: true }));
  money.del.mockResolvedValue({ stream: null, others: [] });
});

const openActivity = () => render(<MemoryRouter><Activity /></MemoryRouter>);
const menuOf = async (row) => {
  fireEvent.contextMenu(row);
  // The menu's code loads on the first press.
  return screen.findByRole('menu', {}, { timeout: 5000 });
};
const labels = (menu) => within(menu).getAllByRole('menuitem').map((i) => i.textContent);

describe('a purchase’s menu in Activity', () => {
  it('offers what applies to it: Category, Looked over, Private, This repeats, Split, Open shop', async () => {
    openActivity();
    const row = await screen.findByRole('button', { name: /^Netflix/ });
    expect(row.classList.contains('row-press')).toBe(true);
    const menu = await menuOf(row);
    expect(menu.getAttribute('aria-label')).toBe('Netflix: actions');
    await waitFor(() => expect(within(menu).getByRole('menuitem', { name: 'This repeats…' })
      .getAttribute('aria-disabled')).not.toBe('true'));
    expect(labels(menu)).toEqual(['Category…', 'Looked over', 'Make it private…', 'This repeats…', 'Split…', 'Open shop']);
    expect(money.get).toHaveBeenCalledWith('/transactions/t1/repeats');
  });

  it('a private one says Make it ordinary, which opens its sheet at the Face ID button', async () => {
    openActivity();
    const menu = await menuOf(await screen.findByRole('button', { name: /^Surprise/ }));
    await waitFor(() => expect(labels(menu)).toContain('Make it ordinary…'));
    expect(labels(menu)).not.toContain('Looked over');
    // A private purchase's shop has no sheet (P1).
    expect(labels(menu)).not.toContain('Open shop');
    fireEvent.click(within(menu).getByRole('menuitem', { name: 'Make it ordinary…' }));
    const ordinary = await screen.findByRole('button', { name: 'Make it ordinary' });
    await waitFor(() => expect(document.activeElement).toBe(ordinary));
    expect(money.del).not.toHaveBeenCalled();
  });

  it('Looked over marks it at once', async () => {
    openActivity();
    const menu = await menuOf(await screen.findByRole('button', { name: /^Netflix/ }));
    fireEvent.click(within(menu).getByRole('menuitem', { name: 'Looked over' }));
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/transactions/t1', { looked: true }));
  });

  it('Category opens its sheet with the category in hand; Split opens its lines', async () => {
    openActivity();
    let menu = await menuOf(await screen.findByRole('button', { name: /^Netflix/ }));
    fireEvent.click(within(menu).getByRole('menuitem', { name: 'Category…' }));
    const select = await screen.findByLabelText('Category');
    await waitFor(() => expect(document.activeElement).toBe(select));
    fireEvent.click(screen.getByRole('button', { name: 'Close purchase' }));
    await waitFor(() => expect(screen.queryByLabelText('Category')).toBeNull());
    menu = await menuOf(screen.getByRole('button', { name: /^Netflix/ }));
    fireEvent.click(within(menu).getByRole('menuitem', { name: 'Split…' }));
    expect(await screen.findByRole('group', { name: 'Split by' })).toBeTruthy();
  });

  it('This repeats opens the sheet with its form open', async () => {
    openActivity();
    const menu = await menuOf(await screen.findByRole('button', { name: /^Netflix/ }));
    const item = within(menu).getByRole('menuitem', { name: 'This repeats…' });
    await waitFor(() => expect(item.getAttribute('aria-disabled')).not.toBe('true'));
    fireEvent.click(item);
    const cadence = await screen.findByLabelText('How often');
    await waitFor(() => expect(document.activeElement).toBe(cadence));
    expect(money.post).not.toHaveBeenCalled();
  });

  it('one that recurs offers Not recurring instead, which has an Undo', async () => {
    repeats = { ...repeats, stream: STREAM };
    openActivity();
    const menu = await menuOf(await screen.findByRole('button', { name: /^Netflix/ }));
    await waitFor(() => expect(labels(menu)).toContain('Not recurring'));
    expect(labels(menu)).not.toContain('This repeats…');
    fireEvent.click(within(menu).getByRole('menuitem', { name: 'Not recurring' }));
    await waitFor(() => expect(money.del).toHaveBeenCalledWith('/transactions/t1/repeats'));
    expect(await screen.findByText('Not recurring: Netflix leaves Recurring and the forecast')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /^Undo(:|$)/ }));
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/recurring/9', { answer: null }));
  });
});

const stream = (over) => ({
  id: 1, name: 'Peloton', kind: 'subscription', status: 'established', answer: '', cadence: 'monthly',
  last_amount: 49.99, average: 49.99, variable: 0, next_date: '2099-01-15', last_date: '2098-12-15', count: 3,
  account_name: 'Sapphire', previous_amount: null, ...over,
});

describe('a recurring payment’s menu', () => {
  beforeEach(() => {
    money.get.mockImplementation((path) => Promise.resolve(
      path === '/recurring' ? { items: [stream()], subscriptions_monthly: 50, subscriptions_count: 1, bills_monthly: 0 }
        : path === '/recurring/1' ? { stream: { ...stream(), merchant_key: 'm:peloton' }, windows: { monthly: 5 },
          charges: [], prices: [], total: 0 } : { month: null, findings: [] }));
    money.patch.mockResolvedValue({ ok: true });
  });

  it('holds Change it, I cancelled it and Not a subscription, as the row and its sheet do', async () => {
    render(<MemoryRouter><Recurring /></MemoryRouter>);
    const row = (await screen.findByRole('button', { name: 'Peloton' })).closest('li');
    const menu = await menuOf(row);
    expect(labels(menu)).toEqual(['Change it…', 'I cancelled it', 'Not a subscription']);
    fireEvent.click(within(menu).getByRole('menuitem', { name: 'I cancelled it' }));
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/recurring/1', { answer: 'cancelled' }));
    expect(await screen.findByText('Peloton: watching for another charge')).toBeTruthy();
  });

  it('Change it opens its sheet with the form open; the name takes the context-menu key', async () => {
    render(<MemoryRouter><Recurring /></MemoryRouter>);
    const name = await screen.findByRole('button', { name: 'Peloton' });
    name.focus();
    fireEvent.keyDown(name, { key: 'ContextMenu' });
    fireEvent.click(await screen.findByRole('menuitem', { name: 'Change it…' }));
    const sheet = await screen.findByRole('dialog', { name: 'Peloton' });
    const cadence = await within(sheet).findByLabelText('How often');
    await waitFor(() => expect(document.activeElement).toBe(cadence));
  });
});

describe('a shop’s menu in Top shops', () => {
  const SHOP = (over = {}) => ({ key: 'm:corner-bistro', name: 'Corner Bistro', bank_name: null, name_id: null,
    month: '2026-11', total: 120, count: 3, first: '2026-09-04', rule: null, purchases: [],
    history: Array.from({ length: 12 }, (_, i) => ({ month: `2026-${String(i + 1).padStart(2, '0')}`, spent: 0 })), ...over });
  let shop;
  beforeEach(() => {
    shop = SHOP();
    money.get.mockImplementation((path) => Promise.resolve(path === '/spending/shops' ? { items: [
      { name: shop.name, spent: 44, count: 1, private: false, key: 'm:corner-bistro' },
      { name: 'Private purchases', spent: 186, count: 1, private: true, key: null },
    ] } : path === '/shops/m%3Acorner-bistro' ? shop : null));
    money.post.mockImplementation((path, body) => {
      if (path === '/shop-names') shop = SHOP({ name: body.name, bank_name: 'CORNER BISTRO NYC', name_id: 4 });
      return Promise.resolve({ ok: true, id: 4 });
    });
    money.del.mockImplementation(() => { shop = SHOP(); return Promise.resolve({ ok: true }); });
  });

  it('opens the shop, or renames it from its sheet with Undo; the private row has no menu', async () => {
    render(<MemoryRouter><TopShops month="2026-11" /></MemoryRouter>);
    const row = await screen.findByRole('button', { name: /^Corner Bistro: \$44/ });
    expect(screen.getByRole('link', { name: /^Private purchases/ }).classList.contains('row-press')).toBe(false);
    const menu = await menuOf(row);
    expect(labels(menu)).toEqual(['Open shop', 'Rename…']);
    fireEvent.click(within(menu).getByRole('menuitem', { name: 'Rename…' }));
    const sheet = await screen.findByRole('dialog', { name: 'Corner Bistro' });
    const box = await within(sheet).findByLabelText('Name');
    await waitFor(() => expect(document.activeElement).toBe(box));
    fireEvent.change(box, { target: { value: 'Corner Bistro (the burger one)' } });
    fireEvent.click(within(sheet).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/shop-names',
      { merchant_key: 'm:corner-bistro', name: 'Corner Bistro (the burger one)' }));
    expect(await within(sheet).findByText('Every purchase from it is now “Corner Bistro (the burger one)”')).toBeTruthy();
    expect(await within(sheet).findByText('Bank’s text: CORNER BISTRO NYC')).toBeTruthy();
    // Top shops reads its names again.
    await waitFor(() => expect(screen.getByRole('button', { name: /^Corner Bistro \(the burger one\): \$44/ })).toBeTruthy());
    fireEvent.click(within(sheet).getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.del).toHaveBeenCalledWith('/shop-names/4'));
    await waitFor(() => expect(within(sheet).queryByText(/Bank’s text/)).toBeNull());
  });
});
