/**
 * Periods (2026-11-11): Spending for any of the last twelve months, a quarter,
 * a year, the last twelve months. A period is a month ("2026-10") or a run
 * ("2026-07..2026-09"), and rides in the address as `month`.
 */
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import { spendingLink, whoPaidLink } from './activityFilters.js';
import { isRun, monthName, periodEnds } from './lib.js';
import { isWhole, periodChoices, reachesNow, stepPeriod } from './periods.js';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

describe('a period in words', () => {
  it.each([
    ['2026-10', 'October 2026'],
    ['2026-07..2026-09', 'Q3 2026'],
    ['2026-01..2026-12', '2026'],
    ['2026-01..2026-11', 'Jan–Nov 2026'],
    ['2025-12..2026-11', 'Dec 2025 – Nov 2026'],
    ['2026-05..2026-07', 'May–Jul 2026'],
  ])('%s is %s', (period, words) => {
    expect(monthName(period)).toBe(words);
  });

  it('knows a run from a month, and where each ends', () => {
    expect([isRun('2026-10'), isRun('2026-07..2026-09')]).toEqual([false, true]);
    expect(periodEnds('2026-10')).toEqual(['2026-10', '2026-10']);
    expect(periodEnds('2026-07..2026-09')).toEqual(['2026-07', '2026-09']);
  });

  it('opens Activity from the first day to the last of a run', () => {
    const q = (search) => Object.fromEntries(new URLSearchParams(search));
    expect(q(spendingLink('groceries', '2026-07..2026-09'))).toMatchObject({ from: '2026-07-01', to: '2026-09-30', category: 'groceries' });
    expect(q(whoPaidLink('partner', '2026-02'))).toMatchObject({ from: '2026-02-01', to: '2026-02-28', whose: 'partner' });
  });
});

describe('what is offered', () => {
  it('is the last twelve months, four quarters and the years', () => {
    const [months, quarters, years] = periodChoices('2026-11');
    expect(months.items).toHaveLength(12);
    expect([months.items[0].value, months.items[11].value]).toEqual(['2026-11', '2025-12']);
    expect(quarters.items.map((i) => i.label)).toEqual(['Q4 2026', 'Q3 2026', 'Q2 2026', 'Q1 2026']);
    expect(quarters.items[0].value).toBe('2026-10..2026-12');
    expect(years.items.map((i) => i.label)).toEqual(['2026 so far', 'The last twelve months', '2025']);
    expect(years.items[1].value).toBe('2025-12..2026-11');
  });

  it('does not offer "so far" in January, and in December never offers one value twice or drops last year', () => {
    expect(periodChoices('2026-01')[2].items.map((i) => i.label)).toEqual(['The last twelve months', '2025']);
    // December: "2026 so far" and "the last twelve months" are the same twelve months, so it is offered once; last year stays.
    const december = periodChoices('2026-12')[2].items;
    expect(december.map((i) => i.label)).toEqual(['2026 so far', '2025']);
    for (const month of ['2026-01', '2026-06', '2026-11', '2026-12']) {
      for (const group of periodChoices(month)) {
        const values = group.items.map((i) => i.value);
        expect(new Set(values).size, `${month} ${group.group}`).toBe(values.length);
      }
    }
  });
});

describe('stepping', () => {
  it('moves a month by one, a quarter by three, a year by twelve', () => {
    expect(stepPeriod('2026-10', -1)).toBe('2026-09');
    expect(stepPeriod('2026-07..2026-09', -1)).toBe('2026-04..2026-06');
    expect(stepPeriod('2026-04..2026-06', 1)).toBe('2026-07..2026-09');
    expect(stepPeriod('2026-01..2026-12', -1)).toBe('2025-01..2025-12');
  });

  it('only steps a whole quarter or year', () => {
    expect([isWhole('2026-10'), isWhole('2026-07..2026-09'), isWhole('2026-01..2026-12')]).toEqual([true, true, true]);
    expect([isWhole('2026-01..2026-11'), isWhole('2025-12..2026-11'), isWhole('2026-05..2026-07')]).toEqual([false, false, false]);
    expect(stepPeriod('2026-01..2026-11', -1)).toBe('2026-01..2026-11');
  });

  it('has nothing after a period that reaches this month', () => {
    expect([reachesNow('2026-11', '2026-11'), reachesNow('2026-10..2026-12', '2026-11'), reachesNow('2026-07..2026-09', '2026-11')])
      .toEqual([true, true, false]);
  });
});

describe('Spending for a period', () => {
  const Where = () => { const l = useLocation(); return <p data-testid="where">{l.pathname}{l.search}{l.hash}</p>; };
  const ask = (path, opts) => {
    const month = opts?.params?.month || '2026-11';
    if (path === '/spending') {
      return { month, current: false, total: 900, usual: null, history: [{ month: '2026-09', spent: 900 }], bills: null,
        categories: [{ id: 'groceries', name: 'Groceries', spent: 900, usual: null, target: null, private: 0 }] };
    }
    return path === '/trips' ? { items: [] } : path === '/spending/shops' ? { items: [{ name: 'Costco', key: 'costco', spent: 400, count: 3, private: false }] } : null;
  };
  beforeEach(() => {
    vi.clearAllMocks();
    resetFolds();
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date('2026-11-11T12:00:00'));
    money.get.mockImplementation((path, opts) => Promise.resolve(ask(path, opts)));
  });
  afterEach(() => vi.useRealTimers());
  const show = async (search = '') => {
    const Spending = (await import('./Spending.jsx')).default;
    render(<MemoryRouter initialEntries={[`/money${search}#spending`]}><Spending /><Where /></MemoryRouter>);
  };

  // Review Nov 15: an earlier month's answer arriving last was drawn under the later heading.
  it('draws only the latest period asked, whichever answer lands last', async () => {
    const held = {};
    const totals = { '2026-10': 500, '2026-09': 888, '2026-08': 777 };
    money.get.mockImplementation((path, opts) => {
      if (path !== '/spending') return Promise.resolve(ask(path, opts));
      const month = opts?.params?.month || '2026-11';
      const answer = { ...ask(path, opts), total: totals[month] ?? 1 };
      if (month === '2026-10') return Promise.resolve(answer);
      return new Promise((ok) => { held[month] = () => ok(answer); });
    });
    await show('?month=2026-10');
    const before = await screen.findByRole('button', { name: 'The month before' });
    fireEvent.click(before);
    await waitFor(() => expect(held['2026-09']).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: 'The month before' }));
    await waitFor(() => expect(held['2026-08']).toBeTruthy());
    await act(async () => { held['2026-08'](); });
    await act(async () => { held['2026-09'](); });
    await waitFor(() => expect(screen.getAllByText(/\$777/).length).toBeGreaterThan(0));
    expect(screen.queryByText(/\$888/)).toBeNull();
  });

  it('asks every tile for the quarter, and names it', async () => {
    await show('?month=2026-07..2026-09');
    const picker = await screen.findByRole('combobox', { name: 'Period' });
    expect(picker.value).toBe('2026-07..2026-09');
    expect(within(picker).getByRole('option', { name: 'Q3 2026' })).toBeTruthy();
    await waitFor(() => expect(money.get).toHaveBeenCalledWith('/spending/shops', { params: { month: '2026-07..2026-09' } }));
    expect(money.get).toHaveBeenCalledWith('/spending', { params: { month: '2026-07..2026-09' } });
  });

  it('picking a period from the list changes the address and asks again', async () => {
    await show();
    const picker = await screen.findByRole('combobox', { name: 'Period' });
    fireEvent.change(picker, { target: { value: '2026-07..2026-09' } });
    await waitFor(() => expect(screen.getByTestId('where').textContent).toContain('month=2026-07..2026-09'));
    await waitFor(() => expect(money.get).toHaveBeenCalledWith('/spending', { params: { month: '2026-07..2026-09' } }));
  });

  it('links a year to its tax year, and a month or a quarter to none', async () => {
    await show('?month=2025-01..2025-12');
    expect(await screen.findByRole('button', { name: /Tax year 2025/ })).toBeTruthy();
    fireEvent.change(screen.getByRole('combobox', { name: 'Period' }), { target: { value: '2026-07..2026-09' } });
    await screen.findByRole('button', { name: /Groceries: \$900/ });
    expect(screen.queryByRole('button', { name: /Tax year/ })).toBeNull();
  });

  it('keeps the tiles that are one month’s out of a run and says why', async () => {
    await show('?month=2026-07..2026-09');
    await screen.findByRole('combobox', { name: 'Period' });
    expect(screen.getByText(/Cash flow, the day calendar and Partner’s month are for one month/)).toBeTruthy();
    expect(money.get).not.toHaveBeenCalledWith('/spending/days', expect.anything());
    expect(money.get).not.toHaveBeenCalledWith('/with-partner', expect.anything());
    expect(screen.queryByRole('button', { name: /in review/ })).toBeNull();
  });

  it('opens a category’s purchases in Activity for the whole period, since a run has no one-month sheet', async () => {
    await show('?month=2026-07..2026-09');
    fireEvent.click(await screen.findByRole('button', { name: /Groceries: \$900, see its purchases/ }));
    await waitFor(() => expect(screen.getByTestId('where').textContent).toMatch(/from=2026-07-01&to=2026-09-30.*category=groceries.*#activity/));
  });

  it('opens a shop’s purchases in Activity for the whole period', async () => {
    await show('?month=2026-07..2026-09');
    const link = await screen.findByRole('link', { name: /Costco: \$400, 3 purchases; see them/ });
    expect(link.getAttribute('href')).toMatch(/from=2026-07-01&to=2026-09-30/);
  });

  it('steps a quarter by a quarter, and does not step a rolling run', async () => {
    await show('?month=2026-07..2026-09');
    fireEvent.click(await screen.findByRole('button', { name: 'The period before' }));
    await waitFor(() => expect(screen.getByTestId('where').textContent).toContain('month=2026-04..2026-06'));
  });

  it('is what it was for one month: the calendar, the partner’s month and the single-month sheet', async () => {
    await show('?month=2026-10');
    await screen.findByRole('combobox', { name: 'Period' });
    await waitFor(() => expect(money.get).toHaveBeenCalledWith('/spending/days', { params: { month: '2026-10' } }));
    expect(screen.getByRole('button', { name: 'The month before' })).toBeTruthy();
    expect(screen.getByRole('button', { name: /Groceries: \$900, see its year/ })).toBeTruthy();
  });

  it('closes an open category sheet when the period becomes a run: the sheet is one month\'s and would ask for a run', async () => {
    await show('?month=2026-10');
    fireEvent.click(await screen.findByRole('button', { name: /Groceries: \$900, see its year/ }));
    await waitFor(() => expect(money.get).toHaveBeenCalledWith('/spending/category', expect.objectContaining({ params: expect.objectContaining({ month: '2026-10' }) })));
    fireEvent.change(screen.getByRole('combobox', { name: 'Period' }), { target: { value: '2026-07..2026-09' } });
    await waitFor(() => expect(money.get).toHaveBeenCalledWith('/spending', { params: { month: '2026-07..2026-09' } }));
    const asked = money.get.mock.calls.filter(([path]) => path === '/spending/category' || path === '/spending/category/purchases');
    expect(asked.every(([, opts]) => !String(opts?.params?.month).includes('..'))).toBe(true);
  });

  it('does not open the sheet again when he goes back from a run to a month (second review, M2)', async () => {
    await show('?month=2026-10');
    fireEvent.click(await screen.findByRole('button', { name: /Groceries: \$900, see its year/ }));
    await waitFor(() => expect(money.get).toHaveBeenCalledWith('/spending/category', expect.objectContaining({ params: expect.objectContaining({ month: '2026-10' }) })));
    fireEvent.change(screen.getByRole('combobox', { name: 'Period' }), { target: { value: '2026-07..2026-09' } });
    await waitFor(() => expect(money.get).toHaveBeenCalledWith('/spending', { params: { month: '2026-07..2026-09' } }));
    money.get.mockClear();
    fireEvent.change(screen.getByRole('combobox', { name: 'Period' }), { target: { value: '2026-09' } });
    await waitFor(() => expect(money.get).toHaveBeenCalledWith('/spending', { params: { month: '2026-09' } }));
    // Give an effect or a late render the chance to ask for it.
    await new Promise((r) => setTimeout(r, 30));
    expect(money.get.mock.calls.filter(([path]) => path === '/spending/category')).toHaveLength(0);
  });

  it('disables the steps for a run that is not a whole quarter or year', async () => {
    await show('?month=2025-12..2026-11');
    expect(await screen.findByRole('button', { name: 'The period before' })).toHaveProperty('disabled', true);
    expect(screen.getByRole('button', { name: 'The period after' })).toHaveProperty('disabled', true);
    // The run is still on the list, as a custom entry, so the picker shows it.
    expect(screen.getByRole('combobox', { name: 'Period' }).value).toBe('2025-12..2026-11');
  });
});
