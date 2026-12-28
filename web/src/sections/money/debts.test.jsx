/**
 * Debts and the payoff planner (roadmap X11): the arithmetic (payoff.js)
 * against figures worked by hand, and the card and sheet on Overview.
 */
import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetArrangements } from '../../shared/arrange.js';
import Debts, { spanWords } from './Debts.jsx';
import { estimatedMinimum, monthAfter, payoffOrder, plan } from './payoff.js';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const CARD = { id: 'amex', name: 'Gold', balance: 1000, rate: 24, minimum: 100 };
const CAR = { id: 'car', name: 'Car', balance: 500, rate: 6, minimum: 50 };

describe('the payoff arithmetic', () => {
  it('one debt at no interest is its balance over the payment', () => {
    const p = plan([{ id: 'a', name: 'A', balance: 1000, rate: 0, minimum: 100 }], { start: '2026-11' });
    expect(p.done).toBe(true);
    expect(p.months).toBe(10);
    expect(p.debtFree).toBe('2027-09');
    expect(p.interest).toBe(0);
    expect(p.paid).toBe(1000);
    expect(p.schedule[0]).toEqual({ month: '2026-12', interest: 0, paid: 100, left: 900, payments: { a: 100 } });
  });

  it('charges a month of interest before each payment', () => {
    // $1,000 at 12% a year: $10 the first month, then on what is left.
    const p = plan([{ id: 'a', name: 'A', balance: 1000, rate: 12, minimum: 510 }], { start: '2026-11' });
    expect(p.schedule[0]).toMatchObject({ interest: 10, paid: 510, left: 500 });
    expect(p.schedule[1]).toMatchObject({ interest: 5, paid: 505, left: 0 });
    expect(p.months).toBe(2);
    expect(p.interest).toBe(15);
  });

  it('avalanche pays the highest rate first; snowball the smallest balance', () => {
    expect(payoffOrder([CAR, CARD], 'avalanche').map((d) => d.id)).toEqual(['amex', 'car']);
    expect(payoffOrder([CARD, CAR], 'snowball').map((d) => d.id)).toEqual(['car', 'amex']);
    // An unknown rate counts as the lowest.
    expect(payoffOrder([{ ...CAR, rate: null }, { ...CARD, rate: 1 }], 'avalanche').map((d) => d.id)).toEqual(['amex', 'car']);
  });

  it('avalanche costs no more than snowball, and the extra rolls on when a debt is paid', () => {
    const a = plan([CARD, CAR], { method: 'avalanche', extra: 200, start: '2026-11' });
    const s = plan([CARD, CAR], { method: 'snowball', extra: 200, start: '2026-11' });
    expect(a.done && s.done).toBe(true);
    expect(a.budget).toBe(350);
    expect(a.interest).toBeLessThan(s.interest);
    // Every month pays the whole budget until the last.
    expect(a.schedule.slice(0, -1).every((m) => m.paid === 350)).toBe(true);
    expect(a.order.map((o) => o.id)).toEqual(['amex', 'car']);
    expect(a.order[0].months).toBeLessThanOrEqual(a.order[1].months);
    expect(s.order[0]).toMatchObject({ id: 'car', month: monthAfter('2026-11', s.order[0].months) });
    // What went in is what was owed plus the interest.
    expect(Math.abs(a.paid - (1500 + a.interest))).toBeLessThan(0.05);
  });

  it('a paid-off debt\'s minimum rolls into the next one', () => {
    // $150 a month throughout: B gets $50 beside A, then the whole $150. Without A's $100 it would take 20 months.
    const a = { id: 'a', name: 'A', balance: 100, rate: 0, minimum: 100 };
    const b = { id: 'b', name: 'B', balance: 1000, rate: 0, minimum: 50 };
    const p = plan([a, b], { method: 'snowball', start: '2026-11' });
    expect(p.schedule.slice(0, 2).map((m) => m.payments)).toEqual([{ a: 100, b: 50 }, { b: 150 }]);
    expect(p.months).toBe(8);
  });

  it('more a month means sooner and cheaper', () => {
    const none = plan([CARD, CAR], { extra: 0 });
    const more = plan([CARD, CAR], { extra: 300 });
    expect(more.months).toBeLessThan(none.months);
    expect(more.interest).toBeLessThan(none.interest);
  });

  it('a payment that never outruns the interest stops at fifty years, said as not done', () => {
    const p = plan([{ id: 'a', name: 'A', balance: 10000, rate: 30, minimum: 100 }], { start: '2026-11' });
    expect(p.done).toBe(false);
    expect(p.months).toBeNull();
    expect(p.debtFree).toBeNull();
    expect(p.schedule).toHaveLength(600);
  });

  it('estimates a missing minimum and plans an unknown rate at 0%, and says which', () => {
    expect(estimatedMinimum(1000, 24)).toBeCloseTo(30);            // 1% + $20 interest
    expect(estimatedMinimum(500, 0)).toBe(25);                      // the $25 floor
    expect(estimatedMinimum(10, 0)).toBe(10);                       // never more than owed
    const p = plan([{ id: 'x', name: 'X', balance: 1000, rate: null, minimum: null }], { start: '2026-11' });
    expect(p.estimated).toEqual(['x']);
    expect(p.unrated).toEqual(['x']);
    expect(p.interest).toBe(0);
    expect(p.months).toBe(40);
  });

  it('leaves out what is owed nothing', () => {
    const p = plan([{ id: 'z', name: 'Z', balance: 0, rate: 20, minimum: 25 }, CAR], { start: '2026-11' });
    expect(p.order.map((o) => o.id)).toEqual(['car']);
  });

  it('says a span in years and months', () => {
    expect(spanWords(1)).toBe('1 month');
    expect(spanWords(12)).toBe('1 year');
    expect(spanWords(26)).toBe('2 years 2 months');
    expect(spanWords(0)).toBe('0 months');
  });
});

const DEBTS = {
  today: '2026-11-07', total: 21200, minimums: 520, without_rate: 1, without_minimum: 0, paid_off: 1, cards_used: 0.14,
  items: [
    { id: 'car', name: 'Car', mask: '0042', owner: 'me', kind: 'auto', kind_words: 'Auto loan', balance: 15000,
      rate: 7.9, rate_type: 'fixed', rate_from: 'lender', minimum: 455, due: '2026-11-15', payoff: '2029-03-15',
      original: 28000, term: '60 months', kind_name: '', overdue: false, limit: null, used: null },
    { id: 'home', name: 'Mortgage', mask: '', owner: 'both', kind: 'mortgage', kind_words: 'Mortgage', balance: 5000,
      rate: 6.125, rate_type: 'fixed', rate_from: 'lender', minimum: 25, due: '2026-12-01', payoff: '2054-06-01',
      original: 400000, term: '30 year', kind_name: 'conventional', overdue: false, limit: null, used: null,
      interest_paid: [{ year: 2027, paid: 1790, read_on: '2027-01-20' }, { year: 2026, paid: 21500, read_on: '2026-12-31' }] },
    { id: 'amex', name: 'Gold', mask: '1004', owner: 'me', kind: 'card', kind_words: 'Card', balance: 1200,
      rate: null, rate_type: null, rate_from: null, minimum: 40, due: '2026-11-22', payoff: null,
      original: null, term: null, kind_name: '', overdue: true, limit: 10000, used: 0.12 },
  ],
};

describe('the Debts card and sheet', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    resetArrangements();
    money.get.mockImplementation((path) => Promise.resolve(path === '/debts' ? DEBTS : null));
  });

  it('draws nothing when nothing is owed', async () => {
    money.get.mockImplementation(() => Promise.resolve({ ...DEBTS, items: [], total: 0 }));
    const { container } = render(<MemoryRouter><Debts /></MemoryRouter>);
    await Promise.resolve();
    expect(container.textContent).toBe('');
  });

  it('lists what is owed in words, past due said, not only colored', async () => {
    render(<MemoryRouter><Debts /></MemoryRouter>);
    const card = (await screen.findByRole('heading', { name: 'Debts' })).closest('section');
    expect(within(card).getByText('$21,200')).toBeTruthy();
    expect(within(card).getByText(/3 debts · \$520 a month in minimums · 1 paid off/)).toBeTruthy();
    const gold = within(card).getByRole('button', { name: /Gold ending 1004: \$1,200 owed, past due/ });
    expect(gold.textContent).toContain('Past due');
    expect(gold.textContent).toContain('rate not shared');
    expect(within(card).getByRole('button', { name: /Car ending 0042/ }).textContent).toContain('Auto loan · 7.9% APR · $455 minimum');
  });

  it('keeps last year’s loan interest beside this year’s', async () => {
    render(<MemoryRouter><Debts /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Plan the payoff' }));
    const sheet = await screen.findByRole('dialog');
    fireEvent.click(within(sheet).getByRole('button', { name: /Every debt/ }));
    expect(within(sheet).getByText('Interest paid in 2026').nextSibling.textContent).toBe('$21,500.00 · from the lender Thu Dec 31, 2026');
    expect(within(sheet).getByText('Interest paid in 2027').nextSibling.textContent).toContain('$1,790.00');
  });

  it('compares avalanche and snowball, takes an extra amount and a missing rate, and lists the plan', async () => {
    render(<MemoryRouter><Debts /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Plan the payoff' }));
    const sheet = await screen.findByRole('dialog');
    const ways = within(sheet).getByRole('group', { name: 'How to pay them off' });
    const avalanche = within(ways).getByRole('button', { name: /Avalanche/ });
    expect(avalanche.getAttribute('aria-pressed')).toBe('true');
    expect(avalanche.textContent).toContain('chosen');
    expect(avalanche.textContent).toMatch(/Debt-free \w+ \d{4} · .* · \$[\d,]+ interest/);
    // The mortgage starts left out: $495 in minimums is the car's and the card's.
    expect(within(sheet).getByText(/on top of \$495 in minimums/)).toBeTruthy();

    // The card's rate wasn't shared: typed here, it changes the order.
    const before = within(sheet).getByRole('list', { name: 'Avalanche order' }).textContent;
    expect(before.indexOf('Car')).toBeLessThan(before.indexOf('Gold'));
    fireEvent.change(within(sheet).getByLabelText(/Rate for Gold/), { target: { value: '24.99' } });
    const after = within(sheet).getByRole('list', { name: 'Avalanche order' }).textContent;
    expect(after.indexOf('Gold')).toBeLessThan(after.indexOf('Car'));

    fireEvent.change(within(sheet).getByLabelText(/Extra each month/), { target: { value: '$300' } });
    expect(within(sheet).getByText(/\$300 more a month: debt-free .* sooner and \$[\d,]+ less interest than minimums alone/)).toBeTruthy();

    fireEvent.click(within(ways).getByRole('button', { name: /Snowball/ }));
    expect(within(ways).getByRole('button', { name: /Snowball/ }).getAttribute('aria-pressed')).toBe('true');
    const snow = within(sheet).getByRole('list', { name: 'Snowball order' }).textContent;
    expect(snow.indexOf('Gold')).toBeLessThan(snow.indexOf('Car'));
    expect(within(sheet).getByText(/Read-only: nothing here pays anything/)).toBeTruthy();
  });

  it('lists the partner’s own debts apart, out of the total and the plan', async () => {
    const hers = { ...DEBTS.items[2], id: 'hers', name: 'Her card', mask: '7777', owner: 'partner', balance: 900, overdue: false };
    money.get.mockImplementation((path) => Promise.resolve(path === '/debts' ? { ...DEBTS, partners: [hers] } : null));
    render(<MemoryRouter><Debts /></MemoryRouter>);
    const card = (await screen.findByRole('heading', { name: 'Debts' })).closest('section');
    expect(within(card).getByText(/3 debts/)).toBeTruthy();
    fireEvent.click(within(card).getByRole('button', { name: 'Plan the payoff' }));
    const sheet = await screen.findByRole('dialog');
    const list = within(sheet).getByRole('list', { name: 'Partner’s own debts' });
    expect(list.textContent).toContain('Her card ••7777');
    expect(within(sheet).getByText(/Partner’s own cards and loans are left out of the total and the plan/)).toBeTruthy();
    expect(within(sheet).getByRole('list', { name: 'Avalanche order' }).textContent).not.toContain('Her card');
  });

  it('puts the mortgage in the plan from Every debt, and shows the month by month', async () => {
    localStorage.clear();
    render(<MemoryRouter><Debts /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Plan the payoff' }));
    const sheet = await screen.findByRole('dialog');
    fireEvent.click(within(sheet).getByRole('button', { name: /Every debt/ }));
    const box = within(sheet).getAllByRole('checkbox', { name: 'In the plan' });
    expect(box.map((b) => b.checked)).toEqual([true, false, true]);
    expect(within(sheet).getByText(/400,000 · 99% paid down/)).toBeTruthy();
    fireEvent.click(box[1]);
    expect(within(sheet).getByText(/on top of \$520 in minimums/)).toBeTruthy();
    fireEvent.click(within(sheet).getByRole('button', { name: /Month by month/ }));
    const months = within(sheet).getByRole('list', { name: 'The plan, month by month' });
    expect(within(months).getAllByRole('listitem')[0].textContent).toMatch(/^December 2026/);
  });
});
