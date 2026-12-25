/**
 * Money's screens against answers shaped like the server's (apps/money/views.py).
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { setViewer } from '../../shared/viewer.js';
import MoneyApp from './App.jsx';
import Activity from './Activity.jsx';
import { byDay, dayHeading, txAmount, txMeta, usd } from './lib.js';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const TX = (over) => ({
  id: 't1', date: '2026-10-21', amount: 16.42, name: 'Sweetgreen', kind: 'spend', category: 'eating_out',
  category_name: 'Eating out', category_source: 'plaid', category_reason: 'Your bank calls it Restaurant',
  guess: 0, account_name: 'Card', account_mask: '1004', private: false, pending: 0, note: '', shared: 0, ...over,
});

const ANSWERS = {
  '/status': { plaid: { ready: true, env: 'sandbox' }, vault: { ready: true }, logins: [{ id: 1, institution_name: 'Bank', status: 'ok' }] },
  '/activity': { items: [TX(), TX({ id: 't2', name: 'Christmas present', private: true, private_label: 'Christmas present', category_name: 'Gifts', amount: 186 }),
    TX({ id: 't3', date: '2026-10-20', name: 'Acme Payroll', kind: 'income', amount: -3450, category: null, category_name: null })], next: null },
  '/review': { need_you: [TX({ id: 't4', name: 'Kiosk 21', guess: 1, category_source: 'claude', category_name: 'Shopping' })], sorted: [TX()] },
  '/categories': { items: [{ id: 'eating_out', name: 'Eating out' }, { id: 'groceries', name: 'Groceries' }] },
  '/labels': { items: ['Christmas present'] },
};

beforeEach(() => {
  vi.clearAllMocks();
  money.get.mockImplementation((path) => Promise.resolve(ANSWERS[path]));
});

describe('words and numbers', () => {
  it('writes money the way a statement does', () => {
    expect(usd(1284.16)).toBe('$1,284.16');
    expect(usd(1840.4, { whole: true })).toBe('$1,840');
    expect(txAmount(-3450)).toBe('+$3,450.00');
    expect(txAmount(16.42)).toBe('$16.42');
  });

  it('names days and groups by them, counting only spending', () => {
    expect(dayHeading('2026-10-22', '2026-10-22')).toBe('Today · Thu Oct 22');
    expect(dayHeading('2026-10-21', '2026-10-22')).toBe('Yesterday · Wed Oct 21');
    const days = byDay(ANSWERS['/activity'].items);
    expect(days.map((d) => [d.date, d.spent])).toEqual([['2026-10-21', 202.42], ['2026-10-20', 0]]);
  });

  it('says private first and never invents a category for income', () => {
    expect(txMeta(TX({ private: true }))).toBe('Private · Eating out · Card ••1004');
    expect(txMeta(TX({ kind: 'income', category_name: null }))).toBe('Income · Card ••1004');
  });
});

describe('dates on the Connections card', () => {
  it('says the year of a date in another year, so a renewal a year out never reads as today', async () => {
    const { dateWithYear } = await import('./lib.js');
    // 2026-11-05: "renew by Fri Nov 5" on Thu Nov 5 2026 meant 2027.
    expect(dateWithYear('2027-11-05T00:00:00Z')).toBe('Fri Nov 5, 2027');
  });

  it('says when a sync happened in local time, not the UTC date that is already tomorrow', async () => {
    const { whenLocal } = await import('./lib.js');
    const now = new Date(2026, 10, 5, 21, 0);                 // Thu Nov 5, 9:00pm here
    const evening = new Date(2026, 10, 5, 20, 12).toISOString(); // 8:12pm here, Nov 6 in UTC
    expect(whenLocal(evening, now)).toBe('today at 8:12pm');
    expect(whenLocal(new Date(2026, 10, 4, 9, 5).toISOString(), now)).toBe('yesterday at 9:05am');
    expect(whenLocal(new Date(2026, 10, 2, 17, 0).toISOString(), now)).toBe('Mon Nov 2 at 5:00pm');
    expect(whenLocal(null, now)).toBe('');
  });
});

describe('Activity', () => {
  it('lists the day, the review and a private purchase by its name only', async () => {
    render(<MemoryRouter><Activity /></MemoryRouter>);
    expect(await screen.findByText('To look over')).toBeTruthy();
    expect(screen.getByText(/Need you · 1/)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Accept 1' })).toBeTruthy();
    expect(screen.getByText(/Claude's guess/)).toBeTruthy();
    const gift = screen.getByRole('button', { name: /^Christmas present/ });
    expect(gift.textContent).toContain('Private');
  });

  it('opens a purchase and changes its category, with an Undo', async () => {
    money.patch.mockResolvedValue({ transaction: TX({ category: 'groceries', category_name: 'Groceries' }), offer_rule: null });
    render(<MemoryRouter><Activity /></MemoryRouter>);
    const rows = (await screen.findAllByRole('button', { name: /Sweetgreen/ })).filter((b) => b.matches('.money-tx'));
    fireEvent.click(rows[rows.length - 1]);
    fireEvent.click(await screen.findByRole('button', { name: /^Category, / }));
    const select = await screen.findByLabelText('Category');
    await waitFor(() => expect(within(select).getByRole('option', { name: 'Groceries' })).toBeTruthy());
    fireEvent.change(select, { target: { value: 'groceries' } });
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/transactions/t1', { category: 'groceries' }));
    expect(await screen.findByText('Moved to Groceries')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Undo' })).toBeTruthy();
  });
});

describe('Activity, Show older', () => {
  // Review Nov 15: a double tap read the same page twice and drew its rows twice.
  it('reads one page at a time, however fast it is tapped', async () => {
    let answer;
    money.get.mockImplementation((path, opts) => {
      if (path === '/activity' && opts?.params?.before) return new Promise((ok) => { answer = ok; });
      if (path === '/activity') return Promise.resolve({ items: [TX()], next: 'c1', sort: 'newest' });
      return Promise.resolve(ANSWERS[path] ?? { items: [] });
    });
    render(<MemoryRouter><Activity /></MemoryRouter>);
    const older = await screen.findByRole('button', { name: 'Show older' });
    fireEvent.click(older);
    fireEvent.click(older);
    await waitFor(() => expect(answer).toBeTruthy());
    answer({ items: [TX({ id: 't9', name: 'Older one', date: '2026-10-01' })], next: null });
    expect(await screen.findByRole('button', { name: /^Older one/ })).toBeTruthy();
    expect(money.get.mock.calls.filter(([path, opts]) => path === '/activity' && opts?.params?.before)).toHaveLength(1);
    expect(screen.getAllByRole('button', { name: /Older one/ }).filter((b) => b.matches('.money-tx'))).toHaveLength(1);
  });
});

describe('Activity, searched, filtered and sorted', () => {
  // 2026-11-05: "There's no way to sort or filter?"
  const PAGE = (items, summary) => ({ items, next: null, sort: 'newest', summary });
  const Where = () => { const l = useLocation(); return <output data-testid="where">{l.search}{l.hash}</output>; };
  const show = (at = '/money') => render(
    <MemoryRouter initialEntries={[at]}><Activity /><Where /></MemoryRouter>);

  beforeEach(() => {
    money.get.mockImplementation((path) => Promise.resolve(path === '/activity'
      ? PAGE(ANSWERS['/activity'].items, { count: 3, spent: 202.42, income: 3450 })
      : path === '/overview' ? { accounts: [{ id: 'amex', name: 'Amex', mask: '1004' }] }
        : path === '/categories' ? { items: [{ id: 'eating_out', name: 'Eating out', kind: 'spend' }] }
          : ANSWERS[path]));
  });

  it('words go to the server in a body, never into the address, and the list is only what matched', async () => {
    money.post.mockResolvedValue(PAGE([TX()], { count: 1, spent: 16.42, income: 0 }));
    show();
    expect(await screen.findByText('To look over')).toBeTruthy();
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search purchases' }), { target: { value: 'sweet' } });
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/search', { q: 'sweet', sort: 'newest' }));
    expect(await screen.findByText('1 purchase')).toBeTruthy();
    expect(screen.getByText('$16.42 spent')).toBeTruthy();
    expect(screen.queryByText('To look over')).toBeNull();
    expect(screen.getByTestId('where').textContent).not.toContain('sweet');
    fireEvent.click(screen.getByRole('button', { name: 'Remove the search for sweet' }));
    expect(await screen.findByText('To look over')).toBeTruthy();
  });

  it('a filter goes in the address and to the server, with a chip that clears it', async () => {
    show();
    // A phone (no matchMedia here): the chip rows sit behind Filters (N22).
    const filters = await screen.findByRole('button', { name: /^Filters/ });
    expect(screen.queryByRole('button', { name: 'Last month' })).toBeNull();
    fireEvent.click(filters);
    fireEvent.click(await screen.findByRole('button', { name: 'Last month' }));
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('?when=last-month#activity'));
    const asked = money.get.mock.calls.filter(([path]) => path === '/activity').at(-1)[1].params;
    expect(Object.keys(asked).sort()).toEqual(['end', 'sort', 'start']);
    expect(await screen.findByText('3 purchases')).toBeTruthy();
    expect(screen.getByText('+$3,450.00 in')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Remove Last month' }));
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('#activity'));
  });

  it('arrives filtered from an address, more filters open, and names the account', async () => {
    show('/money?account=amex&show=spending#activity');
    expect(await screen.findByRole('button', { name: 'Remove Amex ••1004' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Fewer filters' }).getAttribute('aria-expanded')).toBe('true');
    const asked = money.get.mock.calls.find(([path]) => path === '/activity')[1].params;
    expect(asked).toEqual({ account: 'amex', kind: 'spend,refund', sort: 'newest' });
    fireEvent.click(screen.getByRole('button', { name: 'Clear all' }));
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('#activity'));
  });

  it('largest first is one list with the date on each row', async () => {
    show();
    fireEvent.change(await screen.findByRole('combobox', { name: 'Order' }), { target: { value: 'largest' } });
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('?sort=largest#activity'));
    expect(await screen.findByRole('list', { name: 'Largest first' })).toBeTruthy();
    expect(screen.queryByRole('heading', { name: /Oct 21/ })).toBeNull();
    expect(screen.getAllByText(/Wed Oct 21 · /).length).toBeGreaterThan(0);
    // Sorting alone isn't filtering: the review stays.
    expect(screen.getByText('To look over')).toBeTruthy();
  });

  it('an older page asked for before a filter changed is dropped, not added to the new list', async () => {
    let answerOlder;
    money.get.mockImplementation((path, opts) => {
      if (path !== '/activity') return Promise.resolve(ANSWERS[path] ?? { items: [] });
      if (opts?.params?.before) return new Promise((resolve) => { answerOlder = resolve; });
      return Promise.resolve(opts?.params?.start
        ? PAGE([TX({ id: 'late', name: 'Last month only', merchant_name: 'Last month only' })], null)
        : { ...PAGE([TX()], null), next: '2026-10-21t1' });
    });
    show();
    fireEvent.click(await screen.findByRole('button', { name: 'Show older' }));
    fireEvent.click(screen.getByRole('button', { name: /^Filters/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Last month' }));
    expect(await screen.findByText('Last month only')).toBeTruthy();
    answerOlder(PAGE([TX({ id: 'old', name: 'From the old list', merchant_name: 'From the old list' })], null));
    await new Promise((r) => setTimeout(r, 0));
    expect(screen.queryByText('From the old list')).toBeNull();
  });

  it('a purchase opens every one from its shop, but a private one never offers it', async () => {
    money.get.mockImplementation((path) => Promise.resolve(path === '/activity'
      ? PAGE([TX({ merchant_key: 'ent-sweetgreen', merchant_name: 'Sweetgreen' }),
        TX({ id: 't2', private: true, merchant_key: null, name: 'Christmas present' })], null)
      : ANSWERS[path] ?? { items: [] }));
    show();
    fireEvent.click((await screen.findAllByRole('button', { name: /^Christmas present/ })).at(-1));
    expect(await screen.findByRole('heading', { name: 'Christmas present' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Every purchase from/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /Close/ }));
    fireEvent.click((await screen.findAllByRole('button', { name: /^Sweetgreen/ })).at(-1));
    fireEvent.click(await screen.findByRole('button', { name: 'Every purchase from Sweetgreen' }));
    await waitFor(() => expect(screen.getByTestId('where').textContent)
      .toBe('?shop=ent-sweetgreen&shopname=Sweetgreen#activity'));
    expect(await screen.findByRole('button', { name: 'Remove From Sweetgreen' })).toBeTruthy();
  });
});

describe('Spending, opened', () => {
  it('a category opens its year, and from there its purchases for that month', async () => {
    const Spending = (await import('./Spending.jsx')).default;
    money.get.mockImplementation((path) => Promise.resolve(path === '/spending/category'
      ? { id: 'eating_out', name: 'Eating out', month: '2026-10', average: null, shops: [],
        history: [{ month: '2026-10', spent: 300 }] }
      : path === '/spending' ? { month: '2026-10', current: false, total: 300, usual: null, history: [],
        categories: [{ id: 'eating_out', name: 'Eating out', spent: 300, usual: null, target: null, private: 0 }] }
        : { items: [] }));
    const Where = () => { const l = useLocation(); return <output data-testid="where">{l.search}{l.hash}</output>; };
    render(<MemoryRouter initialEntries={['/money?month=2026-10#spending']}><Spending /><Where /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Eating out: $300, see its year' }));
    fireEvent.click(await screen.findByRole('button', { name: 'See them in Activity' }));
    expect(screen.getByTestId('where').textContent)
      .toBe('?from=2026-10-01&to=2026-10-31&show=spending&category=eating_out#activity');
  });
});

describe('the section', () => {
  it('shows how to start until a bank is connected', async () => {
    money.get.mockImplementation((path) => Promise.resolve(path === '/status'
      ? { plaid: { ready: false, problem: 'PLAID_CLIENT_ID and PLAID_SECRET are not both set' }, vault: { ready: false }, logins: [] }
      : ANSWERS[path]));
    render(<MemoryRouter><MoneyApp /></MemoryRouter>);
    expect(await screen.findByText('Before the first bank')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Connect a bank or card' }).disabled).toBe(true);
  });

  // Review Nov 15: /status lists only her own connections, so with none of hers the whole
  // section was the first-run page although his banks fill every screen.
  it('opens Money for the partner when his banks are connected and none are hers', async () => {
    money.get.mockImplementation((path) => Promise.resolve(path === '/status'
      ? { plaid: { ready: true }, vault: { ready: true }, logins: [], connected: true, synced_at: new Date().toISOString() }
      : new Promise(() => {})));
    render(<MemoryRouter><MoneyApp /></MemoryRouter>);
    expect(await screen.findByRole('heading', { name: 'Money' })).toBeTruthy();
    expect(screen.queryByText('Before the first bank')).toBeNull();
    expect(screen.getByText(/^Updated today at/)).toBeTruthy();
  });
});

describe('names', () => {
  it('prefer the cleaned merchant name to the bank’s words', async () => {
    const { txName } = await import('./lib.js');
    expect(txName({ name: 'SQ *BLUE BOTTLE 0423', merchant_name: 'Blue Bottle' })).toBe('Blue Bottle');
    expect(txName({ name: 'Christmas present', merchant_name: null, private: true })).toBe('Christmas present');
  });
});

describe('Settings', () => {
  const SET = {
    '/settings': { cushion: '500', payday: 'auto', face_id: 'on', claude_joint: 'off' },
    '/overview': { accounts: [{ id: 'chk', name: 'Checking', mask: '4821', role: 'checking', joint: 0, owner: 'me', hidden: 0, institution_name: 'Bank' },
      { id: 'joint', name: 'Joint', mask: '9', role: 'checking', joint: 1, owner: 'both', hidden: 0, institution_name: 'Capital One' }] },
    '/status': { plaid: { ready: true }, vault: { ready: true },
      logins: [{ id: 1, institution_name: 'Bank', status: 'ok', synced_at: '2026-10-22T13:00:00Z' }] },
    '/categories': { items: [{ id: 'eating_out', name: 'Eating out', kind: 'spend', target: null }] },
    '/heads-up': { items: [] },
    '/private-shops': { locked: true, count: 2, items: [] },
  };

  it('sends a heads-up, and warns when it is the joint account', async () => {
    const Settings = (await import('./Settings.jsx')).default;
    money.get.mockImplementation((path) => Promise.resolve(SET[path]));
    money.post.mockResolvedValue({});
    render(<MemoryRouter><Settings /></MemoryRouter>);
    fireEvent.change(await screen.findByLabelText('About'), { target: { value: '300' } });
    fireEvent.change(screen.getByLabelText('On'), { target: { value: 'joint' } });
    expect(screen.getByText(/its own app shows the charge to both of you/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Shows as'), { target: { value: 'Anniversary dinner' } });
    fireEvent.click(screen.getByRole('button', { name: 'Expect it' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/heads-up', {
      amount: 300, days: 7, label: 'Anniversary dinner', account_id: 'joint', show_after: null }));
    expect(screen.getByText(/2 shops are always private, named behind Face ID/)).toBeTruthy();
  });
});

describe('Settings, as his partner', () => {
  // Back to him after each, pass or fail: a test that failed before its own last line left every
  // later test in the file running as her (review Nov 20).
  afterEach(() => { setViewer({ person: 'owner', known: true, ownerName: 'Robin', sections: ['today', 'money', 'career'] }); });

  // 2026-11-12: Jordan connected her card, then Settings showed nothing: it read /heads-up, /private-shops
  // and /face-id with the rest, the server refuses her all three, and one refusal blanked the screen.
  it('opens without asking for his heads-ups, private shops or Face ID, and offers her a bank', async () => {
    const viewer = await import('../../shared/viewer.js');
    viewer.setViewer({ person: 'partner', known: true, ownerName: 'Robin', sections: ['today', 'money'] });
    const refused = ['/heads-up', '/private-shops', '/face-id'];
    const mine = {
      '/settings': { partner_name: 'Jordan', split_shared: 'on' },
      '/overview': { accounts: [] },
      '/status': { plaid: { ready: true }, vault: { ready: true }, logins: [{ id: 7, institution_name: 'Capital One', status: 'ok', owner: 'partner' }] },
      '/categories': { items: [] },
    };
    money.get.mockImplementation((path) => (refused.includes(path)
      ? Promise.reject(new Error('Not allowed'))
      : Promise.resolve(mine[path] ?? {})));
    const Settings = (await import('./Settings.jsx')).default;
    render(<MemoryRouter><Settings /></MemoryRouter>);
    expect(await screen.findByRole('button', { name: 'Connect a bank or card' })).toBeTruthy();
    expect(screen.getByText('Capital One')).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
    for (const path of refused) expect(money.get.mock.calls.some(([p]) => p === path)).toBe(false);
    viewer.setViewer({ person: 'owner', known: true, ownerName: 'Robin', sections: ['today', 'money', 'career'] });
  });

  // 2026-11-14: "Compute hers from her accounts and let her set her own limit".
  it('lets her set her own cushion for her own Safe to spend', async () => {
    const viewer = await import('../../shared/viewer.js');
    viewer.setViewer({ person: 'partner', known: true, ownerName: 'Robin', sections: ['today', 'money'] });
    try {
      const mine = {
        '/settings': { partner_name: 'Jordan', split_shared: 'on', cushion: '0', payday: 'auto' },
        '/overview': { accounts: [] },
        '/status': { plaid: { ready: true }, vault: { ready: true }, logins: [] },
        '/categories': { items: [] },
      };
      money.get.mockImplementation((path) => Promise.resolve(mine[path] ?? {}));
      money.patch.mockResolvedValue({ ...mine['/settings'], cushion: '250' });
      const Settings = (await import('./Settings.jsx')).default;
      render(<MemoryRouter><Settings /></MemoryRouter>);
      expect(await screen.findByRole('heading', { name: 'Safe to spend' })).toBeTruthy();
      expect(screen.getByText(/the checking on the banks you connected/)).toBeTruthy();
      const box = screen.getByLabelText('Cushion kept back');
      fireEvent.change(box, { target: { value: '250' } });
      fireEvent.blur(box);
      await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/settings', { cushion: '250' }));
    } finally {
      viewer.setViewer({ person: 'owner', known: true, ownerName: 'Robin', sections: ['today', 'money', 'career'] });
    }
  });
});

describe('Settings, connecting another bank', () => {
  const SET = {
    '/settings': { cushion: '500', payday: 'auto', face_id: 'off' },
    '/overview': { accounts: [] },
    '/status': { plaid: { ready: true }, vault: { ready: true }, logins: [{ id: 1, institution_name: 'Amex', status: 'ok' }] },
    '/categories': { items: [] },
    '/heads-up': { items: [] },
    '/private-shops': { locked: true, count: 0, items: [] },
  };

  it('offers a bank and Robinhood once the first one is in, through the same window', async () => {
    // 2026-11-05: "I don't see a connect button" after the first bank.
    const link = await import('./plaidLink.js');
    const open = vi.spyOn(link, 'openLink').mockResolvedValue(true);
    const Settings = (await import('./Settings.jsx')).default;
    money.get.mockImplementation((path) => Promise.resolve(SET[path]));
    render(<MemoryRouter><Settings /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Connect a bank or card' }));
    expect(await screen.findByText(/Connected. The first two years/)).toBeTruthy();
    expect(open).toHaveBeenCalledWith(expect.objectContaining({ kind: 'bank' }));
    fireEvent.click(screen.getByRole('button', { name: 'Connect a brokerage' }));
    await waitFor(() => expect(open).toHaveBeenCalledWith(expect.objectContaining({ kind: 'investments' })));
    open.mockRestore();
  });

  it('is busy from the tap, so a second tap opens nothing, and a failure always says so', async () => {
    const link = await import('./plaidLink.js');
    let finish;
    const open = vi.spyOn(link, 'openLink').mockImplementation(() => new Promise((resolve, reject) => { finish = { resolve, reject }; }));
    const Settings = (await import('./Settings.jsx')).default;
    money.get.mockImplementation((path) => Promise.resolve(SET[path]));
    render(<MemoryRouter><Settings /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Connect a bank or card' }));
    expect(screen.getByRole('button', { name: 'Opening…' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Connect a brokerage' })).toBeDisabled();
    expect(open).toHaveBeenCalledTimes(1);
    finish.reject(new Error(''));
    expect(await screen.findByText('Could not connect. Try again.')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Connect a bank or card' })).toBeEnabled();
    open.mockRestore();
  });

  it('closing the window says nothing, and the buttons wait for the server', async () => {
    const link = await import('./plaidLink.js');
    const open = vi.spyOn(link, 'openLink').mockResolvedValue(false);
    const Settings = (await import('./Settings.jsx')).default;
    money.get.mockImplementation((path) => Promise.resolve(SET[path]));
    const { unmount } = render(<MemoryRouter><Settings /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Connect a bank or card' }));
    await waitFor(() => expect(open).toHaveBeenCalled());
    expect(screen.queryByRole('status')).toBeNull();
    expect(screen.queryByRole('alert')).toBeNull();
    unmount();
    money.get.mockImplementation((path) => Promise.resolve(path === '/status' ? { ...SET['/status'], vault: { ready: false } } : SET[path]));
    render(<MemoryRouter><Settings /></MemoryRouter>);
    expect(await screen.findByRole('button', { name: 'Connect a brokerage' })).toBeDisabled();
    expect(screen.getByText(/MONEY_TOKEN_KEY isn't set/)).toBeTruthy();
    open.mockRestore();
  });
});

describe('Choose accounts (#24, Schwab)', () => {
  const SET = {
    '/settings': { cushion: '500', payday: 'auto', face_id: 'off' },
    '/overview': { accounts: [] },
    '/status': { plaid: { ready: true }, vault: { ready: true }, logins: [
      { id: 4, institution_name: 'Charles Schwab', source: 'plaid', kind: 'bank', status: 'ok' },
      { id: 3, institution_name: 'Coinbase', source: 'coinbase', status: 'ok' }] },
    '/categories': { items: [] },
    '/heads-up': { items: [] },
    '/private-shops': { locked: true, count: 0, items: [] },
  };

  it('is offered on a Plaid connection that is fine, never on Coinbase, and reports the import', async () => {
    const link = await import('./plaidLink.js');
    const open = vi.spyOn(link, 'openLink').mockImplementation(async ({ onDone }) => { await onDone(); return true; });
    money.post.mockResolvedValue({ ok: true, added: 1 });
    const Settings = (await import('./Settings.jsx')).default;
    money.get.mockImplementation((path) => Promise.resolve(SET[path]));
    render(<MemoryRouter><Settings /></MemoryRouter>);
    const buttons = await screen.findAllByRole('button', { name: 'Choose accounts' });
    expect(buttons).toHaveLength(1);
    fireEvent.click(buttons[0]);
    expect(await screen.findByText('Accounts updated')).toBeTruthy();
    expect(open.mock.calls[0][0]).toMatchObject({ loginId: 4, chooseAccounts: true });
    expect(money.post).toHaveBeenCalledWith('/logins/4/reconnected', { choose_accounts: true });
    open.mockRestore();
  });

  it('closing the window says nothing', async () => {
    const link = await import('./plaidLink.js');
    const open = vi.spyOn(link, 'openLink').mockResolvedValue(false);
    const Settings = (await import('./Settings.jsx')).default;
    money.get.mockImplementation((path) => Promise.resolve(SET[path]));
    render(<MemoryRouter><Settings /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Choose accounts' }));
    await waitFor(() => expect(open).toHaveBeenCalled());
    expect(screen.queryByText('Accounts updated')).toBeNull();
    expect(screen.queryByRole('alert')).toBeNull();
    open.mockRestore();
  });

  it('asks the server for account selection, and exchanges no token after update mode', async () => {
    const { openLink } = await import('./plaidLink.js');
    let options;
    globalThis.Plaid = { create: (o) => { options = o; return { open: () => o.onSuccess('public-x', { accounts: [] }), destroy: () => {} }; } };
    money.post.mockResolvedValue({ link_token: 'link-sandbox' });
    const onDone = vi.fn();
    expect(await openLink({ loginId: 4, chooseAccounts: true, onDone })).toBe(true);
    expect(money.post).toHaveBeenCalledWith('/link/token', { login_id: 4, choose_accounts: true });
    expect(money.post).not.toHaveBeenCalledWith('/link/exchange', expect.anything());
    expect(options.token).toBe('link-sandbox');
    expect(onDone).toHaveBeenCalled();
    delete globalThis.Plaid;
  });
});

describe('Overview, arranged', () => {
  const OVERVIEW = {
    today: '2026-11-02',
    safe: {
      safe: 412, checking_total: 2100, per_day: 41, payday: { date: '2026-11-12' }, short: 0,
      low: { date: '2026-11-11', balance: 900 }, leaving_total: 1200, cushion: 488, leaving: [], checking: [],
      days: [],
    },
    coming: [], month: { total: 900, usual: 1000, categories: [] }, new: 0,
    net_worth: { total: 5000 }, accounts: [],
  };

  it('draws the cards in your order, without the ones you hid', async () => {
    const { resetArrangements } = await import('../../shared/arrange.js');
    resetArrangements();
    localStorage.setItem('superapp.arrange.v1', JSON.stringify({
      'money:overview': { order: ['month', 'safe', 'coming', 'review', 'cards', 'holdings', 'accounts'], hidden: ['coming'] },
    }));
    money.get.mockImplementation((path) => Promise.resolve(path === '/overview' ? OVERVIEW : ANSWERS[path] ?? { items: [] }));
    const { default: Overview } = await import('./Overview.jsx');
    render(<MemoryRouter><Overview status={{ logins: [] }} /></MemoryRouter>);
    const month = await screen.findByRole('heading', { name: 'This month so far' });
    const safe = screen.getByText(/Safe to spend until payday/);
    expect(month.compareDocumentPosition(safe) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.queryByRole('heading', { name: 'Coming up' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Arrange · 1 hidden' })).toBeTruthy();
    resetArrangements();
  });
});

describe('the Cards card', () => {
  // 2026-11-05: one long run of dim text; the balance fell to its own line.
  const CARD = (over) => ({ id: 'plat', name: 'Platinum Card®', mask: '1007', balance: 9870.28, limit: null, used: null,
    statement: { issued: '2026-10-16', balance: 5564.09, due: '2026-11-11' }, paid_since_statement: 0,
    left_to_pay: 5564.09, spent_since_statement: 4304, paid_in_full_streak: 0, ...over });

  it('says where each statement stands first, in words', async () => {
    const { cardDue } = await import('./lib.js');
    const today = '2026-11-05';
    expect(cardDue(CARD(), today)).toMatchObject({ tone: 'soon', amount: 5564.09, days: 6 });
    expect(cardDue(CARD({ statement: { balance: 5564.09, due: '2026-11-30' } }), today).tone).toBe('due');
    expect(cardDue(CARD({ statement: { balance: 5564.09, due: '2026-11-02' } }), today).tone).toBe('late');
    expect(cardDue(CARD({ left_to_pay: 0, paid_since_statement: 5564.09 }), today).tone).toBe('paid');
    expect(cardDue(CARD({ statement: { balance: 0, due: '2026-11-04' }, left_to_pay: 0 }), today).tone).toBe('zero');
    expect(cardDue(CARD({ statement: null, left_to_pay: null }), today).tone).toBe('none');
  });

  it('draws the balance beside the name, the amount due bold, and paid as paid', async () => {
    const { default: Overview } = await import('./Overview.jsx');
    const { resetArrangements } = await import('../../shared/arrange.js');
    resetArrangements();
    money.get.mockImplementation((path) => Promise.resolve(path === '/cards'
      ? { items: [CARD(), CARD({ id: 'qs', name: 'Quicksilver', mask: '0525', balance: 0,
        statement: { balance: 0, due: '2026-11-04' }, left_to_pay: 0, spent_since_statement: 0 })] }
      : path === '/overview' ? {
        today: '2026-11-05', coming: [], month: { total: 0, usual: null, categories: [] }, new: 0,
        net_worth: { total: 0 }, accounts: [], settings: {},
        safe: { safe: 0, checking_total: 0, per_day: 0, payday: { date: '2026-11-13' }, short: 0,
          low: { date: '2026-11-05', balance: 0 }, leaving_total: 0, cushion: 0, leaving: [], checking: [], days: [] } }
        : null));
    render(<MemoryRouter><Overview status={{ logins: [] }} /></MemoryRouter>);
    await screen.findByText('Nothing due');
    const due = document.querySelector('.money-cardrow-due.is-soon');
    expect(due.textContent).toBe('$5,564.09 due Wed Nov 11 · in 6 days');
    expect(within(due).getByText('$5,564.09').tagName).toBe('STRONG');
    expect(screen.getByText('$9,870.28').className).toBe('money-cardrow-balance');
    expect(screen.getByText('Nothing due').closest('p').className).toContain('is-zero');
    expect(screen.getByText('$4,304 spent since the statement')).toBeTruthy();
  });
});

describe('chart month labels', () => {
  it('are three letters (2026-11-05)', async () => {
    const { monthShort } = await import('./lib.js');
    expect(['2025-12', '2026-05', '2026-09'].map(monthShort)).toEqual(['Dec', 'May', 'Sep']);
    expect(monthShort('')).toBe('');
  });
});

describe('Settings, connecting Coinbase', () => {
  const SET = {
    '/settings': { cushion: '500', payday: 'auto', face_id: 'off' },
    '/overview': { accounts: [] },
    '/status': { plaid: { ready: false }, vault: { ready: true }, logins: [] },
    '/categories': { items: [] },
    '/heads-up': { items: [] },
    '/private-shops': { locked: true, count: 0, items: [] },
  };
  const NAME = 'organizations/org-1/apiKeys/key-1';
  const PEM = '-----BEGIN EC PRIVATE KEY-----\nMHc\n-----END EC PRIVATE KEY-----';

  const open = async (status = SET['/status']) => {
    const Settings = (await import('./Settings.jsx')).default;
    money.get.mockImplementation((path) => Promise.resolve(path === '/status' ? status : SET[path]));
    render(<MemoryRouter><Settings /></MemoryRouter>);
  };
  const fill = () => {
    fireEvent.change(screen.getByLabelText('Key name'), { target: { value: NAME } });
    fireEvent.change(screen.getByLabelText('Private key'), { target: { value: PEM } });
  };

  it('works without Plaid, says which boxes to tick, and sends the key once, unremembered', async () => {
    money.post.mockResolvedValue({ ok: true, login_id: 3 });
    await open();
    fireEvent.click(await screen.findByRole('button', { name: 'Connect Coinbase' }));
    const form = screen.getByRole('form', { name: 'Connect Coinbase' });
    expect(within(form).getByRole('link', { name: 'Coinbase’s developer portal' }).getAttribute('href'))
      .toBe('https://portal.cdp.coinbase.com/api-keys/secret');
    expect(form.textContent).toMatch(/View.*only/);
    expect(form.textContent).toMatch(/ECDSA/);
    expect(screen.getByLabelText('Private key').getAttribute('autocomplete')).toBe('off');
    expect(within(form).getByRole('button', { name: 'Connect' })).toBeDisabled();
    fill();
    fireEvent.click(within(form).getByRole('button', { name: 'Connect' }));
    expect(await screen.findByText(/Coinbase connected/)).toBeTruthy();
    expect(money.post).toHaveBeenCalledWith('/coinbase', { name: NAME, private_key: PEM }, { keep: false });
    expect(screen.queryByLabelText('Private key')).toBeNull();
  });

  it('a refused key keeps the form open and says why', async () => {
    money.post.mockRejectedValue(new Error('This key can trade, so Money won’t use it.'));
    await open();
    fireEvent.click(await screen.findByRole('button', { name: 'Connect Coinbase' }));
    fill();
    fireEvent.click(screen.getByRole('button', { name: 'Connect' }));
    expect((await screen.findByRole('alert')).textContent).toMatch(/can trade/);
    expect(screen.getByLabelText('Private key').value).toBe(PEM);
  });

  it('a Coinbase key that stopped working asks for a new key, never a Plaid sign-in', async () => {
    const link = await import('./plaidLink.js');
    const plaidOpen = vi.spyOn(link, 'openLink');
    await open({ ...SET['/status'], logins: [{ id: 3, institution_name: 'Coinbase', source: 'coinbase', status: 'reconnect', status_detail: 'Coinbase didn’t accept the key' }] });
    expect(screen.queryByRole('button', { name: 'Sign in again' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Connect Coinbase' })).toBeNull();
    fireEvent.click(await screen.findByRole('button', { name: 'Paste a new key' }));
    expect(screen.getByRole('form', { name: 'Paste a new Coinbase key' })).toBeTruthy();
    expect(plaidOpen).not.toHaveBeenCalled();
    plaidOpen.mockRestore();
  });

  it('a Coinbase outage asks for nothing, and only Plaid missing says so plainly', async () => {
    await open({ ...SET['/status'], logins: [{ id: 3, institution_name: 'Coinbase', source: 'coinbase', status: 'error', status_detail: 'Coinbase answered 503' }] });
    expect(await screen.findByText('Coinbase answered 503')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Paste a new key' })).toBeNull();
    expect(screen.getByText(/Plaid's keys aren't set on the server.*Coinbase can/)).toBeTruthy();
  });
});

describe('a holding’s line', () => {
  it('counts a coin in its own unit and a stock in shares', async () => {
    const { holdingLine } = await import('./lib.js');
    expect(holdingLine({ name: 'Bitcoin', ticker: 'BTC', type: 'cryptocurrency', quantity: 0.051234567, account_name: 'Coinbase' }))
      .toBe('Bitcoin · 0.05123 BTC · Coinbase');
    expect(holdingLine({ name: 'Ethereum', ticker: 'ETH', type: 'cryptocurrency', quantity: 1.5 })).toBe('Ethereum · 1.5 ETH');
    expect(holdingLine({ name: 'Apple', ticker: 'AAPL', type: 'equity', quantity: 1, account_name: 'Robinhood' }))
      .toBe('Apple · 1 share · Robinhood');
    expect(holdingLine({ name: 'US Dollar', ticker: 'USD', type: 'cash', quantity: 120, account_name: 'Coinbase' }))
      .toBe('US Dollar · Coinbase');
  });
});

describe('logos', () => {
  // Roadmap N15 (Nov 7): the shop's logo, stored all along, in place of the letter.
  it('tags a purchase linked to a Date Night, never a private one', async () => {
    money.get.mockImplementation((path) => Promise.resolve(path === '/activity'
      ? { items: [TX({ id: 'a', date_night: 1 }), TX({ id: 'b', name: 'A present', private: true, private_label: 'A present', date_night: 1 })], next: null }
      : ANSWERS[path]));
    render(<MemoryRouter><Activity /></MemoryRouter>);
    await screen.findAllByText('Sweetgreen');
    expect(screen.getAllByText(/· Date Night/)).toHaveLength(1);
  });

  it('draws a shop’s logo, falls back to its letter, and never shows one for a private purchase', async () => {
    money.get.mockImplementation((path) => Promise.resolve(path === '/activity'
      ? { items: [TX({ id: 'a', logo_url: 'https://logo.example/sweetgreen.png' }), TX({ id: 'b', name: 'Corner Bistro', logo_url: 'https://logo.example/x.png' }),
        TX({ id: 'c', private: true, private_label: 'A present', name: 'A present', logo_url: null })], next: null }
      : ANSWERS[path]));
    const { container } = render(<MemoryRouter><Activity /></MemoryRouter>);
    await screen.findAllByText('Sweetgreen');
    const logos = [...container.querySelectorAll('.money-tx-logo img')];
    expect(logos.map((i) => i.getAttribute('src'))).toEqual(['https://logo.example/sweetgreen.png', 'https://logo.example/x.png']);
    expect(logos[0].getAttribute('referrerpolicy')).toBe('no-referrer');
    fireEvent.error(logos[1]);
    await waitFor(() => expect(container.querySelectorAll('.money-tx-logo img')).toHaveLength(1));
    expect(container.querySelector('button[data-tx="b"] .money-tx-logo').textContent).toBe('C');
  });
});
