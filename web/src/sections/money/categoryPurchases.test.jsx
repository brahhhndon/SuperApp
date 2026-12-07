/**
 * A category's purchases, in its sheet (2026-11-06: "why can't I
 * click into a category to see the transactions that make up that category?
 * What if I want to easily fix 'No type' or see 'Internet and TV'?").
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { CategorySheet } from './SpendingCharts.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const CATS = [
  { id: 'groceries', name: 'Groceries', kind: 'spend', parent: null, children: [] },
  { id: 'bills', name: 'Bills', kind: 'bills', parent: null, children: ['rent', 'internet'] },
  { id: 'rent', name: 'Rent', kind: 'bills', parent: 'bills' },
  { id: 'internet', name: 'Internet and TV', kind: 'bills', parent: 'bills' },
];
const YEAR = {
  id: 'bills', name: 'Bills', parent: null, month: '2026-11', average: 3600,
  history: [{ month: '2026-10', spent: 2500 }, { month: '2026-11', spent: 3662 }],
  types: [{ id: 'bills', name: 'No type', spent: 2500, untyped: true }, { id: 'internet', name: 'Internet and TV', spent: 12 }],
  shops: [{ name: 'Jordan Lee', spent: 2500, count: 2, private: false }],
};
const RENT_A = { id: 'v1', date: '2026-11-01', amount: 2000, category: 'bills', category_name: 'Bills', private: false, pending: false, name: 'Jordan Lee' };
const RENT_B = { id: 'v2', date: '2026-11-01', amount: 1100, category: 'bills', category_name: 'Bills', private: false, pending: false, name: 'Jordan Lee' };
const NET = { id: 'n1', date: '2026-11-03', amount: 12, category: 'internet', category_name: 'Internet and TV', private: false, pending: false, name: 'Spectrum' };
const SECRET = { id: 's1', date: '2026-11-04', amount: 40, category: 'bills', category_name: 'Bills', private: true, pending: false, name: 'Private purchase' };

/** The server: purchases narrowed by `type` as views.category_purchases does. */
function serve({ rule = null, count } = {}) {
  money.get.mockImplementation((path, { params } = {}) => {
    if (path === '/categories') return Promise.resolve({ items: CATS });
    if (path === '/spending/category') return Promise.resolve(YEAR);
    if (path.endsWith('/rule')) return Promise.resolve({ rule });
    if (path === '/spending/category/purchases') {
      const all = [SECRET, NET, RENT_A, RENT_B];
      const items = params.type === 'own' ? all.filter((t) => t.category === 'bills')
        : params.type ? all.filter((t) => t.category === params.type) : all;
      return Promise.resolve({ items, count: count ?? items.length, spent: 0 });
    }
    return Promise.resolve({});
  });
}

const purchasesAsked = () => money.get.mock.calls.filter(([p]) => p === '/spending/category/purchases').map(([, o]) => o.params);
const rows = () => within(screen.getByRole('list', { name: 'Purchases in November 2026' })).getAllByRole('listitem');

function Where() {
  const l = useLocation();
  return <output data-testid="where">{l.search}{l.hash}</output>;
}

beforeEach(() => { vi.clearAllMocks(); });

describe('a category’s purchases', () => {
  it('lists the month’s purchases under By type, a private one only by the server’s words', async () => {
    serve({ count: 23 });
    render(<MemoryRouter><CategorySheet category={{ id: 'bills', name: 'Bills' }} month="2026-11" onClose={() => {}} /><Where /></MemoryRouter>);
    await waitFor(() => expect(rows()).toHaveLength(4));
    expect(rows().map((li) => li.querySelector('.money-row-name').textContent))
      .toEqual(['Private purchase', 'Spectrum', 'Jordan Lee', 'Jordan Lee']);
    expect(within(rows()[2]).getByText('$2,000.00')).toBeTruthy();
    expect(within(rows()[2]).getByText('Sun Nov 1')).toBeTruthy();
    // Right after By type, above where it went.
    const byType = screen.getByRole('heading', { name: 'By type' });
    const buys = screen.getByRole('heading', { name: 'Purchases in November 2026' });
    const where = screen.getByRole('heading', { name: 'Where it went in November 2026' });
    expect(byType.compareDocumentPosition(buys) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(buys.compareDocumentPosition(where) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(purchasesAsked()).toEqual([{ category: 'bills', month: '2026-11' }]);
    fireEvent.click(screen.getByRole('button', { name: 'See all 23 in Activity' }));
    expect(screen.getByTestId('where').textContent).toBe('?from=2026-11-01&to=2026-11-30&show=spending&category=bills#activity');
  });

  it('tapping a type narrows them to it, and tapping it again shows them all', async () => {
    serve();
    render(<MemoryRouter><CategorySheet category={{ id: 'bills', name: 'Bills' }} month="2026-11" onClose={() => {}} /><Where /></MemoryRouter>);
    const bars = await screen.findByRole('list', { name: 'Bills by type in November 2026' });
    const internet = within(bars).getByRole('button', { name: /^Internet and TV/ });
    expect(internet.getAttribute('aria-pressed')).toBe('false');
    fireEvent.click(internet);
    expect(internet.getAttribute('aria-pressed')).toBe('true');
    await waitFor(() => expect(rows()).toHaveLength(1));
    expect(purchasesAsked().at(-1)).toEqual({ category: 'bills', month: '2026-11', type: 'internet' });
    expect(screen.getByText('Just Internet and TV')).toBeTruthy();
    expect(screen.queryByText('Just the ones of no type')).toBeNull();

    // No type: Bills' own only.
    fireEvent.click(within(bars).getByRole('button', { name: /^No type/ }));
    await waitFor(() => expect(rows()).toHaveLength(3));
    expect(purchasesAsked().at(-1)).toEqual({ category: 'bills', month: '2026-11', type: 'own' });
    expect(internet.getAttribute('aria-pressed')).toBe('false');
    fireEvent.click(screen.getByRole('button', { name: 'See all of Bills in Activity' }));
    expect(screen.getByTestId('where').textContent).toContain('category=bills');
  });

  it('a second tap on the type clears it', async () => {
    serve();
    render(<MemoryRouter><CategorySheet category={{ id: 'bills', name: 'Bills', type: 'own' }} month="2026-11" onClose={() => {}} /></MemoryRouter>);
    const noType = await screen.findByRole('button', { name: /^No type/ });
    expect(noType.getAttribute('aria-pressed')).toBe('true');
    await waitFor(() => expect(rows()).toHaveLength(3));
    expect(screen.getByText('Just the ones of no type')).toBeTruthy();
    fireEvent.click(noType);
    expect(noType.getAttribute('aria-pressed')).toBe('false');
    await waitFor(() => expect(rows()).toHaveLength(4));
    expect(purchasesAsked().at(-1)).toEqual({ category: 'bills', month: '2026-11' });
    expect(screen.queryByText(/^Just /)).toBeNull();
  });
});

describe('giving a purchase its type', () => {
  // Review, Nov 7: a PATCH back left Claude's guess as "You chose it"; the
  // batch's Undo puts back exactly what it was.
  it('moves it as a batch of one, reads the sheet again, and Undo puts back exactly what it was', async () => {
    serve();
    money.post.mockImplementation((path) => Promise.resolve(path === '/transactions/batch'
      ? { changed: 1, undo: 31 } : { restored: 1, kind: 'category' }));
    const changed = vi.fn();
    render(<MemoryRouter><CategorySheet category={{ id: 'bills', name: 'Bills' }} month="2026-11" onClose={() => {}} onChanged={changed} /></MemoryRouter>);
    const pick = await screen.findByRole('combobox', { name: 'Type of Jordan Lee, Sun Nov 1, $2,000.00' });
    expect(pick.value).toBe('bills');
    expect(within(pick).getByRole('option', { name: 'No type' }).selected).toBe(true);
    expect(within(pick).getByRole('option', { name: 'Rent' })).toBeTruthy();
    const yearReads = () => money.get.mock.calls.filter(([p]) => p === '/spending/category').length;
    const before = yearReads();
    fireEvent.change(pick, { target: { value: 'rent' } });
    expect(await screen.findByText('Jordan Lee: moved to Bills › Rent')).toBeTruthy();
    expect(money.post).toHaveBeenCalledWith('/transactions/batch', { action: 'category', ids: ['v1'], category: 'rent' });
    await waitFor(() => expect(yearReads()).toBeGreaterThan(before));
    expect(changed).toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenLastCalledWith('/transactions/batch/undo', { undo: 31 }));
    expect(money.patch).not.toHaveBeenCalled();
    expect(await screen.findByText('Undone')).toBeTruthy();
  });

  it('when the payee’s rule says Bills, offers to send every one to Rent', async () => {
    serve({ rule: { id: 7, category: 'bills', category_name: 'Bills' } });
    money.patch.mockResolvedValue({ transaction: {}, offer_rule: null });
    money.post.mockResolvedValue({ ok: true, changed: 5, id: 7 });
    render(<MemoryRouter><CategorySheet category={{ id: 'bills', name: 'Bills' }} month="2026-11" onClose={() => {}} /></MemoryRouter>);
    fireEvent.change(await screen.findByRole('combobox', { name: /^Type of Jordan Lee, Sun Nov 1, \$1,100/ }), { target: { value: 'rent' } });
    expect(await screen.findByText('Its rule still sends later ones to Bills.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Send every one to Bills › Rent' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/rules', { transaction_id: 'v2', category: 'rent' }));
    expect(await screen.findByText('Every one from Jordan Lee goes to Bills › Rent, and 5 more moved')).toBeTruthy();
  });

  it('a private purchase moves, but is never offered a rule that would name its shop', async () => {
    serve();
    money.patch.mockResolvedValue({ transaction: {}, offer_rule: null });
    render(<MemoryRouter><CategorySheet category={{ id: 'bills', name: 'Bills' }} month="2026-11" onClose={() => {}} /></MemoryRouter>);
    fireEvent.change(await screen.findByRole('combobox', { name: /^Type of Private purchase/ }), { target: { value: 'rent' } });
    expect(await screen.findByText('Private purchase: moved to Bills › Rent')).toBeTruthy();
    expect(money.get.mock.calls.some(([p]) => p.endsWith('/rule'))).toBe(false);
    expect(screen.queryByRole('button', { name: /^Every one from/ })).toBeNull();
  });
});

describe('Spending’s Bills card', () => {
  it('its No type row opens Bills with the purchases of no type', async () => {
    const Spending = (await import('./Spending.jsx')).default;
    serve();
    const base = money.get.getMockImplementation();
    money.get.mockImplementation((path, opts) => (path === '/spending' ? Promise.resolve({
      month: '2026-11', current: true, total: 0, usual: null, history: [], categories: [],
      bills: { id: 'bills', name: 'Bills', spent: 3662, usual: null,
        types: [{ id: 'bills', name: 'No type', spent: 2500, usual: null, untyped: true }, { id: 'internet', name: 'Internet and TV', spent: 12, usual: null }] },
    }) : path.startsWith('/spending/') && path !== '/spending/category' && path !== '/spending/category/purchases'
      ? Promise.resolve({ items: [] }) : base(path, opts)));
    render(<MemoryRouter initialEntries={['/money?month=2026-11#spending']}><Spending /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'No type: $2,500, see its purchases' }));
    await waitFor(() => expect(rows()).toHaveLength(3));
    expect(purchasesAsked()).toEqual([{ category: 'bills', month: '2026-11', type: 'own' }]);
    expect(screen.getByRole('button', { name: /^No type/, pressed: true })).toBeTruthy();
  });
});
