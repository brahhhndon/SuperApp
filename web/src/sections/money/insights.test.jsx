/**
 * Insights on screen (2026-11-05): the forecast, cash flow, the month
 * in review, trips, yearly bills and rollover, against answers shaped like
 * apps/money/insights.py's.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import CashFlow from './CashFlow.jsx';
import Forecast from './Forecast.jsx';
import MonthReviewCard, { ReviewBody } from './MonthReview.jsx';
import Trips from './Trips.jsx';
import Yearly from './Yearly.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const day = (d, balance) => ({ date: d, balance });
const FORECAST = {
  today: '2026-11-20', days: 90, start: 5000, end: 9000, cushion: 500, connected: true,
  series: [day('2026-11-20', 5000), day('2026-11-21', 5000), day('2026-11-22', 3000), day('2026-11-23', 9000)],
  events: [
    { date: '2026-11-22', name: 'Rent', amount: -2000, kind: 'bill' },
    { date: '2026-11-23', name: 'Acme Payroll', amount: 6000, kind: 'in' },
  ],
  low: { date: '2026-11-22', balance: 3000 }, below_cushion: null, stale: [],
};

const REVIEW = {
  month: '2026-10', complete: true, spent: 2480, usual: 2200, purchases: 61,
  cashflow: { income: 8000, out: 3100, kept: 4900, rate: 0.613 },
  over: [{ id: 'eating_out', name: 'Eating out', spent: 640, usual: 420 }],
  under: [{ id: 'groceries', name: 'Groceries', spent: 300, usual: 410 }],
  targets: [{ name: 'Eating out', spent: 640, target: 600, met: false }, { name: 'Groceries', spent: 300, target: 450, met: true }],
  new_recurring: [{ name: 'Peloton', amount: 44, cadence: 'monthly' }],
  price_changes: [{ name: 'Netflix', from: 15.49, to: 17.99 }],
  biggest: [{ id: 'x', name: 'Uniqlo', amount: 120, date: '2026-10-06' }],
  date_nights: { count: 3, total: 412.5 },
  net_worth: { from: 40000, to: 42500, change: 2500 },
  trips: [{ id: 1, name: 'Mexico City', total: 1840 }],
};

beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
});

describe('the forecast', () => {
  it('says the low day, reads any day under a finger, and lists what is in it', async () => {
    money.get.mockResolvedValue(FORECAST);
    render(<Forecast />);
    expect(await screen.findByText(/Lowest \$3,000 on Sun Nov 22/)).toBeTruthy();
    expect(screen.getByRole('img', { name: /lowest \$3,000 on Sun Nov 22/ })).toBeTruthy();
    const svg = screen.getByRole('img');
    svg.getBoundingClientRect = () => ({ left: 0, width: 300, top: 0, height: 100 });
    fireEvent.pointerDown(svg, { clientX: 200 });
    expect(screen.getByText('Sun Nov 22: $3,000')).toBeTruthy();
    expect(screen.getByText(/Rent −\$2,000/)).toBeTruthy();
    fireEvent.pointerLeave(svg);
    expect(screen.getByText(/Cushion \$500/)).toBeTruthy();
    // The list starts folded to its count and what comes in and goes out.
    const list = screen.getByRole('button', { name: 'Every bill and paycheck in it 2' });
    expect(list.getAttribute('aria-expanded')).toBe('false');
    expect(screen.getByText(/coming in, .* going out/)).toBeTruthy();
    fireEvent.click(list);
    expect(list.getAttribute('aria-expanded')).toBe('true');
    expect(screen.getAllByRole('listitem')).toHaveLength(2);
  });

  it('says first when a bank has gone quiet, and when it dips below the cushion', async () => {
    money.get.mockResolvedValue({ ...FORECAST, stale: ['Coastal'], below_cushion: day('2026-11-22', 300),
      low: { date: '2026-11-22', balance: 300 } });
    render(<Forecast />);
    expect(await screen.findByText(/Coastal hasn’t answered in two days/)).toBeTruthy();
    expect(screen.getByText(/below your cushion from Sun Nov 22/)).toBeTruthy();
  });
});

describe('cash flow', () => {
  it('in, out and kept, and a tap reads a month', async () => {
    // November 2025 to October 2026.
    const history = Array.from({ length: 12 }, (_, i) => {
      const d = new Date(2025, 10 + i, 1);
      const month = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
      return { month, income: 8000, out: 3000 + i * 10, kept: 5000 - i * 10 };
    });
    money.get.mockResolvedValue({ month: '2026-10', current: false, income: 8000, out: 3100, kept: 4900, rate: 0.613,
      moved_to_saving: 0, history, rate_12: 0.6 });
    render(<MemoryRouter><CashFlow month="2026-10" /></MemoryRouter>);
    expect(await screen.findByText('$8,000')).toBeTruthy();
    expect(screen.getByText('$4,900 · 61%')).toBeTruthy();
    expect(screen.getByText('Kept 60% over 12 months')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /^October 2026:/ }));
    expect(screen.getByText(/October 2026: \$8,000 in, \$3,110 out/)).toBeTruthy();
  });
});

describe('the month in review', () => {
  it('says the numbers and what stood out, every line from the server', () => {
    render(<MemoryRouter><ReviewBody review={REVIEW} /></MemoryRouter>);
    expect(screen.getByText('Spending was $2,480, $280 more than a usual month ($2,200).')).toBeTruthy();
    expect(screen.getByText('$3,100')).toBeTruthy();
    expect(screen.getByText('$220 above usual')).toBeTruthy();
    expect(screen.getByText('$110 below usual')).toBeTruthy();
    expect(screen.getByText('Targets: 1 of 2 met (over: Eating out).')).toBeTruthy();
    expect(screen.getByText('Price changes: Netflix $15.49 to $17.99.')).toBeTruthy();
    expect(screen.getByText('3 date nights, $413.')).toBeTruthy();
    expect(screen.getByText(/Net worth up \$2,500/)).toBeTruthy();
  });

  it('is on Overview for the first two weeks of a month, then steps aside', async () => {
    money.get.mockResolvedValue(REVIEW);
    const { unmount } = render(<MemoryRouter><MonthReviewCard today="2026-11-05" /></MemoryRouter>);
    expect(await screen.findByRole('heading', { name: 'October 2026 in review' })).toBeTruthy();
    unmount();
    render(<MemoryRouter><MonthReviewCard today="2026-11-20" /></MemoryRouter>);
    await waitFor(() => expect(money.get).toHaveBeenCalledTimes(2));
    expect(screen.queryByRole('heading', { name: /in review/ })).toBeNull();
  });
});

describe('trips', () => {
  const TRIP = { id: 1, name: 'Mexico City', start: '2026-10-29', end: '2026-11-03', source: 'trip', during: 1200,
    during_count: 30, abroad: 900, booked_ahead: 640, booked_ahead_count: 1, total: 1840, per_day: 200, days: 6,
    categories: [{ id: 'eating_out', name: 'Eating out', total: 600 }] };

  it('says what each cost, opens its purchases, and a typed-in one can be added and taken off', async () => {
    money.get.mockResolvedValueOnce({ items: [TRIP] })
      .mockResolvedValue({ items: [TRIP, { ...TRIP, id: 2, name: 'Lisbon', source: 'you', start: '2026-06-01', end: '2026-06-08' }] });
    money.post.mockResolvedValue({});
    money.del.mockResolvedValue({ ok: true });
    render(<MemoryRouter><Trips /></MemoryRouter>);
    expect(await screen.findByText('$1,840')).toBeTruthy();
    expect(screen.getByText(/\$1,200 during · \$640 in 1 travel purchase/)).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Purchases during it' }).getAttribute('href'))
      .toBe('/?from=2026-10-29&to=2026-11-03&show=spending#activity');
    // The Trip section's trip can't be taken off here.
    expect(screen.queryByRole('button', { name: 'Remove' })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Add a trip' }));
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Lisbon' } });
    fireEvent.change(screen.getByLabelText('First day'), { target: { value: '2026-06-01' } });
    fireEvent.change(screen.getByLabelText('Last day'), { target: { value: '2026-06-08' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/trips', { name: 'Lisbon', start: '2026-06-01', end: '2026-06-08' }));
    const lisbon = (await screen.findByText('Lisbon')).closest('li');
    globalThis.confirm = () => true;
    fireEvent.click(within(lisbon).getByRole('button', { name: 'Remove' }));
    await waitFor(() => expect(money.del).toHaveBeenCalledWith('/trips/2'));
  });
});

describe('an upcoming trip', () => {
  it('says when it starts and what is booked, not a cost a day', async () => {
    money.get.mockResolvedValue({ items: [{ id: 3, name: 'Tokyo', start: '2099-04-01', end: '2099-04-10', source: 'you',
      during: 0, during_count: 0, abroad: 0, booked_ahead: 1400, booked_ahead_count: 2, total: 1400, per_day: 0, days: 10,
      categories: [] }] });
    render(<MemoryRouter><Trips /></MemoryRouter>);
    expect(await screen.findByText(/Booked so far: \$1,400 in 2 travel purchases/)).toBeTruthy();
    expect(screen.queryByText(/a day/)).toBeNull();
  });
});

describe('yearly bills', () => {
  it('says the monthly share and the switch keeps it back', async () => {
    money.get.mockResolvedValue({ items: [{ id: 1, name: 'Costco', amount: 120, next_date: '2027-05-20', monthly: 10,
      to_be_ready: 20, status: 'established' }], yearly_total: 120, monthly: 10, setting: 'off' });
    money.patch.mockResolvedValue({});
    render(<Yearly />);
    expect(await screen.findByText(/\$10\.00 a month · \$20 a month to be ready by then/)).toBeTruthy();
    fireEvent.click(screen.getByRole('switch', { name: 'Keep it back from Safe to spend' }));
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/settings', { set_aside_yearly: 'on' }));
  });
});

describe('a target rolled over', () => {
  const row = (over) => ({ id: 'eating_out', name: 'Eating out', spent: 20, usual: null, target: 100, private: 0,
    rollover: true, ...over });
  const show = async (category) => {
    const Spending = (await import('./Spending.jsx')).default;
    money.get.mockImplementation((path) => Promise.resolve(path === '/spending'
      ? { month: '2026-11', current: true, total: 20, usual: null, history: [], categories: [category] }
      : path === '/trips' ? { items: [] } : null));
    render(<MemoryRouter initialEntries={['/money#spending']}><Spending /></MemoryRouter>);
  };

  it('says what rolled over beside the room it makes', async () => {
    await show(row({ carried: 50, available: 150 }));
    expect(await screen.findByText(/\$20 of \$150 \(\$50 rolled over\)/)).toBeTruthy();
  });

  it('says plainly when overspending before leaves no room, never a room with its minus lost', async () => {
    await show(row({ carried: -150, available: -50 }));
    expect(await screen.findByText(/\$50 over before this month began/)).toBeTruthy();
    expect(screen.queryByText(/of \$50/)).toBeNull();
  });
});

describe('a month in review opens what makes it up', () => {
  // Roadmap N11 (Nov 7): a category above or below usual opens the month's purchases in it.
  it('links each category line to Activity for that month and category', () => {
    render(<MemoryRouter><ReviewBody review={REVIEW} /></MemoryRouter>);
    const eating = screen.getByRole('link', { name: /Eating out/ });
    const q = new URLSearchParams(eating.getAttribute('href').split('#')[0].split('?')[1]);
    expect(Object.fromEntries(q)).toEqual({ from: '2026-10-01', to: '2026-10-31', show: 'spending', category: 'eating_out' });
    expect(screen.getByRole('link', { name: /Groceries/ }).getAttribute('href')).toContain('category=groceries');
  });
});

describe('past reviews (roadmap X17)', () => {
  it('lists every month that is over, folded, and one opens its review', async () => {
    const Spending = (await import('./Spending.jsx')).default;
    money.get.mockImplementation((path, opts) => Promise.resolve(path === '/spending'
      ? { month: '2026-11', current: true, total: 20, usual: null, history: [], categories: [] }
      : path === '/trips' ? { items: [] }
        : path === '/month-review/months' ? { items: [
          { month: '2026-10', spent: 2480, purchases: 61 }, { month: '2026-09', spent: 1990.4, purchases: 1 }] }
          : path === '/month-review' ? { ...REVIEW, month: opts?.params?.month } : null));
    render(<MemoryRouter initialEntries={['/money#spending']}><Spending /></MemoryRouter>);
    const fold = await screen.findByRole('button', { name: /Past reviews/ });
    expect(fold).toHaveAttribute('aria-expanded', 'false');
    expect(screen.getByText('Every month since September 2026')).toBeTruthy();
    fireEvent.click(fold);
    fireEvent.click(screen.getByRole('button', { name: /September 2026/ }));
    await waitFor(() => expect(money.get).toHaveBeenCalledWith('/month-review', { params: { month: '2026-09' } }));
    expect(await screen.findByRole('heading', { name: 'September 2026 in review' })).toBeTruthy();
    expect(screen.getByText('1 purchase')).toBeTruthy();
  });
});
