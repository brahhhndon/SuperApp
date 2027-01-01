/**
 * Overview's redesign (2026-11-06: "almost unreadable with the
 * disorganized boxes that are all the same color"): what needs you first,
 * the month as a pace line, net worth with its line, and two columns on a
 * wide screen.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetArrangements } from '../../shared/arrange.js';
import { __testing as attention, refreshAttention } from '../../shared/store/attention.js';
import AccountSheet from './AccountSheet.jsx';
import Overview from './Overview.jsx';
import { PaceChart } from './Pace.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const SAFE = {
  safe: 412, checking_total: 2100, per_day: 41, payday: { date: '2026-11-12' }, short: 0,
  low: { date: '2026-11-11', balance: 900 }, leaving_total: 1200, cushion: 488, leaving: [], checking: [], days: [],
};
const OVERVIEW = (over = {}) => ({
  today: '2026-11-06', safe: SAFE, coming: [], new: 0, settings: {},
  month: { total: 429, usual: 209, categories: [{ id: 'shopping', name: 'Shopping', spent: 254, usual: 9 }] },
  pace: { days: 30, today: 3, spent: [10, 10, 40], usual: [5, 10, 15, ...Array(27).fill(20)] },
  net_worth: { total: 34818, history: [{ day: '2026-10-01', total: 33000 }, { day: '2026-11-05', total: 34818 }] },
  accounts: [
    { id: 'chk', name: 'Everyday checking', role: 'checking', current: 6200.4, institution_name: 'Bank', mask: '4821' },
    { id: 'amex', name: 'Gold', role: 'card', current: 1642.08, institution_name: 'Amex', mask: '1004' },
  ],
  ...over,
});
const CARD = { id: 'plat', name: 'Platinum', mask: '1007', balance: 900, statement: { issued: '2026-10-16', balance: 500, due: '2026-11-09' },
  paid_since_statement: 0, left_to_pay: 500, spent_since_statement: 400, paid_in_full_streak: 0 };

const answer = (overview, cards = []) => money.get.mockImplementation((path) => Promise.resolve(
  path === '/overview' ? overview : path === '/cards' ? { items: cards } : path === '/holdings' ? null : {}));

const wideScreen = (wide) => {
  window.matchMedia = (q) => ({ matches: wide && q.includes('1200'), media: q, addEventListener() {}, removeEventListener() {} });
};

// The bell's list (/api/attention), which Needs you reads. Through fetch:
// the store is loaded by test-setup.js before this file's mock of api.js.
let bell;
let fetched;
const reply = (body) => Promise.resolve(new Response(JSON.stringify(body), { status: 200 }));
beforeEach(() => {
  vi.clearAllMocks();
  resetArrangements();
  wideScreen(false);
  attention.reset();
  bell = { items: [] };
  // As the server does: an item acted on is gone from every later read too.
  fetched = vi.fn((url, init) => {
    if (String(url).endsWith('/api/attention/act')) {
      const { id } = JSON.parse(init.body);
      bell = { items: bell.items.filter((i) => i.id !== id) };
      return reply({ attention: bell });
    }
    return reply(bell);
  });
  vi.stubGlobal('fetch', fetched);
});
afterEach(() => { vi.unstubAllGlobals(); });
afterEach(() => { delete window.matchMedia; });

describe('Needs you', () => {
  // 2026-11-10: "1,863 new purchases to look over" opened October's spending,
  // 161 purchases, 64 of them new. The link was a bare #activity, which kept
  // whatever filters the address already had; it says none now, so Activity
  // opens on To look over, which is all of them.
  it('opens Activity with no filters, whatever the address had', async () => {
    answer(OVERVIEW({ new: 1863 }), []);
    await refreshAttention();
    render(<MemoryRouter initialEntries={['/?from=2026-10-01&to=2026-10-31&show=spending']}><Overview status={{ logins: [] }} /></MemoryRouter>);
    const needs = (await screen.findByRole('heading', { name: 'Needs you' }, { timeout: 5000 })).closest('section');
    expect(within(needs).getByRole('link', { name: /1,863 new purchases to look over/ }).getAttribute('href')).toBe('/#activity');
  });

  it('shows the bell’s Money items with their own answers, and the purchases to look over', async () => {
    // One list for both (roadmap N8, Nov 7): Overview drew three of its own
    // and could disagree with the bell.
    bell = { items: [
      { id: 'money:short:2026-11-11', level: 'today', section: 'money', title: '$120 short on Wed Nov 11',
        detail: 'Checking dips below your cushion before payday.', actions: [{ label: 'Open', href: '/money' }] },
      { id: 'money:maybe-sub:3', level: 'fyi', section: 'money', title: 'Netflix, $15.49 a month?', detail: '',
        actions: [{ label: 'Open', href: '/money#recurring' },
          { label: 'Yes, keep it', op: 'money-sub-yes', id: 'money:maybe-sub:3' }] },
      { id: 'dining:drop:1', level: 'today', section: 'dining', title: 'A table drops at 9', detail: '', actions: [] },
    ] };
    answer(OVERVIEW({ new: 2748 }), [CARD]);
    // The list first, as the bell would have it, so the card draws with it.
    await refreshAttention();
    render(<MemoryRouter><Overview status={{ logins: [] }} /></MemoryRouter>);
    const needs = (await screen.findByRole('heading', { name: 'Needs you' }, { timeout: 5000 })).closest('section');
    expect(within(needs).getByText('$120 short on Wed Nov 11')).toBeTruthy();
    expect(within(needs).getByText('Netflix, $15.49 a month?')).toBeTruthy();
    expect(within(needs).queryByText('A table drops at 9')).toBeNull();
    expect(within(needs).getByRole('link', { name: /2,748 new purchases to look over/ }).getAttribute('href')).toBe('/#activity');
    // Tap the button as it is now until it posts: the card can redraw
    // between finding it and the tap (a full parallel run, Nov 7).
    const acted = () => fetched.mock.calls.some(([url]) => String(url).endsWith('/api/attention/act'));
    await waitFor(() => {
      if (!acted()) fireEvent.click(screen.getByRole('button', { name: 'Yes, keep it' }));
      expect(fetched).toHaveBeenCalledWith('/api/attention/act', expect.objectContaining({
        method: 'POST', body: JSON.stringify({ op: 'money-sub-yes', id: 'money:maybe-sub:3' }) }));
    }, { timeout: 5000 });
    // The server's answer is the new list: the item is gone.
    await waitFor(() => expect(screen.queryByText('Netflix, $15.49 a month?')).toBeNull(), { timeout: 5000 });
  }, 15000);

  it('says nothing needs you rather than vanishing', async () => {
    answer(OVERVIEW());
    await refreshAttention();
    render(<MemoryRouter><Overview status={{ logins: [] }} /></MemoryRouter>);
    expect(await screen.findByText('Nothing needs you', {}, { timeout: 5000 })).toBeTruthy();
  });
});

describe('the month and net worth', () => {
  it('draws the pace line against usual, and the biggest categories', async () => {
    answer(OVERVIEW());
    render(<MemoryRouter><Overview status={{ logins: [] }} /></MemoryRouter>);
    expect(await screen.findByRole('img', { name: /\$40 spent by day 3; a usual month is \$15 by then and \$20 in all/ })).toBeTruthy();
    // Over the pace line's usual by day 3 ($15), the number the line shows,
    // not Spending's straight-line share of the month ($209 here).
    expect(screen.getByText('$414 over a usual month by now')).toBeTruthy();
    expect(within(screen.getByRole('list', { name: 'Biggest categories this month' })).getByText('Shopping')).toBeTruthy();
  });

  it('shows net worth with its change, and accounts by kind in whole dollars', async () => {
    answer(OVERVIEW());
    render(<MemoryRouter><Overview status={{ logins: [] }} /></MemoryRouter>);
    const nw = (await screen.findByRole('heading', { name: 'Net worth' })).closest('section');
    expect(within(nw).getByText('$34,818')).toBeTruthy();
    // Oct 1 to Nov 5: the days between the two balances, not the two of them.
    expect(within(nw).getByText(/Up \$1,818 in 35 days/)).toBeTruthy();
    expect(within(nw).getByRole('heading', { name: 'Cash' })).toBeTruthy();
    expect(within(nw).getByRole('heading', { name: 'Cards and loans' })).toBeTruthy();
    expect(within(nw).getByText('$6,200')).toBeTruthy();
  });
});

describe('on a wide screen', () => {
  it('puts the questions on the left and what you have in the rail', async () => {
    wideScreen(true);
    answer(OVERVIEW());
    const { container } = render(<MemoryRouter><Overview status={{ logins: [] }} /></MemoryRouter>);
    await screen.findByRole('heading', { name: 'Net worth' });
    const main = container.querySelector('.money-main');
    const rail = container.querySelector('.money-rail');
    expect(within(main).getByRole('heading', { name: 'This month so far' })).toBeTruthy();
    expect(within(rail).getByRole('heading', { name: 'Net worth' })).toBeTruthy();
    expect(within(rail).getByRole('heading', { name: 'Coming up' })).toBeTruthy();
    expect(within(main).queryByRole('heading', { name: 'Coming up' })).toBeNull();
  });
});

describe('the pace line', () => {
  it('stays inside its chart when refunds take the month below zero', () => {
    const { container } = render(<PaceChart pace={{ days: 30, today: 3, spent: [-80, -50, 40], usual: null }} monthLabel="Nov" />);
    const ys = (sel) => [...container.querySelector(sel).getAttribute('d').matchAll(/,(-?[\d.]+)/g)].map((m) => Number(m[1]));
    for (const y of [...ys('.money-forecast-line'), ...ys('.money-forecast-area')]) {
      expect(y).toBeGreaterThanOrEqual(0);
      expect(y).toBeLessThanOrEqual(104);
    }
    // Zero is the base line, above the lowest point.
    const base = Number(container.querySelector('.money-pace-base').getAttribute('y1'));
    expect(base).toBeLessThan(Math.max(...ys('.money-forecast-line')));
  });
});

describe('a card, opened', () => {
  // Roadmap N12 (Nov 7): the row was a dead end; the sheet shows the rate,
  // interest this year and every statement, and opens the card's purchases.
  it('shows what’s owed, the rate, interest this year and its statements', async () => {
    const card = { ...CARD, limit: 5000, used: 0.18, apr: 24.99, interest_ytd: 5.6, interest_last_year: 41.2, last_year: 2025, paid_since_statement: 0, left_to_pay: 500,
      usage: [{ day: '2026-11-05', used: 0.1 }, { day: '2026-11-06', used: 0.3 }, { day: '2026-11-07', used: 0.18 }],
      statements: [{ issued: '2026-10-16', balance: 500, due: '2026-11-09', minimum: 35, interest: 3.1, apr: 24.99 },
        { issued: '2026-09-16', balance: 380, due: '2026-10-09', minimum: 35, interest: 2.5, apr: 24.99 }] };
    answer(OVERVIEW(), [card]);
    render(<MemoryRouter><Overview status={{ logins: [] }} /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: /^Platinum.*1007.*\$900\.00.*, open the card$/ }));
    const sheet = await screen.findByRole('dialog', { name: 'Platinum ••1007' });
    expect(within(sheet).getByText('18% of a $5,000 limit')).toBeTruthy();
    expect(within(sheet).getByText('24.99%')).toBeTruthy();
    expect(within(sheet).getByRole('img', { name: /^Limit used, 3 days from Thu Nov 5: 10% then, 18% now; highest 30%/ })).toBeTruthy();
    expect(within(sheet).getByText('$5.60')).toBeTruthy();
    expect(within(sheet).getByText('Interest in 2025').nextSibling.textContent).toBe('$41.20');
    expect(within(within(sheet).getByRole('list', { name: 'Platinum statements' })).getAllByRole('listitem')).toHaveLength(2);
    expect(within(sheet).getByRole('link', { name: 'See this card’s purchases' }).getAttribute('href')).toBe('/?account=plat#activity');
  });
});

describe('an account, opened', () => {
  // Roadmap N13 (Nov 7): an account row opens its balance over time, its
  // age and its purchases.
  it('draws its balance line from the daily readings, says how old it is, and opens its purchases', async () => {
    const chk = { id: 'chk', name: 'Everyday checking', mask: '4821', role: 'checking', owner: 'me', hidden: 0,
      current: 6200, available: 6100, institution_name: 'Coastal', balance_at: '2026-11-07T09:00:00Z', synced_at: '2026-11-07T09:00:00Z' };
    money.get.mockImplementation((path) => Promise.resolve(
      path === '/overview' ? OVERVIEW({ accounts: [chk] }) : path === '/cards' ? { items: [] }
        : path === '/accounts/chk/balances' ? { id: 'chk', balances: [
          { day: '2026-11-05', current: 5800, available: 5700 }, { day: '2026-11-06', current: 6000, available: 5900 },
          { day: '2026-11-07', current: 6200, available: 6100 }] } : null));
    render(<MemoryRouter><Overview status={{ logins: [] }} /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: /^Everyday checking.*4821.*\$6,200.*, open the account$/ }));
    const sheet = await screen.findByRole('dialog', { name: 'Everyday checking ••4821' });
    expect(within(sheet).getByText(/\$6,100\.00 available/)).toBeTruthy();
    expect(await within(sheet).findByRole('img', { name: /Everyday checking, 3 days from Thu Nov 5: \$5,800 then, \$6,200 now/ })).toBeTruthy();
    expect(within(sheet).getByText('Coastal')).toBeTruthy();
    expect(within(sheet).getByRole('link', { name: 'See its purchases' }).getAttribute('href')).toBe('/?account=chk#activity');
    expect(within(sheet).getByText('Balance as of').nextSibling.textContent).toMatch(/Nov 7/);
    expect(within(sheet).getByText('Money last asked').nextSibling.textContent).toMatch(/Nov 7/);
  });

  it('has a line for each date the server sends, and none for one it does not', async () => {
    const chk = { id: 'chk', name: 'Everyday checking', mask: '4821', role: 'checking', owner: 'me', hidden: 0, current: 6200,
      available: null, institution_name: 'Coastal' };
    const show = (account) => <MemoryRouter><AccountSheet account={account} onClose={() => {}} /></MemoryRouter>;
    money.get.mockResolvedValue({ balances: [] });
    const { rerender } = render(show(chk));
    expect(await screen.findByText('$6,200.00')).toBeTruthy();
    expect(screen.queryByText(/Balance as of|Money last asked|Not yet/)).toBeNull();
    rerender(show({ ...chk, balance_at: null, synced_at: null }));
    expect(screen.getAllByText('Not yet')).toHaveLength(2);
  });
});

describe('net worth over time', () => {
  // Roadmap N16 (Nov 7): the card opens every day, a range, by whose, read by a finger.
  it('opens the line, changes its range and whose, and reads a day', async () => {
    const days = [
      { day: '2026-08-01', cash: 5000, invested: 100000, owed: 900, total: 104100, me: 103000, partner: 0, both: 1100 },
      { day: '2026-11-05', cash: 6000, invested: 150000, owed: 800, total: 155200, me: 154000, partner: 0, both: 1200 },
      { day: '2026-11-06', cash: 6200, invested: 150184, owed: 900, total: 155484, me: 154284, partner: 0, both: 1200 }];
    money.get.mockImplementation((path) => Promise.resolve(
      path === '/overview' ? OVERVIEW() : path === '/cards' ? { items: [] } : path === '/net-worth/days' ? { days, owners: ['me', 'partner', 'both'] } : null));
    render(<MemoryRouter><Overview status={{ logins: [] }} /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: /^Net worth .*, see it over time$/ }));
    const sheet = await screen.findByRole('dialog', { name: 'Net worth' });
    // 3M by default: the August reading is left out.
    expect(await within(sheet).findByRole('img', { name: /^In all net worth, 2 days from Thu Nov 5/ })).toBeTruthy();
    expect(within(sheet).getByText('$155,484')).toBeTruthy();
    expect(within(sheet).getByText('−$900')).toBeTruthy();
    fireEvent.click(within(sheet).getByRole('button', { name: 'All' }));
    expect(within(sheet).getByRole('img', { name: /^In all net worth, 3 days from Sat Aug 1/ })).toBeTruthy();
    // The partner holds nothing here: no chip for her.
    expect(within(sheet).queryByRole('button', { name: 'Partner’s' })).toBeNull();
    fireEvent.click(within(sheet).getByRole('button', { name: 'Joint' }));
    expect(within(sheet).getByText('$1,200')).toBeTruthy();
  });
});

describe('Overview with no checking account', () => {
  it('says what Safe to spend needs, not $0', async () => {
    answer(OVERVIEW({ safe: { ...SAFE, safe: 0, per_day: 0, checking_total: 0, connected: false } }));
    await refreshAttention();
    render(<MemoryRouter><Overview status={{ logins: [] }} /></MemoryRouter>);
    expect(await screen.findByText(/Connect a checking account in Settings to see it/)).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'Safe to spend' })).toBeTruthy();
    expect(screen.queryByText(/a day for/)).toBeNull();
  });
});

describe('Overview, for his partner', () => {
  // 2026-11-14: "Let her use the AI budget wherever it is applicable": Ask Money answers her from her own accounts.
  it('has Ask Money, saying it reads her own accounts and never his', async () => {
    const viewer = await import('../../shared/viewer.js');
    viewer.setViewer({ person: 'partner', known: true, ownerName: 'Robin', sections: ['today', 'money'] });
    try {
      answer(OVERVIEW());
      await refreshAttention();
      render(<MemoryRouter><Overview status={{ logins: [] }} /></MemoryRouter>);
      expect(await screen.findByRole('heading', { name: 'Ask Money' }, { timeout: 5000 })).toBeTruthy();
      expect(screen.getByText(/Claude sees your own accounts’ totals and purchases, never Robin’s accounts/)).toBeTruthy();
    } finally {
      viewer.setViewer({ person: 'owner', known: true, ownerName: 'Robin', sections: ['today', 'money', 'career'] });
    }
  });
});
