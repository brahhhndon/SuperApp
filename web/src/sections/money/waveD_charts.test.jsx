import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import { resetHidden, setHidden } from './hideAmounts.js';
import { DayTxDrawer, PaceChart } from './Pace.jsx';
import { DayCalendar, WhereItWent } from './SpendingCharts.jsx';
import Spending from './Spending.jsx';
import activityFixture from '../../test/fixtures/money-activity.json';
import purchasesFixture from '../../test/fixtures/money-category-purchases.json';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const PACE = {
  days: 30,
  today: 3,
  spent: [10, 25, 40],
  usual: [5, 12, 18, ...Array(27).fill(30)],
};

const FLOW = {
  month: '2026-11',
  income: 3450,
  bills: 2492,
  spending: 429,
  bought: 429,
  refunds: 0,
  saving: 0,
  left: 529,
  from_before: 0,
  categories: [
    { id: 'shopping', name: 'Shopping', spent: 254 },
    { id: 'groceries', name: 'Groceries', spent: 175 },
  ],
};

const DAYS = {
  month: '2026-11',
  first_weekday: 6,
  length: 30,
  days: [
    { date: '2026-11-01', spent: 68, income: false },
    { date: '2026-11-02', spent: 42.5, income: false },
    { date: '2026-11-03', spent: 0, income: true },
  ],
};

const SPENDING_DATA = {
  month: '2026-11',
  current: true,
  total: 429,
  usual: 300,
  history: [{ month: '2026-11', spent: 429 }],
  bills: null,
  categories: [
    { id: 'shopping', name: 'Shopping', spent: 254, usual: 200, target: null, private: 0 },
    { id: 'groceries', name: 'Groceries', spent: 175, usual: 180, target: null, private: 0 },
  ],
};

const TX_NOV_2 = [
  { id: 'tx-1', date: '2026-11-02', name: 'Uniqlo', amount: 42.5, category: 'shopping', category_name: 'Shopping', kind: 'spend', account_name: 'Amex', account_mask: '1004' },
];

const TX_SHOPPING = [
  { id: 'tx-1', date: '2026-11-02', name: 'Uniqlo', amount: 42.5, category: 'shopping', category_name: 'Shopping', kind: 'spend', account_name: 'Amex', account_mask: '1004' },
  { id: 'tx-2', date: '2026-11-01', name: 'Muji', amount: 211.5, category: 'shopping', category_name: 'Shopping', kind: 'spend', account_name: 'Amex', account_mask: '1004' },
];

function LocationProbe() {
  const loc = useLocation();
  return <output data-testid="loc">{`${loc.pathname}${loc.search}${loc.hash}`}</output>;
}

const setWide = (wide) => {
  window.matchMedia = (q) => ({
    matches: wide && q.includes('1200'),
    media: q,
    addEventListener() {},
    removeEventListener() {},
  });
};

beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  resetHidden();
  localStorage.clear();
  setWide(false);
});

afterEach(() => {
  resetHidden();
  delete window.matchMedia;
});

describe('Wave D2: PaceChart scrub, lock & privacy masking', () => {
  it('clicking PaceChart selects a day, shows tabular-nums callout pill, fetches day transactions, and clears on Clear filter', async () => {
    money.get.mockResolvedValue({ items: TX_NOV_2 });
    const onSelectDay = vi.fn();

    const { container, rerender } = render(
      <div className="section-money">
        <MemoryRouter>
          <PaceChart pace={PACE} monthLabel="Nov" month="2026-11" selectedDay={null} onSelectDay={onSelectDay} />
        </MemoryRouter>
      </div>,
    );

    const svg = screen.getByRole('img', { name: /spent by day 3/ });
    svg.getBoundingClientRect = () => ({ left: 0, width: 290, top: 0, height: 104 });

    // Hover updates live scrub reading
    fireEvent.pointerMove(svg, { clientX: 20 }); // day 3 -> share 20/290*29 = 2 -> day 3
    expect(screen.getByText(/Nov 3: \$40 spent · usual \$18/)).toBeTruthy();

    // Click day 2 (clientX = 10 -> share 10/290*29 = 1 -> day 2)
    fireEvent.click(svg, { clientX: 10 });
    expect(onSelectDay).toHaveBeenCalledWith(2);

    rerender(
      <div className="section-money">
        <MemoryRouter>
          <PaceChart pace={PACE} monthLabel="Nov" month="2026-11" selectedDay={2} onSelectDay={onSelectDay} />
        </MemoryRouter>
      </div>,
    );

    const pill = container.querySelector('.money-scrub-pill');
    expect(pill).toBeTruthy();
    expect(pill.textContent).toContain('Nov 2');
    expect(pill.textContent).toContain('$25 spent');
    expect(pill.textContent).toContain('usual $12');
    expect(window.getComputedStyle(pill).fontVariantNumeric).toBe('tabular-nums');

    await waitFor(() => expect(money.get).toHaveBeenCalledWith('/activity', {
      params: { start: '2026-11-02', end: '2026-11-02', kind: 'spend,refund', limit: 15, work: 'hide' },
    }));
    expect(await screen.findByText('Uniqlo')).toBeTruthy();
    expect(screen.getByText('$42.50')).toBeTruthy();

    // Clicking the same day again toggles off
    fireEvent.click(svg, { clientX: 10 });
    expect(onSelectDay).toHaveBeenLastCalledWith(null);

    // Clear filter chip clears selection
    fireEvent.click(screen.getByRole('button', { name: 'Clear filter' }));
    expect(onSelectDay).toHaveBeenLastCalledWith(null);
  });

  it('D7: masks SVG title and aria-label amounts without duplicating •••• strings when moneyHidden is true', async () => {
    money.get.mockResolvedValue({ items: TX_NOV_2 });

    const { container } = render(
      <div className="section-money">
        <MemoryRouter>
          <PaceChart pace={PACE} monthLabel="Nov" month="2026-11" selectedDay={2} moneyHidden />
        </MemoryRouter>
      </div>,
    );

    const svgTitle = container.querySelector('.money-pace-svg title');
    expect(svgTitle?.textContent).toContain('amounts hidden');
    const slider = screen.getByRole('slider', { name: 'Inspect Nov pace day' });
    expect(slider.getAttribute('aria-valuetext')).toContain('amounts hidden');
    expect(container.textContent).not.toContain('••••');

    expect(await screen.findByText('Uniqlo')).toBeTruthy();
    expect(screen.getByText('$42.50')).toBeInTheDocument();
  });

  it('D6: supports semantic keyboard scrubbing via slider and lock button without requiring SVG click', async () => {
    money.get.mockResolvedValue({ items: TX_NOV_2 });
    const onSelectDay = vi.fn();

    render(
      <div className="section-money">
        <MemoryRouter>
          <PaceChart pace={PACE} monthLabel="Nov" month="2026-11" selectedDay={null} onSelectDay={onSelectDay} />
        </MemoryRouter>
      </div>,
    );

    const slider = screen.getByRole('slider', { name: 'Inspect Nov pace day' });
    fireEvent.change(slider, { target: { value: '2' } });
    expect(screen.getByText(/Nov 2: \$25 spent · usual \$12/)).toBeInTheDocument();
    fireEvent.keyDown(slider, { key: 'Enter' });
    expect(onSelectDay).toHaveBeenCalledWith(2);
  });

  it('respects useMoneyHidden() when hide amounts is enabled or visibilityState is hidden for a11y masking', async () => {
    money.get.mockResolvedValue({ items: TX_NOV_2 });
    setHidden(true);

    const { container } = render(
      <div className="section-money">
        <MemoryRouter>
          <PaceChart pace={PACE} monthLabel="Nov" month="2026-11" selectedDay={2} />
        </MemoryRouter>
      </div>,
    );

    expect(await screen.findByText('Uniqlo')).toBeTruthy();
    expect(container.querySelector('.money-pace-svg title')?.textContent).toContain('amounts hidden');

    // Also test visibilitychange -> hidden
    act(() => { setHidden(false); });
    const visSpy = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden');
    act(() => { document.dispatchEvent(new Event('visibilitychange')); });
    await waitFor(() => expect(container.querySelector('.money-pace-svg title')?.textContent).toContain('amounts hidden'));
    visSpy.mockRestore();
  });
});

describe('Wave D2: DayCalendar, WhereItWent, and Spending cross-filtering', () => {
  it('DayCalendar with onSelectDay highlights day and renders inline drawer with Open in Activity', async () => {
    money.get.mockImplementation((path) => {
      if (path === '/spending/days') return Promise.resolve(DAYS);
      if (path === '/activity') return Promise.resolve({ items: TX_NOV_2 });
      return Promise.resolve({});
    });
    const onSelectDay = vi.fn();

    const { rerender } = render(
      <div className="section-money">
        <MemoryRouter>
          <DayCalendar month="2026-11" selectedDay={null} onSelectDay={onSelectDay} />
          <LocationProbe />
        </MemoryRouter>
      </div>,
    );

    const dayBtn = await screen.findByRole('button', { name: /Mon Nov 2/ });
    fireEvent.click(dayBtn);
    expect(onSelectDay).toHaveBeenCalledWith('2026-11-02');

    rerender(
      <div className="section-money">
        <MemoryRouter>
          <DayCalendar month="2026-11" selectedDay="2026-11-02" onSelectDay={onSelectDay} />
          <LocationProbe />
        </MemoryRouter>
      </div>,
    );

    expect(dayBtn.className).toContain('is-selected');
    expect(dayBtn.getAttribute('aria-pressed')).toBe('true');
    expect(await screen.findByText('Uniqlo')).toBeTruthy();
    const activityLink = screen.getByRole('link', { name: 'Open in Activity' });
    expect(activityLink.getAttribute('href')).toContain('from=2026-11-02');
    expect(activityLink.getAttribute('href')).toContain('#activity');
  });

  it('WhereItWent makes category bars clickable on narrow screens and Sankey buttons clickable on wide screens', async () => {
    money.get.mockResolvedValue(FLOW);
    const onSelectCategory = vi.fn();

    setWide(false);
    const { rerender } = render(
      <div className="section-money">
        <MemoryRouter>
          <WhereItWent month="2026-11" selectedCategory={null} onSelectCategory={onSelectCategory} suppressDrawer />
        </MemoryRouter>
      </div>,
    );

    const shoppingBtn = await screen.findByRole('button', { name: /Shopping: \$254, filter purchases/ });
    fireEvent.click(shoppingBtn);
    expect(onSelectCategory).toHaveBeenCalledWith('shopping');

    // Wide screen Sankey
    setWide(true);
    rerender(
      <div className="section-money">
        <MemoryRouter>
          <WhereItWent month="2026-11" selectedCategory="shopping" onSelectCategory={onSelectCategory} suppressDrawer />
        </MemoryRouter>
      </div>,
    );
    const sankeyBtn = screen.getByRole('button', { name: /Shopping: \$254, filter purchases/ });
    expect(sankeyBtn.getAttribute('aria-pressed')).toBe('true');
    expect(sankeyBtn.className).toContain('is-selected');
  });

  it('Spending cross-filters by day and category, syncs URL params, clears via Clear filter, and clears on month change', async () => {
    money.get.mockImplementation((path, opts) => {
      if (path === '/spending') return Promise.resolve({ ...SPENDING_DATA, month: opts?.params?.month || '2026-11' });
      if (path === '/spending/flow') return Promise.resolve(FLOW);
      if (path === '/spending/days') return Promise.resolve(DAYS);
      if (path === '/spending/shops') return Promise.resolve({ items: [] });
      if (path === '/spending/category/purchases') return Promise.resolve({ items: TX_SHOPPING, count: 2 });
      if (path === '/activity') return Promise.resolve({ items: TX_NOV_2 });
      return Promise.resolve({ items: [] });
    });

    render(
      <div className="section-money">
        <MemoryRouter initialEntries={['/money?month=2026-11#spending']}>
          <Spending />
          <LocationProbe />
        </MemoryRouter>
      </div>,
    );

    // Click a category in WhereItWent -> updates ?month=2026-11&cat=shopping#spending and fetches category purchases
    const catBtn = await screen.findByRole('button', { name: /Shopping: \$254, filter purchases/ });
    fireEvent.click(catBtn);

    await waitFor(() => expect(screen.getByTestId('loc').textContent).toContain('cat=shopping'));
    expect(screen.getByTestId('loc').textContent).toContain('month=2026-11');
    expect(screen.getByTestId('loc').textContent).toContain('#spending');
    expect(await screen.findByText('Muji')).toBeTruthy();

    // Click a day in DayCalendar -> adds day=2026-11-02 to URL and fetches /activity with day + category
    const dayBtn = await screen.findByRole('button', { name: /Mon Nov 2/ });
    fireEvent.click(dayBtn);

    await waitFor(() => expect(screen.getByTestId('loc').textContent).toContain('day=2026-11-02'));
    expect(screen.getByTestId('loc').textContent).toContain('cat=shopping');
    await waitFor(() => expect(money.get).toHaveBeenCalledWith('/activity', {
      params: { start: '2026-11-02', end: '2026-11-02', kind: 'spend,refund', limit: 15, category: 'shopping', work: 'hide' },
    }));
    const drawer = await screen.findByRole('region', { name: /Filtered purchases/ });
    expect(await within(drawer).findByText('Uniqlo')).toBeTruthy();
    expect(within(drawer).queryByText('Muji')).toBeNull();

    // Clear filter clears day and cat from URL while preserving month and #spending
    fireEvent.click(within(drawer).getByRole('button', { name: 'Clear filter' }));
    await waitFor(() => {
      const loc = screen.getByTestId('loc').textContent;
      expect(loc).not.toContain('day=');
      expect(loc).not.toContain('cat=');
      expect(loc).toContain('month=2026-11');
      expect(loc).toContain('#spending');
    });
    expect(screen.queryByRole('region', { name: /Filtered purchases/ })).toBeNull();

    // Re-select day, then step month -> clears day param
    fireEvent.click(dayBtn);
    await waitFor(() => expect(screen.getByTestId('loc').textContent).toContain('day=2026-11-02'));
    fireEvent.click(screen.getByRole('button', { name: 'The month before' }));
    await waitFor(() => expect(screen.getByTestId('loc').textContent).toBe('/money?month=2026-10#spending'));
  });

  it('D7: Spending masks DayCalendar aria-label dollar amounts without duplicating •••• strings when amounts are hidden', async () => {
    setHidden(true);
    money.get.mockImplementation((path) => {
      if (path === '/spending') return Promise.resolve(SPENDING_DATA);
      if (path === '/spending/flow') return Promise.resolve(FLOW);
      if (path === '/spending/days') return Promise.resolve(DAYS);
      if (path === '/spending/shops') return Promise.resolve({ items: [] });
      if (path === '/activity') return Promise.resolve({ items: TX_NOV_2 });
      return Promise.resolve({ items: [] });
    });

    const { container } = render(
      <div className="section-money">
        <MemoryRouter initialEntries={['/money?month=2026-11&day=2026-11-02#spending']}>
          <Spending />
        </MemoryRouter>
      </div>,
    );

    const drawer = await screen.findByRole('region', { name: /Filtered purchases/ });
    expect(await within(drawer).findByText('Uniqlo')).toBeTruthy();
    expect(container.textContent).not.toContain('••••');
    const dayBtn = screen.getByRole('button', { name: /Mon Nov 2/ });
    expect(dayBtn.getAttribute('aria-label')).toContain('hidden amount');
  });

  it('D1/D2/D-N8/D-N9: DayTxDrawer never sends work=include to /activity, renders server count/spent + cap + badges from real fixtures, and Spending rejects out-of-period ?day=', async () => {
    const twentyItems = Array.from({ length: 20 }, (_, i) => ({
      ...purchasesFixture.items[i % purchasesFixture.items.length],
      id: `cap-${i}`,
      name: `Shop ${i + 1}`,
      pending: i === 0,
      split: i === 1,
    }));
    money.get.mockImplementation((path) => {
      if (path === '/activity') return Promise.resolve(activityFixture);
      if (path === '/spending/category/purchases') {
        return Promise.resolve({ ...purchasesFixture, count: 40, spent: 1850.5, items: twentyItems });
      }
      return Promise.resolve({});
    });

    // D1: includeWork=true must omit work on /activity (never send work='include').
    const { rerender, unmount } = render(
      <div className="section-money">
        <MemoryRouter>
          <DayTxDrawer dayIso="2026-10-22" includeWork />
        </MemoryRouter>
      </div>,
    );
    await waitFor(() => expect(money.get).toHaveBeenCalledWith('/activity', {
      params: { start: '2026-10-22', end: '2026-10-22', kind: 'spend,refund', limit: 15 },
    }));
    const activityParams = money.get.mock.calls.find(([p]) => p === '/activity')[1].params;
    expect(activityParams).not.toHaveProperty('work');
    expect(activityParams).not.toHaveProperty('from');
    expect(await screen.findByText(/163 purchases · \$17,562\.96/)).toBeInTheDocument();

    // D2/D-N8: server count/spent, 15-row cap, "and 25 more", Pending/Split markers, and live status.
    rerender(
      <div className="section-money">
        <MemoryRouter>
          <DayTxDrawer month="2026-10" categoryId="eating_out" categoryName="Eating out" includeWork />
        </MemoryRouter>
      </div>,
    );
    await waitFor(() => expect(money.get).toHaveBeenCalledWith('/spending/category/purchases', {
      params: { category: 'eating_out', month: '2026-10', limit: 15, work: 'include' },
    }));
    expect(await screen.findByText(/40 purchases · \$1,850\.50/)).toBeInTheDocument();
    const listRows = document.querySelectorAll('.money-tx-drawer-row');
    expect(listRows).toHaveLength(15);
    expect(screen.getByText('and 25 more')).toBeInTheDocument();
    expect(screen.getByText(/Pending/)).toBeInTheDocument();
    expect(screen.getByText(/Split/)).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('Showing 15 of 40 purchases');

    // D-N9: ?day= outside a quarter run must not render the drawer.
    unmount();
    vi.clearAllMocks();
    money.get.mockImplementation((path) => {
      if (path === '/spending') return Promise.resolve({ ...SPENDING_DATA, month: '2026-07..2026-09' });
      if (path === '/spending/flow') return Promise.resolve(FLOW);
      if (path === '/spending/days') return Promise.resolve(DAYS);
      if (path === '/spending/shops') return Promise.resolve({ items: [] });
      return Promise.resolve({ items: [] });
    });
    render(
      <div className="section-money">
        <MemoryRouter initialEntries={['/money?month=2026-07..2026-09&day=2026-11-02#spending']}>
          <Spending />
        </MemoryRouter>
      </div>,
    );
    expect(await screen.findByText('Day by day').catch(() => true)).toBeTruthy();
    await waitFor(() => expect(money.get).toHaveBeenCalledWith('/spending', expect.anything()));
    expect(screen.queryByRole('region', { name: /Filtered purchases/ })).toBeNull();
  });

  it('H2 + G5: reads `line` from category-purchases contract fixture for Split badge and links "Select these" with ?pick=ids or pick=all', async () => {
    const splitFixture = {
      ...purchasesFixture,
      count: 1,
      spent: 5.04,
      items: [{ ...purchasesFixture.items[0], line: 1 }],
    };
    money.get.mockImplementation((path) => {
      if (path === '/spending/category/purchases') return Promise.resolve(splitFixture);
      return Promise.resolve({});
    });

    const { rerender } = render(
      <div className="section-money">
        <MemoryRouter>
          <DayTxDrawer month="2026-10" categoryId="eating_out" categoryName="Eating out" />
        </MemoryRouter>
      </div>,
    );

    expect(await screen.findByText(/Split/)).toBeInTheDocument();
    const selectThese = screen.getByRole('link', { name: 'Select these' });
    expect(selectThese.getAttribute('href')).toContain(`pick=${encodeURIComponent(purchasesFixture.items[0].id)}`);
    expect(selectThese.getAttribute('href')).toContain('#activity');

    // When drawer is capped below server count, "Select these" hands off pick=all.
    money.get.mockImplementation((path) => {
      if (path === '/spending/category/purchases') return Promise.resolve({ ...splitFixture, count: 40 });
      return Promise.resolve({});
    });
    rerender(
      <div className="section-money">
        <MemoryRouter>
          <DayTxDrawer month="2026-10" categoryId="coffee" categoryName="Coffee" />
        </MemoryRouter>
      </div>,
    );
    const selectAllLink = await screen.findByRole('link', { name: 'Select these' });
    expect(selectAllLink.getAttribute('href')).toContain('pick=all');
  });
});
