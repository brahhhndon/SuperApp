/**
 * Whose each account is (2026-11-06: "I would also like to be able
 * to apply an account to myself, the partner, or both. So that bank accounts and
 * cards can show who they belong to"). Settings sets it; Overview, Cards,
 * Activity and the purchase sheet say it in words; Activity filters by it.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetArrangements } from '../../shared/arrange.js';
import Activity from './Activity.jsx';
import Overview from './Overview.jsx';
import { described, fromSearch, request, toSearch } from './activityFilters.js';
import { accountLine, ownerLabel, setPartnerName, txMeta } from './lib.js';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const ACCOUNTS = [
  { id: 'chk', name: 'Everyday checking', mask: '4821', role: 'checking', owner: 'me', joint: 0, hidden: 0, current: 6200, institution_name: 'Coastal' },
  { id: 'joint', name: 'House checking', mask: '0009', role: 'checking', owner: 'both', joint: 1, hidden: 0, current: 3100, institution_name: 'Capital One' },
  { id: 'kchk', name: 'Ally checking', mask: '0042', role: 'checking', owner: 'partner', joint: 1, hidden: 0, current: 8000, institution_name: 'Ally' },
  { id: 'kcard', name: 'Ally card', mask: '7788', role: 'card', owner: 'partner', joint: 1, hidden: 0, current: 300, institution_name: 'Ally' },
];

// The partner's name as Settings would have it (lib.setPartnerName, from /status).
beforeEach(() => { vi.clearAllMocks(); resetArrangements(); setPartnerName('Sam'); });
afterEach(() => setPartnerName());

describe('the words', () => {
  it('labels only what is not the owner’s alone', () => {
    expect(ownerLabel('me')).toBe('');
    expect(ownerLabel(undefined)).toBe('');
    expect(ownerLabel('partner')).toBe('Sam’s');
    expect(ownerLabel('both')).toBe('Joint');
    expect(accountLine('Ally card', '7788', 'partner')).toBe('Ally card ••7788 · Sam’s');
    expect(accountLine('Gold', '', 'me')).toBe('Gold');
  });

  it('says “Partner” until a name is set, and takes the name /status carries', () => {
    setPartnerName();
    expect(ownerLabel('partner')).toBe('Partner’s');
    setPartnerName('  Alex   Kim ');
    expect(ownerLabel('partner')).toBe('Alex Kim’s');
    setPartnerName('   ');
    expect(ownerLabel('partner')).toBe('Partner’s');
  });

  it('puts whose on a purchase’s line, which the sheet shares', () => {
    const tx = { kind: 'spend', category_name: 'Shopping', account_name: 'Ally card', account_mask: '7788', pending: 1 };
    expect(txMeta({ ...tx, account_owner: 'partner' })).toBe('Shopping · Ally card ••7788 · Sam’s · pending');
    expect(txMeta({ ...tx, account_owner: 'both' })).toBe('Shopping · Ally card ••7788 · Joint · pending');
    expect(txMeta({ ...tx, account_owner: 'me' })).toBe('Shopping · Ally card ••7788 · pending');
  });
});

describe('Settings › Accounts', () => {
  const SET = {
    '/settings': { cushion: '500', payday: 'auto', face_id: 'off', claude_joint: 'off' },
    '/overview': { accounts: ACCOUNTS },
    '/status': { plaid: { ready: true }, vault: { ready: true }, logins: [{ id: 1, institution_name: 'Ally', status: 'ok' }] },
    '/categories': { items: [] },
    '/heads-up': { items: [] },
    '/private-shops': { locked: true, count: 0, items: [] },
  };

  it('is a three-way choice per account, pressed where it stands, replacing the joint switch', async () => {
    const Settings = (await import('./Settings.jsx')).default;
    money.get.mockImplementation((path) => Promise.resolve(SET[path]));
    money.patch.mockResolvedValue({});
    render(<MemoryRouter><Settings /></MemoryRouter>);
    // Settings loads eight reads at once: under a full parallel run it can take
    // past findBy's 1s (seen once in check-all, Nov 6).
    const mine = await screen.findByRole('group', { name: 'Whose Everyday checking is' }, { timeout: 5000 });
    expect(within(mine).getAllByRole('button').map((b) => [b.textContent, b.getAttribute('aria-pressed')]))
      .toEqual([['Me', 'true'], ['Sam', 'false'], ['Both', 'false']]);
    // Each account draws as its own row; the next may not be there yet.
    expect(within(await screen.findByRole('group', { name: 'Whose Ally checking is' }, { timeout: 5000 }))
      .getByRole('button', { name: 'Sam' }).getAttribute('aria-pressed')).toBe('true');
    expect(screen.queryByRole('switch', { name: 'Joint' })).toBeNull();
    // Words, not color alone: the row says whose under its name.
    expect(screen.getAllByText('Ally · Sam’s', { selector: '.money-row-sub' })).toHaveLength(2);
    expect(screen.getByText(/Needs you names the account, not the shop/)).toBeTruthy();

    // Settings draws in parts and can redraw a row between finding it and the
    // tap; tap the row as it is now until the save goes (pre-push, Nov 7).
    await waitFor(() => {
      if (!money.patch.mock.calls.length) {
        fireEvent.click(within(screen.getByRole('group', { name: 'Whose Everyday checking is' }))
          .getByRole('button', { name: 'Sam' }));
      }
      expect(money.patch).toHaveBeenCalledWith('/accounts/chk', { owner: 'partner' });
    }, { timeout: 5000 });
    expect(await screen.findByText('Everyday checking: Sam’s', {}, { timeout: 5000 })).toBeTruthy();
  });

  it('sets the partner’s name, and writes it from then on', async () => {
    const Settings = (await import('./Settings.jsx')).default;
    let settings = { ...SET['/settings'], partner_name: 'Sam' };
    money.get.mockImplementation((path) => Promise.resolve(path === '/settings' ? settings : SET[path]));
    money.patch.mockImplementation((path, body) => {
      if (path === '/settings') settings = { ...settings, ...body };
      return Promise.resolve(settings);
    });
    render(<MemoryRouter><Settings /></MemoryRouter>);
    const field = await screen.findByRole('textbox', { name: /^Partner’s name/ });
    expect(field.value).toBe('Sam');
    fireEvent.change(field, { target: { value: ' Alex ' } });
    fireEvent.blur(field);
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/settings', { partner_name: 'Alex' }));
    expect(await screen.findByText('Written as Alex')).toBeTruthy();
    expect(ownerLabel('partner')).toBe('Alex’s');
    expect(await screen.findByText(/Alex’s own accounts are never sent to Claude/)).toBeTruthy();
  });

  it('has a switch, off at first, that lets Claude see joint accounts and never Sam’s', async () => {
    const Settings = (await import('./Settings.jsx')).default;
    let settings = SET['/settings'];
    money.get.mockImplementation((path) => Promise.resolve(path === '/settings' ? settings : SET[path]));
    money.patch.mockImplementation((path, body) => {
      if (path === '/settings') settings = { ...settings, ...body };
      return Promise.resolve(settings);
    });
    render(<MemoryRouter><Settings /></MemoryRouter>);
    const toggle = await screen.findByRole('switch', { name: 'Let Claude see joint accounts' }, { timeout: 5000 });
    expect(toggle.checked).toBe(false);
    expect(screen.getByText(/Sam’s own accounts are never sent to Claude/)).toBeTruthy();
    fireEvent.click(toggle);
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/settings', { claude_joint: 'on' }));
    expect(await screen.findByText('Claude can see joint accounts')).toBeTruthy();
    await waitFor(() => expect(screen.getByRole('switch', { name: 'Let Claude see joint accounts' }).checked).toBe(true));
    fireEvent.click(screen.getByRole('switch', { name: 'Let Claude see joint accounts' }));
    await waitFor(() => expect(money.patch).toHaveBeenLastCalledWith('/settings', { claude_joint: 'off' }));
    expect(await screen.findByText('Joint accounts are kept from Claude')).toBeTruthy();
  });

  it('asks nothing when the pressed choice is pressed again', async () => {
    const Settings = (await import('./Settings.jsx')).default;
    money.get.mockImplementation((path) => Promise.resolve(SET[path]));
    render(<MemoryRouter><Settings /></MemoryRouter>);
    fireEvent.click(within(await screen.findByRole('group', { name: 'Whose House checking is' }))
      .getByRole('button', { name: 'Both' }));
    expect(money.patch).not.toHaveBeenCalled();
  });

  it('warns that Sam’s own card shows her a heads-up’s charge', async () => {
    const Settings = (await import('./Settings.jsx')).default;
    money.get.mockImplementation((path) => Promise.resolve(SET[path]));
    render(<MemoryRouter><Settings /></MemoryRouter>);
    const on = await screen.findByLabelText('On');
    expect(within(on).getByRole('option', { name: 'Ally card ••7788 · Sam’s' })).toBeTruthy();
    fireEvent.change(on, { target: { value: 'kcard' } });
    expect(screen.getByText(/That is Sam’s account: its own app shows her the charge/)).toBeTruthy();
    fireEvent.change(on, { target: { value: 'chk' } });
    expect(screen.queryByText(/its own app shows/)).toBeNull();
  });
});

describe('Overview', () => {
  const SAFE = {
    safe: 412, checking_total: 9300, per_day: 41, payday: { date: '2026-11-12' }, short: 0,
    low: { date: '2026-11-11', balance: 900 }, leaving_total: 0, cushion: 500, leaving: [], checking: [], days: [],
  };
  const OVERVIEW = {
    today: '2026-11-06', safe: SAFE, coming: [], new: 0, settings: {},
    month: { total: 0, usual: 0, categories: [] }, pace: null,
    net_worth: { total: 17000, by_owner: { me: 6200, both: 3100, partner: 7700 }, history: [] },
    accounts: ACCOUNTS,
  };
  const CARDS = [
    { id: 'amex', name: 'Gold', mask: '1004', owner: 'me', balance: 900, statement: { issued: '2026-10-16', balance: 500, due: '2026-11-09' },
      paid_since_statement: 0, left_to_pay: 500, spent_since_statement: 400, paid_in_full_streak: 0 },
    { id: 'kcard', name: 'Ally card', mask: '7788', owner: 'partner', balance: 300, statement: { issued: '2026-10-16', balance: 300, due: '2026-11-08' },
      paid_since_statement: 0, left_to_pay: 300, spent_since_statement: 0, paid_in_full_streak: 0 },
  ];
  const show = () => {
    money.get.mockImplementation((path) => Promise.resolve(
      path === '/overview' ? OVERVIEW : path === '/cards' ? { items: CARDS } : path === '/holdings' ? null : {}));
    return render(<MemoryRouter><Overview status={{ logins: [] }} /></MemoryRouter>);
  };

  beforeEach(() => {
    window.matchMedia = (q) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {} });
  });
  afterEach(() => { delete window.matchMedia; });

  it('says whose on each net worth row that isn’t the owner’s, and splits the total', async () => {
    show();
    const nw = (await screen.findByRole('heading', { name: 'Net worth' })).closest('section');
    expect(within(nw).getByText('Yours $6,200 · Joint $3,100 · Sam’s $7,700')).toBeTruthy();
    const row = (name) => within(nw).getByText(name).closest('li').querySelector('.money-row-sub').textContent;
    expect(row('Everyday checking')).toBe('Coastal ••4821');
    expect(row('House checking')).toBe('Capital One ••0009 · Joint');
    expect(row('Ally checking')).toBe('Ally ••0042 · Sam’s');
    expect(row('Ally card')).toBe('Ally ••7788 · owed · Sam’s');
  });

  it('labels Sam’s card in Cards, and Needs you doesn’t name it', async () => {
    show();
    const cards = (await screen.findByRole('heading', { name: 'Cards' })).closest('section');
    expect(within(cards).getByText(/· Sam’s/).closest('.money-row-name').textContent).toBe('Ally card ••7788 · Sam’s');
    expect(within(cards).getByText('Gold').closest('.money-row-name').textContent).toBe('Gold ••1004');
    // Needs you is the server's list now (signals.card_due counts his and
    // joint cards only: test_alert_actions covers the partner's).
    const needs = screen.getByRole('heading', { name: 'Needs you' }).closest('section');
    expect(within(needs).queryByText(/Ally card/)).toBeNull();
  });

  it('draws no split while every account is the owner’s', async () => {
    money.get.mockImplementation((path) => Promise.resolve(
      path === '/overview' ? { ...OVERVIEW, accounts: [ACCOUNTS[0]] } : path === '/cards' ? { items: [] } : null));
    render(<MemoryRouter><Overview status={{ logins: [] }} /></MemoryRouter>);
    const nw = (await screen.findByRole('heading', { name: 'Net worth' })).closest('section');
    expect(within(nw).queryByText(/^Yours /)).toBeNull();
  });
});

describe('Activity’s Whose filter', () => {
  const PAGE = (items, summary) => ({ items, next: null, sort: 'newest', summary });
  const Where = () => { const l = useLocation(); return <output data-testid="where">{l.search}{l.hash}</output>; };
  const TX = { id: 't1', date: '2026-10-21', amount: 75, name: 'Boutique', kind: 'spend', category_name: 'Shopping',
    guess: 0, account_name: 'Ally checking', account_mask: '0042', account_owner: 'partner', private: false, pending: 0, looked_at: '2026-10-22' };
  const answer = (accounts = ACCOUNTS) => money.get.mockImplementation((path, opts) => Promise.resolve(
    path === '/activity' ? PAGE([TX], { count: opts?.params?.owner === 'partner' ? 6 : 7, spent: 75, income: 0 })
      : path === '/overview' ? { accounts } : path === '/categories' ? { items: [] } : path === '/review' ? { need_you: [], sorted: [] } : {}));

  it('lives in the address, goes to the server as owner, and its chip clears it', async () => {
    answer();
    render(<MemoryRouter initialEntries={['/money']}><Activity /><Where /></MemoryRouter>);
    expect(await screen.findByText('Shopping · Ally checking ••0042 · Sam’s')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /^(More filters|Filters)/ }));
    const whose = await screen.findByRole('combobox', { name: 'Whose' });
    expect(within(whose).getAllByRole('option').map((o) => o.textContent))
      .toEqual(['Anyone’s accounts', 'My accounts', 'Sam’s accounts', 'Joint accounts']);
    fireEvent.change(whose, { target: { value: 'partner' } });
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('?whose=partner#activity'));
    await waitFor(() => expect(money.get.mock.calls.filter(([p]) => p === '/activity').at(-1)[1].params)
      .toEqual({ owner: 'partner', sort: 'newest' }));
    // The count is the server's, over the same filtered set as the list.
    expect(await screen.findByText('6 purchases')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Remove Sam’s accounts' }));
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('#activity'));
  });

  it('arrives filtered from an address with more filters open', async () => {
    answer();
    render(<MemoryRouter initialEntries={['/money?whose=both#activity']}><Activity /><Where /></MemoryRouter>);
    expect(await screen.findByRole('button', { name: 'Remove Joint accounts' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Fewer filters' }).getAttribute('aria-expanded')).toBe('true');
  });

  it('is not offered while every account is the owner’s', async () => {
    answer([ACCOUNTS[0]]);
    render(<MemoryRouter initialEntries={['/money']}><Activity /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: /^(More filters|Filters)/ }));
    expect(await screen.findByRole('combobox', { name: 'Account' })).toBeTruthy();
    expect(screen.queryByRole('combobox', { name: 'Whose' })).toBeNull();
  });

  it('drops an owner the address made up, and keeps a steady order', () => {
    expect(fromSearch('?whose=roommate').whose).toBe('');
    const f = fromSearch('?account=kchk&whose=partner&show=spending');
    expect(toSearch(f)).toBe('?show=spending&whose=partner&account=kchk');
    expect(request(f, '', new Date(2026, 10, 6))).toEqual({ kind: 'spend,refund', owner: 'partner', account: 'kchk', sort: 'newest' });
    expect(described(f, { accounts: ACCOUNTS }).map((c) => c.label))
      .toEqual(['Spending', 'Sam’s accounts', 'Ally checking ••0042 · Sam’s']);
  });
});
