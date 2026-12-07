/**
 * Who paid, by category (2026-11-11): each category's money split by whose paid
 * it, in the By category tile (a switch), in Bills, and in the category's sheet.
 */
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const PARTNER = { person: 'partner', known: true, ownerName: 'Robin', sections: ['today', 'money'] };
const OWNER = { person: 'owner', known: true, ownerName: 'Robin', sections: ['today', 'money', 'career'] };

const o = (spent, count = spent ? 1 : 0) => ({ spent, count });
const owners = (me, partner, both) => ({ me: o(me), partner: o(partner), both: o(both) });
const MONTHS = ['2025-11', '2025-12', '2026-01', '2026-02', '2026-03', '2026-04', '2026-05', '2026-06', '2026-07', '2026-08', '2026-09', '2026-10'];
const history = (f) => MONTHS.map((month, i) => ({ month, owners: f(i) }));

/** A fresh module graph with this person looking, and everything the screen reads loaded after. */
async function load(person = OWNER) {
  vi.resetModules();
  const viewer = await import('../../shared/viewer.js');
  viewer.setViewer(person);
  const api = await import('../../shared/api.js');
  const lib = await import('./lib.js');
  lib.setPartnerName('Jordan');
  const folds = await import('../../shared/folds.js');
  folds.resetFolds?.();
  return { money: api.money, lib, viewer, CategoryWho: await import('./CategoryWho.jsx'), filters: await import('./activityFilters.js') };
}

const CATEGORIES = [
  { id: 'groceries', name: 'Groceries', spent: 1000, usual: null, target: null, private: 0, owners: owners(700, 200, 100) },
  { id: 'eating_out', name: 'Eating out', spent: 400, usual: null, target: null, private: 0, owners: owners(400, 0, 0) },
  { id: 'gifts', name: 'Gifts', spent: 90, usual: null, target: null, private: 0, owners: owners(0, 0, 0) },
];
const BILLS = { id: 'bills', name: 'Bills', spent: 2500, usual: null, owners: owners(1825, 1825, 0),
  types: [{ id: 'rent', name: 'Rent', spent: 2500, usual: null, owners: owners(1825, 1825, 0) }] };

const spendingAnswer = (month) => ({ month, current: false, total: 1490, usual: null, bills: BILLS, categories: CATEGORIES,
  history: MONTHS.map((m) => ({ month: m, spent: 1000 })) });
const yearAnswer = (extra = {}) => ({ id: 'groceries', name: 'Groceries', parent: null, month: '2026-10', average: 900, types: [], shops: [],
  history: MONTHS.map((m) => ({ month: m, spent: 900 })), owners: owners(700, 200, 100),
  owners_history: history((i) => owners(500 + i, i % 2 ? 200 : 0, 50)), ...extra });

afterEach(() => { cleanup(); localStorage.clear(); vi.restoreAllMocks(); });
beforeEach(() => { localStorage.clear(); });

describe('the words', () => {
  it('says each share by its percent, in order, the viewer’s own first', async () => {
    const { CategoryWho: C } = await load();
    expect(C.paidByWords(owners(700, 200, 100))).toBe('Mine 70% · Jordan’s 20% · Joint 10%');
  });

  it('says "All mine" when one paid it all, and nothing when nothing was spent', async () => {
    const { CategoryWho: C } = await load();
    expect(C.paidByWords(owners(400, 0, 0))).toBe('All mine');
    expect(C.paidByWords(owners(0, 0, 25))).toBe('All joint');
    expect(C.paidByWords(owners(0, 0, 0))).toBe('');
  });

  it('always adds to 100%, whatever the rounding', async () => {
    const { CategoryWho: C } = await load();
    expect(C.paidByWords(owners(150, 90, 0))).toBe('Mine 63% · Jordan’s 37%');          // 62.5 and 37.5
    expect(C.paidByWords(owners(1, 1, 1))).toBe('Mine 34% · Jordan’s 33% · Joint 33%');
    expect(C.wholePercents({ me: 0.333, partner: 0.333, both: 0.334 }, ['me', 'partner', 'both'])).toEqual({ me: 33, partner: 33, both: 34 });
  });

  it('shares what was spent, so a refund leaves no one a negative share', async () => {
    const { CategoryWho: C } = await load();
    expect(C.sharesOf(owners(100, -30, 0)).shares).toEqual({ me: 1, partner: 0, both: 0 });
    expect(C.paidByWords(owners(100, -30, 0))).toBe('All mine');
  });

  it('flips for his partner: hers is "Mine", his is his name', async () => {
    const { CategoryWho: C } = await load(PARTNER);
    expect(C.paidByWords(owners(700, 200, 100))).toBe('Mine 20% · Robin’s 70% · Joint 10%');
    expect(C.paidByWords(owners(0, 80, 0))).toBe('All mine');
  });

  it('opens Activity for the category, the owner and the period', async () => {
    const { filters } = await load();
    const q = (s) => Object.fromEntries(new URLSearchParams(s));
    expect(q(filters.categoryWhoLink('partner', 'groceries', '2026-10')))
      .toMatchObject({ show: 'spending', whose: 'partner', category: 'groceries', from: '2026-10-01', to: '2026-10-31' });
    expect(q(filters.categoryWhoLink('both', null, '2026-07..2026-09')))
      .toMatchObject({ whose: 'both', category: 'none', from: '2026-07-01', to: '2026-09-30' });
  });
});

describe('the By category tile', () => {
  const show = async (person = OWNER, search = '?month=2026-10') => {
    const ctx = await load(person);
    ctx.money.get.mockImplementation((path, opts) => Promise.resolve(
      path === '/spending' ? spendingAnswer(opts?.params?.month || '2026-10')
        : path === '/spending/category' ? yearAnswer()
          : path === '/trips' ? { items: [] } : path === '/categories' ? { items: [] } : path === '/spending/category/purchases' ? { items: [], count: 0 } : null));
    const Spending = (await import('./Spending.jsx')).default;
    render(<MemoryRouter initialEntries={[`/money${search}#spending`]}><Spending /></MemoryRouter>);
    await screen.findByRole('switch', { name: 'Split by who paid' });
    return ctx;
  };

  it('is as it was until the switch is on', async () => {
    await show();
    expect(screen.getByRole('switch', { name: 'Split by who paid' }).checked).toBe(false);
    expect(screen.queryByText(/Mine 70%/)).toBeNull();
  });

  it('shows who paid under each category, a bar and the words, once switched on', async () => {
    await show();
    fireEvent.click(screen.getByRole('switch', { name: 'Split by who paid' }));
    expect(screen.getByText('Mine 70% · Jordan’s 20% · Joint 10%')).toBeTruthy();
    expect(screen.getByRole('img', { name: 'Groceries, paid by: Mine 70% · Jordan’s 20% · Joint 10%' })).toBeTruthy();
    // One paid it all: a few words, no bar. Nothing paid for: no line at all.
    expect(screen.getByText('All mine')).toBeTruthy();
    expect(screen.queryByRole('img', { name: /Eating out, paid by/ })).toBeNull();
    expect(screen.queryByRole('img', { name: /Gifts, paid by/ })).toBeNull();
  });

  it('splits Bills, and each type of it', async () => {
    await show();
    fireEvent.click(screen.getByRole('switch', { name: 'Split by who paid' }));
    expect(screen.getByRole('img', { name: 'Bills, paid by: Mine 50% · Jordan’s 50%' })).toBeTruthy();
    expect(screen.getByRole('img', { name: 'Rent, paid by: Mine 50% · Jordan’s 50%' })).toBeTruthy();
  });

  it('keeps the switch on this device, per person', async () => {
    await show();
    fireEvent.click(screen.getByRole('switch', { name: 'Split by who paid' }));
    expect(localStorage.getItem('super-app:money:category-who')).toBe('on');
    cleanup();
    await show();
    expect(screen.getByRole('switch', { name: 'Split by who paid' }).checked).toBe(true);
    expect(screen.getByText('Mine 70% · Jordan’s 20% · Joint 10%')).toBeTruthy();
  });

  it('sits in the title’s own row, a real switch, with the words that say what it does', async () => {
    await show();
    const toggle = screen.getByRole('switch', { name: 'Split by who paid' });
    expect(toggle.getAttribute('type')).toBe('checkbox');
    const head = toggle.closest('.money-card-head');
    expect(within(head).getByRole('heading', { name: 'By category' })).toBeTruthy();
    expect(toggle.closest('label').textContent).toBe('Split by who paid');
    expect(toggle.closest('label').querySelector('.money-toggle-track .money-toggle-thumb')).toBeTruthy();
  });

  it('is off to begin with, one tap turns it on for every category, one tap turns it off, with no reload', async () => {
    await show();
    const toggle = screen.getByRole('switch', { name: 'Split by who paid' });
    expect(toggle.checked).toBe(false);
    expect(localStorage.getItem('super-app:money:category-who')).toBeNull();
    fireEvent.click(toggle);
    expect(toggle.checked).toBe(true);
    expect(screen.getByRole('img', { name: /Groceries, paid by/ })).toBeTruthy();
    expect(screen.getByText('All mine')).toBeTruthy();                     // Eating out, in the same tap
    expect(screen.getByRole('img', { name: 'Bills, paid by: Mine 50% · Jordan’s 50%' })).toBeTruthy();
    fireEvent.click(toggle);
    expect(toggle.checked).toBe(false);
    expect(screen.queryByRole('img', { name: /paid by/ })).toBeNull();
    expect(screen.queryByText('All mine')).toBeNull();
    expect(localStorage.getItem('super-app:money:category-who')).toBe('off');
  });

  it('is not drawn when there is nothing to split', async () => {
    const ctx = await load();
    ctx.money.get.mockImplementation((path) => Promise.resolve(path === '/spending'
      ? { ...spendingAnswer('2026-10'), categories: [] } : path === '/trips' ? { items: [] } : null));
    const Spending = (await import('./Spending.jsx')).default;
    render(<MemoryRouter initialEntries={['/money?month=2026-10#spending']}><Spending /></MemoryRouter>);
    await screen.findByRole('heading', { name: 'By category' });
    expect(screen.queryByRole('switch', { name: 'Split by who paid' })).toBeNull();
  });

  it('keeps his partner’s own switch under her name, never his', async () => {
    await show();
    fireEvent.click(screen.getByRole('switch', { name: 'Split by who paid' }));
    cleanup();
    await show(PARTNER);
    expect(screen.getByRole('switch', { name: 'Split by who paid' }).checked).toBe(false);
    fireEvent.click(screen.getByRole('switch', { name: 'Split by who paid' }));
    expect(localStorage.getItem('partner:super-app:money:category-who')).toBe('on');
  });

  it('says it from her side, with her accounts as "Mine"', async () => {
    await show(PARTNER);
    fireEvent.click(screen.getByRole('switch', { name: 'Split by who paid' }));
    expect(screen.getByText('Mine 20% · Robin’s 70% · Joint 10%')).toBeTruthy();
  });

  it('says nothing about private purchases left out of a category, and one category-free line for her', async () => {
    // The server keeps a private purchase out of every category and sends one line with no category;
    // no field says one was "left out" (a count or a gap would give its category away).
    const ctx = await load(PARTNER);
    ctx.money.get.mockImplementation((path) => Promise.resolve(path === '/spending'
      ? { ...spendingAnswer('2026-10'), private_purchases: { spent: 257.1, count: 1 } }
      : path === '/trips' ? { items: [] } : null));
    const Spending = (await import('./Spending.jsx')).default;
    render(<MemoryRouter initialEntries={['/money?month=2026-10#spending']}><Spending /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('switch', { name: 'Split by who paid' }));
    expect(screen.queryByText(/not in who paid/)).toBeNull();
    const line = screen.getByText(/Private purchases:/);
    expect(line.textContent).toContain('$257');
    expect(line.textContent).toContain('1 purchase, in the total');
    expect(line.textContent).not.toMatch(/Groceries|Gifts|category/i);
  });

  it('splits a run of months too, and a category still opens its purchases in Activity', async () => {
    await show(OWNER, '?month=2026-07..2026-09');
    fireEvent.click(screen.getByRole('switch', { name: 'Split by who paid' }));
    expect(screen.getByText('Mine 70% · Jordan’s 20% · Joint 10%')).toBeTruthy();
    expect(screen.getByRole('button', { name: /Groceries: \$1,000, see its purchases/ })).toBeTruthy();
  });
});

describe('the category sheet', () => {
  const open = async (person = OWNER, year = yearAnswer()) => {
    const ctx = await load(person);
    ctx.money.get.mockImplementation((path) => Promise.resolve(
      path === '/spending' ? spendingAnswer('2026-10') : path === '/spending/category' ? year
        : path === '/trips' ? { items: [] } : path === '/categories' ? { items: [] } : path === '/spending/category/purchases' ? { items: [], count: 0 } : null));
    const Spending = (await import('./Spending.jsx')).default;
    render(<MemoryRouter initialEntries={['/money?month=2026-10#spending']}><Spending /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: /Groceries: \$1,000, see its year/ }));
    return screen.findByRole('heading', { name: 'Who paid', level: 3 });
  };

  it('says who paid the month, with each share’s dollars, percent and purchases', async () => {
    await open();
    expect(screen.getByText(/October 2026: \$1,000 on Groceries\./)).toBeTruthy();
    expect(screen.getByText('$700 · 70%')).toBeTruthy();
    expect(screen.getByText('$200 · 20%')).toBeTruthy();
    expect(screen.getByText('$100 · 10%')).toBeTruthy();
  });

  it('opens each share’s purchases in Activity, and the count is the one on the card', async () => {
    await open();
    const link = screen.getByRole('link', { name: 'See Groceries paid from Jordan’s accounts' });
    const href = link.getAttribute('href');
    expect(Object.fromEntries(new URLSearchParams(href.split('#')[0].split('?')[1])))
      .toMatchObject({ whose: 'partner', category: 'groceries', from: '2026-10-01', to: '2026-10-31', show: 'spending' });
    expect(link.closest('li').textContent).toMatch(/1 purchase · See them/);
  });

  it('says a joint card paid from one person’s account counts for that person, so Joint can read $0 (second review, L7)', async () => {
    await open(OWNER, yearAnswer({ owners: owners(700, 300, 0), owners_history: history(() => owners(700, 300, 0)) }));
    expect(screen.getByText(/a joint card paid from one person’s account counts for that person, and Joint can read \$0/i)).toBeTruthy();
  });

  it('draws the twelve months of shares', async () => {
    await open();
    const list = screen.getByRole('list', { name: 'Each month, Groceries by who paid' });
    expect(within(list).getAllByRole('listitem')).toHaveLength(12);
  });

  it('says in a line, and draws no bar, when only one person ever paid', async () => {
    await open(OWNER, yearAnswer({ owners: owners(900, 0, 0), owners_history: history(() => owners(900, 0, 0)) }));
    expect(screen.getByText('All of Groceries in the last twelve months was paid from My accounts.')).toBeTruthy();
    expect(screen.queryByRole('img', { name: /Groceries by who paid/ })).toBeNull();
  });

  it('is not there when nothing was ever paid for, or when an older answer has no shares', async () => {
    const ctx = await load();
    ctx.money.get.mockImplementation((path) => Promise.resolve(
      path === '/spending' ? spendingAnswer('2026-10') : path === '/spending/category'
        ? yearAnswer({ owners: undefined, owners_history: undefined }) : path === '/trips' ? { items: [] }
          : path === '/categories' ? { items: [] } : { items: [], count: 0 }));
    const Spending = (await import('./Spending.jsx')).default;
    render(<MemoryRouter initialEntries={['/money?month=2026-10#spending']}><Spending /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: /Groceries: \$1,000, see its year/ }));
    await screen.findByRole('heading', { name: /Purchases in October 2026/ });
    expect(screen.queryByRole('heading', { name: 'Who paid', level: 3 })).toBeNull();
  });

  it('says it from her side, and nothing about private purchases left out of the shares', async () => {
    await open(PARTNER, yearAnswer({}));
    expect(screen.queryByText(/not in these shares/)).toBeNull();
    expect(screen.getByRole('link', { name: 'See Groceries paid from Robin’s accounts' })).toBeTruthy();
    expect(screen.getByRole('link', { name: 'See Groceries paid from My accounts' })).toBeTruthy();
  });
});
