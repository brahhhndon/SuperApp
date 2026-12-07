/**
 * Spending's charts (2026-11-06: "very limited ways to visualize any
 * of the data"): a category's year, top shops, the month day by day.
 */
import { useEffect } from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import { CategorySheet, DayCalendar, TopShops, WhereItWent } from './SpendingCharts.jsx';
import CashFlow from './CashFlow.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const YEAR = {
  id: 'eating_out', name: 'Eating out', month: '2026-11', average: 158,
  history: Array.from({ length: 12 }, (_, i) => ({ month: `2026-${String(i + 1).padStart(2, '0')}`, spent: i === 10 ? 0 : 100 + i })).map((h, i) => (i === 11 ? { month: '2026-11', spent: 57 } : h)),
  shops: [{ name: 'Corner Bistro', spent: 44, count: 1, private: false, key: 'm:corner-bistro' },
    { name: 'Private purchases', spent: 12, count: 1, private: true, key: null }],
};

const seen = { at: null };
function Where() {
  const at = useLocation();
  useEffect(() => { seen.at = at; });
  return null;
}

beforeEach(() => { vi.clearAllMocks(); resetFolds(); seen.at = null; });

describe('a category, tapped', () => {
  it('shows its month against usual, its year and where it went', async () => {
    money.get.mockResolvedValue(YEAR);
    render(<MemoryRouter><CategorySheet category={{ id: 'eating_out', name: 'Eating out' }} month="2026-11" onClose={() => {}} /><Where /></MemoryRouter>);
    expect(await screen.findByText('$57 in November 2026')).toBeTruthy();
    expect(money.get).toHaveBeenCalledWith('/spending/category', { params: { category: 'eating_out', month: '2026-11' } });
    expect(screen.getByText('About $158 in a usual month')).toBeTruthy();
    expect(screen.getByRole('img', { name: 'Eating out, the last twelve months; usual $158' })).toBeTruthy();
    expect(screen.getByText('Corner Bistro')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'See them in Activity' }));
    await waitFor(() => expect(seen.at.hash).toBe('#activity'));
    expect(seen.at.search).toContain('category=eating_out');
  });

  it('asks for unsorted purchases as "none"', async () => {
    money.get.mockResolvedValue({ ...YEAR, id: null, name: 'Not sorted yet', average: null });
    render(<MemoryRouter><CategorySheet category={{ id: null, name: 'Not sorted yet' }} month="2026-11" onClose={() => {}} /></MemoryRouter>);
    expect(await screen.findByText('No full month to compare with yet')).toBeTruthy();
    expect(money.get).toHaveBeenCalledWith('/spending/category', { params: { category: 'none', month: '2026-11' } });
  });
});

describe('top shops and the calendar', () => {
  it('lists shops biggest first, a private one only by the server’s words', async () => {
    money.get.mockResolvedValue({ items: YEAR.shops });
    render(<MemoryRouter><TopShops month="2026-11" /></MemoryRouter>);
    const list = await screen.findByRole('list', { name: 'Top shops in November 2026' });
    expect(within(list).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      'Corner Bistro$441 purchase', 'Private purchases$121 purchase']);
  });

  it('draws each day, Sunday first, and a day opens its purchases', async () => {
    money.get.mockResolvedValue({ month: '2026-11', first_weekday: 6, length: 30, days: [
      { date: '2026-11-01', spent: 68, income: false }, { date: '2026-11-02', spent: 0, income: true }] });
    render(<MemoryRouter><DayCalendar month="2026-11" /><Where /></MemoryRouter>);
    const sunday = await screen.findByRole('button', { name: 'Sun Nov 1: $68 spent' });
    expect(screen.getByRole('button', { name: 'Mon Nov 2: nothing spent, money came in' })).toBeTruthy();
    // Nov 1 2026 is a Sunday: the first cell, nothing before it.
    expect(sunday.parentElement.firstElementChild).toBe(sunday);
    fireEvent.click(sunday);
    await waitFor(() => expect(seen.at.hash).toBe('#activity'));
    expect(seen.at.search).toContain('from=2026-11-01');
    expect(seen.at.search).toContain('to=2026-11-01');
  });
});

describe('where it went', () => {
  const FLOW = { month: '2026-11', income: 3450, bills: 2492, spending: 429, bought: 429, refunds: 0, saving: 0, left: 529, from_before: 0,
    categories: [{ id: 'shopping', name: 'Shopping', spent: 254 }, { id: 'groceries', name: 'Groceries', spent: 175 }] };
  const screenWidth = (wide) => {
    window.matchMedia = (q) => ({ matches: wide && q.includes('1200'), media: q, addEventListener() {}, removeEventListener() {} });
  };

  it('on a phone, one bar with each part in words', async () => {
    screenWidth(false);
    money.get.mockResolvedValue(FLOW);
    render(<MemoryRouter><WhereItWent month="2026-11" /></MemoryRouter>);
    expect(await screen.findByRole('img', { name: '$3,450 came in: bills $2,492, spending $429, left over $529.' })).toBeTruthy();
    expect(screen.getByText('Bills')).toBeTruthy();
    delete window.matchMedia;
  });

  it('on a wide screen, a Sankey from what came in to each category', async () => {
    screenWidth(true);
    money.get.mockResolvedValue(FLOW);
    const { container } = render(<MemoryRouter><WhereItWent month="2026-11" /></MemoryRouter>);
    await screen.findByRole('img', { name: /came in/ });
    // Came in; bills, spending, left over; two categories.
    expect(container.querySelectorAll('.money-sankey-node')).toHaveLength(6);
    // Came in to three parts, spending to two categories.
    expect(container.querySelectorAll('.money-sankey-ribbon')).toHaveLength(5);
    expect(container.textContent).toContain('Shopping $254');
    // Each category opens its month's purchases (roadmap N11).
    const shopping = screen.getByRole('link', { name: 'Shopping: $254, see its purchases' });
    expect(shopping.getAttribute('href')).toContain('category=shopping');
    expect(shopping.getAttribute('href')).toContain('from=2026-11-01');
    delete window.matchMedia;
  });

  it('draws refunds as money that came back, so the categories fit inside Spending', async () => {
    screenWidth(true);
    // Shopping's return (-$210) beat its purchases: bought $300, spending $90 net.
    money.get.mockResolvedValue({ ...FLOW, income: 3000, bills: 1200, spending: 90, bought: 300, refunds: 210, left: 1710,
      categories: [{ id: 'eating_out', name: 'Eating out', spent: 300 }] });
    const { container } = render(<MemoryRouter><WhereItWent month="2026-11" /></MemoryRouter>);
    expect(await screen.findByRole('img', {
      name: '$3,000 came in and $210 in refunds: bills $1,200, spending $300, left over $1,710. Spending: Eating out $300.' })).toBeTruthy();
    // What came in and what went are the same amount of ink, and Spending's
    // categories fill it exactly (the gaps between nodes aside).
    const nodes = [...container.querySelectorAll('.money-sankey-node')].map((n) => ({
      x: Number(n.getAttribute('x')), h: Number(n.getAttribute('height')) }));
    const ink = (x) => nodes.filter((n) => n.x === x).reduce((a, n) => a + n.h, 0);
    expect(nodes.filter((n) => n.x === 0)).toHaveLength(2);
    expect(Math.abs(ink(0) - ink(330))).toBeLessThan(0.5);
    delete window.matchMedia;
  });

  it('draws nothing for a month with nothing in or out', async () => {
    screenWidth(false);
    money.get.mockResolvedValue({ ...FLOW, income: 0, bills: 0, spending: 0, bought: 0, left: 0, categories: [] });
    const { container } = render(<MemoryRouter><WhereItWent month="2026-11" /></MemoryRouter>);
    await waitFor(() => expect(money.get).toHaveBeenCalled());
    expect(container.querySelector('.money-card')).toBeNull();
    delete window.matchMedia;
  });
});

describe('a category sheet, opened on another category', () => {
  it('never shows the last category’s year under the new name', async () => {
    let answerShopping;
    money.get.mockImplementation((path, { params } = {}) => (path !== '/spending/category' ? Promise.resolve({ items: [] })
      : params.category === 'eating_out' ? Promise.resolve(YEAR)
        : new Promise((resolve) => { answerShopping = resolve; })));
    const { rerender } = render(<MemoryRouter><CategorySheet category={{ id: 'eating_out', name: 'Eating out' }} month="2026-11" onClose={() => {}} /></MemoryRouter>);
    expect(await screen.findByText('Corner Bistro')).toBeTruthy();
    rerender(<MemoryRouter><CategorySheet category={{ id: 'shopping', name: 'Shopping' }} month="2026-11" onClose={() => {}} /></MemoryRouter>);
    expect(screen.queryByText('Corner Bistro')).toBeNull();
    expect(screen.getByText('Reading its year…')).toBeTruthy();
    answerShopping({ ...YEAR, id: 'shopping', name: 'Shopping', shops: [{ name: 'Uniqlo', spent: 40, count: 1, private: false }] });
    expect(await screen.findByText('Uniqlo')).toBeTruthy();
  });

  it('says each month of the year in words', async () => {
    money.get.mockResolvedValue(YEAR);
    render(<MemoryRouter><CategorySheet category={{ id: 'eating_out', name: 'Eating out' }} month="2026-11" onClose={() => {}} /></MemoryRouter>);
    expect(await screen.findByText('October 2026: $109')).toBeTruthy();
    expect(screen.getByText('November 2026: $57')).toBeTruthy();
  });
});

describe('every number opens what makes it up', () => {
  // Roadmap N11 (Nov 7): Top shops, a category's shops and months, and Cash
  // flow's months open Activity filtered to them.
  const query = (a) => new URLSearchParams(a.getAttribute('href').split('#')[0].split('?')[1]);

  it('a shop opens its sheet; the private row opens the private ones, by label', async () => {
    const SHOP = { key: 'm:corner-bistro', name: 'Corner Bistro', month: '2026-11', total: 120, count: 3, first: '2026-09-04',
      history: Array.from({ length: 12 }, (_, i) => ({ month: `2026-${String(i + 1).padStart(2, '0')}`, spent: i === 10 ? 44 : 0 })),
      rule: { category: 'eating_out', category_name: 'Eating out' },
      purchases: [{ id: 'p1', date: '2026-11-02', amount: 44, category_name: 'Eating out', account_name: 'Amex' }] };
    money.get.mockImplementation((path) => Promise.resolve(path === '/spending/shops' ? { items: YEAR.shops }
      : path === '/shops/m%3Acorner-bistro' ? SHOP : null));
    render(<MemoryRouter><TopShops month="2026-11" /><Where /></MemoryRouter>);
    const secret = await screen.findByRole('link', { name: /^Private purchases/ });
    expect(Object.fromEntries(query(secret))).toEqual({ from: '2026-11-01', to: '2026-11-30', show: 'private' });
    fireEvent.click(screen.getByRole('button', { name: /^Corner Bistro: \$44, 1 purchase; open the shop/ }));
    const sheet = await screen.findByRole('dialog', { name: 'Corner Bistro' });
    expect(await within(sheet).findByText('$120 over 3 purchases since Fri Sep 4')).toBeTruthy();
    expect(within(sheet).getByText('Eating out')).toBeTruthy();
    expect(within(within(sheet).getByRole('list', { name: 'Corner Bistro’s latest purchases' })).getAllByRole('listitem')).toHaveLength(1);
    fireEvent.click(within(sheet).getByRole('button', { name: 'See all 3 in Activity' }));
    await waitFor(() => expect(seen.at.hash).toBe('#activity'));
    expect(seen.at.search).toContain('shop=m%3Acorner-bistro');
  });

  it('in a category, a shop keeps the category, and a month read opens that month', async () => {
    money.get.mockResolvedValue(YEAR);
    const onClose = vi.fn();
    render(<MemoryRouter><CategorySheet category={{ id: 'eating_out', name: 'Eating out' }} month="2026-11" onClose={onClose} /><Where /></MemoryRouter>);
    const shop = await screen.findByRole('link', { name: /^Corner Bistro/ });
    expect(query(shop).get('category')).toBe('eating_out');
    expect(query(shop).get('shop')).toBe('m:corner-bistro');
    // A finger on March: the reading stays, with a way to its purchases.
    const bars = screen.getByRole('img', { name: /Eating out, the last twelve months/ });
    bars.getBoundingClientRect = () => ({ left: 0, width: 120, top: 0, height: 40 });
    fireEvent.pointerDown(bars, { clientX: 25, pointerType: 'touch' });
    fireEvent.pointerLeave(bars, { pointerType: 'touch' });
    fireEvent.click(await screen.findByRole('button', { name: 'See Mar’s purchases' }));
    expect(onClose).toHaveBeenCalled();
    await waitFor(() => expect(seen.at.hash).toBe('#activity'));
    expect(seen.at.search).toContain('category=eating_out');
    expect(seen.at.search).toContain('from=2026-03-01');
    expect(seen.at.search).toContain('to=2026-03-31');
  });

  it('a month of cash flow, tapped, offers its purchases', async () => {
    money.get.mockResolvedValue({ month: '2026-11', income: 100, out: 50, kept: 50, rate_12: null, moved_to_saving: 0,
      history: [{ month: '2026-10', income: 5000, out: 4200, kept: 800 }, { month: '2026-11', income: 100, out: 50, kept: 50 }] });
    render(<MemoryRouter><CashFlow month="2026-11" /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: /^October 2026: / }));
    expect(screen.getByText(/\$800 kept \(16%\)/)).toBeTruthy();
    const link = screen.getByRole('link', { name: 'See Oct’s purchases' });
    expect(Object.fromEntries(query(link))).toEqual({ from: '2026-10-01', to: '2026-10-31' });
  });

  it('reads this month against the same days of the last, dotted and in words (gameplan item 11)', async () => {
    money.get.mockResolvedValue({ month: '2026-11', current: true, income: 3000, out: 240, kept: 2760, rate_12: null,
      moved_to_saving: 0,
      history: [{ month: '2026-10', income: 5000, out: 4200, kept: 800 }, { month: '2026-11', income: 3000, out: 240, kept: 2760 }],
      prior: { month: '2026-10', days: 3, through: '2026-10-03', income: 0, out: 410 },
      daily: { days: 30, this: [40, 40, 240], last: [100, 100, 410] } });
    const { container } = render(<MemoryRouter><CashFlow month="2026-11" /></MemoryRouter>);
    // Named in words, not by color: a key and a sentence with both figures.
    expect(await screen.findByText('Last month')).toBeTruthy();
    expect(screen.getByText('This month')).toBeTruthy();
    expect(screen.getByText('By Nov 3, $240 out; last month by Oct 3, $410.')).toBeTruthy();
    expect(container.querySelector('.money-flow-last-line')).toBeTruthy();
    // A finger on day 2 reads both.
    const chart = screen.getByRole('img', { name: /Money out day by day, this month against Oct/ });
    chart.getBoundingClientRect = () => ({ left: 0, width: 290, top: 0, height: 96 });
    fireEvent.pointerDown(chart, { clientX: 10, pointerType: 'touch' });
    expect(screen.getByText('Nov 2: $40 out · Oct 2: $100')).toBeTruthy();
    fireEvent.pointerLeave(chart, { pointerType: 'touch' });
    expect(screen.getByText('Last month')).toBeTruthy();
  });

  it('a month that is over is read against all of the one before, by name', async () => {
    money.get.mockResolvedValue({ month: '2026-10', current: false, income: 5000, out: 4200, kept: 800, rate_12: null,
      moved_to_saving: 0, history: [{ month: '2026-10', income: 5000, out: 4200, kept: 800 }],
      prior: { month: '2026-09', days: 30, through: '2026-09-30', income: 5000, out: 3900 },
      daily: { days: 31, this: Array.from({ length: 31 }, (_, i) => (i + 1) * 135.48), last: Array.from({ length: 30 }, (_, i) => (i + 1) * 130) } });
    render(<MemoryRouter><CashFlow month="2026-10" /></MemoryRouter>);
    expect(await screen.findByText('$4,200 out in Oct; $3,900 in Sep.')).toBeTruthy();
    expect(screen.getByText('Sep')).toBeTruthy();
  });

  it('draws no comparison without one', async () => {
    money.get.mockResolvedValue({ month: '2026-11', current: true, income: 100, out: 50, kept: 50, rate_12: null,
      moved_to_saving: 0, history: [{ month: '2026-11', income: 100, out: 50, kept: 50 }] });
    render(<MemoryRouter><CashFlow month="2026-11" /></MemoryRouter>);
    expect(await screen.findByText('Came in')).toBeTruthy();
    expect(screen.queryByText('Last month')).toBeNull();
  });
});
