/**
 * What a period shows while its own answer is read, review Nov 20 2026 (M4): never the period
 * before's figures under the new heading. Spending's tiles, Top shops, Day by day and With the
 * partner each keep their answer with the month it was for; With the partner also lands only
 * the latest month asked.
 */
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import { DayCalendar, TopShops } from './SpendingCharts.jsx';
import WithPartner from './WithPartner.jsx';
import { setPartnerName } from './lib.js';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const spending = (month, total) => ({ month, current: false, total, usual: null, history: [{ month, spent: total }], bills: null,
  categories: [{ id: 'groceries', name: 'Groceries', spent: total, usual: null, target: null, private: 0 }] });

beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  setPartnerName('Sam');
});
afterEach(() => { vi.useRealTimers(); setPartnerName(); });

describe('Spending, stepping back a month', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date('2026-11-11T12:00:00'));
  });

  it('stops drawing November’s total once October is asked for', async () => {
    let october;
    money.get.mockImplementation((path, opts) => {
      const month = opts?.params?.month;
      if (path === '/spending' && month === '2026-10') return new Promise((ok) => { october = () => ok(spending('2026-10', 222)); });
      if (path === '/spending') return Promise.resolve(spending(month, 9871));
      return Promise.resolve(path === '/trips' ? { items: [] } : null);
    });
    const Spending = (await import('./Spending.jsx')).default;
    render(<MemoryRouter initialEntries={['/money#spending']}><Spending /></MemoryRouter>);
    await waitFor(() => expect(screen.getAllByText(/\$9,871/).length).toBeGreaterThan(0));
    fireEvent.click(screen.getByRole('button', { name: 'The month before' }));
    await waitFor(() => expect(october).toBeTruthy());
    expect(screen.queryByText(/\$9,871/)).toBeNull();
    // The period bar stays, so ‹ can be tapped again while October is read.
    expect(screen.getByRole('combobox', { name: 'Period' }).value).toBe('2026-10');
    expect(screen.getByRole('button', { name: 'The month before' })).toBeTruthy();
    await act(async () => { october(); });
    await waitFor(() => expect(screen.getAllByText(/\$222/).length).toBeGreaterThan(0));
  });
});

describe('Top shops and Day by day', () => {
  it('draw nothing under the new month until its own answer comes', async () => {
    const held = {};
    money.get.mockImplementation((path, opts) => {
      const month = opts?.params?.month;
      const answer = path === '/spending/shops'
        ? { items: [{ name: month === '2026-11' ? 'Costco' : 'Target', key: 'k', spent: 400, count: 3, private: false }] }
        : { first_weekday: 0, days: [{ date: `${month}-01`, spent: month === '2026-11' ? 4321 : 12, income: 0 }] };
      if (month === '2026-11') return Promise.resolve(answer);
      return new Promise((ok) => { held[path] = () => ok(answer); });
    });
    const view = render(<MemoryRouter><TopShops month="2026-11" /><DayCalendar month="2026-11" /></MemoryRouter>);
    expect(await screen.findByText('Costco')).toBeTruthy();
    expect(screen.getAllByText(/\$4,321/).length).toBeGreaterThan(0);
    view.rerender(<MemoryRouter><TopShops month="2026-10" /><DayCalendar month="2026-10" /></MemoryRouter>);
    expect(screen.queryByText('Costco')).toBeNull();
    expect(screen.queryByText(/\$4,321/)).toBeNull();
    await act(async () => { held['/spending/shops'](); held['/spending/days'](); });
    expect(await screen.findByText('Target')).toBeTruthy();
  });
});

describe('With the partner', () => {
  const answer = (month, left) => ({ month,
    owed: [{ id: 66, name: 'Jordan Lee', amount: 2500, paid: 2500 - left, payments: 1, left, settled: left === 0 }],
    shared: { total: 0, count: 0, split: false, half: null } });

  it('lands only the latest month asked, whichever answer comes last', async () => {
    const held = {};
    money.get.mockImplementation((path, opts) => new Promise((ok) => { held[opts.params.month] = ok; }));
    const view = render(<MemoryRouter><WithPartner month="2026-10" /></MemoryRouter>);
    view.rerender(<MemoryRouter><WithPartner month="2026-09" /></MemoryRouter>);
    await waitFor(() => expect(held['2026-09']).toBeTruthy());
    await act(async () => { held['2026-09'](answer('2026-09', 1100)); });
    await act(async () => { held['2026-10'](answer('2026-10', 999)); });
    const card = await screen.findByRole('region', { name: /^With Sam/ });
    expect(within(card).getByText(/\$1,100\.00 to go/)).toBeTruthy();
    expect(screen.queryByText(/\$999/)).toBeNull();
  });

  it('draws nothing under the new month while it is read', async () => {
    let october;
    money.get.mockImplementation((path, opts) => (opts.params.month === '2026-11'
      ? Promise.resolve(answer('2026-11', 1100)) : new Promise((ok) => { october = ok; })));
    const view = render(<MemoryRouter><WithPartner month="2026-11" /></MemoryRouter>);
    expect(await screen.findByText(/\$1,100\.00 to go/)).toBeTruthy();
    view.rerender(<MemoryRouter><WithPartner month="2026-10" /></MemoryRouter>);
    expect(screen.queryByText(/\$1,100\.00 to go/)).toBeNull();
    await act(async () => { october(answer('2026-10', 0)); });
    expect(await screen.findAllByText(/settled/)).toBeTruthy();
  });
});
