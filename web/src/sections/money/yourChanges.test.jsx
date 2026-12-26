/**
 * Settings' "Your changes" and "Find a setting" (2026-11-08: "I want easier
 * settings to find anything that has been changed. Which purchases and
 * vendors have been marked as private? Can I mark a single purchase private
 * from a non-private vendor?").
 */
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds, setFolded } from '../../shared/folds.js';
import YourChanges, { countWords } from './YourChanges.jsx';
import FindSetting, { matches } from './FindSetting.jsx';
import Fold from '../../shared/Fold.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const check = vi.fn();
vi.mock('./faceid.js', async (real) => ({ ...(await real()), useFaceId: () => ({ ready: null, check }) }));

const GIFT = { type: 'tx', id: 'gift', date: '2026-10-20', amount: 420, private: true, title: 'Anniversary',
  account: 'Amex ••1004', category: 'Gifts', sub: '', until: '2026-12-25' };
const LOCKED = {
  locked: true, count: 6,
  groups: [
    { id: 'private', title: 'Private', count: 2, parts: [
      { id: 'shops', title: 'Every purchase from this shop', count: 1, items: [], hidden: 0, note: '' },
      { id: 'purchases', title: 'Just this purchase', count: 1, items: [GIFT], hidden: 0, note: '' },
    ] },
    { id: 'names', title: 'Names', count: 2, parts: [
      { id: 'shops', title: 'Shops you renamed', count: 1, hidden: 1, note: '',
        items: [{ type: 'shop_name', id: 4, title: 'Trader Joe’s', bank_name: 'TRADER JOE S #552', count: 3 }] },
      { id: 'merges', title: 'Shops merged into one', count: 1, hidden: 0, note: '',
        items: [{ type: 'merge', key: 'e:bbc', title: 'Blue Bottle Coffee Inc', into: 'Blue Bottle', count: 2 }] },
    ] },
    { id: 'sorting', title: 'Sorting', count: 2, parts: [
      { id: 'by_hand', title: 'Sorted by hand, this purchase only', count: 1, hidden: 0, note: '',
        items: [{ type: 'tx', id: 'tj', date: '2026-10-25', amount: 42, private: false, title: 'Trader Joe’s',
          account: 'Amex ••1004', category: 'Groceries', sub: 'Groceries' }] },
      { id: 'recurring', title: 'Recurring payments you decided on', count: 1, hidden: 0, note: '',
        items: [{ type: 'stream', id: 7, title: 'Netflix', sub: 'Not recurring', answer: 'not_one', cadence: 'monthly',
          kind: 'subscription', account: 'Amex ••1004' }] },
    ] },
    { id: 'notes', title: 'Splits, notes, tags and work', count: 0, parts: [] },
    { id: 'other', title: 'Hidden, targets and alerts', count: 0, parts: [] },
  ],
};
const OPEN = {
  ...LOCKED, locked: false,
  groups: [{ ...LOCKED.groups[0], parts: [
    { ...LOCKED.groups[0].parts[0], items: [{ type: 'private_shop', label: 'Christmas present', shop: 'Catbird', count: 2 }] },
    { ...LOCKED.groups[0].parts[1], items: [{ ...GIFT, shop: 'Tiffany' }] },
  ] }, ...LOCKED.groups.slice(1)],
};
const SHEET_TX = { id: 'gift', date: '2026-10-20', amount: 420, name: 'Anniversary', shown_name: 'Anniversary',
  private: true, private_label: 'Anniversary', kind: 'spend', category: 'gifts', category_name: 'Gifts',
  account_name: 'Amex', account_mask: '1004', note: null, merchant_key: null, pending: 0, shared: 0 };

function answers(path, opts) {
  if (path === '/changes') return Promise.resolve(opts?.headers ? OPEN : LOCKED);
  if (path === '/transactions/gift') return Promise.resolve(SHEET_TX);
  if (path === '/categories') return Promise.resolve({ items: [{ id: 'gifts', name: 'Gifts', kind: 'spend' }] });
  if (path === '/labels') return Promise.resolve({ items: [] });
  if (path.endsWith('/rule')) return Promise.resolve({ rule: null });
  if (path.endsWith('/repeats')) return Promise.resolve({ stream: null, others: [] });
  if (path === '/recurring/7') {
    return Promise.resolve({ stream: { id: 7, name: 'Netflix', cadence: 'monthly', kind: 'subscription', answer: 'not_one',
      last_amount: 15.49, average: 15.49 }, charges: [], prices: [] });
  }
  return Promise.resolve({ items: [] });
}

const show = (props = {}) => render(<MemoryRouter><YourChanges {...props} /></MemoryRouter>);
const group = (name) => screen.getByRole('button', { name: new RegExp(`^${name}`) });

beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  money.get.mockImplementation(answers);
  money.patch.mockResolvedValue({ ok: true });
  check.mockResolvedValue({ 'X-Money-Unlock': 'tok' });
});

describe('Your changes', () => {
  it('folds every group to its title and count, and names nothing private while folded', async () => {
    show();
    expect(await screen.findByRole('heading', { name: 'Your changes' })).toBeTruthy();
    expect(group('Private').getAttribute('aria-expanded')).toBe('false');
    expect(group('Private').textContent).toContain('2');
    expect(screen.getByText('1 shop, every purchase · 1 purchase on its own')).toBeTruthy();
    expect(screen.queryByText('Anniversary')).toBeNull();
    expect(screen.queryByText(/Catbird|Tiffany/)).toBeNull();
    expect(money.get).toHaveBeenCalledWith('/changes', { keep: false });
  });

  it('says plainly that one purchase can be private while its shop stays ordinary', async () => {
    show();
    fireEvent.click(await screen.findByRole('button', { name: /^Private/ }));
    expect(screen.getByText(/Just this purchase hides one purchase’s shop; the shop’s other purchases stay ordinary/))
      .toBeTruthy();
    expect(screen.getByRole('heading', { name: 'Just this purchase 1' })).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'Every purchase from this shop 1' })).toBeTruthy();
    // Locked: the shop is counted, and the purchase is its label, date and amount.
    expect(screen.getByText('Named behind Face ID')).toBeTruthy();
    const row = screen.getByRole('button', { name: 'Anniversary, Tue Oct 20, $420.00: open the purchase' });
    expect(row.textContent).toContain('shows again after Fri Dec 25');
    expect(screen.queryByText(/Tiffany|Catbird/)).toBeNull();
  });

  it('names the shops after Face ID, and forgets them when Private folds', async () => {
    show();
    fireEvent.click(await screen.findByRole('button', { name: /^Private/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Show the shops' }));
    expect(await screen.findByText('Catbird')).toBeTruthy();
    expect(check).toHaveBeenCalled();
    expect(money.get).toHaveBeenCalledWith('/changes', { keep: false, headers: { 'X-Money-Unlock': 'tok' } });
    expect(screen.getByText(/Shop: Tiffany/)).toBeTruthy();
    expect(screen.getByText('Shows as “Christmas present” · 2 purchases')).toBeTruthy();
    fireEvent.click(group('Private'));
    fireEvent.click(group('Private'));
    expect(await screen.findByText('Named behind Face ID')).toBeTruthy();
    expect(screen.queryByText('Catbird')).toBeNull();
    expect(screen.queryByText(/Tiffany/)).toBeNull();
  });

  it('keeps one group open at a time', async () => {
    show();
    fireEvent.click(await screen.findByRole('button', { name: /^Private/ }));
    fireEvent.click(group('Names'));
    await waitFor(() => expect(group('Private').getAttribute('aria-expanded')).toBe('false'));
    expect(group('Names').getAttribute('aria-expanded')).toBe('true');
    expect(screen.queryByText('Anniversary')).toBeNull();
  });

  it('opens a purchase in its own sheet', async () => {
    show();
    fireEvent.click(await screen.findByRole('button', { name: /^Private/ }));
    fireEvent.click(screen.getByRole('button', { name: /^Anniversary, Tue Oct 20/ }));
    await waitFor(() => expect(money.get).toHaveBeenCalledWith('/transactions/gift', { keep: false }));
    expect(await screen.findByRole('button', { name: 'Make it ordinary' })).toBeTruthy();
  });

  // Review Nov 15: a note saved on the way out answered after the close and opened the sheet again.
  it('a note saved on the way out closes the sheet once it is saved, for good', async () => {
    let answer;
    money.patch.mockImplementation(() => new Promise((ok) => { answer = ok; }));
    show();
    fireEvent.click(await screen.findByRole('button', { name: /^Private/ }));
    fireEvent.click(screen.getByRole('button', { name: /^Anniversary, Tue Oct 20/ }));
    fireEvent.click(await screen.findByRole('button', { name: 'Your note, Add' }));
    fireEvent.change(screen.getByLabelText('Your note'), { target: { value: 'Ring' } });
    fireEvent.click(screen.getByRole('button', { name: 'Close purchase' }));
    // Open until the note is saved, then gone for good.
    expect(screen.getByLabelText('Your note')).toBeTruthy();
    await act(async () => { answer({ transaction: { ...SHEET_TX, note: 'Ring' } }); });
    await new Promise((ok) => { setTimeout(ok, 20); });
    expect(screen.queryByRole('button', { name: 'Close purchase' })).toBeNull();
  });

  it('sends a shop’s name, merge or rule to the Settings list that edits it', async () => {
    const onJump = vi.fn();
    show({ onJump });
    fireEvent.click(await screen.findByRole('button', { name: /^Names/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Trader Joe’s: edit in Renamed shops' }));
    expect(onJump).toHaveBeenCalledWith('names');
    fireEvent.click(screen.getByRole('button', { name: /^Blue Bottle Coffee Inc, counts as Blue Bottle/ }));
    expect(onJump).toHaveBeenLastCalledWith('merges');
    expect(screen.getByText('1 more is at a shop kept private.')).toBeTruthy();
  });

  it('puts a payment set aside back, with Undo', async () => {
    show();
    fireEvent.click(await screen.findByRole('button', { name: /^Sorting/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Netflix: It recurs' }));
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/recurring/7', { answer: '' }));
    const said = await screen.findByText('Netflix: recurring again');
    fireEvent.click(within(said).getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.patch).toHaveBeenLastCalledWith('/recurring/7', { answer: 'not_one' }));
    expect(await screen.findByText('Undone')).toBeTruthy();
  });

  // Review Nov 20 (L6): a double tap on Undo sent it twice.
  it('sends Undo once for a double tap, saying Undoing…', async () => {
    show();
    fireEvent.click(await screen.findByRole('button', { name: /^Sorting/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Netflix: It recurs' }));
    const said = await screen.findByText('Netflix: recurring again');
    let back;
    money.patch.mockImplementation(() => new Promise((ok) => { back = ok; }));
    const undo = within(said).getByRole('button', { name: 'Undo' });
    fireEvent.click(undo);
    fireEvent.click(undo);
    expect(await within(said).findByRole('button', { name: 'Undoing…' })).toBeTruthy();
    expect(money.patch.mock.calls.filter(([, body]) => body.answer === 'not_one')).toHaveLength(1);
    await act(async () => { back({ ok: true }); });
    expect(await screen.findByText('Undone')).toBeTruthy();
  });

  it('opens a recurring payment in its sheet', async () => {
    show();
    fireEvent.click(await screen.findByRole('button', { name: /^Sorting/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Netflix, Not recurring: open the payment' }));
    await waitFor(() => expect(money.get).toHaveBeenCalledWith('/recurring/7'));
    expect(await screen.findByRole('button', { name: 'Change it' })).toBeTruthy();
  });

  it('says what an empty group holds', async () => {
    show();
    fireEvent.click(await screen.findByRole('button', { name: /^Splits, notes, tags and work/ }));
    expect(screen.getByText('No splits, notes or tags yet.')).toBeTruthy();
  });

  it('counts in words', () => {
    expect(countWords(LOCKED.groups[1])).toBe('1 shop renamed · 1 merge');
  });
});

describe('Find a setting', () => {
  const PLACES = [
    { key: 'merges', title: 'Merged shops', heading: 'h-merges', folds: ['t:merges'], words: 'merge duplicate' },
    { key: 'targets', title: 'Targets', heading: 'h-targets', folds: ['t:targets'], words: 'budget roll over' },
    { key: 'cafe', title: 'Café Grumpy', where: 'Your changes › Names', heading: 'h-merges', folds: ['t:merges'] },
  ];

  it('matches every word, in titles and the words a place answers to', () => {
    expect(matches(PLACES, 'budget').map((p) => p.key)).toEqual(['targets']);
    expect(matches(PLACES, 'roll budget').map((p) => p.key)).toEqual(['targets']);
    expect(matches(PLACES, 'cafe').map((p) => p.key)).toEqual(['cafe']);
    expect(matches(PLACES, 'budget merge')).toEqual([]);
    expect(matches(PLACES, '  ')).toEqual([]);
  });

  it('opens the matching fold and brings it into view, sending the words nowhere', async () => {
    const scrolled = vi.fn();
    render(
      <>
        <FindSetting places={PLACES} />
        <Fold id="t:merges" title="Merged shops" defaultOpen={false} headingId="h-merges"><p>Inside merges</p></Fold>
      </>);
    document.getElementById('h-merges').scrollIntoView = scrolled;
    const field = screen.getByRole('searchbox', { name: 'Find a setting' });
    fireEvent.change(field, { target: { value: 'duplicate' } });
    expect(screen.getByRole('status').textContent).toBe('1 match');
    fireEvent.click(within(screen.getByRole('list', { name: 'Matching settings' })).getByRole('button', { name: /Merged shops/ }));
    expect(await screen.findByText('Inside merges')).toBeTruthy();
    await waitFor(() => expect(scrolled).toHaveBeenCalled());
    expect(field.value).toBe('');
    expect(money.get).not.toHaveBeenCalled();
    expect(window.location.href).not.toContain('duplicate');
  });

  it('goes to the first match on Return, and says when nothing matches', () => {
    setFolded('t:targets', true);
    render(<FindSetting places={PLACES} />);
    const field = screen.getByRole('searchbox', { name: 'Find a setting' });
    fireEvent.change(field, { target: { value: 'zebra' } });
    expect(screen.getByText('No setting matches “zebra”.')).toBeTruthy();
    fireEvent.change(field, { target: { value: 'budget' } });
    fireEvent.keyDown(field, { key: 'Enter' });
    expect(field.value).toBe('');
  });
});

describe('Settings, with both at the top', () => {
  const SET = {
    '/settings': { cushion: '500', payday: 'auto', face_id: 'on', claude_joint: 'off' },
    '/overview': { accounts: [{ id: 'chk', name: 'Checking', mask: '4821', role: 'checking', joint: 0, owner: 'me',
      hidden: 0, institution_name: 'Bank' }] },
    '/status': { plaid: { ready: true }, vault: { ready: true }, logins: [] },
    '/categories': { items: [{ id: 'eating_out', name: 'Eating out', kind: 'spend', target: null }] },
    '/heads-up': { items: [] },
    '/private-shops': { locked: true, count: 1, items: [] },
    '/face-id': { on: true, devices: [] },
    '/changes': LOCKED,
  };

  it('finds a change by its name and opens its group; and answers the private question', async () => {
    const Settings = (await import('./Settings.jsx')).default;
    money.get.mockImplementation((path) => Promise.resolve(SET[path] ?? { items: [] }));
    render(<MemoryRouter><Settings /></MemoryRouter>);
    const field = await screen.findByRole('searchbox', { name: 'Find a setting' });
    expect(await screen.findByRole('heading', { name: 'Your changes' })).toBeTruthy();
    // The private purchase section says both ways in words.
    const ways = screen.getByRole('list', { name: 'Two ways to keep a purchase private' });
    expect(within(ways).getByText('Just this purchase')).toBeTruthy();
    expect(within(ways).getByText('Every purchase from this shop')).toBeTruthy();
    expect(within(ways).getByText(/the shop’s other purchases stay ordinary/)).toBeTruthy();
    // A renamed shop, found by its own name, opens Names.
    fireEvent.change(field, { target: { value: 'trader' } });
    const found = screen.getByRole('list', { name: 'Matching settings' });
    fireEvent.click(within(found).getAllByRole('button')[0]);
    await waitFor(() => expect(group('Names').getAttribute('aria-expanded')).toBe('true'));
    // A card by what it is for: Targets for "budget".
    fireEvent.change(field, { target: { value: 'budget' } });
    expect(within(screen.getByRole('list', { name: 'Matching settings' })).getByRole('button', { name: /^Targets/ }))
      .toBeTruthy();
    // Never a private shop's name in the index, nor the words in a request.
    fireEvent.change(field, { target: { value: 'anniversary' } });
    expect(screen.getByRole('list', { name: 'Matching settings' })).toBeTruthy();
    expect(money.get.mock.calls.some(([path]) => /trader|budget|anniversary/i.test(path))).toBe(false);
  });
});

describe('who changed it (apps/money/who.py)', () => {
  it('names her on a rule, a purchase and a category she changed, and counts what she looked over', async () => {
    const lib = await import('./lib.js');
    lib.setPartnerName('Jordan');
    const BY_HER = {
      locked: false, count: 4,
      groups: [
        { id: 'sorting', title: 'Sorting', count: 3, parts: [
          { id: 'rules', title: 'Shop rules', count: 1, hidden: 0, note: '',
            items: [{ type: 'rule', id: 3, title: 'Blue Bottle', category: 'Coffee', by: 'partner' }] },
          { id: 'by_hand', title: 'Sorted by hand, this purchase only', count: 1, hidden: 0, note: '',
            items: [{ type: 'tx', id: 'tj', date: '2026-10-25', amount: 42, private: false, title: 'Trader Joe’s',
              account: 'Amex ••1004', category: 'Groceries', sub: 'Groceries', by: 'partner' }] },
          { id: 'looked_by_partner', title: 'Looked over by Jordan', count: 2, hidden: 0, note: '', items: [] },
        ] },
        { id: 'other', title: 'Hidden, targets and alerts', count: 1, parts: [
          { id: 'categories', title: 'Hidden categories', count: 1, hidden: 0, note: '',
            items: [{ type: 'category', id: 'coffee', title: 'Coffee', by: 'me' }] },
        ] },
      ],
    };
    expect(countWords(BY_HER.groups[0])).toBe('1 shop rule · 1 sorted by hand · 2 looked over by Jordan');
    money.get.mockResolvedValue(BY_HER);
    render(<MemoryRouter><YourChanges faceOn={false} /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: /Sorting/ }));
    expect(await screen.findByText('Always Coffee · by Jordan')).toBeTruthy();
    expect(screen.getByText(/Groceries · by Jordan/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /Hidden, targets and alerts/ }));
    expect(await screen.findByText('Hidden')).toBeTruthy();
    expect(screen.queryByText(/Hidden · by/)).toBeNull();
  });
});
