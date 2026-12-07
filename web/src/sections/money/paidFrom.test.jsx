/**
 * Which account pays each card (2026-11-10: "note which bank account
 * different cards get paid out of"): a "Paid from" row on the card's sheet,
 * the guess from where its payments came from, the card row and the paying
 * account saying so.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetArrangements } from '../../shared/arrange.js';
import { setViewer } from '../../shared/viewer.js';
import Overview from './Overview.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const SAFE = {
  safe: 412, checking_total: 2100, per_day: 41, payday: { date: '2026-11-12' }, short: 0,
  low: { date: '2026-11-11', balance: 900 }, leaving_total: 1200, cushion: 488, leaving: [], checking: [], days: [],
};
const ACCOUNTS = [
  { id: 'coastal', name: 'Checking', role: 'checking', current: 6200, institution_name: 'Example Credit Union', mask: '4821', hidden: 0 },
  { id: 'schwab', name: 'Schwab Checking', role: 'checking', current: 900, institution_name: 'Charles Schwab', mask: '77', hidden: 0 },
  { id: 'amex', name: 'Gold', role: 'card', current: 1642, institution_name: 'American Express', mask: '1004', hidden: 0 },
];
const OVERVIEW = {
  today: '2026-11-06', safe: SAFE, coming: [], new: 0, settings: {},
  month: { total: 429, usual: 209, categories: [] },
  pace: { days: 30, today: 3, spent: [10, 10, 40], usual: [5, 10, 15, ...Array(27).fill(20)] },
  net_worth: { total: 34818, history: [{ day: '2026-10-01', total: 33000 }, { day: '2026-11-05', total: 34818 }] },
  accounts: ACCOUNTS,
};
const CARD = (over = {}) => ({
  id: 'amex', name: 'Gold', mask: '1004', balance: 1642, statement: { issued: '2026-10-16', balance: 500, due: '2026-11-09' },
  paid_since_statement: 0, left_to_pay: 500, spent_since_statement: 400, paid_in_full_streak: 0,
  paid_from: null, paid_from_name: '', paid_from_suggestion: null, ...over,
});

let card;
beforeEach(() => {
  vi.clearAllMocks();
  resetArrangements();
  card = CARD();
  window.matchMedia = (q) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {} });
  money.get.mockImplementation((path) => Promise.resolve(
    path === '/overview' ? OVERVIEW : path === '/cards' ? { items: [card] } : path === '/holdings' ? null : {}));
  money.patch.mockImplementation(() => Promise.resolve({}));
});

// Overview is the largest screen in Money: under a loaded machine (the pre-commit hook runs every
// suite at once) its first render can take longer than findBy's one second, so these wait longer.
const SLOW = { timeout: 8000 };
const openCard = async () => {
  render(<MemoryRouter><Overview status={{ logins: [] }} /></MemoryRouter>);
  fireEvent.click(await screen.findByRole('button', { name: /^Gold ending 1004: \$1,642\.00, open the card/ }, SLOW));
  return screen.findByRole('dialog', { name: 'Gold ••1004' }, SLOW);
};

// Each test renders the whole Overview and opens a sheet: about 1s alone, past 5s while the Python
// suites run beside it in a hook. The longer limit keeps a slow machine from reading as a bug.
describe('a card’s Paid from', { timeout: 20000 }, () => {
  it('says which share in Who paid the card counts under, once an account pays it', async () => {
    card = CARD({ paid_from: { id: 'coastal', name: 'Checking', mask: '4821', owner: 'me', institution_name: 'Example Credit Union' } });
    const sheet = await openCard();
    // Found, not got: the line renders after the account list loads, which under a loaded machine is a tick later.
    expect(await within(sheet).findByText(/In Who paid, this card’s purchases count under My accounts\./)).toBeTruthy();
  });

  it('says nothing of Who paid while no account is noted', async () => {
    const sheet = await openCard();
    expect(within(sheet).queryByText(/In Who paid/)).toBeNull();
  });

  it('says Not noted, and choosing an account saves it and then says which', async () => {
    const sheet = await openCard();
    fireEvent.click(within(sheet).getByRole('button', { name: /^Paid from, Not noted/ }));
    // Only the accounts that can pay it: no cards, not the card itself.
    const select = within(sheet).getByLabelText('Paid from');
    expect([...select.options].map((o) => o.text)).toEqual(
      ['Not noted', 'Example Credit Union · Checking ••4821', 'Charles Schwab · Schwab Checking ••77', 'A bank that isn’t connected…']);
    card = CARD({ paid_from: { id: 'coastal', name: 'Checking', mask: '4821', institution_name: 'Example Credit Union' } });
    fireEvent.change(select, { target: { value: 'coastal' } });
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/accounts/amex', { paid_from: 'coastal' }));
    expect(await within(sheet).findByRole('button', { name: /^Paid from, Example Credit Union · Checking ••4821/ })).toBeTruthy();
  });

  it('a bank that isn’t connected is typed in, and saved by name', async () => {
    const sheet = await openCard();
    fireEvent.click(within(sheet).getByRole('button', { name: /^Paid from/ }));
    fireEvent.change(within(sheet).getByLabelText('Paid from'), { target: { value: '__other' } });
    const save = within(sheet).getByRole('button', { name: 'Save' });
    expect(save.disabled).toBe(true);
    fireEvent.change(within(sheet).getByLabelText('Bank’s name'), { target: { value: 'Navy Federal' } });
    fireEvent.click(save);
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/accounts/amex', { paid_from_name: 'Navy Federal' }));
  });

  it('Not noted takes it off again', async () => {
    card = CARD({ paid_from: { id: 'coastal', name: 'Checking', mask: '4821', institution_name: 'Example Credit Union' } });
    const sheet = await openCard();
    fireEvent.click(within(sheet).getByRole('button', { name: /^Paid from, Example Credit Union/ }));
    fireEvent.change(within(sheet).getByLabelText('Paid from'), { target: { value: '' } });
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/accounts/amex', { paid_from: null, paid_from_name: '' }));
  });

  it('offers where its payments came from, and Use it notes that', async () => {
    card = CARD({ paid_from_suggestion: { id: 'schwab', name: 'Schwab Checking', mask: '77', institution_name: 'Charles Schwab', payments: 3, of: 4 } });
    const sheet = await openCard();
    expect(within(sheet).getByText(/Looks like Charles Schwab · Schwab Checking ••77: 3 of the last 4 payments came from it\./)).toBeTruthy();
    fireEvent.click(within(sheet).getByRole('button', { name: 'Use it' }));
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/accounts/amex', { paid_from: 'schwab' }));
  });

  it('says a refusal in the row and keeps the sheet open', async () => {
    money.patch.mockRejectedValueOnce(new Error('pick the account that pays it, not another card or loan'));
    const sheet = await openCard();
    fireEvent.click(within(sheet).getByRole('button', { name: /^Paid from/ }));
    fireEvent.change(within(sheet).getByLabelText('Paid from'), { target: { value: 'coastal' } });
    expect(await within(sheet).findByText('pick the account that pays it, not another card or loan')).toBeTruthy();
  });
});

describe('where it shows up', { timeout: 20000 }, () => {
  it('the card’s row says where it is paid from', async () => {
    card = CARD({ paid_from: { id: 'coastal', name: 'Checking', mask: '4821', institution_name: 'Example Credit Union' } });
    render(<MemoryRouter><Overview status={{ logins: [] }} /></MemoryRouter>);
    expect(await screen.findByText(/paid from Example Credit Union/)).toBeTruthy();
  });

  it('the paying account lists the cards it pays', async () => {
    card = CARD({ paid_from: { id: 'coastal', name: 'Checking', mask: '4821', institution_name: 'Example Credit Union' } });
    render(<MemoryRouter><Overview status={{ logins: [] }} /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: /^Checking ending 4821: \$6,200, open the account/ }));
    const sheet = await screen.findByRole('dialog', { name: 'Checking ••4821' });
    expect(within(sheet).getByText('Pays')).toBeTruthy();
    expect(within(sheet).getByText('Gold ••1004')).toBeTruthy();
  });
});

// Review, Nov 15: his card's Paid from decides his Safe to spend, so the server refuses it to her; her
// screen offers it only on her own or a joint card, and only her own or joint accounts to choose.
describe('for the partner', { timeout: 20000 }, () => {
  const HER = { person: 'partner', known: true, ownerName: 'Robin', sections: ['today', 'money'] };
  const HIM = { person: 'owner', known: true, ownerName: 'Robin', sections: ['today', 'money', 'career'] };
  afterEach(() => setViewer(HIM));

  it('his card’s Paid from is a line she reads, not a choice', async () => {
    setViewer(HER);
    card = CARD({ owner: 'me', paid_from: { id: 'coastal', name: 'Checking', mask: '4821', owner: 'me', institution_name: 'Example Credit Union' } });
    const sheet = await openCard();
    expect(within(sheet).getByText('Example Credit Union · Checking ••4821')).toBeTruthy();
    expect(within(sheet).queryByRole('button', { name: /^Paid from/ })).toBeNull();
    expect(within(sheet).queryByLabelText('Paid from')).toBeNull();
  });

  it('on a joint card she chooses from her own and joint accounts only', async () => {
    setViewer(HER);
    OVERVIEW.accounts = [...ACCOUNTS, { id: 'hers', name: 'Her checking', role: 'checking', owner: 'partner', current: 50,
      institution_name: 'Capital One', mask: '12', hidden: 0 }];
    card = CARD({ owner: 'both' });
    try {
      const sheet = await openCard();
      fireEvent.click(within(sheet).getByRole('button', { name: /^Paid from, Not noted/ }));
      expect([...within(sheet).getByLabelText('Paid from').options].map((o) => o.text)).toEqual(
        ['Not noted', 'Capital One · Her checking ••12', 'A bank that isn’t connected…']);
    } finally {
      OVERVIEW.accounts = ACCOUNTS;
    }
  });
});
