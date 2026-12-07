/**
 * Optional subcategories (2026-11-06: "better classify some of the
 * bills (rent, internet, cell phone, etc.)"): chosen on a purchase, shown as
 * Bills by type on Spending and in a category's sheet, fanned out in Where it
 * went, filtered in Activity, and added in Settings.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import TransactionSheet from './TransactionSheet.jsx';
import { CategorySheet, WhereItWent } from './SpendingCharts.jsx';
import { described } from './activityFilters.js';
import { categoryLabel, grouped, isBill } from './categories.js';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const CATS = [
  { id: 'eating_out', name: 'Eating out', kind: 'spend', parent: null, children: ['coffee', 'bars'] },
  { id: 'coffee', name: 'Coffee', kind: 'spend', parent: 'eating_out' },
  { id: 'bars', name: 'Bars', kind: 'spend', parent: 'eating_out', hidden: 1 },
  { id: 'groceries', name: 'Groceries', kind: 'spend', parent: null, children: [] },
  { id: 'bills', name: 'Bills', kind: 'bills', parent: null, children: ['rent', 'internet'] },
  { id: 'rent', name: 'Rent', kind: 'bills', parent: 'bills' },
  { id: 'internet', name: 'Internet and TV', kind: 'bills', parent: 'bills' },
  { id: 'saving', name: 'Saving', kind: 'saving', parent: null, children: [] },
];
const TX = {
  id: 't1', date: '2026-11-02', amount: 80, name: 'SPECTRUM', merchant_name: 'Spectrum', kind: 'spend',
  category: 'bills', category_name: 'Bills', category_source: 'claude', category_reason: 'Claude’s guess',
  guess: 0, account_name: 'Amex', account_mask: '1004', private: false, pending: 0, note: '', shared: 0,
};

beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  money.get.mockImplementation((path) => Promise.resolve(
    path === '/categories' ? { items: CATS } : path === '/labels' ? { items: [] }
      : path.endsWith('/rule') ? { rule: null } : {}));
});

describe('the helpers', () => {
  it('group each category with its shown types and name a type with its parent', () => {
    const groups = grouped(CATS, { kinds: ['spend', 'bills'] });
    expect(groups.map((g) => [g.id, g.types.map((t) => t.id)])).toEqual([
      ['eating_out', ['coffee']], ['groceries', []], ['bills', ['rent', 'internet']]]);
    expect(grouped(CATS, { keep: 'bars' })[0].types.map((t) => t.id)).toEqual(['coffee', 'bars']);
    expect(categoryLabel('internet', CATS)).toBe('Bills › Internet and TV');
    expect(categoryLabel('groceries', CATS)).toBe('Groceries');
    expect([isBill('rent', CATS), isBill('bills', CATS), isBill('coffee', CATS), isBill('bills', [])]).toEqual([true, true, false, true]);
  });

  it('a filter chip says the type with its parent', () => {
    expect(described({ category: 'internet' }, { categories: CATS }).map((c) => c.label)).toEqual(['Bills › Internet and TV']);
  });
});

describe('a purchase’s category', () => {
  const sheet = (tx = TX) => render(<MemoryRouter><TransactionSheet tx={tx} onClose={() => {}} onChanged={() => {}} /></MemoryRouter>);

  it('lists each type under its category, the category itself first', async () => {
    sheet();
    fireEvent.click(await screen.findByRole('button', { name: /^Category, / }));
    const select = screen.getByLabelText('Category');
    await within(select).findByRole('option', { name: 'Internet and TV' });
    const groups = [...select.querySelectorAll('optgroup')].map((g) => [g.label, [...g.querySelectorAll('option')].map((o) => o.textContent)]);
    expect(groups).toEqual([['Eating out', ['Eating out (any)', 'Coffee']], ['Bills', ['Bills (any)', 'Rent', 'Internet and TV']]]);
    // Categories without types stay plain options; a hidden type isn't offered.
    expect(within(select).getByRole('option', { name: 'Groceries' }).parentElement.tagName).toBe('SELECT');
    expect(within(select).queryByRole('option', { name: 'Bars' })).toBeNull();
  });

  it('moving it to a type names the type with its parent, and so does the rule', async () => {
    money.patch.mockResolvedValue({ ok: true });
    money.post.mockResolvedValue({ ok: true, changed: 1, id: 4 });
    sheet();
    fireEvent.click(await screen.findByRole('button', { name: /^Category, / }));
    const select = screen.getByLabelText('Category');
    await within(select).findByRole('option', { name: 'Internet and TV' });
    fireEvent.change(select, { target: { value: 'internet' } });
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/transactions/t1', { category: 'internet' }));
    expect(await screen.findByText('Use Bills › Internet and TV for…')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Every Spectrum' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/rules', { transaction_id: 't1', category: 'internet' }));
    expect(await screen.findByText('Every purchase from Spectrum goes to Bills › Internet and TV')).toBeTruthy();
  });

  it('a purchase in a type offers to always use it, by its full name', async () => {
    sheet({ ...TX, category: 'coffee', category_name: 'Coffee', merchant_name: 'Blue Bottle' });
    fireEvent.click(await screen.findByRole('button', { name: /^Category, / }));
    expect(await screen.findByRole('button', { name: 'Always use Eating out › Coffee for Blue Bottle' })).toBeTruthy();
  });
});

describe('Spending’s Bills card', () => {
  const SPENDING = {
    month: '2026-10', current: false, total: 300, usual: 280, history: [],
    categories: [{ id: 'eating_out', name: 'Eating out', spent: 300, usual: 280, target: null, private: 0 }],
    bills: { id: 'bills', name: 'Bills', spent: 2510, usual: 2490,
      types: [{ id: 'rent', name: 'Rent', spent: 2400, usual: 2400 }, { id: 'internet', name: 'Internet and TV', spent: 80, usual: 65 },
        { id: 'bills', name: 'No type', spent: 30, usual: null, untyped: true }] },
  };
  const YEAR = { id: 'internet', name: 'Internet and TV', parent: { id: 'bills', name: 'Bills' }, month: '2026-10', average: 65,
    history: [{ month: '2026-09', spent: 65 }, { month: '2026-10', spent: 80 }], types: [], shops: [] };

  it('shows each type against usual, and a type opens its year', async () => {
    const Spending = (await import('./Spending.jsx')).default;
    money.get.mockImplementation((path) => Promise.resolve(path === '/spending' ? SPENDING
      : path === '/spending/category' ? YEAR : { items: [] }));
    const Where = () => { const l = useLocation(); return <output data-testid="where">{l.search}{l.hash}</output>; };
    render(<MemoryRouter initialEntries={['/money?month=2026-10#spending']}><Spending /><Where /></MemoryRouter>);
    const card = (await screen.findByRole('heading', { name: 'Bills' })).closest('section');
    expect(within(card).getByText('$2,510')).toBeTruthy();
    expect(within(card).getByText('A usual month is $2,490')).toBeTruthy();
    const types = within(card).getByRole('list', { name: 'Bills by type' });
    expect(within(types).getAllByRole('listitem').map((li) => li.querySelector('.money-row-name').textContent))
      .toEqual(['Rent', 'Internet and TV', 'No type']);
    expect(within(card).getByText('$15 above usual')).toBeTruthy();
    // Bills of no type are Bills' own: the row opens Bills' purchases of no type.
    expect(within(card).getByRole('button', { name: 'No type: $30, see its purchases' })).toBeTruthy();
    fireEvent.click(within(card).getByRole('button', { name: 'Internet and TV: $80, see its year' }));
    expect(await screen.findByText('$80 in October 2026')).toBeTruthy();
    expect(screen.getByText('About $65 in a usual month · counts in Bills')).toBeTruthy();
    expect(money.get).toHaveBeenCalledWith('/spending/category', { params: { category: 'internet', month: '2026-10' } });
    fireEvent.click(screen.getByRole('button', { name: 'See them in Activity' }));
    expect(screen.getByTestId('where').textContent)
      .toBe('?from=2026-10-01&to=2026-10-31&show=spending&category=internet#activity');
  });

  it('is not drawn for a month without bills', async () => {
    const Spending = (await import('./Spending.jsx')).default;
    money.get.mockImplementation((path) => Promise.resolve(path === '/spending'
      ? { ...SPENDING, bills: { id: 'bills', name: 'Bills', spent: 0, usual: null, types: [] } } : { items: [] }));
    render(<MemoryRouter><Spending /></MemoryRouter>);
    await screen.findByRole('heading', { name: 'By category' });
    expect(screen.queryByRole('heading', { name: 'Bills' })).toBeNull();
  });
});

describe('a category with types, tapped', () => {
  it('shows its month by type above where it went', async () => {
    money.get.mockResolvedValue({ id: 'eating_out', name: 'Eating out', parent: null, month: '2026-11', average: 150,
      history: [{ month: '2026-10', spent: 140 }, { month: '2026-11', spent: 120 }],
      types: [{ id: 'restaurants', name: 'Restaurants', spent: 90 }, { id: 'eating_out', name: 'No type', spent: 20, untyped: true },
        { id: 'coffee', name: 'Coffee', spent: 10 }],
      shops: [{ name: 'Lilia', spent: 90, count: 1, private: false }] });
    render(<MemoryRouter><CategorySheet category={{ id: 'eating_out', name: 'Eating out' }} month="2026-11" onClose={() => {}} /></MemoryRouter>);
    const heading = await screen.findByRole('heading', { name: 'By type' });
    const list = screen.getByRole('list', { name: 'Eating out by type in November 2026' });
    expect(within(list).getAllByRole('listitem').map((li) => li.textContent)).toEqual(['Restaurants$90', 'No type$20', 'Coffee$10']);
    const where = screen.getByRole('heading', { name: 'Where it went in November 2026' });
    expect(heading.compareDocumentPosition(where) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('a category without types has no By type', async () => {
    money.get.mockResolvedValue({ id: 'groceries', name: 'Groceries', parent: null, month: '2026-11', average: null,
      history: [{ month: '2026-11', spent: 40 }], types: [], shops: [] });
    render(<MemoryRouter><CategorySheet category={{ id: 'groceries', name: 'Groceries' }} month="2026-11" onClose={() => {}} /></MemoryRouter>);
    await screen.findByText('$40 in November 2026');
    expect(screen.queryByRole('heading', { name: 'By type' })).toBeNull();
  });
});

describe('where it went', () => {
  it('fans Bills out by type beside Spending’s categories', async () => {
    window.matchMedia = (q) => ({ matches: q.includes('1200'), media: q, addEventListener() {}, removeEventListener() {} });
    money.get.mockResolvedValue({ month: '2026-11', income: 3450, bills: 2480, spending: 300, bought: 300, refunds: 0, saving: 0,
      left: 670, from_before: 0, categories: [{ id: 'eating_out', name: 'Eating out', spent: 300 }],
      bill_types: [{ id: 'rent', name: 'Rent', spent: 2400 }, { id: 'internet', name: 'Internet and TV', spent: 80 }] });
    const { container } = render(<MemoryRouter><WhereItWent month="2026-11" /></MemoryRouter>);
    expect(await screen.findByRole('img', { name: /Bills: Rent \$2,400, Internet and TV \$80\. Spending: Eating out \$300\.$/ })).toBeTruthy();
    // Came in, then Bills, Spending, Left over, then Rent, Internet and Eating out.
    expect(container.querySelectorAll('.money-sankey-node')).toHaveLength(7);
    // Came in to three; Bills to its two types; Spending to its one category.
    expect(container.querySelectorAll('.money-sankey-ribbon')).toHaveLength(6);
    expect(container.querySelectorAll('.money-sankey-ribbon.is-neutral')).toHaveLength(3);
    delete window.matchMedia;
  });
});

describe('Settings › Categories', () => {
  const SET = {
    '/settings': { cushion: '500', payday: 'auto', face_id: 'off', claude_joint: 'off' },
    '/overview': { accounts: [] },
    '/status': { plaid: { ready: true }, vault: { ready: true }, logins: [] },
    '/categories': { items: CATS },
    '/heads-up': { items: [] },
    '/private-shops': { locked: false, count: 0, items: [] },
    '/rules': { items: [], names: [] },
  };

  it('lists types under their category, renames and hides one, and adds one', async () => {
    const Settings = (await import('./Settings.jsx')).default;
    money.get.mockImplementation((path) => Promise.resolve(SET[path] || {}));
    money.patch.mockResolvedValue({});
    money.post.mockResolvedValue({ id: 'car_insurance' });
    render(<MemoryRouter><Settings /></MemoryRouter>);
    // Categories start folded to their count and how many subcategories.
    // Opened by the button as it is now: Settings' wait can come in just
    // after it drew, under a full parallel run (Pending.jsx).
    expect(await screen.findByText('4 subcategories, 1 hidden', {}, { timeout: 5000 })).toBeTruthy();
    await waitFor(() => {
      const open = screen.getByRole('button', { name: /^Categories/ });
      if (open.getAttribute('aria-expanded') === 'false') fireEvent.click(open);
      expect(screen.getByRole('list', { name: 'Bills’s subcategories' })).toBeTruthy();
    }, { timeout: 5000 });
    const card = screen.getByRole('heading', { name: /^Categories/ }).closest('section');
    const bills = within(card).getByRole('list', { name: 'Bills’s subcategories' });
    expect(within(bills).getAllByRole('textbox').map((i) => i.value)).toEqual(['Rent', 'Internet and TV']);
    // Hidden ones are listed too, to show them again.
    const eating = within(card).getByRole('list', { name: 'Eating out’s subcategories' });
    expect(within(eating).getAllByRole('switch').map((s) => s.checked)).toEqual([true, false]);
    // Targets are for top-level categories only.
    // Settings draws in parts: Targets can come after Categories.
    const targets = (await screen.findByRole('heading', { name: /^Targets/ }, { timeout: 5000 })).closest('section');
    expect(within(targets).queryByLabelText('Coffee')).toBeNull();

    const name = within(bills).getByLabelText('Name of Bills › Internet and TV');
    fireEvent.change(name, { target: { value: 'Internet' } });
    fireEvent.blur(name);
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/categories/internet', { name: 'Internet' }));
    fireEvent.click(within(eating).getAllByRole('switch')[1]);
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/categories/bars', { hidden: false }));

    fireEvent.click(within(card).getByRole('button', { name: 'Add a subcategory to Bills' }));
    const field = within(card).getByLabelText('New subcategory of Bills');
    expect(within(card).getByRole('button', { name: 'Add' }).disabled).toBe(true);
    fireEvent.change(field, { target: { value: ' Car insurance ' } });
    fireEvent.click(within(card).getByRole('button', { name: 'Add' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/categories', { name: 'Car insurance', parent: 'bills' }));
    expect(await screen.findByText('Added Bills › Car insurance')).toBeTruthy();

    // And a category of its own (roadmap N23).
    fireEvent.click(within(card).getByRole('button', { name: 'Add a category' }));
    fireEvent.change(within(card).getByLabelText('New category'), { target: { value: 'Pets' } });
    fireEvent.click(within(card).getByRole('button', { name: 'Add' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/categories', { name: 'Pets' }));
  });
});
