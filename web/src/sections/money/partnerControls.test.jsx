/**
 * What her screens draw (2026-11-13): no control the server refuses her (server/tests/
 * test_partner_screens.py lists each), and her own note beside his.
 */
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import { setViewer } from '../../shared/viewer.js';
import Activity from './Activity.jsx';
import Goals from './Goals.jsx';
import ShopSheet from './ShopSheet.jsx';
import SubscriptionCheck from './SubscriptionCheck.jsx';
import TransactionSheet from './TransactionSheet.jsx';
import Trips from './Trips.jsx';
import Yearly from './Yearly.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const HER = { person: 'partner', known: true, ownerName: 'Robin', sections: ['today', 'money'] };
const HIM = { person: 'owner', known: true, ownerName: 'Robin', sections: ['today', 'money', 'career'] };
const TX = {
  id: 'c1', date: '2026-11-10', amount: 6.5, name: 'Blue Bottle', merchant_name: 'Blue Bottle', merchant_key: 'e:bb',
  kind: 'spend', category: 'coffee', category_name: 'Coffee', guess: 0, account_name: 'Card', account_mask: '1004',
  private: false, pending: 0, shared: 0, note: 'meeting with Sam', partner_note: 'my oat latte',
};

beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  money.get.mockImplementation((path) => Promise.resolve(path === '/categories' ? { items: [] } : {}));
});
afterEach(() => { cleanup(); setViewer(HIM); });

const sheet = () => render(<MemoryRouter><TransactionSheet tx={TX} onClose={() => {}} onChanged={() => {}}
  onShowShop={() => {}} onOpenShop={() => {}} /></MemoryRouter>);

describe('a purchase’s sheet', () => {
  it('for her: her note to write, his to read, and no rename, privacy or merge', async () => {
    setViewer(HER);
    sheet();
    expect(await screen.findByText('Your note')).toBeTruthy();
    expect(screen.getByText('my oat latte')).toBeTruthy();
    expect(screen.getByText('Robin’s note')).toBeTruthy();
    expect(screen.getByText('meeting with Sam')).toBeTruthy();
    for (const label of ['Name', 'Private', 'Merge with…']) expect(screen.queryByText(label, { selector: '.inset-label, span, button' })).toBeNull();
    // Review Nov 20: guarded only by isPartner() here (the server refuses them too).
    expect(screen.queryByRole('switch', { name: 'Work expense' })).toBeNull();
    expect(money.get.mock.calls.some(([p]) => p === '/labels')).toBe(false);
  });

  it('for him: his own note, hers to read, and every control', async () => {
    sheet();
    expect(await screen.findByText('Your note')).toBeTruthy();
    expect(screen.getByText('meeting with Sam')).toBeTruthy();
    expect(screen.getByText(/’s note$/)).toBeTruthy();
    expect(screen.getByText('my oat latte')).toBeTruthy();
    expect(screen.getAllByText('Private').length).toBeGreaterThan(0);
    expect(screen.getByText('Merge with…')).toBeTruthy();
  });

  it('saves her note as hers', async () => {
    setViewer(HER);
    money.patch.mockResolvedValue({ transaction: { ...TX, partner_note: 'oat, no sugar' } });
    sheet();
    fireEvent.click(await screen.findByText('Your note'));
    const box = screen.getByLabelText('Your note');
    expect(box.value).toBe('my oat latte');
    fireEvent.change(box, { target: { value: 'oat, no sugar' } });
    fireEvent.blur(box);
    await vi.waitFor(() => expect(money.patch).toHaveBeenCalledWith('/transactions/c1', { note: 'oat, no sugar' }));
  });
});

describe('his private purchase, for her', () => {
  it('is its amount and day, with nothing to press that would be refused', async () => {
    setViewer(HER);
    render(<MemoryRouter><TransactionSheet onClose={() => {}} onChanged={() => {}} onShowShop={() => {}} onOpenShop={() => {}}
      tx={{ ...TX, name: 'A private purchase', merchant_name: null, merchant_key: null, private: true, category: null,
        category_hidden: true, note: '', partner_note: '' }} /></MemoryRouter>);
    expect(await screen.findByText('Only Robin can see what this was or change it.')).toBeTruthy();
    expect(screen.getByText('$6.50')).toBeTruthy();
    for (const name of [/looked over/i, /What it is/, /Your note/, /Shared with/]) {
      expect(screen.queryByRole('button', { name })).toBeNull();
      expect(screen.queryByRole('switch', { name })).toBeNull();
    }
  });

  it('and the monthly subscription check, his, is not asked for', async () => {
    setViewer(HER);
    render(<SubscriptionCheck />);
    expect(money.get).not.toHaveBeenCalled();
  });
});

describe('a shop’s sheet, for her', () => {
  it('reads the name and offers no rename, privacy or merge', async () => {
    setViewer(HER);
    money.get.mockImplementation((path) => Promise.resolve(path === '/shops/e%3Abb' ? {
      key: 'e:bb', name: 'Blue Bottle', bank_name: null, merged: [{ key: 'e:b2', name: 'BLUE BTL' }], month: '2026-11', total: 12,
      count: 2, first: '2026-01-04', new: 0,
      history: Array.from({ length: 12 }, (_, i) => ({ month: `2026-${String(i + 1).padStart(2, '0')}`, spent: 1 })), rule: null, tags: [], streams: [], purchases: [] } : { items: [] }));
    render(<MemoryRouter><ShopSheet shop={{ key: 'e:bb', name: 'Blue Bottle' }} month="2026-11" onClose={() => {}} /></MemoryRouter>);
    expect(await screen.findByText('Category rule')).toBeTruthy();
    expect(screen.queryByText('Merge with…')).toBeNull();
    expect(screen.queryByRole('button', { name: /Unmerge/ })).toBeNull();
    expect(screen.queryByText('Private')).toBeNull();
    expect(screen.queryByRole('form', { name: 'Rename the shop' })).toBeNull();
  });
});

describe('her own plans (2026-11-14: "Give her her own")', () => {
  it('Goals: hers to add, edit, note and remove', async () => {
    setViewer(HER);
    money.get.mockResolvedValue({ items: [{ id: 1, name: 'Her car', target: 9000, has: 300, to_go: 8700, progress: 0.03,
      state: 'no_date', due: null, monthly: null, amounts: [], account: null, unlinked: null }], accounts: [] });
    money.del.mockResolvedValue({ ok: true });
    render(<Goals />);
    expect(await screen.findByText(/Her car/, {}, { timeout: 5000 })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Add a goal' })).toBeTruthy();
    fireEvent.click(screen.getByText(/Her car/));
    expect(await screen.findByRole('button', { name: 'Put aside' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Edit' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Remove' }));
    await vi.waitFor(() => expect(money.del).toHaveBeenCalledWith('/goals/1'));
  });

  it('Trips: hers to add and remove, and the Trip section’s to read', async () => {
    setViewer(HER);
    money.get.mockResolvedValue({ items: [
      { id: 1, name: 'Lisbon', start: '2026-06-01', end: '2026-06-08', source: 'you',
        during: 900, abroad: 0, booked_ahead: 0, booked_ahead_count: 0, total: 900, per_day: 112, categories: [] },
      { id: 2, name: 'Mexico City', start: '2026-09-01', end: '2026-09-07', source: 'trip',
        during: 500, abroad: 0, booked_ahead: 0, booked_ahead_count: 0, total: 500, per_day: 70, categories: [] }] });
    render(<MemoryRouter><Trips /></MemoryRouter>);
    expect(await screen.findByText('Lisbon')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Add a trip' })).toBeTruthy();
    expect(screen.getAllByRole('button', { name: 'Remove' })).toHaveLength(1);
  });

  it('Once a year: no Safe to spend switch', async () => {
    setViewer(HER);
    money.get.mockResolvedValue({ items: [{ id: 1, name: 'Amazon Prime', amount: 139, monthly: 11.58, to_be_ready: 11.58,
      next_date: '2099-03-01' }], yearly_total: 139, monthly: 12, setting: 'on' });
    render(<Yearly />);
    fireEvent.click(await screen.findByRole('button', { name: 'Once a year 1' }));
    fireEvent.click(screen.getByRole('button', { name: 'Once a year 1' }));
    expect(screen.queryByRole('switch')).toBeNull();
  });
});

describe('Activity, for her', () => {
  // Review Nov 20: the CSV button and the row menu's "Make it private…" are his, guarded in the UI.
  it('has no CSV download and no Make it private… in a row’s menu', async () => {
    setViewer(HER);
    money.get.mockImplementation((path) => Promise.resolve(
      path === '/activity' ? { items: [TX], next: null, sort: 'newest', summary: { count: 1, spent: 6.5, income: 0, net: -6.5, unreviewed: 0 } }
        : path === '/review' ? { need_you: [], need_count: 0, sorted: [], sorted_count: 0, auto: null }
          : path === '/overview' ? { accounts: [] } : path === '/categories' ? { items: [] }
            : path.endsWith('/repeats') ? { stream: null, others: [] } : {}));
    render(<MemoryRouter><Activity /></MemoryRouter>);
    const row = (await screen.findAllByRole('button', { name: /Blue Bottle/ })).find((b) => b.matches('.money-tx'));
    expect(screen.queryByRole('button', { name: /Download this list/ })).toBeNull();
    fireEvent.contextMenu(row);
    const menu = await screen.findByRole('menu', {}, { timeout: 5000 });
    expect(within(menu).getAllByRole('menuitem').length).toBeGreaterThan(0);
    expect(within(menu).queryByRole('menuitem', { name: /Make it private/ })).toBeNull();
  });
});
