/**
 * Looking over, fast, and how far a category change goes (owner,
 * 2026-11-06; Copilot's review and "apply to similar"): the ask after a
 * change, names containing words, Mark all looked over with Undo, and the
 * Mac's keys.
 */
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { __testing, installShortcuts } from '../../shared/shortcuts.js';
import { resetFolds } from '../../shared/folds.js';
import Activity from './Activity.jsx';
import TransactionSheet from './TransactionSheet.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const CATS = [{ id: 'eating_out', name: 'Eating out', kind: 'spend' }, { id: 'shopping', name: 'Shopping', kind: 'spend' }];
const TX = (over = {}) => ({
  id: 't1', date: '2026-11-02', amount: 30, name: 'AMZN MKTP US*2K4', merchant_name: 'Amazon', kind: 'spend',
  category: 'eating_out', category_name: 'Eating out', category_source: 'plaid', category_reason: 'Your bank’s guess',
  guess: 1, account_name: 'Amex', account_mask: '1004', private: false, pending: 0, note: '', shared: 0,
  looked_at: null, merchant_key: 'amazon', ...over,
});

beforeEach(() => {
  vi.clearAllMocks();
  money.get.mockImplementation((path) => Promise.resolve(
    path === '/categories' ? { items: CATS } : path === '/labels' ? { items: [] }
      : path.endsWith('/rule') ? { rule: null } : path.endsWith('/repeats') ? { stream: null, suggested: 'monthly' } : {}));
});

const sheet = (tx) => render(<MemoryRouter><TransactionSheet tx={tx} onClose={() => {}} onChanged={() => {}} /></MemoryRouter>);

async function change(tx, to = 'shopping') {
  money.patch.mockResolvedValue({ transaction: { ...tx, category: to }, offer_rule: null });
  sheet(tx);
  fireEvent.click(await screen.findByRole('button', { name: /^Category, / }));
  const select = await screen.findByLabelText('Category');
  await waitFor(() => expect(within(select).getByRole('option', { name: 'Shopping' })).toBeTruthy());
  fireEvent.change(select, { target: { value: to } });
  return screen.findByRole('group', { name: 'Use Shopping for…' });
}

describe('after a category change', () => {
  it('asks how far it goes, and Just this one leaves it at that', async () => {
    const ask = await change(TX());
    expect(within(ask).getByRole('button', { name: 'Every Amazon' })).toBeTruthy();
    fireEvent.click(within(ask).getByRole('button', { name: 'Just this one' }));
    expect(screen.queryByRole('group', { name: 'Use Shopping for…' })).toBeNull();
    expect(money.post).not.toHaveBeenCalledWith('/rules', expect.anything());
  });

  it('Every Amazon makes the shop rule', async () => {
    money.post.mockResolvedValue({ ok: true, changed: 1, id: 4 });
    const ask = await change(TX());
    fireEvent.click(within(ask).getByRole('button', { name: 'Every Amazon' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/rules', { transaction_id: 't1', category: 'shopping' }));
  });

  it('Names containing starts from the bank’s words, counts what they find, then makes the rule', async () => {
    money.post.mockImplementation((path) => Promise.resolve(path === '/name-rules/preview'
      ? { matches: 12, would_change: 4 } : { ok: true, id: 7, changed: 4 }));
    const ask = await change(TX());
    fireEvent.click(within(ask).getByRole('button', { name: 'Names containing…' }));
    const field = screen.getByLabelText('Bank names containing');
    expect(field.value).toBe('AMZN MKTP US*2K4');
    fireEvent.change(field, { target: { value: 'AMZN MKTP' } });
    expect(await screen.findByText(/Finds 12 purchases you didn’t sort by hand; 4 would move to Shopping/)).toBeTruthy();
    expect(money.post).toHaveBeenCalledWith('/name-rules/preview', { transaction_id: 't1', pattern: 'AMZN MKTP', category: 'shopping' });
    fireEvent.click(screen.getByRole('button', { name: 'Make the rule' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/name-rules', { transaction_id: 't1', pattern: 'AMZN MKTP', category: 'shopping' }));
    expect(await screen.findByText('Names containing “AMZN MKTP” go to Shopping, and 4 earlier purchases moved')).toBeTruthy();
  });

  it('a private purchase is offered only its shop, never by name', async () => {
    const ask = await change(TX({ private: true, private_label: 'A present', name: 'A present', merchant_name: null }));
    expect(within(ask).getByRole('button', { name: 'Every purchase there' })).toBeTruthy();
    expect(within(ask).queryByRole('button', { name: 'Names containing…' })).toBeNull();
    expect(screen.queryByText(/AMZN|Amazon/)).toBeNull();
  });

  it('a new purchase can be marked looked over from its sheet', async () => {
    money.patch.mockResolvedValue({ transaction: TX({ guess: 0, looked_at: '2026-11-06T10:00:00Z' }) });
    sheet(TX({ guess: 0 }));
    expect(screen.queryByRole('button', { name: 'Looks right' })).toBeNull();
    fireEvent.click(await screen.findByRole('button', { name: 'Mark looked over' }));
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/transactions/t1', { looked: true }));
  });

  it('a guess wears its tag, and Looks right accepts it as Approve does, with Undo', async () => {
    const onChanged = vi.fn();
    money.post.mockImplementation((path) => Promise.resolve(path === '/review/accept' ? { accepted: 1, guessed: ['t1'] } : { restored: 1 }));
    render(<MemoryRouter><TransactionSheet tx={TX()} onClose={() => {}} onChanged={onChanged} /></MemoryRouter>);
    expect(await screen.findByRole('button', { name: 'Category, Eating out, Guess' })).toBeTruthy();
    // One primary action, and no Mark looked over beside it.
    expect(screen.queryByRole('button', { name: 'Mark looked over' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Looks right' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/review/accept', { ids: ['t1'] }));
    expect(onChanged).toHaveBeenCalledWith(expect.objectContaining({ id: 't1', guess: 0, looked_at: expect.any(String) }));
    expect(await screen.findByText('Looked over, in Eating out')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/review/unaccept', { ids: ['t1'], guessed: ['t1'] }));
    expect(onChanged).toHaveBeenLastCalledWith(TX());
  });

  it('Looked over is a switch that goes both ways, and an error shows by the row it came from', async () => {
    money.patch.mockRejectedValueOnce(new Error('Offline')).mockResolvedValue({ transaction: TX({ looked_at: null }) });
    sheet(TX({ looked_at: '2026-11-06T10:00:00Z' }));
    const looked = await screen.findByRole('switch', { name: 'Looked over' });
    expect(looked.checked).toBe(true);
    fireEvent.click(looked);
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/transactions/t1', { looked: false }));
    const row = looked.closest('li');
    expect((await within(row).findByRole('alert')).textContent).toBe('Offline');
  });
});

describe('the purchase sheet’s Work expense switch', () => {
  it('flags with Undo, and says what Spending does about it', async () => {
    money.post.mockResolvedValue({ changed: 1, undo: 77 });
    const onChanged = vi.fn();
    render(<MemoryRouter><TransactionSheet tx={TX()} onClose={() => {}} onChanged={onChanged} /></MemoryRouter>);
    const work = await screen.findByRole('switch', { name: 'Work expense' });
    expect(work.checked).toBe(false);
    fireEvent.click(work);
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/work/flag', { ids: ['t1'], on: true }));
    expect(await screen.findByText('Marked as a work expense: Spending leaves it out')).toBeTruthy();
    expect(onChanged).toHaveBeenLastCalledWith(expect.objectContaining({ id: 't1', work: 1 }));
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/work/undo', { undo: 77 }));
    await waitFor(() => expect(onChanged).toHaveBeenLastCalledWith(expect.objectContaining({ id: 't1', work: 0 })));
  });

  it('shows an error by its own row', async () => {
    money.post.mockRejectedValueOnce(new Error('Offline'));
    sheet(TX({ work: 1 }));
    const work = await screen.findByRole('switch', { name: 'Work expense' });
    expect(work.checked).toBe(true);
    fireEvent.click(work);
    expect((await within(work.closest('li')).findByRole('alert')).textContent).toBe('Offline');
  });
});

describe('Activity, looked over fast', () => {
  const PAGE = (items, summary) => ({ items, next: null, sort: 'newest', summary });
  let uninstall;
  beforeEach(() => {
    __testing.reset();
    money.get.mockImplementation((path) => Promise.resolve(
      path === '/activity' ? PAGE([TX(), TX({ id: 't2', name: 'BLUE BOTTLE', merchant_name: 'Blue Bottle', merchant_key: 'bb' })],
        { count: 2, spent: 60, income: 100, net: 40, unreviewed: 2748 })
        : path === '/review' ? { need_you: [], sorted: [] }
          : path === '/overview' ? { accounts: [] } : path === '/categories' ? { items: CATS } : {}));
  });
  afterEach(() => { uninstall?.(); uninstall = null; delete window.matchMedia; });

  it('marks everything still new, and Undo puts it back', async () => {
    money.post.mockImplementation((path) => Promise.resolve(path === '/review/accept-all'
      ? { accepted: 2748, ids: ['t1', 't2'] } : { restored: 2 }));
    render(<MemoryRouter><Activity /></MemoryRouter>);
    expect(await screen.findByText('New in all · 2,748')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Mark all looked over' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/review/accept-all', { sort: 'newest' }));
    expect(await screen.findByText('2,748 looked over')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /^Undo(:|$)/ }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/review/unaccept', { ids: ['t1', 't2'], guessed: [] }));
  });

  it('a filtered list says its net, and marks only what it shows', async () => {
    money.post.mockResolvedValue({ accepted: 2, ids: ['t1', 't2'] });
    render(<MemoryRouter initialEntries={['/money?show=spending']}><Activity /></MemoryRouter>);
    expect(await screen.findByText('+$40.00 net')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Mark all 2,748 looked over' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/review/accept-all', { kind: 'spend,refund', sort: 'newest' }));
  });

  it('a new purchase wears a dot, and on the Mac J moves and R marks it looked over, in place', async () => {
    window.matchMedia = (q) => ({ matches: q.includes('pointer: fine'), media: q, addEventListener() {}, removeEventListener() {} });
    uninstall = installShortcuts(document);
    money.patch.mockResolvedValue({ transaction: TX({ looked_at: '2026-11-06T10:00:00Z' }) });
    render(<MemoryRouter><Activity /></MemoryRouter>);
    const first = await screen.findByRole('button', { name: /Amazon\s*\(new\)/ });
    act(() => { fireEvent.keyDown(document.body, { key: 'j' }); });
    expect(document.activeElement).toBe(first);
    act(() => { fireEvent.keyDown(document.activeElement, { key: 'r' }); });
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/transactions/t1', { looked: true }));
    await waitFor(() => expect(screen.queryByRole('button', { name: /Amazon\s*\(new\)/ })).toBeNull());
    // Still there, still first: the list doesn't jump.
    const rows = screen.getAllByRole('button', { name: /Amazon|Blue Bottle/ }).filter((b) => b.matches('.money-tx'));
    expect(rows[0].textContent).toContain('Amazon');
    act(() => { fireEvent.keyDown(document.activeElement, { key: 'j' }); });
    expect(document.activeElement.textContent).toContain('Blue Bottle');
  });
});

describe('To look over, in waves', () => {
  // 2026-11-06: 237 needing him, "Why can't I collapse it? Why
  // can't I multi select for approval so that I can do it in waves?"
  const PAGE = { items: [], next: null, sort: 'newest', summary: { count: 0, spent: 0, income: 0, net: 0, unreviewed: 2745 } };
  const NEED = Array.from({ length: 30 }, (_, i) => TX({ id: `n${i}`, name: `Shop ${i}`, merchant_name: `Shop ${i}`,
    amount: 10 + i, category_source: 'claude' }));
  let need;
  beforeEach(() => {
    resetFolds();
    need = NEED;
    money.get.mockImplementation((path) => Promise.resolve(
      path === '/activity' ? PAGE
        : path === '/review' ? { need_you: need, sorted: [TX({ id: 's1', guess: 0 })] }
          : path === '/overview' ? { accounts: [] } : path === '/categories' ? { items: CATS } : {}));
  });
  const rowsShown = () => screen.getAllByRole('button').filter((b) => b.matches('.money-tx'));

  it('shows 25 at a time, and the next 5 on asking', async () => {
    render(<MemoryRouter><Activity /></MemoryRouter>);
    await screen.findByText('Need you · 30');
    expect(rowsShown()).toHaveLength(25);
    fireEvent.click(screen.getByRole('button', { name: 'Show 5 more of 30' }));
    expect(rowsShown()).toHaveLength(30);
  });

  it('folds to its title and count, says what it holds, and stays folded', async () => {
    const { unmount } = render(<MemoryRouter><Activity /></MemoryRouter>);
    // The live toggle, tapped until it folds: the card can redraw between
    // finding it and the tap (CI, Nov 7).
    const toggle = () => screen.getByRole('button', { name: 'To look over 30' });
    await screen.findByRole('button', { name: 'To look over 30' });
    await waitFor(() => {
      if (toggle().getAttribute('aria-expanded') !== 'false') fireEvent.click(toggle());
      expect(toggle().getAttribute('aria-expanded')).toBe('false');
    }, { timeout: 5000 });
    expect(screen.queryByText('Need you · 30')).toBeNull();
    expect(screen.getByText('30 need you · 1 sorted for you · 2,745 new in all')).toBeTruthy();
    unmount();
    render(<MemoryRouter><Activity /></MemoryRouter>);
    expect((await screen.findByRole('button', { name: 'To look over 30' })).getAttribute('aria-expanded')).toBe('false');
  });

  it('picks a few, adds them up, accepts just those, and Undo makes them guesses again', async () => {
    money.post.mockImplementation((path, body) => Promise.resolve(path === '/review/accept'
      ? { accepted: body.ids.length, guessed: body.ids } : { restored: 2 }));
    render(<MemoryRouter><Activity /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Select' }));
    expect(screen.getByText('Tap purchases to select them')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Accept' }).disabled).toBe(true);
    const first = screen.getByRole('button', { name: /Shop 0\b/ });
    fireEvent.click(first);
    fireEvent.click(screen.getByRole('button', { name: /Shop 2\b/ }));
    // A pick doesn't open the purchase; it's pressed.
    expect(first.getAttribute('aria-pressed')).toBe('true');
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(screen.getByText('2 selected · $22.00')).toBeTruthy();
    need = NEED.slice(1, 2).concat(NEED.slice(3));
    fireEvent.click(screen.getByRole('button', { name: 'Accept 2' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/review/accept', { ids: ['n0', 'n2'] }));
    expect(await screen.findByText('2 looked over')).toBeTruthy();
    expect(await screen.findByText('Need you · 28')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /^Undo(:|$)/ }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/review/unaccept', { ids: ['n0', 'n2'], guessed: ['n0', 'n2'] }));
  });

  it('Accept and remember shops sends shops, says what else it looked over, and Undo takes the rules away', async () => {
    money.post.mockImplementation((path) => Promise.resolve(path === '/review/accept'
      ? { accepted: 2, guessed: ['n0', 'n2'], ids: ['n0', 'n2', 'e1', 'e2', 'e3'], rules: [4, 5], shops: 2, earlier: 3 }
      : { restored: 5 }));
    render(<MemoryRouter><Activity /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Select' }));
    expect(screen.getByRole('button', { name: 'Accept and remember shops' }).disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: /Shop 0\b/ }));
    fireEvent.click(screen.getByRole('button', { name: /Shop 2\b/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Accept and remember shops' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/review/accept', { ids: ['n0', 'n2'], shops: true }));
    expect(await screen.findByText('2 looked over · 3 earlier from the same shops · 2 shops sort themselves from now on'))
      .toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /^Undo(:|$)/ }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/review/unaccept',
      { ids: ['n0', 'n2', 'e1', 'e2', 'e3'], guessed: ['n0', 'n2'], rules: [4, 5] }));
  });

  it('selects the wave shown in one tap, and Done leaves Select with nothing picked', async () => {
    render(<MemoryRouter><Activity /></MemoryRouter>);
    fireEvent.click(await screen.findByRole('button', { name: 'Select' }));
    fireEvent.click(screen.getByRole('button', { name: 'Select these 25' }));
    expect(screen.getByText(/^25 selected · /)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Clear these' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    expect(screen.queryByText(/selected/)).toBeNull();
    // Out of Select, a row opens its purchase again.
    expect(screen.getByRole('button', { name: /^Shop 0\b/ }).getAttribute('aria-pressed')).toBeNull();
  });
});

describe('in Settings', () => {
  it('lists names-containing rules to change or remove, and a private one without its words', async () => {
    const SET = {
      '/settings': { cushion: '500', payday: 'auto', face_id: 'off' },
      '/overview': { accounts: [] },
      '/status': { plaid: { ready: true }, vault: { ready: true }, logins: [] },
      '/categories': { items: CATS },
      '/heads-up': { items: [] },
      '/private-shops': { locked: true, count: 0, items: [] },
      '/rules': { items: [], names: [{ id: 3, pattern: 'AMZN', category: 'shopping', category_name: 'Shopping' },
        { id: 4, pattern: null, category: 'eating_out', category_name: 'Eating out' }] },
    };
    money.get.mockImplementation((path) => Promise.resolve(SET[path]));
    money.patch.mockResolvedValue({ ok: true, changed: 2 });
    money.del.mockResolvedValue({ ok: true });
    const Settings = (await import('./Settings.jsx')).default;
    render(<MemoryRouter><Settings /></MemoryRouter>);
    const list = await screen.findByRole('list', { name: 'Rules on bank names' });
    expect(within(list).getByText('Names containing “AMZN”')).toBeTruthy();
    expect(within(list).getByText('Private: they match a private purchase')).toBeTruthy();
    fireEvent.change(within(list).getByLabelText('Category for Names containing “AMZN”'), { target: { value: 'eating_out' } });
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/name-rules/3', { category: 'eating_out' }));
    // Stop waits for the change before it (each shows it is saving).
    const stop = within(list).getByRole('button', { name: 'Stop Names containing “AMZN”' });
    await waitFor(() => expect(stop.disabled).toBe(false));
    fireEvent.click(stop);
    await waitFor(() => expect(money.del).toHaveBeenCalledWith('/name-rules/3'));
  });
});
